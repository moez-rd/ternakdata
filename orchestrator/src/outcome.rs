//! How a run ended, as it is recorded on the run. The orchestrator reads a runner's status
//! and error; its result is kept as given, for the control plane to read.

use serde::Deserialize;
use serde_json::Value;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Status {
    Succeeded,
    Failed,
    Cancelled,
}

impl Status {
    /// As the runs table spells it.
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Succeeded => "succeeded",
            Self::Failed => "failed",
            Self::Cancelled => "cancelled",
        }
    }
}

#[derive(Debug, PartialEq)]
pub struct Outcome {
    pub status: Status,
    /// What the runner reported about its work, stored as given.
    pub result: Option<Value>,
    /// Why the run failed, safe to show.
    pub error: Option<String>,
}

impl Outcome {
    pub fn failed(error: impl Into<String>) -> Self {
        Self {
            status: Status::Failed,
            result: None,
            error: Some(error.into()),
        }
    }

    pub fn cancelled() -> Self {
        Self {
            status: Status::Cancelled,
            result: None,
            error: None,
        }
    }
}

/// What every runner writes as the last line of stdout: its status and error, and its own
/// `result`, which the orchestrator does not look into.
#[derive(Deserialize)]
struct RunResult {
    status: ResultStatus,
    #[serde(default)]
    result: Option<Value>,
    #[serde(default)]
    error: Option<String>,
}

#[derive(Deserialize, PartialEq)]
#[serde(rename_all = "lowercase")]
enum ResultStatus {
    Succeeded,
    Failed,
}

/// The outcome the runner reported: its last line of stdout. None when that is not a
/// RunResult, as when the runner crashed.
pub fn parse(stdout: &str) -> Option<Outcome> {
    let line = stdout.lines().rev().find(|line| !line.trim().is_empty())?;
    let reported: RunResult = serde_json::from_str(line.trim()).ok()?;
    Some(Outcome {
        status: match reported.status {
            ResultStatus::Succeeded => Status::Succeeded,
            ResultStatus::Failed => Status::Failed,
        },
        result: reported.result,
        error: reported.error,
    })
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    #[test]
    fn the_result_is_kept_as_given() {
        let stdout = "noise\n{\"status\": \"succeeded\", \"result\": {\"anything\": [1, {\"x\": null}]}}\n\n";

        let outcome = parse(stdout).unwrap();

        assert_eq!(outcome.status, Status::Succeeded);
        assert_eq!(outcome.result, Some(json!({"anything": [1, {"x": null}]})));
        assert_eq!(outcome.error, None);
    }

    #[test]
    fn a_failed_run_says_why_and_may_still_have_a_result() {
        let stdout =
            r#"{"status": "failed", "result": {"commit": "abc"}, "error": "1 of 1 failed"}"#;

        let outcome = parse(stdout).unwrap();

        assert_eq!(outcome.status, Status::Failed);
        assert_eq!(outcome.result, Some(json!({"commit": "abc"})));
        assert_eq!(outcome.error.as_deref(), Some("1 of 1 failed"));
        assert_eq!(
            parse(r#"{"status": "failed", "error": "refused"}"#),
            Some(Outcome::failed("refused"))
        );
    }

    #[test]
    fn anything_else_is_no_result() {
        for stdout in [
            "",
            "Traceback (most recent call last):",
            r#"{"status": "running"}"#,
            r#"{"result": {}}"#,
        ] {
            assert_eq!(parse(stdout), None, "{stdout}");
        }
    }
}
