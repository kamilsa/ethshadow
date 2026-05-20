#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/../.." && pwd)"

run_dir="${1:-}"
if [[ -z "$run_dir" ]]; then
  search_roots=("$repo_root")
  if [[ -d "$repo_root/outputs" ]]; then
    search_roots+=("$repo_root/outputs")
  fi

  run_dir="$(
    find "${search_roots[@]}" -maxdepth 1 -type d -name 'data-*prometheus*' -printf '%T@ %p\n' \
      | sort -nr \
      | awk 'NR == 1 {print $2}'
  )"
fi

if [[ -z "$run_dir" ]]; then
  echo "No Prometheus run directory found. Pass one explicitly, for example:"
  echo "  $0 outputs/data-prysm-supernodes-fullnodes-blobs-prometheus-run3"
  exit 1
fi

run_dir="$(cd "$run_dir" && pwd)"
mapfile -t prometheus_dirs < <(
  find "$run_dir" -mindepth 2 -maxdepth 2 -type d -path "$run_dir/node*monitoring/prometheus" | sort
)
if [[ "${#prometheus_dirs[@]}" -ne 1 ]]; then
  echo "Expected one Prometheus data directory under $run_dir/node*monitoring/prometheus, found ${#prometheus_dirs[@]}"
  printf '  %s\n' "${prometheus_dirs[@]}"
  exit 1
fi
prometheus_src="${prometheus_dirs[0]}"

viewer_dir="$repo_root/.metrics-viewer/$(basename "$run_dir")"
rm -rf "$viewer_dir"
mkdir -p "$viewer_dir"
cp -a "$prometheus_src" "$viewer_dir/prometheus"

export ETHSHADOW_PROMETHEUS_DATA="$viewer_dir/prometheus"
export ETHSHADOW_UID="$(id -u)"
export ETHSHADOW_GID="$(id -g)"

if docker compose version >/dev/null 2>&1; then
  compose=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
  compose=(docker-compose)
else
  echo "Docker Compose is required. Install the Docker Compose plugin or docker-compose."
  exit 1
fi

"${compose[@]}" -p ethshadow-metrics-viewer -f "$script_dir/docker-compose.yml" up -d

cat <<EOF
Metrics viewer started from:
  $run_dir

Prometheus: http://localhost:${ETHSHADOW_PROMETHEUS_PORT:-9090}
Grafana:    http://localhost:${ETHSHADOW_GRAFANA_PORT:-3000}
Login:      ${ETHSHADOW_GRAFANA_USER:-admin} / ${ETHSHADOW_GRAFANA_PASSWORD:-admin}

Dashboards are provisioned under the Ethshadow folder. The default time range is
2000-01-01 00:00:00 UTC to 2000-01-01 00:10:00 UTC, which matches Shadow runs.
EOF
