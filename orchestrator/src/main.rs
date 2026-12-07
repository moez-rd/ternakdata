//! Ternak Data's orchestrator: runs the runs the control plane queues, with the runners
//! in runners/, and the runs jobs ask for: on their schedules, after other runs, and to
//! retry. Headless: the control plane and the console own jobs, runs and their history.

mod config;
mod control_plane;
mod db;
mod logs;
mod outcome;
mod presence;
mod process;
mod scheduler;
mod worker;

use std::process::ExitCode;
use std::sync::Arc;

use anyhow::{Context, Result};
use tokio::sync::watch;
use tracing::{error, info};
use tracing_subscriber::EnvFilter;

use crate::config::Config;
use crate::control_plane::ControlPlane;
use crate::worker::Worker;

#[tokio::main]
async fn main() -> ExitCode {
    // .env in the directory it runs in, when there is one: for development.
    let _ = dotenvy::dotenv();
    tracing_subscriber::fmt()
        .with_env_filter(
            EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info")),
        )
        .init();
    match run().await {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            error!("{error:#}");
            ExitCode::FAILURE
        }
    }
}

async fn run() -> Result<()> {
    let config = Config::from_env()?;
    let pool = db::connect(&config.database_url)
        .await
        .context("cannot connect to the database (DATABASE_URL)")?;
    let control_plane = ControlPlane::new(&config.control_plane_url, &config.internal_token)?;
    info!(
        worker = %config.worker_id,
        max_concurrent_runs = config.max_concurrent_runs,
        control_plane = %config.control_plane_url,
        "orchestrator started"
    );

    let (stop, stopped) = watch::channel(false);
    let reaper = tokio::spawn(worker::reap(pool.clone(), stopped.clone()));
    let scheduler = tokio::spawn(scheduler::run(pool.clone(), stopped.clone()));
    let presence = tokio::spawn(presence::run(
        pool.clone(),
        config.worker_id.clone(),
        config.max_concurrent_runs,
        stopped.clone(),
    ));
    let worker = Arc::new(Worker::new(pool, config, control_plane));
    let worker = tokio::spawn(worker.run(stopped));

    stop_signal().await;
    info!("stopping");
    let _ = stop.send(true);
    let _ = worker.await;
    let _ = reaper.await;
    let _ = scheduler.await;
    let _ = presence.await;
    info!("stopped");
    Ok(())
}

/// Ctrl+C, or SIGTERM where there is one (docker stop).
async fn stop_signal() {
    #[cfg(unix)]
    {
        use tokio::signal::unix::{SignalKind, signal};
        match signal(SignalKind::terminate()) {
            Ok(mut terminate) => {
                tokio::select! {
                    _ = tokio::signal::ctrl_c() => {}
                    _ = terminate.recv() => {}
                }
            }
            Err(_) => {
                let _ = tokio::signal::ctrl_c().await;
            }
        }
    }
    #[cfg(not(unix))]
    {
        let _ = tokio::signal::ctrl_c().await;
    }
}
