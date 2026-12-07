use crate::clients::{render, Client, CommonParams};
use crate::config::shadow::Process;
use crate::node::{NodeInfo, SimulationContext};
use crate::validators::ValidatorSet;
use crate::Error;
use serde::Deserialize;

/// Any other process on a node: a measurement sink, a scraper. `executable` is required;
/// `extra_args` are its arguments. Both arguments and environment may use the placeholders of
/// [`render`].
#[derive(Deserialize, Debug, Clone)]
#[serde(default)]
pub struct Exec {
    #[serde(flatten)]
    pub common: CommonParams,
    pub start_time: String,
    pub expected_final_state: String,
}

impl Default for Exec {
    fn default() -> Self {
        Self {
            common: CommonParams::default(),
            start_time: "1s".into(),
            expected_final_state: "running".into(),
        }
    }
}

#[typetag::deserialize(name = "exec")]
impl Client for Exec {
    fn add_to_node<'a>(
        &self,
        node: &NodeInfo<'a>,
        ctx: &mut SimulationContext<'a>,
        _vs: &ValidatorSet,
    ) -> Result<Process, Error> {
        if self.common.executable.is_empty() {
            return Err(Error::MissingExecutable("exec".into()));
        }
        Ok(Process {
            path: self.common.executable.clone().into(),
            args: render(&self.common.extra_args, node, ctx),
            environment: self.common.environment(node, ctx),
            expected_final_state: self.expected_final_state.clone().into(),
            start_time: self.start_time.clone().into(),
        })
    }
}
