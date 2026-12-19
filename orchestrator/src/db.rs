//! The runs, jobs, environments and orchestrators tables, as the orchestrator works on
//! them. The control plane owns the schema (its migrations), queues runs and environments,
//! and keeps the jobs; the orchestrator claims runs, holds them with a lease while they
//! run, records how they ended, and queues the runs that jobs ask for: on their schedules,
//! after other runs, and to retry. It builds environments the same way. It also keeps
//! itself in the orchestrators table while it runs.

use std::time::Duration;

use chrono::{DateTime, Utc};
use serde_json::Value;
use sqlx::postgres::{PgPoolOptions, PgRow};
use sqlx::types::Json;
use sqlx::{PgConnection, PgPool, Row};
use uuid::Uuid;

use crate::outcome::{Outcome, Status};

/// How long a run stays this orchestrator's without a heartbeat.
pub const LEASE: Duration = Duration::from_secs(60);

/// The channels the control plane notifies; the payload is a run's id.
pub const QUEUED_CHANNEL: &str = "runs_queued";
pub const CANCEL_CHANNEL: &str = "runs_cancel";
/// Notified when an environment is queued; the payload is its hash.
pub const BUILDS_CHANNEL: &str = "environments_queued";

pub async fn connect(url: &str) -> sqlx::Result<PgPool> {
    PgPoolOptions::new().max_connections(10).connect(url).await
}

/// Takes the oldest queued run whose target has no run going, if there is one.
pub async fn claim(pool: &PgPool, worker_id: &str) -> sqlx::Result<Option<Uuid>> {
    let claimed = sqlx::query(
        "UPDATE runs
        SET status = 'running', worker_id = $1, started_at = now(),
            lease_expires_at = now() + make_interval(secs => $2)
        WHERE id = (
            SELECT queued.id FROM runs AS queued
            WHERE queued.status = 'queued'
              AND (queued.not_before IS NULL OR queued.not_before <= now())
              AND NOT EXISTS (
                  SELECT 1 FROM runs AS running
                  WHERE running.status = 'running'
                    AND running.target_id = queued.target_id)
            ORDER BY queued.created_at, queued.id
            LIMIT 1
            FOR UPDATE SKIP LOCKED)
        RETURNING id",
    )
    .bind(worker_id)
    .bind(LEASE.as_secs_f64())
    .fetch_optional(pool)
    .await;
    match claimed {
        Ok(row) => row.map(|row| row.try_get("id")).transpose(),
        // Another orchestrator claimed a run of the same target meanwhile: one running
        // run per target (a unique index). The queued run waits its turn.
        Err(error) if is_unique_violation(&error) => Ok(None),
        Err(error) => Err(error),
    }
}

/// Renews the lease. Some(whether someone asked to cancel the run), or None when the run
/// is no longer this orchestrator's: it was taken as lost.
pub async fn heartbeat(pool: &PgPool, run_id: Uuid, worker_id: &str) -> sqlx::Result<Option<bool>> {
    let row = sqlx::query(
        "UPDATE runs SET lease_expires_at = now() + make_interval(secs => $3)
        WHERE id = $1 AND worker_id = $2 AND status = 'running'
        RETURNING cancel_requested_at IS NOT NULL AS cancel",
    )
    .bind(run_id)
    .bind(worker_id)
    .bind(LEASE.as_secs_f64())
    .fetch_optional(pool)
    .await?;
    row.map(|row| row.try_get("cancel")).transpose()
}

/// A run that ended, as far as the runs that follow it go.
struct Ended {
    id: Uuid,
    target_id: Uuid,
    job_id: Option<Uuid>,
    attempt: i32,
    parameters: Json<Value>,
}

impl Ended {
    fn of(row: &PgRow) -> sqlx::Result<Self> {
        Ok(Self {
            id: row.try_get("id")?,
            target_id: row.try_get("target_id")?,
            job_id: row.try_get("job_id")?,
            attempt: row.try_get("attempt")?,
            parameters: row.try_get("parameters")?,
        })
    }
}

/// The runs queued because a run ended.
#[derive(Debug, Default, PartialEq)]
pub struct FollowUps {
    /// Started by after triggers on the run's target: one per job, unless its target
    /// already had a run waiting.
    pub after: Vec<Uuid>,
    /// The run's job tries it again: the new run, and when.
    pub retry: Option<(Uuid, DateTime<Utc>)>,
}

