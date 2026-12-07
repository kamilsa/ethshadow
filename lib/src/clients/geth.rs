use crate::clients::render;
use crate::clients::CommonParams;
use crate::clients::EL_PROMETHEUS_PORT;
use crate::clients::ENGINE_API_PORT;
use crate::clients::{Client, JSON_RPC_PORT};
use crate::config::shadow::Process;
use crate::node::{NodeInfo, SimulationContext};
use crate::utils::log_and_wait;
use crate::validators::ValidatorSet;
use crate::Error;
use libsecp256k1::{PublicKey, SecretKey};
use log::debug;
use serde::Deserialize;
use std::fs;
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
    /// Give every geth a node key and make the first one the boot node of the others. For geth
    /// versions that no longer ship the `bootnode` binary of `geth_bootnode`.
    pub self_bootstrap: bool,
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

        let bootstrap_args = if self.self_bootstrap {
            let node_key = SecretKey::random(ctx.rng());
            let pub_key = hex::encode(&PublicKey::from_secret_key(&node_key).serialize()[1..]);
            let key_file = node.dir().join("geth-nodekey");
            fs::write(&key_file, hex::encode(node_key.serialize()))?;
            let nodekey = format!(
                " --nodekey {}",
                key_file.to_str().ok_or(Error::NonUTF8Path)?
            );
            if ctx.el_bootnode_enodes().is_empty() {
                // The first geth: it starts without a boot node and is everyone else's.
                ctx.add_el_bootnode_enode(format!("enode://{pub_key}@{}:{PORT}", node.ip()));
                nodekey
            } else {
                format!(
                    "{nodekey} --bootnodes {}",
                    ctx.el_bootnode_enodes().join(",")
                )
            }
        } else {
            format!(" --bootnodes {}", ctx.el_bootnode_enodes().join(","))
        };

        let mut environment = self.common.environment(node, ctx);
        // Go preempts goroutines with signals, which Shadow's syscall interception does not
        // always survive.
        environment
            .entry("GODEBUG".into())
            .or_insert("asyncpreemptoff=1".into());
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
                --port {PORT}{bootstrap_args} \
                --nat extip:{} \
                --log.file {dir}/geth.log {}",
                ctx.jwt_path().to_str().ok_or(Error::NonUTF8Path)?,
                node.ip(),
                render(
                    &self.common.arguments("--syncmode full --ipcdisable"),
                    node,
                    ctx
                ),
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
