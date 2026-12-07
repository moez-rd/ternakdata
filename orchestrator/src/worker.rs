//! Claims queued runs and runs them: up to MAX_CONCURRENT_RUNS at once, one at a time per
//! target. A NOTIFY from the control plane wakes it at once; it also looks every few
//! seconds, for what a notification could not tell (a target that became free).

use std::collections::HashMap;
use std::process::ExitStatus;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use sqlx::PgPool;
use sqlx::postgres::PgListener;
use tokio::sync::{Notify, Semaphore, mpsc, watch};
use tokio::task::JoinSet;
use tokio::time::{MissedTickBehavior, interval, sleep};
use tracing::{Instrument, info, info_span, warn};
use uuid::Uuid;

use crate::config::Config;
use crate::control_plane::{ControlPlane, RunSpec, Runner, SpecError};
use crate::outcome::{self, Outcome};
use crate::{db, logs, process};

const POLL_EVERY: Duration = Duration::from_secs(5);
const HEARTBEAT_EVERY: Duration = Duration::from_secs(20);
const REAP_EVERY: Duration = Duration::from_secs(30);

pub struct Worker {
    pool: PgPool,
    config: Config,
    control_plane: ControlPlane,
    /// The runs going on here, and how to tell each to stop.
    running: Mutex<HashMap<Uuid, Arc<Notify>>>,
    /// Set when a run ends: a slot, and maybe its target, is free again.
    ended: Notify,
}

enum Event {
    Queued,
    Cancel(Uuid),
}

/// How the runner's process ended.
enum End {
    Exited(std::io::Result<ExitStatus>),
    TimedOut,
    Cancelled,
    /// The orchestrator is stopping.
    Interrupted,
    /// The run is no longer this orchestrator's: its lease ran out and it was failed.
    Lost,
}

impl Worker {
    pub fn new(pool: PgPool, config: Config, control_plane: ControlPlane) -> Self {
        Self {
            pool,
            config,
            control_plane,
            running: Mutex::new(HashMap::new()),
            ended: Notify::new(),
        }
    }

    /// Claims and runs runs until `stop` turns true, then interrupts the runs going on.
    pub async fn run(self: Arc<Self>, mut stop: watch::Receiver<bool>) {
        let (events, mut received) = mpsc::channel(256);
        let listener = tokio::spawn(listen(self.pool.clone(), events));
        let slots = Arc::new(Semaphore::new(self.config.max_concurrent_runs));
        let mut runs = JoinSet::new();
        let mut poll = interval(POLL_EVERY);
        poll.set_missed_tick_behavior(MissedTickBehavior::Delay);
        loop {
            while let Ok(slot) = slots.clone().try_acquire_owned() {
                let run_id = match db::claim(&self.pool, &self.config.worker_id).await {
                    Ok(Some(run_id)) => run_id,
                    Ok(None) => break,
                    Err(error) => {
                        warn!(%error, "cannot claim runs");
                        break;
                    }
                };
                let cancel = Arc::new(Notify::new());
                self.running.lock().unwrap().insert(run_id, cancel.clone());
                let worker = self.clone();
                let stop = stop.clone();
                runs.spawn(async move {
                    worker
                        .execute(run_id, &cancel, stop)
                        .instrument(info_span!("run", id = %run_id))
                        .await;
                    worker.running.lock().unwrap().remove(&run_id);
                    drop(slot);
                    worker.ended.notify_one();
                });
            }
            tokio::select! {
                event = received.recv() => {
                    if let Some(Event::Cancel(run_id)) = event
                        && let Some(cancel) = self.running.lock().unwrap().get(&run_id)
                    {
                        cancel.notify_one();
                    }
                }
                _ = poll.tick() => {}
                () = self.ended.notified() => {}
                Some(_) = runs.join_next(), if !runs.is_empty() => {}
                _ = stop.changed() => break,
            }
        }
        listener.abort();
        if !runs.is_empty() {
            info!(runs = runs.len(), "interrupting the runs going on");
        }
        while runs.join_next().await.is_some() {}
    }

    async fn execute(&self, run_id: Uuid, cancel: &Notify, mut stop: watch::Receiver<bool>) {
        info!("claimed");
        let outcome = match self.control_plane.spec(run_id).await {
            Ok(spec) => self.supervise(run_id, spec, cancel, &mut stop).await,
            Err(SpecError::CannotStart(reason)) => Some(Outcome::failed(reason)),
            Err(SpecError::Failed(reason)) => Some(Outcome::failed(format!(
                "The control plane did not give the run's spec: {reason}"
            ))),
        };
        let Some(outcome) = outcome else {
            warn!("the run's lease ran out: it was taken as lost");
            return;
        };
        // A few tries: a run left running would only be failed as lost.
        for attempt in 1..=3 {
            match db::finish(&self.pool, run_id, &self.config.worker_id, &outcome).await {
                Ok(Some(follow_ups)) => {
                    info!(status = outcome.status.as_str(), "ended");
                    tell(&follow_ups);
                    return;
                }
                Ok(None) => {
                    warn!("the run was no longer this orchestrator's when it ended");
                    return;
                }
                Err(error) => {
                    warn!(%error, attempt, "cannot record how the run ended");
                    sleep(Duration::from_secs(2)).await;
                }
            }
        }
    }

