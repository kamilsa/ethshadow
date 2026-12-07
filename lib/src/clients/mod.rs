use crate::config::shadow::Process;
use crate::node::{NodeInfo, SimulationContext};
use crate::validators::ValidatorSet;
use crate::CowStr;
use crate::Error;
use serde::Deserialize;
use std::collections::HashMap;
use std::fmt::Debug;

const ENGINE_API_PORT: &str = "21001";
const JSON_RPC_PORT: &str = "22001";
const BEACON_API_PORT: &str = "31001";
const CL_PROMETHEUS_PORT: &str = "32001";
const VC_PROMETHEUS_PORT: &str = "32002";
const EL_PROMETHEUS_PORT: &str = "32003";

pub mod blobssss;
pub mod exec;
pub mod geth;
pub mod geth_bootnode;
pub mod lighthouse;
pub mod lighthouse_bootnode;
pub mod lighthouse_vc;
pub mod prometheus;
pub mod prysm;
pub mod prysm_vc;
pub mod reth;

pub enum ValidatorDemand {
    /// We do not need validator keys. The validator slice will be empty.
    None,
    /// We want validators, but the user does not care about the amount. If we can't get any,
    /// the validator slice will be empty.
    Any,
    /// We want validators, and the slice will have exactly this amount of elements. Generation
    /// fails if we can not satisfy this.
    Count(usize),
}

#[typetag::deserialize(tag = "type")]
pub trait Client: Debug {
    fn add_to_node<'a>(
        &self,
        node: &NodeInfo<'a>,
        ctx: &mut SimulationContext<'a>,
        validators: &ValidatorSet,
    ) -> Result<Process, Error>;

    fn validator_demand(&self) -> ValidatorDemand {
        ValidatorDemand::None
    }

    fn is_cl_client(&self) -> bool {
        false
    }
    fn is_el_client(&self) -> bool {
        false
    }
}

#[derive(Deserialize, Debug, Clone)]
#[serde(default)]
pub struct CommonParams {
    pub executable: String,
    pub extra_args: String,
    pub use_recommended_args: bool,
    /// Environment of the process. Values may use the placeholders of [`render`].
    pub environment: HashMap<String, String>,
}

impl Default for CommonParams {
    fn default() -> Self {
        CommonParams {
            executable: String::new(),
            extra_args: String::new(),
            use_recommended_args: true,
            environment: HashMap::new(),
        }
    }
}

/// Fill the per-node placeholders of an argument string or environment value:
/// `{node_name}` (the Shadow host name), `{node_dir}`, `{ip}` and `{pq_keys_dir}`.
pub fn render(text: &str, node: &NodeInfo, ctx: &SimulationContext) -> String {
    let mut text = text
        .replace("{node_name}", node.name())
        .replace("{node_dir}", &node.dir().to_string_lossy())
        .replace("{ip}", &node.ip().to_string());
    if let Some(keys_dir) = ctx.pq_keys_dir() {
        text = text.replace("{pq_keys_dir}", &keys_dir.to_string_lossy());
    }
    text
}

impl CommonParams {
    pub fn executable_or(&self, default: &'static str) -> CowStr {
        if self.executable.is_empty() {
            default.into()
        } else {
            self.executable.clone().into()
        }
    }

    pub fn arguments(&self, recommended: &'static str) -> String {
        if self.use_recommended_args && !recommended.is_empty() {
            format!("{} {}", recommended, self.extra_args)
        } else {
            self.extra_args.clone()
        }
    }

    /// The configured environment with its placeholders filled.
    pub fn environment(&self, node: &NodeInfo, ctx: &SimulationContext) -> HashMap<CowStr, CowStr> {
        self.environment
            .iter()
            .map(|(key, value)| (key.clone().into(), render(value, node, ctx).into()))
            .collect()
    }

    pub fn has_extra_arg(&self, arg: &str) -> bool {
        self.extra_args.split_whitespace().any(|extra| extra == arg)
    }
}
