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
    /// How each run's container is made.
    pub containers: Containers,
    /// Runs at once, over all targets.
    pub max_concurrent_runs: usize,
    /// How long one run may take before it is stopped.
    pub run_timeout: Duration,
    /// Names this orchestrator on the runs it holds.
    pub worker_id: String,
}

/// How run containers are made: one per run, from one image, with the same limits. Build
/// containers are made the same way.
#[derive(Clone, Debug)]
pub struct Containers {
    /// Holds every runner, as `<name>-runner` on its PATH.
    pub image: String,
    /// The network of runs that may reach only the platform (transformations and scripts).
    pub network: String,
    /// The network of runs that may reach the internet too (ingestions).
    pub internet_network: String,
    /// The network of builds: the internet, none of the platform. Made by the orchestrator
    /// when it is not there.
    pub builds_network: String,
    /// Labels this deployment's run containers: an orchestrator removes leftovers of its
    /// own scope only. The runs network's name, which is unique on a Docker Engine.
    pub scope: String,
    /// CPUs a run may use.
    pub cpus: f64,
    /// Memory a run may use, in bytes, its Spark included. It gets no swap.
    pub memory: i64,
}

impl Config {
    /// From environment variables, then the nearest `.env` (the root one, on the host).
    ///
    /// The file's values are only read here, never put into the environment: the root
    /// .env holds every password.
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
        let cpus = match optional("RUN_CPUS") {
            None => 2.0,
            Some(value) => value
                .trim()
                .parse::<f64>()
                .ok()
                .filter(|cpus| cpus.is_finite() && *cpus >= 0.1)
                .with_context(|| {
                    format!("RUN_CPUS: '{value}' is not a number of CPUs (0.1 or more)")
                })?,
        };
        let memory = optional("RUN_MEMORY").unwrap_or_else(|| "4g".to_owned());
        let memory = bytes(&memory)
            .with_context(|| format!("RUN_MEMORY: '{memory}' is not a size such as 4g or 512m"))?;
        if memory < MIN_RUN_MEMORY {
            bail!("RUN_MEMORY must be at least 512m: a run's Spark needs it");
        }
        let network = optional("RUNS_NETWORK").unwrap_or_else(|| "ternakdata_runs".to_owned());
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
            containers: Containers {
                image: optional("RUNNER_IMAGE").unwrap_or_else(|| DEFAULT_RUNNER_IMAGE.to_owned()),
                scope: network.clone(),
                network,
                internet_network: optional("RUNS_INTERNET_NETWORK")
                    .unwrap_or_else(|| "ternakdata_runs-internet".to_owned()),
                builds_network: optional("BUILDS_NETWORK")
                    .unwrap_or_else(|| "ternakdata-builds".to_owned()),
                cpus,
                memory,
            },
            max_concurrent_runs: usize::try_from(max_concurrent_runs)
                .context("MAX_CONCURRENT_RUNS is too large")?,
            run_timeout: Duration::from_secs(run_timeout),
            worker_id: worker_id(),
        })
    }
}

const DEFAULT_RUNNER_IMAGE: &str = "ghcr.io/moez-rd/ternakdata/runner:latest";
const MIN_RUN_MEMORY: i64 = 512 * 1024 * 1024;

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

/// A size as Docker writes it: a whole number, with k, m or g for KiB, MiB or GiB.
fn bytes(text: &str) -> Option<i64> {
    let text = text.trim().to_ascii_lowercase();
    let (number, unit) = match text.strip_suffix(['k', 'm', 'g']) {
        Some(number) => (number, &text[number.len()..]),
        None => (text.as_str(), ""),
    };
    let factor: i64 = match unit {
        "k" => 1 << 10,
        "m" => 1 << 20,
        "g" => 1 << 30,
        _ => 1,
    };
    number.parse::<i64>().ok()?.checked_mul(factor)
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
    fn run_containers_have_defaults() {
        let config = load(&[("DATABASE_URL", "postgres://x"), ("INTERNAL_TOKEN", "t")]).unwrap();

        assert_eq!(config.containers.image, DEFAULT_RUNNER_IMAGE);
        assert_eq!(config.containers.network, "ternakdata_runs");
        assert_eq!(config.containers.scope, "ternakdata_runs");
        assert_eq!(
            config.containers.internet_network,
            "ternakdata_runs-internet"
        );
        assert_eq!(config.containers.builds_network, "ternakdata-builds");
        assert_eq!(config.containers.cpus, 2.0);
        assert_eq!(config.containers.memory, 4 << 30);
    }

    #[test]
    fn sizes_read_as_docker_writes_them() {
        assert_eq!(bytes("4g"), Some(4 << 30));
        assert_eq!(bytes("512M"), Some(512 << 20));
        assert_eq!(bytes("64k"), Some(64 << 10));
        assert_eq!(bytes("1000"), Some(1000));
        for bad in ["", "g", "1.5g", "4gb", "-"] {
            assert_eq!(bytes(bad), None, "{bad}");
        }
    }

    #[test]
    fn bad_limits_are_refused() {
        let base = [("DATABASE_URL", "postgres://x"), ("INTERNAL_TOKEN", "t")];
        for (name, value) in [
            ("RUN_MEMORY", "256m"),
            ("RUN_MEMORY", "lots"),
            ("RUN_CPUS", "0"),
            ("RUN_CPUS", "two"),
        ] {
            let mut pairs = base.to_vec();
            pairs.push((name, value));
            assert!(load(&pairs).is_err(), "{name}={value}");
        }
    }
}
