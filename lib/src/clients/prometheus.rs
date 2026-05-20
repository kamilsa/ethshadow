use crate::clients::Client;
use crate::clients::CommonParams;
use crate::config::shadow::Process;
use crate::node::{NodeInfo, SimulationContext};
use crate::validators::ValidatorSet;
use crate::Error;
use serde::{Deserialize, Serialize};
use serde_yaml::to_writer;
use std::collections::HashMap;
use std::fs::File;

#[derive(Deserialize, Debug, Clone, Default)]
#[serde(default)]
pub struct Prometheus {
    #[serde(flatten)]
    common: CommonParams,
}

#[derive(Serialize)]
struct PrometheusYaml<'a> {
    scrape_configs: Vec<ScrapeConfig<'a>>,
}

#[derive(Serialize)]
struct ScrapeConfig<'a> {
    job_name: String,
    scrape_interval: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    metrics_path: Option<String>,
    static_configs: Vec<StaticConfig<'a>>,
}

#[derive(Serialize)]
struct StaticConfig<'a> {
    targets: &'a [String],
    labels: HashMap<&'static str, &'a str>,
}

fn static_configs<'a>(
    endpoints: &'a HashMap<(&'a str, &'a str), Vec<String>>,
) -> Vec<StaticConfig<'a>> {
    let mut groups: Vec<_> = endpoints.iter().collect();
    groups.sort_by(
        |((location_a, reliability_a), _), ((location_b, reliability_b), _)| {
            location_a
                .cmp(location_b)
                .then_with(|| reliability_a.cmp(reliability_b))
        },
    );
    groups
        .into_iter()
        .map(|((location, reliability), targets)| StaticConfig {
            targets,
            labels: [("location", *location), ("reliability", *reliability)]
                .into_iter()
                .collect(),
        })
        .collect()
}

fn cl_static_configs<'a>(
    endpoints: &'a HashMap<(&'a str, &'a str, &'static str, &'static str), Vec<String>>,
) -> Vec<StaticConfig<'a>> {
    let mut groups: Vec<_> = endpoints.iter().collect();
    groups.sort_by(
        |((location_a, reliability_a, consensus_client_a, supernode_a), _),
         ((location_b, reliability_b, consensus_client_b, supernode_b), _)| {
            location_a
                .cmp(location_b)
                .then_with(|| reliability_a.cmp(reliability_b))
                .then_with(|| consensus_client_a.cmp(consensus_client_b))
                .then_with(|| supernode_a.cmp(supernode_b))
        },
    );
    groups
        .into_iter()
        .map(
            |((location, reliability, consensus_client, supernode), targets)| StaticConfig {
                targets,
                labels: [
                    ("location", *location),
                    ("reliability", *reliability),
                    ("consensus_client", *consensus_client),
                    ("supernode", *supernode),
                ]
                .into_iter()
                .collect(),
            },
        )
        .collect()
}

#[typetag::deserialize(name = "prometheus")]
impl Client for Prometheus {
    fn add_to_node(
        &self,
        node: &NodeInfo,
        ctx: &mut SimulationContext,
        _vs: &ValidatorSet,
    ) -> Result<Process, Error> {
        let dir = node.dir().join("prometheus");
        let config_file = node.dir().join("prometheus.yaml");

        let config = PrometheusYaml {
            scrape_configs: vec![
                ScrapeConfig {
                    job_name: "consensus_clients".to_string(),
                    scrape_interval: "15s".to_string(),
                    metrics_path: None,
                    static_configs: cl_static_configs(ctx.cl_monitoring_endpoints()),
                },
                ScrapeConfig {
                    job_name: "validator_clients".to_string(),
                    scrape_interval: "15s".to_string(),
                    metrics_path: None,
                    static_configs: static_configs(ctx.vc_monitoring_endpoints()),
                },
                ScrapeConfig {
                    job_name: "execution_clients".to_string(),
                    scrape_interval: "15s".to_string(),
                    metrics_path: Some("/debug/metrics/prometheus".to_string()),
                    static_configs: static_configs(ctx.el_monitoring_endpoints()),
                },
            ],
        };

        to_writer(File::create_new(&config_file)?, &config)?;

        Ok(Process {
            path: self.common.executable_or("prometheus"),
            args: format!(
                "--storage.tsdb.path={} --config.file={} {}",
                dir.to_str().ok_or(Error::NonUTF8Path)?,
                config_file.to_str().ok_or(Error::NonUTF8Path)?,
                self.common.arguments(""),
            ),
            environment: HashMap::default(),
            expected_final_state: "running".into(),
            start_time: "10s".into(),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cl_static_configs_add_consensus_client_label() {
        let mut endpoints = HashMap::new();
        endpoints.insert(
            ("europe", "reliable", "prysm", "True"),
            vec!["10.0.0.1:32001".to_string()],
        );
        endpoints.insert(
            ("europe", "reliable", "lighthouse", "False"),
            vec!["10.0.0.2:32001".to_string()],
        );

        let configs = cl_static_configs(&endpoints);

        assert_eq!(configs.len(), 2);
        assert!(configs.iter().any(|config| {
            config.targets == ["10.0.0.1:32001"]
                && config.labels.get("consensus_client") == Some(&"prysm")
                && config.labels.get("supernode") == Some(&"True")
        }));
        assert!(configs.iter().any(|config| {
            config.targets == ["10.0.0.2:32001"]
                && config.labels.get("consensus_client") == Some(&"lighthouse")
                && config.labels.get("supernode") == Some(&"False")
        }));
    }
}
