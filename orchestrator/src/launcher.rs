//! The launcher: starts each run in a sandbox of its own, and removes the sandbox after.
//! A port: `docker` (docker.rs) now; a `kubernetes` launcher would start a pod instead.
//!
//! Whatever the sandbox, a runner sees only its spec: it goes in on stdin, the result
//! comes out on stdout, and what the runner writes to stderr is the run's log. It gets
//! nothing of the orchestrator's environment.
//!
//! It also builds environments: a version's packages, installed from its lockfile in a
//! sandbox that may reach the internet but not the platform, and kept where the runs of
//! that version find them read-only (ENVIRONMENT_PATH).

use std::future::Future;

use anyhow::Result;
use serde::Deserialize;
use serde_json::Value;
use tokio::sync::mpsc;
use uuid::Uuid;

/// What to start for one run.
pub struct Launch {
    pub run_id: Uuid,
    /// The program and its arguments, inside the sandbox.
    pub command: Vec<String>,
    /// How long the run may reach the internet. Besides, it reaches only the platform:
    /// the control plane, the catalog server and the object storage.
    pub internet: Internet,
    /// Written to the runner's stdin: the spec, with secrets.
    pub input: Vec<u8>,
    /// The hash of the environment the run gets at ENVIRONMENT_PATH, read-only.
    pub environment: Option<String>,
}

/// Where a run finds its environment, and where a build installs it.
pub const ENVIRONMENT_PATH: &str = "/environment";

/// What to start to build one environment.
pub struct Build {
    /// The environment's hash, the SHA-256 of its lockfile: it names what the build fills.
    pub hash: String,
    /// The program and its arguments, inside the sandbox: BUILD_COMMAND.
    pub command: Vec<String>,
    /// Written to the builder's stdin: the lockfile.
    pub input: Vec<u8>,
}

/// Installs the lockfile on stdin into ENVIRONMENT_PATH: exactly its packages, wheels
/// only, each checked against its hash. Installing a wheel runs none of its code.
pub const BUILD_COMMAND: &[&str] = &[
    "uv",
    "pip",
    "sync",
    "-",
    "--target",
    ENVIRONMENT_PATH,
    "--python",
    "python3",
    "--only-binary",
    ":all:",
    "--require-hashes",
    "--compile-bytecode",
    "--link-mode",
    "copy",
    "--no-config",
    "--no-cache",
    "--color",
    "never",
];

/// Whether `text` is an environment's hash: 64 lowercase hexadecimal digits. Names of
/// sandboxes and volumes are made from it.
pub fn is_hash(text: &str) -> bool {
    text.len() == 64
        && text
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

/// How long a run may reach the internet.
#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Internet {
    /// The whole run: ingestions read outside systems.
    Run,
    /// Only while its runner fetches its code (a Git repository, dbt packages). The runner
    /// is started with OFFLINE_AFTER_FETCH, and says on stdout when it is done (FETCHED);
    /// the run is then taken off the internet, and the runner waits for that before it
    /// runs any of the run's code.
    Fetch,
}

/// Tells the runner to fetch its code, say so, and wait to be taken off the internet.
pub const OFFLINE_AFTER_FETCH: &str = "--offline-after-fetch";

/// Whether a line of the runner's stdout says it has fetched its code:
/// `{"event": "fetched"}`.
pub fn is_fetched(line: &[u8]) -> bool {
    serde_json::from_slice::<Value>(line)
        .is_ok_and(|value| value == serde_json::json!({"event": "fetched"}))
}

/// How a runner ended.
#[derive(Debug, PartialEq)]
pub struct Exit {
    pub code: i64,
    /// Stopped for going over its memory limit.
    pub out_of_memory: bool,
}

