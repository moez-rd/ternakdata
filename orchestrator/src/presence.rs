//! Keeps this orchestrator in the `orchestrators` table while it runs, so the control
//! plane can tell when none is: queued runs then only wait, and no job fires.

use std::time::Duration;

use sqlx::PgPool;
use tokio::sync::watch;
use tokio::time::{MissedTickBehavior, interval};
use tracing::warn;

use crate::db;

/// How often it says it is still there. The control plane takes an orchestrator not
/// seen for 30 seconds as gone.
const EVERY: Duration = Duration::from_secs(10);

/// Says this orchestrator is running until `stop` turns true, then that it is not.
pub async fn run(
    pool: PgPool,
    worker_id: String,
    max_concurrent_runs: usize,
    mut stop: watch::Receiver<bool>,
) {
    let max = i32::try_from(max_concurrent_runs).unwrap_or(i32::MAX);
    if let Err(error) = db::announce(&pool, &worker_id, max).await {
        warn!(%error, "cannot say this orchestrator is running");
    }
    let mut every = interval(EVERY);
    every.set_missed_tick_behavior(MissedTickBehavior::Delay);
    // The first tick is now: announce just said it.
    every.tick().await;
    loop {
        tokio::select! {
            _ = every.tick() => {
                if let Err(error) = db::still_here(&pool, &worker_id, max).await {
                    warn!(%error, "cannot say this orchestrator is still running");
                }
            }
            _ = stop.changed() => break,
        }
    }
    if let Err(error) = db::withdraw(&pool, &worker_id).await {
        warn!(%error, "cannot say this orchestrator stopped");
    }
}
