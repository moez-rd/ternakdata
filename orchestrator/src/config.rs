//! Configuration, from environment variables and the repository's root `.env`.

use std::collections::HashMap;
use std::env;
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
    /// From environment variables, then the nearest `.env` (the root one, on the host).
    ///
    /// The file's values are only read here, never put into the environment: the runners
    /// inherit the orchestrator's environment, and the root .env holds every password.
    pub fn load() -> Result<Self> {
        let file: HashMap<String, String> = match dotenvy::dotenv_iter() {
            Ok(entries) => entries
                .collect::<Result<_, _>>()
                .context("cannot read .env")?,
            Err(_) => HashMap::new(),
        };
        Self::from_lookup(|name| {
            env::var(name)
                .ok()
                .or_else(|| file.get(name).cloned())
                .filter(|value| !value.trim().is_empty())
        })
    }

    fn from_lookup(get: impl Fn(&str) -> Option<String>) -> Result<Self> {
        let optional = |name: &str| get(name);
        let required = |name: &str| optional(name).with_context(|| format!("{name} is not set"));
        let number = |name: &str, default: u64| -> Result<u64> {
            match optional(name) {
                None => Ok(default),
                Some(value) => value
                    .trim()
                    .parse()
                    .map_err(|error| anyhow!("{name}: {error}")),
            }
        };
        let max_concurrent_runs = number("MAX_CONCURRENT_RUNS", 4)?;
        if max_concurrent_runs == 0 {
            bail!("MAX_CONCURRENT_RUNS must be at least 1");
        }
        let run_timeout = number("RUN_TIMEOUT_SECONDS", 3600)?;
        if run_timeout == 0 {
            bail!("RUN_TIMEOUT_SECONDS must be at least 1");
        }
        // On the host, the addresses are built from the root .env's parts. 127.0.0.1, not
        // localhost: compose binds IPv4 only.
        let database_url = match (
            optional("DATABASE_URL"),
            optional("CONTROL_PLANE_DB_PASSWORD"),
        ) {
            (Some(url), _) => url,
            (None, Some(password)) => format!(
                "postgres://ternakdata:{}@127.0.0.1:{}/ternakdata",
                url_encode(&password),
                optional("POSTGRES_PORT").unwrap_or_else(|| "5432".to_owned()),
            ),
            (None, None) => bail!("DATABASE_URL is not set"),
        };
        Ok(Self {
            database_url,
            control_plane_url: optional("CONTROL_PLANE_URL")
                .unwrap_or_else(|| {
                    let port = optional("CONTROL_PLANE_PORT").unwrap_or_else(|| "8000".to_owned());
                    format!("http://127.0.0.1:{port}")
                })
                .trim_end_matches('/')
                .to_owned(),
            internal_token: required("INTERNAL_TOKEN")?,
            runners: runners(optional("RUNNERS").as_deref().unwrap_or(DEFAULT_RUNNERS))?,
            max_concurrent_runs: usize::try_from(max_concurrent_runs)
                .context("MAX_CONCURRENT_RUNS is too large")?,
            run_timeout: Duration::from_secs(run_timeout),
            worker_id: worker_id(),
        })
    }
}

/// Percent-encodes everything but RFC 3986's unreserved characters, for a URL's password.
fn url_encode(text: &str) -> String {
    text.bytes()
        .map(|byte| match byte {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'.' | b'_' | b'~' => {
                (byte as char).to_string()
            }
            _ => format!("%{byte:02X}"),
        })
        .collect()
}

/// What RUNNERS is when unset: the runners of this repository, run with uv.
const DEFAULT_RUNNERS: &str = "dlt=uv --directory ../runners/dlt run --frozen dlt-runner;\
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
        let runners = runners("dlt=a --x 1; dbt=/opt/b").unwrap();

        assert_eq!(runners["dlt"], ["a", "--x", "1"]);
        assert_eq!(runners["dbt"], ["/opt/b"]);
        assert!(super::runners(DEFAULT_RUNNERS).unwrap().contains_key("dbt"));
    }

    fn load(pairs: &[(&str, &str)]) -> Result<Config> {
        let values: HashMap<String, String> = pairs
            .iter()
            .map(|(key, value)| ((*key).to_owned(), (*value).to_owned()))
            .collect();
        Config::from_lookup(|name| values.get(name).cloned())
    }

    #[test]
    fn on_the_host_the_database_url_comes_from_the_root_env_parts() {
        let config = load(&[
            ("CONTROL_PLANE_DB_PASSWORD", "pass/word"),
            ("POSTGRES_PORT", "6000"),
            ("CONTROL_PLANE_PORT", "8100"),
            ("INTERNAL_TOKEN", "token"),
        ])
        .unwrap();

        assert_eq!(
            config.database_url,
            "postgres://ternakdata:pass%2Fword@127.0.0.1:6000/ternakdata"
        );
        assert_eq!(config.control_plane_url, "http://127.0.0.1:8100");
    }

    #[test]
    fn a_given_database_url_is_kept() {
        let config = load(&[
            (
                "DATABASE_URL",
                "postgres://ternakdata:x@postgres:5432/ternakdata",
            ),
            ("CONTROL_PLANE_DB_PASSWORD", "ignored"),
            ("INTERNAL_TOKEN", "token"),
        ])
        .unwrap();

        assert_eq!(
            config.database_url,
            "postgres://ternakdata:x@postgres:5432/ternakdata"
        );
        assert!(load(&[("INTERNAL_TOKEN", "token")]).is_err());
    }

    #[test]
    fn bad_runners_are_refused() {
        for text in ["dlt", "=a", "dlt=", "a=b;a=c"] {
            assert!(runners(text).is_err(), "{text}");
        }
    }
}