/// Records how the run ended, and queues the runs that follow from it, at once. None
/// when the run was no longer this orchestrator's.
pub async fn finish(
    pool: &PgPool,
    run_id: Uuid,
    worker_id: &str,
    outcome: &Outcome,
) -> sqlx::Result<Option<FollowUps>> {
    let mut tx = pool.begin().await?;
    let row = sqlx::query(
        "UPDATE runs
        SET status = $3, result = $4, error = $5,
            finished_at = now(), lease_expires_at = NULL
        WHERE id = $1 AND worker_id = $2 AND status = 'running'
        RETURNING id, target_id, job_id, attempt, parameters",
    )
    .bind(run_id)
    .bind(worker_id)
    .bind(outcome.status.as_str())
    .bind(outcome.result.as_ref().map(Json))
    .bind(outcome.error.as_deref())
    .fetch_optional(&mut *tx)
    .await?;
    let Some(row) = row else {
        return Ok(None);
    };
    let follow_ups = follow_up(&mut tx, &Ended::of(&row)?, outcome.status).await?;
    tx.commit().await?;
    Ok(Some(follow_ups))
}

/// Queues what follows a run that ended with `status`: after a success, the jobs whose
/// after triggers point at its target; after a failure, a retry if its job has one left.
async fn follow_up(
    tx: &mut PgConnection,
    ended: &Ended,
    status: Status,
) -> sqlx::Result<FollowUps> {
    let mut follow_ups = FollowUps::default();
    match status {
        Status::Succeeded => {
            let jobs = sqlx::query(
                "SELECT DISTINCT jobs.id, jobs.target_id, jobs.parameters
                FROM jobs JOIN job_triggers ON job_triggers.job_id = jobs.id
                WHERE jobs.enabled AND job_triggers.kind = 'after'
                  AND job_triggers.after_target_id = $1",
            )
            .bind(ended.target_id)
            .fetch_all(&mut *tx)
            .await?;
            for job in jobs {
                let queued = queue(
                    &mut *tx,
                    &Queue {
                        target_id: job.try_get("target_id")?,
                        job_id: job.try_get("id")?,
                        cause: "after",
                        cause_run_id: Some(ended.id),
                        attempt: 1,
                        parameters: job.try_get("parameters")?,
                        delay: None,
                    },
                )
                .await?;
                follow_ups.after.extend(queued.map(|(id, _)| id));
            }
        }
        Status::Failed => {
            let Some(job_id) = ended.job_id else {
                return Ok(follow_ups);
            };
            let job = sqlx::query(
                "SELECT retry_delay_seconds FROM jobs
                WHERE id = $1 AND enabled AND retries >= $2",
            )
            .bind(job_id)
            .bind(ended.attempt)
            .fetch_optional(&mut *tx)
            .await?;
            if let Some(job) = job {
                let delay: i32 = job.try_get("retry_delay_seconds")?;
                follow_ups.retry = queue(
                    &mut *tx,
                    &Queue {
                        target_id: ended.target_id,
                        job_id: Some(job_id),
                        cause: "retry",
                        cause_run_id: Some(ended.id),
                        attempt: ended.attempt + 1,
                        // The same run again, whatever the job says now.
                        parameters: ended.parameters.clone(),
                        delay: Some(delay),
                    },
                )
                .await?;
            }
        }
        Status::Cancelled => {}
    }
    Ok(follow_ups)
}

/// A run to queue.
pub struct Queue {
    pub target_id: Uuid,
    pub job_id: Option<Uuid>,
    /// As the runs table spells it: schedule, after or retry.
    pub cause: &'static str,
    pub cause_run_id: Option<Uuid>,
    pub attempt: i32,
    pub parameters: Json<Value>,
    /// Seconds it waits in the queue.
    pub delay: Option<i32>,
}

/// Queues a run and notifies the orchestrators (on commit). None when its target
/// already has a run waiting: that one does instead.
pub async fn queue(
    tx: &mut PgConnection,
    run: &Queue,
) -> sqlx::Result<Option<(Uuid, DateTime<Utc>)>> {
    let row = sqlx::query(
        "INSERT INTO runs (id, target_id, job_id, cause, cause_run_id,
            attempt, parameters, not_before, status)
        VALUES ($1, $2, $3, $4, $5, $6, $7,
            now() + make_interval(secs => coalesce($8, 0)), 'queued')
        ON CONFLICT DO NOTHING
        RETURNING id, not_before",
    )
    .bind(Uuid::now_v7())
    .bind(run.target_id)
    .bind(run.job_id)
    .bind(run.cause)
    .bind(run.cause_run_id)
    .bind(run.attempt)
    .bind(&run.parameters)
    .bind(run.delay.map(f64::from))
    .fetch_optional(&mut *tx)
    .await?;
    let Some(row) = row else {
        return Ok(None);
    };
    let id: Uuid = row.try_get("id")?;
    sqlx::query("SELECT pg_notify($1, $2)")
        .bind(QUEUED_CHANNEL)
        .bind(id.to_string())
        .execute(&mut *tx)
        .await?;
    Ok(Some((id, row.try_get("not_before")?)))
}

