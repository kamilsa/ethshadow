# Geth patches

`getblobs-v3-latency.patch` adds support for `GETH_GETBLOBS_LATENCY` to
go-ethereum. The Ethshadow `geth.get_blobs_latency` client option sets this
environment variable for each simulated geth process.

Apply and build it from a go-ethereum checkout:

```bash
git checkout b9c5fe6d26342d625c9a393bef9ccd5209c6d888
git apply /path/to/ethshadow/tools/geth-patches/getblobs-v3-latency.patch
go test ./eth/catalyst -run TestParseGetBlobsV3Latency
go run build/ci.go install ./cmd/geth
cp build/bin/geth /path/to/ethshadow/bin/geth
```
