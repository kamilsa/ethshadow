# Ethshadow: Discrete-event Ethereum network simulator

<!--- ANCHOR: overview (for mdbook) -->

Ethshadow is a tool to easily configure and run simulated Ethereum networks. Under the hood, it uses
[Shadow](https://shadow.github.io/), a discrete-event network simulator that enables us to run simulations with actual
Ethereum clients instead of specifically written simulation code.

The advantages of using Ethshadow are as follows.

1. It already includes everything in the simulation (e.g. libp2p, discv5, etc).
2. It uses the same software as the mainnet and the public testnets.
3. If there is any upgades in the supported clients, we can integrate those upgrades easily in the simulation.

If you want to simulate a new Ethereum protocol, what you need to do is just to implement it in supported clients and
run it using this simulator.

<!--- ANCHOR_END: overview (for mdbook) -->

## Quickstart

We assume that you already have Go, Rust, Docker, and `bazelisk` installed.

Install Shadow
```sh
sudo apt-get install -y cmake findutils libclang-dev libc-dbg libglib2.0-0 libglib2.0-dev make netbase python3 python3-networkx xz-utils util-linux gcc g++
git clone https://github.com/shadow/shadow.git
cd shadow
./setup build --clean
./setup install
echo 'export PATH="${PATH}:/home/${USER}/.local/bin"' >> ~/.bashrc && source ~/.bashrc
cd ..
```

Install Ethshadow.
```sh
git clone https://github.com/ethereum/ethshadow.git
cd ethshadow
cargo install --path .
cd ..
```

Build the client binaries used by the local Fulu network.

The Prysm/Lighthouse Fulu config below references executables in `./bin`. Build clients from branches that include
Fulu support, then copy or symlink the resulting binaries into this repository:

```sh
# Lighthouse, built from the upstream development branch with Fulu support.
sudo apt update && sudo apt install -y git gcc g++ make cmake pkg-config llvm-dev libclang-dev clang
git clone https://github.com/sigp/lighthouse.git
cd lighthouse
git checkout unstable
make
make install-lcli
cd ../ethshadow
mkdir -p bin
cp ../lighthouse/target/release/lighthouse ./bin/lighthouse
cp ../lighthouse/target/release/lcli ./bin/lcli

# Prysm, built from the partial-cells branch.
cd ..
git clone https://github.com/OffchainLabs/prysm.git
cd prysm
git checkout prysm/partial-cells-current
bazelisk build //cmd/beacon-chain:beacon-chain //cmd/validator:validator
cd ../ethshadow
cp ../prysm/bazel-bin/cmd/beacon-chain/beacon-chain_/beacon-chain ./bin/prysm
cp ../prysm/bazel-bin/cmd/validator/validator_/validator ./bin/prysm_vc

# Geth, built from a branch with Fulu Engine API support.
cd ..
git clone https://github.com/ethereum/go-ethereum.git
cd go-ethereum
make all
cd ../ethshadow
cp ../go-ethereum/build/bin/geth ./bin/geth
cp ../go-ethereum/build/bin/bootnode ./bin/bootnode

ls -l ./bin/{bootnode,geth,lcli,lighthouse,prysm,prysm_vc}
```

Create the Prysm/Lighthouse Fulu network config as `prysm-lighthouse-small.yaml`.

```yaml
general:
  stop_time: 8 min
  progress: true
  heartbeat_interval: 1m

experimental:
  runahead: 20ms
  use_memory_manager: true

ethereum:
  validators: 30
  genesis:
    generator_image: ethpandaops/ethereum-genesis-generator:6.0.5
    delay: 5
    electra_epoch: 0
    fulu_epoch: 0
  nodes:
    - location: europe
      reliability: reliable
      tag: boot
      clients:
        el: geth_bootnode
        cl: lighthouse_bootnode
    - location: europe
      reliability: reliable
      tag: prysm
      clients:
        el: geth
        cl: prysm
        vc: prysm_vc
    - location: europe
      reliability: reliable
      tag: lighthouse
      clients:
        el: geth
        cl: lighthouse
        vc: lighthouse_vc
  clients:
    geth:
      type: geth
      executable: ./bin/geth
    geth_bootnode:
      type: geth_bootnode
      executable: ./bin/bootnode
    lighthouse:
      type: lighthouse
      executable: ./bin/lighthouse
    lighthouse_vc:
      type: lighthouse_vc
      executable: ./bin/lighthouse
    lighthouse_bootnode:
      type: lighthouse_bootnode
      executable: ./bin/lighthouse
      lcli_executable: ./bin/lcli
    prysm:
      type: prysm
      executable: ./bin/prysm
    prysm_vc:
      type: prysm_vc
      executable: ./bin/prysm_vc
```

Run the simulation. Use a new `-d` directory for each run, or remove the previous output directory first.

```sh
ethshadow -d data-prysm-lighthouse-fulu prysm-lighthouse-small.yaml
```

The run is healthy when Shadow prints `** Shadow completed successfully`. The generated chain config is written to
`data-prysm-lighthouse-fulu/metadata/config.yaml`; for this network, `ELECTRA_FORK_EPOCH` and `FULU_FORK_EPOCH` should
both be `0`, and `GLOAS_FORK_EPOCH` should be `18446744073709551615`.

Client logs are under `data-prysm-lighthouse-fulu/shadow/hosts`. The most useful files for this setup are the Prysm
beacon node stderr under `node1prysm`, the Lighthouse beacon node stdout under `node2lighthouse`, and each node's Geth
stderr. Low peer-count, missing subnet peer, and Shadow filesystem watcher warnings are expected in this tiny network.

## Supported clients

<!--- ANCHOR: supported-clients (for mdbook) -->

✅ = Available, works out-of-the-box with latest release

🚧 = Available, works with modifications (see subpage for details)

❌ = Unavailable, does not currently work

❔ = Unavailable, not yet tested

A client is considered to work if it can follow the chain and perform the necessary duties for validating. Other
features might not work.

### Execution Layer

| Name                         | Node | Boot Node | Latest tested version |
|------------------------------|:----:|:---------:|:---------------------:|
| Besu                         |  ❌  |     ❔    |                       |
| Erigon                       |  ❔  |     ❔    |                       |
| EthereumJS                   |  ❔  |     ❔    |                       |
| [Geth](docs/clients/geth.md) |  ✅  |     ✅    | v1.14.11              |
| Nethermind                   |  ❌  |     ❔    |                       |
| Reth                         |  🚧  |     ❔    |                       |


### Consensus Layer

| Name                                     | Node | Boot Node | Validator Client | Latest tested version |
|------------------------------------------|:----:|:---------:|:----------------:|:---------------------:|
| Grandine                                 |  ❔  |    ❔     |        ❔        |                       |
| [Lighthouse](docs/clients/lighthouse.md) |  ✅  |    ✅     |        ✅        | v5.3.0                |
| Lodestar                                 |  ❔  |    ❔     |        ❔        |                       |
| Nimbus                                   |  ❔  |    ❔     |        ❔        |                       |
| [Prysm](docs/clients/prysm.md)           |  ✅  |    ❔     |        ✅        | v5.3.0                |
| Teku                                     |  ❌  |    ❔     |        ❔        |                       |

<!--- ANCHOR_END: supported-clients (for mdbook) -->

## More Information

See https://ethereum.github.io/ethshadow for the documentation
