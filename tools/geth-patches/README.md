# Geth patches

`getblobs-v3-latency.patch` adds support for GetBlobsV3 simulation hooks in
go-ethereum:

- `GETH_GETBLOBS_LATENCY` adds response latency. The Ethshadow
  `geth.get_blobs_latency` client option sets this environment variable for each
  simulated geth process.
- `GETH_GETBLOBS_PRIVATE_BLOB_COUNT` hides the first N requested blobs from
  non-local GetBlobsV3 responses. The Ethshadow
  `geth.get_blobs_private_blob_count` client option sets this environment
  variable. Requests matching a locally built payload still receive all blobs.

Apply and build it from a go-ethereum checkout:

```bash
git checkout b9c5fe6d26342d625c9a393bef9ccd5209c6d888
git apply /path/to/ethshadow/tools/geth-patches/getblobs-v3-latency.patch
go test ./eth/catalyst -run 'TestParseGetBlobsV3|TestGetBlobsV2And3|TestGetBlobsV3PrivateBlob'
go run build/ci.go install ./cmd/geth
cp build/bin/geth /path/to/ethshadow/bin/geth
```