pub async fn append_log(pool: &PgPool, run_id: Uuid, seq: i32, text: &str) -> sqlx::Result<()> {
    sqlx::query("INSERT INTO run_logs (run_id, seq, text) VALUES ($1, $2, $3)")
        .bind(run_id)
        .bind(seq)
        .bind(text)
        .execute(pool)
        .await?;
    Ok(())
}

/// Fails the running runs whose lease ran out (the orchestrator running them stopped),
/// and queues their retries.
pub async fn reap(pool: &PgPool) -> sqlx::Result<Vec<(Uuid, FollowUps)>> {
    let mut tx = pool.begin().await?;
    let rows = sqlx::query(
        "UPDATE runs
        SET status = 'failed', finished_at = now(), lease_expires_at = NULL,
            error = 'Lost: the orchestrator running it stopped answering'
        WHERE status = 'running' AND lease_expires_at < now()
        RETURNING id, target_id, job_id, attempt, parameters",
    )
    .fetch_all(&mut *tx)
    .await?;
    let mut lost = Vec::with_capacity(rows.len());
    for row in &rows {
        let ended = Ended::of(row)?;
        let follow_ups = follow_up(&mut tx, &ended, Status::Failed).await?;
        lost.push((ended.id, follow_ups));
    }
    tx.commit().await?;
    Ok(lost)
}

/// Which of `run_ids` are running: their sandboxes must stay.
pub async fn running(pool: &PgPool, run_ids: &[Uuid]) -> sqlx::Result<Vec<Uuid>> {
    sqlx::query_scalar("SELECT id FROM runs WHERE id = ANY($1) AND status = 'running'")
        .bind(run_ids)
        .fetch_all(pool)
        .await
}

/// A job's schedule, as the scheduler works on it.
pub struct Schedule {
    pub trigger_id: Uuid,
    pub cron: String,
    pub timezone: String,
}

impl Schedule {
    fn of(row: &PgRow) -> sqlx::Result<Self> {
        Ok(Self {
            trigger_id: row.try_get("id")?,
            cron: row.try_get("cron")?,
            timezone: row.try_get("timezone")?,
        })
    }
}

/// The schedules of enabled jobs that do not know when they fire next: new, changed, or
/// of a job enabled again.
pub async fn unplanned_schedules(pool: &PgPool) -> sqlx::Result<Vec<Schedule>> {
    let rows = sqlx::query(
        "SELECT job_triggers.id, job_triggers.cron, job_triggers.timezone
        FROM job_triggers JOIN jobs ON jobs.id = job_triggers.job_id
        WHERE job_triggers.kind = 'schedule' AND job_triggers.next_run_at IS NULL
          AND jobs.enabled",
    )
    .fetch_all(pool)
    .await?;
    rows.iter().map(Schedule::of).collect()
}

/// Sets when a schedule fires next, unless someone else did meanwhile.
pub async fn plan(pool: &PgPool, trigger_id: Uuid, next: DateTime<Utc>) -> sqlx::Result<()> {
    sqlx::query("UPDATE job_triggers SET next_run_at = $2 WHERE id = $1 AND next_run_at IS NULL")
        .bind(trigger_id)
        .bind(next)
        .execute(pool)
        .await?;
    Ok(())
}

/// A schedule whose time has come, and the run its job asks for.
pub struct Due {
    pub schedule: Schedule,
    /// When it was to fire.
    pub at: DateTime<Utc>,
    pub run: Queue,
}

