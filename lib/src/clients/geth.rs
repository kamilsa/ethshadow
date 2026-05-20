use crate::clients::CommonParams;
use crate::clients::EL_PROMETHEUS_PORT;
use crate::clients::ENGINE_API_PORT;
use crate::clients::{Client, JSON_RPC_PORT};
use crate::config::shadow::Process;
use crate::node::{NodeInfo, SimulationContext};
use crate::utils::log_and_wait;
use crate::validators::ValidatorSet;
use crate::Error;
use log::debug;
use serde::Deserialize;
use std::collections::HashMap;
use std::process::Command;
use std::time::Duration;

const PORT: &str = "21000";

#[derive(Deserialize, Debug, Clone, Default)]
#[serde(default)]
pub struct Geth {
    #[serde(flatten)]
    pub common: CommonParams,
    pub get_blobs_latency: Option<humantime_serde::Serde<Duration>>,
    pub get_blobs_private_blob_count: Option<u64>,
}

#[typetag::deserialize(name = "geth")]
impl Client for Geth {
    fn add_to_node<'a>(
        &self,
        node: &NodeInfo<'a>,
        ctx: &mut SimulationContext<'a>,
        _vs: &ValidatorSet,
    ) -> Result<Process, Error> {
        let genesis_file = ctx.metadata_path().join("genesis.json");
        let genesis_file = genesis_file.to_str().ok_or(Error::NonUTF8Path)?;

        let dir = node.dir().join("geth");
        let dir = dir.to_str().ok_or(Error::NonUTF8Path)?;

        let executable = self.common.executable_or("geth");

        debug!("Calling geth init");
        let status = log_and_wait(
            Command::new(executable.as_ref())
                .arg("init")
                .arg("--datadir")
                .arg(dir)
                .arg(genesis_file),
        )?;
        if !status.success() {
            return Err(Error::ChildProcessFailure("geth init".to_string()));
        }

        ctx.add_el_http_endpoint(format!("http://{}:{JSON_RPC_PORT}", node.ip()));
        ctx.add_el_monitoring_endpoint(
            node.location(),
            node.reliability(),
            format!("{}:{EL_PROMETHEUS_PORT}", node.ip()),
        );

        let mut environment = HashMap::new();
        if let Some(latency) = self.get_blobs_latency {
            environment.insert(
                "GETH_GETBLOBS_LATENCY".into(),
                format!("{}ns", latency.into_inner().as_nanos()).into(),
            );
        }
        if let Some(count) = self.get_blobs_private_blob_count {
            environment.insert(
                "GETH_GETBLOBS_PRIVATE_BLOB_COUNT".into(),
                count.to_string().into(),
            );
        }

        Ok(Process {
            path: executable,
            args: format!(
                "--datadir {dir} \
                --authrpc.port {ENGINE_API_PORT} \
                --authrpc.jwtsecret {} \
                --http \
                --http.addr 0.0.0.0 \
                --http.port {JSON_RPC_PORT} \
                --http.api eth,rpc,web3 \
                --metrics \
                --metrics.addr 0.0.0.0 \
                --metrics.port {EL_PROMETHEUS_PORT} \
                --port {PORT} \
                --bootnodes {} \
                --nat extip:{} \
                --log.file {dir}/geth.log {}",
                ctx.jwt_path().to_str().ok_or(Error::NonUTF8Path)?,
                ctx.el_bootnode_enodes().join(","),
                node.ip(),
                self.common.arguments("--syncmode full --ipcdisable"),
            ),
            environment,
            expected_final_state: "running".into(),
            start_time: "5s".into(),
        })
    }

    fn is_el_client(&self) -> bool {
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn deserializes_get_blobs_private_blob_count() {
        let geth: Geth = serde_yaml::from_str(
            r#"
get_blobs_latency: 250ms
get_blobs_private_blob_count: 2
"#,
        )
        .unwrap();

        assert_eq!(
            geth.get_blobs_latency.unwrap().into_inner(),
            Duration::from_millis(250)
        );
        assert_eq!(geth.get_blobs_private_blob_count, Some(2));
    }
}
