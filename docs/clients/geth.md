# Geth

## Installation

Install both `geth` and `bootnode.

```sh
git clone https://github.com/ethereum/go-ethereum.git
cd go-ethereum
git checkout v1.14.11 # The latest tested version
make all
sudo cp build/bin/geth /usr/local/bin/geth # Make it globally accessible
sudo cp build/bin/bootnode /usr/local/bin/bootnode # Make it globally accessible
```

Or consult the [official page](https://geth.ethereum.org/docs/getting-started/installing-geth) for the installation.

## Configuration

### Bootnode

- `executable`: Specify path of the `bootnode` binary to use. Defaults to `bootnode`, i.e. the executable available in 
your PATH.

### Geth

- `executable`: Specify path of  the `geth` binary to use. Defaults to `geth`, i.e. the executable available in your
PATH.
- `get_blobs_latency`: Optional duration to add to every `engine_getBlobsV3`
  response when using an Ethshadow-patched geth binary. This is passed to geth
  as `GETH_GETBLOBS_LATENCY` and accepts values like `50ms`, `250ms`, or `1s`.
- `get_blobs_private_blob_count`: Optional number of leading blobs to hide from
  non-local `engine_getBlobsV3` responses when using an Ethshadow-patched geth
  binary. This is passed to geth as `GETH_GETBLOBS_PRIVATE_BLOB_COUNT`. Requests
  that match a locally built payload still receive all blobs so the
  proposer/builder can publish its block.

The patch is tracked at `tools/geth-patches/getblobs-v3-latency.patch`.

To verify private blob simulation in a run with Prometheus, check that
`beacon_engine_getBlobsV3_partial_responses_total{job="consensus_clients"}` is
increasing on non-proposer nodes and that
`beacon_partial_message_useful_cells_total` records useful cells from partial
responses.