/// Takes the due schedules of enabled jobs, locked until the transaction ends: another
/// orchestrator skips them.
pub async fn due_schedules(tx: &mut PgConnection) -> sqlx::Result<Vec<Due>> {
    let rows = sqlx::query(
        "SELECT job_triggers.id, job_triggers.cron, job_triggers.timezone,
            job_triggers.next_run_at, jobs.id AS job_id, jobs.target_id, jobs.parameters
        FROM job_triggers JOIN jobs ON jobs.id = job_triggers.job_id
        WHERE job_triggers.kind = 'schedule' AND job_triggers.next_run_at <= now()
          AND jobs.enabled
        ORDER BY job_triggers.next_run_at
        FOR UPDATE OF job_triggers SKIP LOCKED",
    )
    .fetch_all(&mut *tx)
    .await?;
    rows.iter()
        .map(|row| {
            Ok(Due {
                schedule: Schedule::of(row)?,
                at: row.try_get("next_run_at")?,
                run: Queue {
                    target_id: row.try_get("target_id")?,
                    job_id: row.try_get("job_id")?,
                    cause: "schedule",
                    cause_run_id: None,
                    attempt: 1,
                    parameters: row.try_get("parameters")?,
                    delay: None,
                },
            })
        })
        .collect()
}

/// Sets when a due schedule fires next; None when it never does again.
pub async fn replan(
    tx: &mut PgConnection,
    trigger_id: Uuid,
    next: Option<DateTime<Utc>>,
) -> sqlx::Result<()> {
    sqlx::query("UPDATE job_triggers SET next_run_at = $2 WHERE id = $1")
        .bind(trigger_id)
        .bind(next)
        .execute(&mut *tx)
        .await?;
    Ok(())
}

/// Adds this orchestrator to the running ones, as just started, and forgets those not
/// seen for a day: they stopped without a word.
pub async fn announce(
    pool: &PgPool,
    worker_id: &str,
    max_concurrent_runs: i32,
) -> sqlx::Result<()> {
    sqlx::query("DELETE FROM orchestrators WHERE seen_at < now() - interval '1 day'")
        .execute(pool)
        .await?;
    sqlx::query(
        "INSERT INTO orchestrators (worker_id, max_concurrent_runs) VALUES ($1, $2)
        ON CONFLICT (worker_id) DO UPDATE
        SET max_concurrent_runs = $2, started_at = now(), seen_at = now()",
    )
    .bind(worker_id)
    .bind(max_concurrent_runs)
    .execute(pool)
    .await?;
    Ok(())
}

/// Says this orchestrator is still running; adds it again if it is gone (the database
/// was wiped, say).
pub async fn still_here(
    pool: &PgPool,
    worker_id: &str,
    max_concurrent_runs: i32,
) -> sqlx::Result<()> {
    sqlx::query(
        "INSERT INTO orchestrators (worker_id, max_concurrent_runs) VALUES ($1, $2)
        ON CONFLICT (worker_id) DO UPDATE SET seen_at = now()",
    )
    .bind(worker_id)
    .bind(max_concurrent_runs)
    .execute(pool)
    .await?;
    Ok(())
}

/// Removes this orchestrator from the running ones.
pub async fn withdraw(pool: &PgPool, worker_id: &str) -> sqlx::Result<()> {
    sqlx::query("DELETE FROM orchestrators WHERE worker_id = $1")
        .bind(worker_id)
        .execute(pool)
        .await?;
    Ok(())
}

/// An environment to build.
pub struct ClaimedBuild {
    pub hash: String,
    pub lockfile: String,
}

/// Takes the oldest queued environment, if there is one, with a fresh log.
pub async fn claim_build(pool: &PgPool, worker_id: &str) -> sqlx::Result<Option<ClaimedBuild>> {
    let row = sqlx::query(
        "UPDATE environments
        SET status = 'building', worker_id = $1, started_at = now(), finished_at = NULL,
            log = '', error = NULL, lease_expires_at = now() + make_interval(secs => $2)
        WHERE hash = (
            SELECT hash FROM environments
            WHERE status = 'queued'
            ORDER BY created_at, hash
            LIMIT 1
            FOR UPDATE SKIP LOCKED)
        RETURNING hash, lockfile",
    )
    .bind(worker_id)
    .bind(LEASE.as_secs_f64())
    .fetch_optional(pool)
    .await?;
    row.map(|row| {
        Ok(ClaimedBuild {
            hash: row.try_get("hash")?,
            lockfile: row.try_get("lockfile")?,
        })
    })
    .transpose()
}

/// Renews a build's lease. False when the environment is no longer this orchestrator's
/// to build: taken as lost, or deleted.
pub async fn renew_build(pool: &PgPool, hash: &str, worker_id: &str) -> sqlx::Result<bool> {
    let renewed = sqlx::query(
        "UPDATE environments SET lease_expires_at = now() + make_interval(secs => $3)
        WHERE hash = $1 AND worker_id = $2 AND status = 'building'",
    )
    .bind(hash)
    .bind(worker_id)
    .bind(LEASE.as_secs_f64())
    .execute(pool)
    .await?;
    Ok(renewed.rows_affected() == 1)
}

