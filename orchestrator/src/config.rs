//! Configuration, from environment variables (and `.env`, loaded by main).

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
    /// How to start each runner: a program and its arguments.
    pub ingest_runner_command: Vec<String>,
    pub dbt_runner_command: Vec<String>,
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
            ingest_runner_command: command(
                "INGEST_RUNNER_COMMAND",
                "uv --directory ../runners/ingest run --frozen ingest-runner",
            ),
            dbt_runner_command: command(
                "DBT_RUNNER_COMMAND",
                "uv --directory ../runners/dbt run --frozen dbt-runner",
            ),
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

/// A command and its arguments, separated by spaces.
fn command(name: &str, default: &str) -> Vec<String> {
    optional(name)
        .as_deref()
        .unwrap_or(default)
        .split_whitespace()
        .map(str::to_owned)
        .collect()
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
