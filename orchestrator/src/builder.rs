//! Builds environments: the packages of a published version, installed from its lockfile
//! in a sandbox of their own (launcher.rs) that may reach the internet and nothing of the
//! platform. Up to MAX_CONCURRENT_BUILDS at once, with a lease, like runs. A NOTIFY from
//! the control plane wakes it at once; it also looks every few seconds.
//!
//! Runs mount an environment read-only once it is ready. The reaper removes the
//! environments no version uses any more, and queues again those whose volume is gone.

use std::sync::Arc;
use std::time::Duration;

use sqlx::PgPool;
use tokio::sync::{Notify, Semaphore, mpsc, watch};
use tokio::task::JoinSet;
use tokio::time::{MissedTickBehavior, interval, sleep};
use tracing::{Instrument, info, info_span, warn};

use crate::db::{self, ClaimedBuild};
use crate::launcher::{BUILD_COMMAND, Build, Exit, Launcher, Sandbox};
use crate::listen::listen;
use crate::logs::{self, Log};

/// Builds at once on this orchestrator.
const MAX_CONCURRENT_BUILDS: usize = 2;
const POLL_EVERY: Duration = Duration::from_secs(5);
const HEARTBEAT_EVERY: Duration = Duration::from_secs(20);

pub struct Builder<L> {
    pool: PgPool,
    launcher: Arc<L>,
    worker_id: String,
    /// How long one build may take: as long as a run.
    timeout: Duration,
    /// Set when a build ends: a slot is free again.
    ended: Notify,
}

/// How a build ended.
enum End {
    Built,
    Failed(String),
    /// The orchestrator is stopping: another builds it.
    Interrupted,
    /// The environment is no longer this orchestrator's to build.
    Lost,
}

impl<L: Launcher> Builder<L> {
    pub fn new(pool: PgPool, launcher: Arc<L>, worker_id: String, timeout: Duration) -> Self {
        Self {
            pool,
            launcher,
            worker_id,
            timeout,
            ended: Notify::new(),
        }
    }

    /// Claims and builds environments until `stop` turns true; those it is building then
    /// go back to the queue.
    pub async fn run(self: Arc<Self>, mut stop: watch::Receiver<bool>) {
        let (events, mut received) = mpsc::channel(256);
        let listener = tokio::spawn(listen(self.pool.clone(), &[db::BUILDS_CHANNEL], events));
        let slots = Arc::new(Semaphore::new(MAX_CONCURRENT_BUILDS));
        let mut builds = JoinSet::new();
        let mut poll = interval(POLL_EVERY);
        poll.set_missed_tick_behavior(MissedTickBehavior::Delay);
        loop {
            while let Ok(slot) = slots.clone().try_acquire_owned() {
                let claimed = match db::claim_build(&self.pool, &self.worker_id).await {
                    Ok(Some(claimed)) => claimed,
                    Ok(None) => break,
                    Err(error) => {
                        warn!(%error, "cannot claim environments to build");
                        break;
                    }
                };
                let builder = self.clone();
                let stop = stop.clone();
                let span = info_span!("build", environment = %&claimed.hash[..12]);
                builds.spawn(async move {
                    builder.build(claimed, stop).instrument(span).await;
                    drop(slot);
                    builder.ended.notify_one();
                });
            }
            tokio::select! {
                _ = received.recv() => {}
                _ = poll.tick() => {}
                () = self.ended.notified() => {}
                Some(_) = builds.join_next(), if !builds.is_empty() => {}
                _ = stop.changed() => break,
            }
        }
        listener.abort();
        while builds.join_next().await.is_some() {}
    }