    /// Runs the runner. None when the run was lost meanwhile.
    async fn supervise(
        &self,
        run_id: Uuid,
        spec: RunSpec,
        cancel: &Notify,
        stop: &mut watch::Receiver<bool>,
    ) -> Option<Outcome> {
        let command = match spec.runner {
            Runner::Ingest => &self.config.ingest_runner_command,
            Runner::Dbt => &self.config.dbt_runner_command,
        };
        let (log, received) = mpsc::channel(64);
        let writer = tokio::spawn(logs::write(self.pool.clone(), run_id, received));
        let input = serde_json::to_vec(&spec.spec).expect("JSON serializes");
        let mut process = match process::spawn(command, input, log.clone()) {
            Ok(process) => process,
            Err(error) => {
                drop(log);
                let _ = writer.await;
                return Some(Outcome::failed(format!(
                    "The runner could not be started ({}): {error}",
                    command[0]
                )));
            }
        };

        let mut heartbeat = interval(HEARTBEAT_EVERY);
        heartbeat.set_missed_tick_behavior(MissedTickBehavior::Delay);
        let deadline = sleep(self.config.run_timeout);
        tokio::pin!(deadline);
        let end = loop {
            tokio::select! {
                status = process.wait() => break End::Exited(status),
                () = &mut deadline => break End::TimedOut,
                () = cancel.notified() => break End::Cancelled,
                _ = stop.changed() => break End::Interrupted,
                _ = heartbeat.tick() => {
                    match db::heartbeat(&self.pool, run_id, &self.config.worker_id).await {
                        Ok(Some(true)) => break End::Cancelled,
                        Ok(Some(false)) => {}
                        Ok(None) => break End::Lost,
                        Err(error) => warn!(%error, "cannot renew the run's lease"),
                    }
                }
            }
        };
        let note = match end {
            End::Exited(_) => None,
            End::TimedOut => Some(format!(
                "The run took longer than {} and was stopped",
                duration(self.config.run_timeout)
            )),
            End::Cancelled => Some("Cancelled: the run was stopped".to_owned()),
            End::Interrupted => {
                Some("Interrupted: the orchestrator stopped during the run".to_owned())
            }
            End::Lost => Some("Lost: the run's lease ran out, so it was stopped".to_owned()),
        };
        if let Some(note) = &note {
            info!("{note}");
            process.kill().await;
            let _ = log.send(format!("\n[orchestrator] {note}\n")).await;
        }
        drop(log);
        let stdout = process.finish().await;
        let _ = writer.await;

        match end {
            End::Exited(Ok(status)) => Some(
                outcome::parse(&String::from_utf8_lossy(&stdout), spec.runner).unwrap_or_else(
                    || {
                        Outcome::failed(format!(
                            "The runner stopped without a result ({})",
                            exit_status(status)
                        ))
                    },
                ),
            ),
            End::Exited(Err(error)) => Some(Outcome::failed(format!(
                "The runner could not be watched: {error}"
            ))),
            End::Cancelled => Some(Outcome::cancelled()),
            End::TimedOut | End::Interrupted => note.map(Outcome::failed),
            End::Lost => None,
        }
    }
}

/// Fails the runs whose lease ran out, every REAP_EVERY, until `stop` turns true.
pub async fn reap(pool: PgPool, mut stop: watch::Receiver<bool>) {
    let mut every = interval(REAP_EVERY);
    every.set_missed_tick_behavior(MissedTickBehavior::Delay);
    loop {
        tokio::select! {
            _ = every.tick() => match db::reap(&pool).await {
                Ok(lost) => {
                    for (run_id, follow_ups) in lost {
                        warn!(run = %run_id, "failed a lost run: its lease ran out");
                        tell(&follow_ups);
                    }
                }
                Err(error) => warn!(%error, "cannot look for lost runs"),
            },
            _ = stop.changed() => return,
        }
    }
}

/// Passes the control plane's notifications on, connecting again when it has to.
async fn listen(pool: PgPool, events: mpsc::Sender<Event>) {
    loop {
        let mut listener = match PgListener::connect_with(&pool).await {
            Ok(listener) => listener,
            Err(error) => {
                warn!(%error, "cannot listen for new runs");
                sleep(POLL_EVERY).await;
                continue;
            }
        };
        if let Err(error) = listener
            .listen_all([db::QUEUED_CHANNEL, db::CANCEL_CHANNEL])
            .await
        {
            warn!(%error, "cannot listen for new runs");
            sleep(POLL_EVERY).await;
            continue;
        }
        loop {
            let notification = match listener.recv().await {
                Ok(notification) => notification,
                Err(error) => {
                    warn!(%error, "stopped listening for new runs; listening again");
                    sleep(POLL_EVERY).await;
                    break;
                }
            };
            let event = if notification.channel() == db::CANCEL_CHANNEL {
                match notification.payload().parse() {
                    Ok(run_id) => Event::Cancel(run_id),
                    Err(_) => continue,
                }
            } else {
                Event::Queued
            };
            if events.send(event).await.is_err() {
                return;
            }
        }
    }
}

/// Logs the runs queued because a run ended.
fn tell(follow_ups: &db::FollowUps) {
    for run in &follow_ups.after {
        info!(%run, "queued a run of a job that runs after it");
    }
    if let Some((run, at)) = &follow_ups.retry {
        info!(%run, %at, "its job tries it again");
    }
}

fn exit_status(status: ExitStatus) -> String {
    match status.code() {
        Some(code) => format!("exit code {code}"),
        None => status.to_string(),
    }
}

/// 1h, 90m, 45s.
fn duration(duration: Duration) -> String {
    let seconds = duration.as_secs();
    if seconds.is_multiple_of(3600) {
        format!("{}h", seconds / 3600)
    } else if seconds.is_multiple_of(60) {
        format!("{}m", seconds / 60)
    } else {
        format!("{seconds}s")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn durations_read_short() {
        assert_eq!(duration(Duration::from_secs(3600)), "1h");
        assert_eq!(duration(Duration::from_secs(5400)), "90m");
        assert_eq!(duration(Duration::from_secs(45)), "45s");
    }
}
