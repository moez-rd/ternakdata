//! How a run ended, as it is recorded on the run.

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::control_plane::Runner;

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
    /// An ingestion's run: rows written per table, once it succeeded.
    pub tables: Option<Value>,
    /// A transformation's run: the commit it used, and how each node went.
    pub commit: Option<String>,
    pub nodes: Option<Value>,
    /// Why the run failed, safe to show.
    pub error: Option<String>,
}

impl Outcome {
    pub fn failed(error: impl Into<String>) -> Self {
        Self {
            status: Status::Failed,
            tables: None,
            commit: None,
            nodes: None,
            error: Some(error.into()),
        }
    }

    pub fn cancelled() -> Self {
        Self {
            status: Status::Cancelled,
            tables: None,
            commit: None,
            nodes: None,
            error: None,
        }
    }
}

/// The RunResult the runners write as their last line of stdout (their src/*/spec.py).
#[derive(Deserialize)]
struct RunResult {
    status: ResultStatus,
    #[serde(default)]
    tables: Vec<TableRows>,
    #[serde(default)]
    commit: Option<String>,
    #[serde(default)]
    nodes: Vec<NodeResult>,
    #[serde(default)]
    error: Option<String>,
}

#[derive(Deserialize, PartialEq)]
#[serde(rename_all = "lowercase")]
enum ResultStatus {
    Succeeded,
    Failed,
}

#[derive(Deserialize, Serialize)]
struct TableRows {
    name: String,
    rows: u64,
}

#[derive(Deserialize, Serialize)]
struct NodeResult {
    name: String,
    kind: String,
    status: NodeStatus,
    seconds: f64,
    #[serde(default)]
    message: Option<String>,
    #[serde(default)]
    relation: Option<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
enum NodeStatus {
    Success,
    Warn,
    Error,
    Skipped,
}

/// The outcome the runner reported: its last line of stdout. None when that is not a
/// RunResult, as when the runner crashed.
pub fn parse(stdout: &str, runner: Runner) -> Option<Outcome> {
    let line = stdout.lines().rev().find(|line| !line.trim().is_empty())?;
    let result: RunResult = serde_json::from_str(line.trim()).ok()?;
    let succeeded = result.status == ResultStatus::Succeeded;
    let status = if succeeded {
        Status::Succeeded
    } else {
        Status::Failed
    };
    Some(match runner {
        Runner::Ingest => Outcome {
            status,
            tables: succeeded.then(|| to_value(&result.tables)),
            commit: None,
            nodes: None,
            error: result.error,
        },
        Runner::Dbt => Outcome {
            status,
            tables: None,
            // A commit is 40 characters (SHA-1), as long as the column.
            commit: result.commit.filter(|commit| commit.len() <= 40),
            // Failed runs too: their nodes tell which ones failed.
            nodes: Some(to_value(&result.nodes)),
            error: result.error,
        },
    })
}

fn to_value(value: &impl Serialize) -> Value {
    serde_json::to_value(value).expect("plain data serializes")
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    #[test]
    fn a_ingestion_records_its_tables_when_it_succeeded() {
        let stdout = "noise\n{\"status\": \"succeeded\", \"tables\": [{\"name\": \"orders\", \"rows\": 3}]}\n\n";

        let outcome = parse(stdout, Runner::Ingest).unwrap();

        assert_eq!(outcome.status, Status::Succeeded);
        assert_eq!(outcome.tables, Some(json!([{"name": "orders", "rows": 3}])));
        assert_eq!(
            (outcome.commit, outcome.nodes, outcome.error),
            (None, None, None)
        );
    }

    #[test]
    fn a_failed_ingestion_says_why() {
        let stdout = r#"{"status": "failed", "tables": [], "error": "OperationalError: refused"}"#;

        let outcome = parse(stdout, Runner::Ingest).unwrap();

        assert_eq!(outcome, Outcome::failed("OperationalError: refused"));
    }

    #[test]
    fn a_transformation_records_its_commit_and_nodes_even_when_it_failed() {
        let stdout = r#"{"status": "failed", "commit": "83050db07eba66455c25662857e895b3fa41a4fc",
            "nodes": [{"name": "unique_id", "kind": "test", "status": "error", "seconds": 0.2,
            "message": "Got 3 results", "relation": null}], "error": "1 of 1 failed"}"#
            .replace('\n', " ");

        let outcome = parse(&stdout, Runner::Dbt).unwrap();

        assert_eq!(outcome.status, Status::Failed);
        assert_eq!(
            outcome.commit.as_deref(),
            Some("83050db07eba66455c25662857e895b3fa41a4fc")
        );
        assert_eq!(
            outcome.nodes,
            Some(
                json!([{"name": "unique_id", "kind": "test", "status": "error",
                "seconds": 0.2, "message": "Got 3 results", "relation": null}])
            )
        );
        assert_eq!(outcome.error.as_deref(), Some("1 of 1 failed"));
    }

    #[test]
    fn anything_else_is_no_result() {
        for stdout in [
            "",
            "Traceback (most recent call last):",
            r#"{"status": "running"}"#,
            r#"{"status": "succeeded", "tables": [{"name": "orders", "rows": -1}]}"#,
            r#"{"status": "failed", "nodes": [{"name": "x", "kind": "model", "status": "odd", "seconds": 1}]}"#,
        ] {
            assert_eq!(parse(stdout, Runner::Dbt), None, "{stdout}");
        }
    }
}