    async fn build(&self, claimed: ClaimedBuild, mut stop: watch::Receiver<bool>) {
        info!("claimed");
        let hash = claimed.hash;
        let (log, received) = mpsc::channel(64);
        let writer = tokio::spawn(logs::write(
            self.pool.clone(),
            Log::Build {
                hash: hash.clone(),
                worker_id: self.worker_id.clone(),
            },
            received,
        ));
        let build = Build {
            hash: hash.clone(),
            command: BUILD_COMMAND
                .iter()
                .map(|part| (*part).to_owned())
                .collect(),
            input: claimed.lockfile.into_bytes(),
        };
        let end = match self.launcher.build(build, log.clone()).await {
            Ok(sandbox) => self.supervise(&hash, sandbox, &mut stop, &log).await,
            Err(error) => End::Failed(format!(
                "The build's container could not be started: {error:#}"
            )),
        };
        drop(log);
        let _ = writer.await;

        // An environment taken over meanwhile is another build's: leave its volume alone.
        let ours = !matches!(end, End::Lost)
            && db::renew_build(&self.pool, &hash, &self.worker_id)
                .await
                .unwrap_or(true);
        if !ours {
            warn!("the environment was no longer this orchestrator's to build");
            return;
        }
        if !matches!(end, End::Built)
            && let Err(error) = self.launcher.remove_environment(&hash).await
        {
            warn!("cannot remove what the build left: {error:#}");
        }
        let recorded = match &end {
            End::Built => db::finish_build(&self.pool, &hash, &self.worker_id, None).await,
            End::Failed(error) => {
                db::finish_build(&self.pool, &hash, &self.worker_id, Some(error)).await
            }
            End::Interrupted => db::release_build(&self.pool, &hash, &self.worker_id).await,
            End::Lost => return,
        };
        match recorded {
            Ok(true) => match &end {
                End::Built => info!("built"),
                End::Failed(error) => info!(%error, "failed"),
                _ => info!("interrupted: queued again"),
            },
            Ok(false) => warn!("the environment was no longer this orchestrator's to build"),
            Err(error) => warn!(%error, "cannot record how the build ended"),
        }
    }

    /// Waits for the build to end, renewing its lease.
    async fn supervise(
        &self,
        hash: &str,
        mut sandbox: L::Sandbox,
        stop: &mut watch::Receiver<bool>,
        log: &mpsc::Sender<String>,
    ) -> End {
        let mut heartbeat = interval(HEARTBEAT_EVERY);
        heartbeat.set_missed_tick_behavior(MissedTickBehavior::Delay);
        let deadline = sleep(self.timeout);
        tokio::pin!(deadline);
        let stopped = loop {
            tokio::select! {
                exit = sandbox.wait() => {
                    let end = match exit {
                        Ok(exit) if exit.code == 0 => End::Built,
                        Ok(exit) => End::Failed(failure(&exit)),
                        Err(error) => End::Failed(format!(
                            "The build could not be watched: {error:#}"
                        )),
                    };
                    sandbox.finish().await;
                    return end;
                }
                () = &mut deadline => break End::Failed(format!(
                    "The build took longer than {}s and was stopped",
                    self.timeout.as_secs()
                )),
                _ = stop.changed() => break End::Interrupted,
                _ = heartbeat.tick() => {
                    match db::renew_build(&self.pool, hash, &self.worker_id).await {
                        Ok(true) => {}
                        Ok(false) => break End::Lost,
                        Err(error) => warn!(%error, "cannot renew the build's lease"),
                    }
                }
            }
        };
        sandbox.stop().await;
        if let End::Failed(note) = &stopped {
            let _ = log.send(format!("\n[orchestrator] {note}\n")).await;
        }
        sandbox.finish().await;
        stopped
    }
}

/// Why a build that ended on its own failed.
fn failure(exit: &Exit) -> String {
    if exit.out_of_memory {
        "The build used more memory than it may (RUN_MEMORY) and was stopped".to_owned()
    } else {
        format!(
            "The packages could not be installed (exit code {}): the build's log says why",
            exit.code
        )
    }
}

/// Queues again the builds whose orchestrator stopped, and the ready environments whose
/// volume is gone; removes the environments no version uses.
pub async fn clear_environments(pool: &PgPool, launcher: &impl Launcher) -> anyhow::Result<()> {
    for hash in db::reap_builds(pool).await? {
        warn!(environment = %&hash[..12], "queued a lost build again: its lease ran out");
    }
    // Read before the volumes are listed: a ready one has its volume by then.
    let ready = db::ready_environments(pool).await?;
    let present = launcher.environments().await?;
    let missing: Vec<String> = ready
        .into_iter()
        .filter(|hash| !present.contains(hash))
        .collect();
    if !missing.is_empty() {
        for hash in db::rebuild(pool, &missing).await? {
            warn!(environment = %&hash[..12], "queued an environment again: its volume is gone");
        }
    }
    // Read after: one queued meanwhile is not removed.
    let known = db::known_environments(pool, &present).await?;
    for hash in present.iter().filter(|hash| !known.contains(hash)) {
        match launcher.remove_environment(hash).await {
            Ok(()) => info!(environment = %&hash[..12], "removed an environment no version uses"),
            Err(error) => warn!(
                environment = %&hash[..12],
                "cannot remove an environment no version uses: {error:#}"
            ),
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_failed_build_says_why() {
        let killed = Exit {
            code: 137,
            out_of_memory: true,
        };
        let refused = Exit {
            code: 2,
            out_of_memory: false,
        };

        assert!(failure(&killed).contains("RUN_MEMORY"));
        assert_eq!(
            failure(&refused),
            "The packages could not be installed (exit code 2): the build's log says why"
        );
    }
}
