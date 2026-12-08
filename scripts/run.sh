#!/usr/bin/env bash
# Generate and run one pq-devnet-2-shaped simulation.
#
#   scripts/run.sh <scenario> <epochs> <out-dir> [gen_config.py options...]
#
# Environment:
#   BIN_DIR       directory with lighthouse-sim, lcli-sim, geth, otlp-sink, ethshadow  (required)
#   PROVER_MODEL  JSON model of the mock prover                                       (required)
#   KEYS_ROOT     where key material is kept between runs       (default: <out-dir>/../keys)
#   PARALLELISM   Shadow worker threads              (default: every CPU the run may use)
#   CPUS          taskset CPU list the whole run is pinned to   (default: no pinning)
#   GEN_ONLY=1    stop after generating the Shadow configuration
#   SHADOW_ARGS   further options for Shadow
#
# Writes <out-dir>/{config.yaml,config.yaml.manifest.json,run.json,mem.tsv,mem-procs.tsv,shadow.log} next to
# what ethshadow and Shadow write there.
set -euo pipefail

scenario=$1; epochs=$2; out=$3; shift 3
gen_args="$*"
here=$(cd "$(dirname "$0")" && pwd)
: "${BIN_DIR:?}" "${PROVER_MODEL:?}"
CHAIN_ID=3151908

if [ -e "$out" ]; then echo "run.sh: $out exists; runs are never overwritten" >&2; exit 1; fi
parent=$(mkdir -p "$(dirname "$out")" && cd "$(dirname "$out")" && pwd)
out=$parent/$(basename "$out")
keys=${KEYS_ROOT:-$parent/keys}/$scenario
staging=$(mktemp -d "$parent/.staging.XXXXXX")
trap 'rm -rf "$staging"' EXIT

pin=()
if [ -n "${CPUS:-}" ]; then
  pin=(taskset -c "$CPUS")
fi
# Shadow runs on ONE worker thread unless told otherwise (its "0" does not mean all cores).
: "${PARALLELISM:=$("${pin[@]}" nproc)}"

nodes=$(python3 "$here/gen_config.py" --scenario "$scenario" --epochs "$epochs" \
  --bin-dir "$BIN_DIR" --keys-dir "$keys" --prover-model "$PROVER_MODEL" \
  --parallelism "$PARALLELISM" --out "$staging/config.yaml" "$@")

# Keys depend on the node layout and the chain only; keep them for the next run of the scenario.
if [ ! -f "$keys/.done" ] || [ "$(cat "$keys/.done")" != "$nodes" ]; then
  rm -rf "$keys"; mkdir -p "$(dirname "$keys")"
  t0=$(date +%s)
  "${pin[@]}" "$BIN_DIR/lcli-sim" pq-sim-keys --out "$keys" --nodes "$nodes" --chain-id $CHAIN_ID
  echo "$nodes" > "$keys/.done"
  echo "run.sh: keys for $nodes in $(( $(date +%s) - t0 )) s"
fi

"$BIN_DIR/ethshadow" -d "$out" --gen-only "$staging/config.yaml"
mv "$staging/config.yaml" "$staging/config.yaml.manifest.json" "$out/"
[ "${GEN_ONLY:-0}" = 1 ] && { echo "run.sh: generated $out"; exit 0; }

# Resident memory by program every 10 s (kB): the processes Shadow manages are its children.
(
  printf 'unix_s\tshadow\tbeacon\tvalidator\tgeth\tother\tmem_available\n'
  while sleep 10; do
    ps -eo rss=,args= | awk -v now="$(date +%s)" -v avail="$(awk '/MemAvailable/ {print $2}' /proc/meminfo)" -v bin="$BIN_DIR" '
      index($0, bin "/lighthouse-sim") && / beacon_node / { bn += $1; next }
      index($0, bin "/lighthouse-sim") && / (validator_client|vc) / { vc += $1; next }
      index($0, bin "/lighthouse-sim") { other += $1; next }
      index($0, bin "/geth") { geth += $1; next }
      index($0, bin "/otlp-sink") { other += $1; next }
      $2 ~ /(^|\/)shadow$/ { shadow += $1 }
      END { printf "%d\t%d\t%d\t%d\t%d\t%d\t%d\n", now, shadow, bn, vc, geth, other, avail }'
    # Once a minute, every process on its own: resident kB, CPU seconds so far, role, node.
    if [ $(( $(date +%s) / 10 % 6 )) = 0 ]; then
      ps -eo rss=,cputimes=,args= | awk -v now="$(date +%s)" -v bin="$BIN_DIR" -v run="$out/" '
        index($0, bin "/") {
          role = "other"
          if ($0 ~ / beacon_node /) role = "beacon"; else if ($0 ~ / validator_client /) role = "validator"
          else if ($0 ~ / boot_node /) role = "bootnode"; else if (index($3, "/geth")) role = "geth"
          else if (index($3, "/otlp-sink")) role = "sink"
          node = "?"; at = index($0, run "node")
          if (at) { node = substr($0, at + length(run)); sub(/[\/ "].*/, "", node) }
          printf "%d\t%d\t%d\t%s\t%s\n", now, $1, $2, role, node
        }' >> "$out/mem-procs.tsv"
    fi
  done
) > "$out/mem.tsv" &
sampler=$!
trap 'kill $sampler 2>/dev/null || true; rm -rf "$staging"' EXIT

start=$(date +%s)
status=0
"${pin[@]}" shadow ${SHADOW_ARGS:-} -d "$out/shadow" "$out/shadow.yaml" > "$out/shadow.log" 2>&1 || status=$?
end=$(date +%s)
kill $sampler 2>/dev/null || true

cat > "$out/run.json" <<EOF
{"scenario": "$scenario", "epochs": $epochs, "gen_args": "$gen_args", "shadow_exit": $status, "wall_s": $((end - start)),
 "start_unix": $start, "cpus": "${CPUS:-all}", "parallelism": $PARALLELISM,
 "host": "$(hostname)", "shadow": "$(shadow --version | head -1)",
 "lighthouse_sha256": "$(sha256sum "$BIN_DIR/lighthouse-sim" | cut -d' ' -f1)",
 "geth_sha256": "$(sha256sum "$BIN_DIR/geth" | cut -d' ' -f1)",
 "prover_model": $(cat "$PROVER_MODEL")}
EOF
echo "run.sh: shadow exit $status after $((end - start)) s -> $out"
exit $status