/// Records how a build ended: ready, or failed with why. False when it was no longer this
/// orchestrator's.
pub async fn finish_build(
    pool: &PgPool,
    hash: &str,
    worker_id: &str,
    error: Option<&str>,
) -> sqlx::Result<bool> {
    let finished = sqlx::query(
        "UPDATE environments
        SET status = CASE WHEN $3::text IS NULL THEN 'ready' ELSE 'failed' END, error = $3,
            finished_at = now(), lease_expires_at = NULL
        WHERE hash = $1 AND worker_id = $2 AND status = 'building'",
    )
    .bind(hash)
    .bind(worker_id)
    .bind(error)
    .execute(pool)
    .await?;
    Ok(finished.rows_affected() == 1)
}

/// Queues a build this orchestrator could not finish again, and tells the others.
pub async fn release_build(pool: &PgPool, hash: &str, worker_id: &str) -> sqlx::Result<bool> {
    let mut tx = pool.begin().await?;
    let released = sqlx::query(
        "UPDATE environments
        SET status = 'queued', worker_id = NULL, lease_expires_at = NULL, started_at = NULL
        WHERE hash = $1 AND worker_id = $2 AND status = 'building'",
    )
    .bind(hash)
    .bind(worker_id)
    .execute(&mut *tx)
    .await?;
    if released.rows_affected() == 0 {
        return Ok(false);
    }
    notify_builds(&mut tx, hash).await?;
    tx.commit().await?;
    Ok(true)
}

/// Queues again the builds whose lease ran out: the orchestrator building them stopped.
pub async fn reap_builds(pool: &PgPool) -> sqlx::Result<Vec<String>> {
    sqlx::query_scalar(
        "UPDATE environments
        SET status = 'queued', worker_id = NULL, lease_expires_at = NULL, started_at = NULL
        WHERE status = 'building' AND lease_expires_at < now()
        RETURNING hash",
    )
    .fetch_all(pool)
    .await
}

pub async fn append_build_log(
    pool: &PgPool,
    hash: &str,
    worker_id: &str,
    text: &str,
) -> sqlx::Result<()> {
    sqlx::query(
        "UPDATE environments SET log = log || $3
        WHERE hash = $1 AND worker_id = $2 AND status = 'building'",
    )
    .bind(hash)
    .bind(worker_id)
    .bind(text)
    .execute(pool)
    .await?;
    Ok(())
}

/// The environments runs may use: their volumes must be there.
pub async fn ready_environments(pool: &PgPool) -> sqlx::Result<Vec<String>> {
    sqlx::query_scalar("SELECT hash FROM environments WHERE status = 'ready'")
        .fetch_all(pool)
        .await
}

/// Which of `hashes` are environments still: the volumes of the others can go.
pub async fn known_environments(pool: &PgPool, hashes: &[String]) -> sqlx::Result<Vec<String>> {
    sqlx::query_scalar("SELECT hash FROM environments WHERE hash = ANY($1)")
        .bind(hashes)
        .fetch_all(pool)
        .await
}

/// Queues ready environments to be built again: their volumes are gone.
pub async fn rebuild(pool: &PgPool, hashes: &[String]) -> sqlx::Result<Vec<String>> {
    let mut tx = pool.begin().await?;
    let queued: Vec<String> = sqlx::query_scalar(
        "UPDATE environments
        SET status = 'queued', log = '', error = NULL, worker_id = NULL,
            lease_expires_at = NULL, started_at = NULL, finished_at = NULL
        WHERE hash = ANY($1) AND status = 'ready'
        RETURNING hash",
    )
    .bind(hashes)
    .fetch_all(&mut *tx)
    .await?;
    for hash in &queued {
        notify_builds(&mut tx, hash).await?;
    }
    tx.commit().await?;
    Ok(queued)
}

/// Tells the orchestrators, on commit, that an environment is queued.
async fn notify_builds(tx: &mut PgConnection, hash: &str) -> sqlx::Result<()> {
    sqlx::query("SELECT pg_notify($1, $2)")
        .bind(BUILDS_CHANNEL)
        .bind(hash)
        .execute(&mut *tx)
        .await?;
    Ok(())
}

fn is_unique_violation(error: &sqlx::Error) -> bool {
    error
        .as_database_error()
        .is_some_and(|error| error.is_unique_violation())
}
