//! Configuration, from environment variables (and `.env`, loaded by main).

use std::collections::HashMap;
use std::env;
use std::fmt::Display;
use std::str::FromStr;
use std::time::Duration;

use anyhow::{Context, Result, anyhow, bail};

pub struct Config {
    /// The control plane's database, where runs are queued and recorded.
    pub database_url: String,
    /// The control plane, which gives each run's spec.
    pub control_plane_url: String,
    /// The secret the orchestrator signs in to the control plane's internal API with.
    pub internal_token: String,
    /// How to start each runner, by name: a program and its arguments. The control plane
    /// names the runner of each run.
    pub runners: HashMap<String, Vec<String>>,
    /// Runs at once, over all targets.
    pub max_concurrent_runs: usize,
    /// How long one run may take before it is stopped.
    pub run_timeout: Duration,
    /// Names this orchestrator on the runs it holds.
    pub worker_id: String,
}

impl Config {
    pub fn from_env() -> Result<Self> {
        let max_concurrent_runs = number("MAX_CONCURRENT_RUNS", 4)?;
        if max_concurrent_runs == 0 {
            bail!("MAX_CONCURRENT_RUNS must be at least 1");
        }
        let run_timeout = number("RUN_TIMEOUT_SECONDS", 3600)?;
        if run_timeout == 0 {
            bail!("RUN_TIMEOUT_SECONDS must be at least 1");
        }
        Ok(Self {
            database_url: required("DATABASE_URL")?,
            control_plane_url: optional("CONTROL_PLANE_URL")
                .unwrap_or_else(|| "http://127.0.0.1:8000".to_owned())
                .trim_end_matches('/')
                .to_owned(),
            internal_token: required("INTERNAL_TOKEN")?,
            runners: runners(optional("RUNNERS").as_deref().unwrap_or(DEFAULT_RUNNERS))?,
            max_concurrent_runs,
            run_timeout: Duration::from_secs(run_timeout),
            worker_id: worker_id(),
        })
    }
}

fn optional(name: &str) -> Option<String> {
    env::var(name).ok().filter(|value| !value.trim().is_empty())
}

fn required(name: &str) -> Result<String> {
    optional(name).with_context(|| format!("{name} is not set"))
}

fn number<T>(name: &str, default: T) -> Result<T>
where
    T: FromStr,
    T::Err: Display,
{
    match optional(name) {
        None => Ok(default),
        Some(value) => value
            .trim()
            .parse()
            .map_err(|error| anyhow!("{name}: {error}")),
    }
}

/// What RUNNERS is when unset: the runners of this repository, run with uv.
const DEFAULT_RUNNERS: &str = "ingest=uv --directory ../runners/ingest run --frozen ingest-runner;\
    dbt=uv --directory ../runners/dbt run --frozen dbt-runner";

/// The runners as RUNNERS gives them: `name=command` entries separated by `;`, each command a
/// program and its arguments separated by spaces.
fn runners(text: &str) -> Result<HashMap<String, Vec<String>>> {
    let mut runners = HashMap::new();
    for entry in text.split(';').map(str::trim).filter(|e| !e.is_empty()) {
        let (name, command) = entry
            .split_once('=')
            .with_context(|| format!("RUNNERS: '{entry}' is not name=command"))?;
        let command: Vec<String> = command.split_whitespace().map(str::to_owned).collect();
        if name.trim().is_empty() || command.is_empty() {
            bail!("RUNNERS: '{entry}' is not name=command");
        }
        if runners.insert(name.trim().to_owned(), command).is_some() {
            bail!("RUNNERS: '{}' is listed twice", name.trim());
        }
    }
    Ok(runners)
}

/// The host and the process: unique while this orchestrator runs.
fn worker_id() -> String {
    let host = env::var("HOSTNAME")
        .or_else(|_| env::var("COMPUTERNAME"))
        .unwrap_or_else(|_| "orchestrator".to_owned());
    let mut id = format!("{host}-{}", std::process::id());
    // The column's length.
    id.truncate(100);
    id
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn runners_are_named_commands() {
        let runners = runners("ingest=a --x 1; dbt=/opt/b").unwrap();

        assert_eq!(runners["ingest"], ["a", "--x", "1"]);
        assert_eq!(runners["dbt"], ["/opt/b"]);
        assert!(super::runners(DEFAULT_RUNNERS).unwrap().contains_key("dbt"));
    }

    #[test]
    fn bad_runners_are_refused() {
        for text in ["ingest", "=a", "ingest=", "a=b;a=c"] {
            assert!(runners(text).is_err(), "{text}");
        }
    }
}
