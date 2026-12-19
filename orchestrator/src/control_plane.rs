//! The control plane's internal API: the spec of each run. The control plane keeps the
//! secrets; the orchestrator only passes the spec on to the runner, and never logs it.

use std::time::Duration;

use anyhow::Result;
use reqwest::StatusCode;
use serde::Deserialize;
use serde_json::Value;
use uuid::Uuid;

use crate::launcher::Internet;

#[derive(Deserialize)]
pub struct RunSpec {
    /// The runner to start: `<runner>-runner` in the runner image.
    pub runner: String,
    /// How long the run may reach the internet.
    pub internet: Internet,
    /// Holds secrets.
    pub spec: Value,
    /// The hash of the environment to mount, read-only.
    pub environment: Option<String>,
}

pub enum SpecError {
    /// The run cannot start as its target is now; why, safe to show.
    CannotStart(String),
    /// The control plane could not be asked.
    Failed(String),
}

pub struct ControlPlane {
    http: reqwest::Client,
    url: String,
    token: String,
}

#[derive(Deserialize)]
struct Detail {
    detail: Value,
}

impl ControlPlane {
    pub fn new(url: &str, token: &str) -> Result<Self> {
        let http = reqwest::Client::builder()
            .timeout(Duration::from_secs(60))
            .build()?;
        Ok(Self {
            http,
            url: url.to_owned(),
            token: token.to_owned(),
        })
    }

    pub async fn spec(&self, run_id: Uuid) -> Result<RunSpec, SpecError> {
        let response = self
            .http
            .post(format!("{}/internal/v1/runs/{run_id}/spec", self.url))
            .bearer_auth(&self.token)
            .send()
            .await
            .map_err(|error| SpecError::Failed(format!("it cannot be reached ({error})")))?;
        let status = response.status();
        if status.is_success() {
            return response.json().await.map_err(|error| {
                SpecError::Failed(format!("its answer cannot be read ({error})"))
            });
        }
        let detail = match response.json::<Detail>().await {
            Ok(Detail {
                detail: Value::String(detail),
            }) => detail,
            Ok(Detail { detail }) => detail.to_string(),
            Err(_) => status.to_string(),
        };
        Err(if status == StatusCode::UNPROCESSABLE_ENTITY {
            SpecError::CannotStart(detail)
        } else {
            SpecError::Failed(format!("{status}: {detail}"))
        })
    }
}