pub trait Launcher: Send + Sync + 'static {
    type Sandbox: Sandbox;

    /// Starts the run's runner. What it writes to stderr goes to `logs`, line by line.
    fn start(
        &self,
        launch: Launch,
        logs: mpsc::Sender<String>,
    ) -> impl Future<Output = Result<Self::Sandbox>> + Send;

    /// The runs whose sandboxes are still there, whatever state they are in.
    fn leftovers(&self) -> impl Future<Output = Result<Vec<Uuid>>> + Send;

    /// Stops a run's sandbox if it still runs, and removes it.
    fn remove(&self, run_id: Uuid) -> impl Future<Output = Result<()>> + Send;

    /// Starts building an environment where runs find it. What the builder writes to
    /// stderr goes to `logs`, line by line.
    fn build(
        &self,
        build: Build,
        logs: mpsc::Sender<String>,
    ) -> impl Future<Output = Result<Self::Sandbox>> + Send;

    /// The hashes of the environments there, built or not.
    fn environments(&self) -> impl Future<Output = Result<Vec<String>>> + Send;

    /// Removes an environment, and its build's sandbox if one is left.
    fn remove_environment(&self, hash: &str) -> impl Future<Output = Result<()>> + Send;
}

/// One run's sandbox, while its runner runs.
pub trait Sandbox: Send {
    /// Waits for the runner to end. Safe to cancel.
    fn wait(&mut self) -> impl Future<Output = Result<Exit>> + Send;

    /// Stops the runner and everything it started.
    fn stop(&mut self) -> impl Future<Output = ()> + Send;

    /// Once the runner has ended or been stopped: what it wrote to stdout (its end, if it
    /// wrote much), its log sent. The sandbox is removed.
    fn finish(self) -> impl Future<Output = Vec<u8>> + Send;
}

/// A line longer than this is sent on without waiting for its end.
pub const MAX_LINE: usize = 64 * 1024;

/// The complete lines at the start of `pending`, as text, taken out of it. With `all`,
/// or when a line has grown longer than MAX_LINE, everything.
pub fn take_lines(pending: &mut Vec<u8>, all: bool) -> Option<String> {
    let end = if all || pending.len() > MAX_LINE {
        pending.len()
    } else {
        pending
            .iter()
            .rposition(|&byte| byte == b'\n')
            .map_or(0, |at| at + 1)
    };
    if end == 0 {
        return None;
    }
    let bytes: Vec<u8> = pending.drain(..end).collect();
    Some(String::from_utf8_lossy(&bytes).into_owned())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lines_are_taken_whole() {
        let mut pending = b"one\ntwo\nthr".to_vec();

        assert_eq!(
            take_lines(&mut pending, false).as_deref(),
            Some("one\ntwo\n")
        );
        assert_eq!(take_lines(&mut pending, false), None);
        assert_eq!(take_lines(&mut pending, true).as_deref(), Some("thr"));
        assert!(pending.is_empty());
    }

    #[test]
    fn only_the_fetched_event_takes_a_run_off_the_internet() {
        assert!(is_fetched(br#"{"event": "fetched"}"#));
        assert!(is_fetched(b" {\"event\":\"fetched\"}\r"));
        for other in [
            &b"fetched"[..],
            br#"{"event": "fetched", "more": 1}"#,
            br#"{"status": "succeeded"}"#,
            b"",
        ] {
            assert!(!is_fetched(other));
        }
    }

    #[test]
    fn only_a_sha256_in_hex_is_a_hash() {
        assert!(is_hash(&"0123456789abcdef".repeat(4)));
        for bad in [
            "",
            &"0".repeat(63),
            &"0".repeat(65),
            &"A".repeat(64),
            &format!("{}/..", "0".repeat(61)),
        ] {
            assert!(!is_hash(bad), "{bad}");
        }
    }

    #[test]
    fn a_build_installs_wheels_only_and_checks_their_hashes() {
        assert!(
            BUILD_COMMAND
                .windows(2)
                .any(|pair| pair == ["--only-binary", ":all:"])
        );
        assert!(BUILD_COMMAND.contains(&"--require-hashes"));
        assert!(
            BUILD_COMMAND
                .windows(2)
                .any(|pair| pair == ["--target", ENVIRONMENT_PATH])
        );
    }

    #[test]
    fn a_long_line_is_not_held_back() {
        let mut pending = vec![b'x'; MAX_LINE + 1];

        assert_eq!(
            take_lines(&mut pending, false).map(|text| text.len()),
            Some(MAX_LINE + 1)
        );
    }
}
