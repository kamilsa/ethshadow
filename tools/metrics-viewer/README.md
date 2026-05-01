# Ethshadow metrics viewer

This stack opens Prometheus data from a completed Shadow run and provisions
Grafana dashboards for offline inspection.

It requires Docker with either the Compose plugin (`docker compose`) or the
legacy `docker-compose` command.

```bash
tools/metrics-viewer/view-metrics.sh outputs/data-prysm-supernodes-fullnodes-blobs-prometheus-run3
```

If no run directory is provided, the helper uses the newest top-level
`data-*prometheus*` directory with Prometheus data, checking both the repo root
and `outputs/`.

The helper copies the run's `node5monitoring/prometheus` directory into
`.metrics-viewer/` and starts:

- Prometheus at `http://localhost:9090`
- Grafana at `http://localhost:3000`

Grafana login defaults to `admin` / `admin`. The provisioned dashboards are in
the `Ethshadow` folder and use a default UTC time range of
`2000-01-01 00:00:00` to `2000-01-01 00:10:00`.

Ports and Grafana credentials can be changed with environment variables:

```bash
ETHSHADOW_PROMETHEUS_PORT=19090 \
ETHSHADOW_GRAFANA_PORT=13000 \
ETHSHADOW_GRAFANA_USER=admin \
ETHSHADOW_GRAFANA_PASSWORD=secret \
tools/metrics-viewer/view-metrics.sh outputs/data-prysm-supernodes-fullnodes-blobs-prometheus-run3
```
