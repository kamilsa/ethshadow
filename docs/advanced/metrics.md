# Capture Metrics

Currently, metrics are captured for Lighthouse and Prysm consensus clients,
Prysm validators, and Geth execution clients. To capture metrics, add a node
with the `prometheus` client to your configuration. **IMPORTANT:** currently,
only nodes mentioned before the Prometheus node are considered for monitoring.

```yaml
ethereum:
  nodes:
    ...monitored nodes here...
    - location: europe
      reliability: reliable
      tag: monitoring
      clients:
        monitoring: prometheus
```

Metrics are persisted in the Prometheus node's data directory. For example, if
the monitoring node is `node5monitoring`, the TSDB is written to:

```text
<data_dir>/node5monitoring/prometheus
```

Consensus client scrape targets include a static `consensus_client` label with
the client family, currently `lighthouse` or `prysm`.

## Private Blob Checks

When `geth.get_blobs_private_blob_count` is enabled, useful checks are:

```promql
rate(beacon_engine_getBlobsV3_partial_responses_total{job="consensus_clients"}[5m])
```

```promql
sum by (instance) (rate(beacon_partial_message_useful_cells_total[5m]))
```

The first query should increase when non-proposer nodes receive partial
GetBlobsV3 responses. The second confirms that partial messages are contributing
useful cells.

## View Metrics After a Run

The easiest way to inspect a finished run is to start the offline viewer stack:

```shell
tools/metrics-viewer/view-metrics.sh <data_dir>
```

This requires Docker with either the Compose plugin (`docker compose`) or the
legacy `docker-compose` command.

For example:

```shell
tools/metrics-viewer/view-metrics.sh outputs/data-prysm-supernodes-fullnodes-blobs-prometheus-run3
```

The helper copies the persisted Prometheus TSDB into `.metrics-viewer/` and
starts:

- Prometheus at `http://localhost:9090`
- Grafana at `http://localhost:3000`

Grafana uses `admin` / `admin` by default and provisions dashboards in the
`Ethshadow` folder. The dashboards default to `2000-01-01 00:00:00 UTC` through
`2000-01-01 00:10:00 UTC`, since Shadow starts simulations at simulated time
`2000-01-01 00:00:00 UTC`.

Ports and Grafana credentials can be overridden:

```shell
ETHSHADOW_PROMETHEUS_PORT=19090 \
ETHSHADOW_GRAFANA_PORT=13000 \
ETHSHADOW_GRAFANA_PASSWORD=secret \
tools/metrics-viewer/view-metrics.sh <data_dir>
```

You can also open the TSDB manually with Prometheus:

```shell
prometheus \
  --storage.tsdb.path=<data_dir>/<node_subdir>/prometheus \
  --storage.tsdb.retention.time=100y \
  --config.file=tools/metrics-viewer/prometheus-offline.yml
```
