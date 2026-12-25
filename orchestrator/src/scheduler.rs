//! Fires the schedules of jobs: every few seconds, it queues a run for each schedule
//! whose time has come and works out its next time. Several orchestrators may run it:
//! a due schedule is locked by the one that fires it.

use std::collections::HashSet;
use std::str::FromStr;
use std::time::Duration;

use chrono::{DateTime, TimeDelta, Utc};
use chrono_tz::Tz;
use croner::Cron;
use sqlx::PgPool;
use tokio::sync::watch;
use tokio::time::{MissedTickBehavior, interval};
use tracing::{info, warn};
use uuid::Uuid;

use crate::db::{self, Schedule};

const EVERY: Duration = Duration::from_secs(5);
/// A time missed by more than this (the orchestrator was not running, or the platform was
/// restored from a backup) is skipped: the schedule goes on from now.
const MISSED_AFTER: TimeDelta = TimeDelta::minutes(5);

/// Fires schedules until `stop` turns true.
pub async fn run(pool: PgPool, mut stop: watch::Receiver<bool>) {
    let mut every = interval(EVERY);
    every.set_missed_tick_behavior(MissedTickBehavior::Delay);
    // Schedules that cannot be worked out, told once each.
    let mut broken = HashSet::new();
    loop {
        tokio::select! {
            _ = every.tick() => {
                if let Err(error) = plan(&pool, &mut broken).await {
                    warn!(%error, "cannot work out when schedules fire");
                }
                if let Err(error) = fire(&pool, &mut broken).await {
                    warn!(%error, "cannot fire schedules");
                }
            }
            _ = stop.changed() => return,
        }
    }
}

/// Works out when new or changed schedules fire first.
async fn plan(pool: &PgPool, broken: &mut HashSet<Uuid>) -> sqlx::Result<()> {
    for schedule in db::unplanned_schedules(pool).await? {
        if let Some(next) = next_time(&schedule, Utc::now(), broken) {
            db::plan(pool, schedule.trigger_id, next).await?;
        }
    }
    Ok(())
}

/// Queues a run for each due schedule, and moves it on to its next time.
async fn fire(pool: &PgPool, broken: &mut HashSet<Uuid>) -> sqlx::Result<()> {
    let mut tx = pool.begin().await?;
    let now = Utc::now();
    for due in db::due_schedules(&mut tx).await? {
        let trigger = due.schedule.trigger_id;
        if missed(due.at, now) {
            info!(%trigger, at = %due.at, "skipped a schedule's time that passed long ago");
        } else {
            match db::queue(&mut tx, &due.run).await? {
                Some((run, _)) => info!(%trigger, %run, "a schedule queued a run"),
                None => info!(%trigger, "a schedule fired; its target already had a run waiting"),
            }
        }
        db::replan(&mut tx, trigger, next_time(&due.schedule, now, broken)).await?;
    }
    tx.commit().await
}

/// Whether a due time passed too long ago to run for it now.
fn missed(due: DateTime<Utc>, now: DateTime<Utc>) -> bool {
    now - due > MISSED_AFTER
}

/// When the schedule fires next after `after`; None, told once, when that cannot be
/// worked out.
fn next_time(
    schedule: &Schedule,
    after: DateTime<Utc>,
    broken: &mut HashSet<Uuid>,
) -> Option<DateTime<Utc>> {
    match next(&schedule.cron, &schedule.timezone, after) {
        Ok(next) => Some(next),
        Err(reason) => {
            if broken.insert(schedule.trigger_id) {
                warn!(
                    trigger = %schedule.trigger_id,
                    cron = %schedule.cron,
                    timezone = %schedule.timezone,
                    "a schedule will not fire: {reason}"
                );
            }
            None
        }
    }
}

/// The first time after `after` that `cron` gives, read in `timezone`.
fn next(cron: &str, timezone: &str, after: DateTime<Utc>) -> Result<DateTime<Utc>, String> {
    let timezone =
        Tz::from_str(timezone).map_err(|_| format!("{timezone} is not a known time zone"))?;
    let cron = Cron::from_str(cron).map_err(|error| error.to_string())?;
    let next = cron
        .find_next_occurrence(&after.with_timezone(&timezone), false)
        .map_err(|error| error.to_string())?;
    Ok(next.with_timezone(&Utc))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn at(text: &str) -> DateTime<Utc> {
        DateTime::parse_from_rfc3339(text)
            .unwrap()
            .with_timezone(&Utc)
    }

    fn next_after(cron: &str, timezone: &str, after: &str) -> String {
        next(cron, timezone, at(after)).unwrap().to_rfc3339()
    }

    #[test]
    fn schedules_are_read_in_their_time_zone() {
        // 02:00 in Jakarta (UTC+7) is 19:00 UTC the day before.
        assert_eq!(
            next_after("0 2 * * *", "Asia/Jakarta", "2026-12-07T10:00:00Z"),
            "2026-12-07T19:00:00+00:00"
        );
        assert_eq!(
            next_after("0 2 * * *", "UTC", "2026-12-07T10:00:00Z"),
            "2026-12-08T02:00:00+00:00"
        );
    }

    #[test]
    fn the_next_time_is_after_now() {
        assert_eq!(
            next_after("*/15 * * * *", "UTC", "2026-12-07T10:15:00Z"),
            "2026-12-07T10:30:00+00:00"
        );
    }

    #[test]
    fn what_passed_while_nothing_ran_is_not_made_up_for() {
        // As after a restore from a backup of three days ago.
        let now = "2026-12-07T10:05:00Z";
        assert!(missed(at("2026-12-04T10:15:00Z"), at(now)));
        assert!(missed(at("2026-12-07T09:59:59Z"), at(now)));
        assert!(!missed(at("2026-12-07T10:00:00Z"), at(now)));
        assert_eq!(
            next_after("*/15 * * * *", "UTC", now),
            "2026-12-07T10:15:00+00:00"
        );
    }

    #[test]
    fn patterns_as_the_control_plane_takes_them() {
        // 2026-12-07 is a Monday.
        let cases = [
            ("@daily", "2026-12-08T00:00:00+00:00"),
            ("@hourly", "2026-12-07T11:00:00+00:00"),
            ("@weekly", "2026-12-13T00:00:00+00:00"),
            ("@monthly", "2027-01-01T00:00:00+00:00"),
            ("@annually", "2027-01-01T00:00:00+00:00"),
            ("30 2 1,15 JAN-JUN MON-FRI", "2027-01-01T02:30:00+00:00"),
            ("0 0 * * 7", "2026-12-13T00:00:00+00:00"),
            ("0 0 * * SUN", "2026-12-13T00:00:00+00:00"),
            ("0-30/10 12 * * *", "2026-12-07T12:00:00+00:00"),
        ];
        for (cron, expected) in cases {
            assert_eq!(
                next_after(cron, "UTC", "2026-12-07T10:05:00Z"),
                expected,
                "{cron}"
            );
        }
    }

    #[test]
    fn day_of_month_or_day_of_week() {
        // As cron has it: either, when both are set. The 13th, or the Friday before it.
        assert_eq!(
            next_after("0 0 13 * FRI", "UTC", "2026-12-07T10:00:00Z"),
            "2026-12-11T00:00:00+00:00"
        );
    }

    #[test]
    fn what_cannot_be_worked_out_says_why() {
        assert!(next("0 0 * * *", "Mars/Olympus", Utc::now()).is_err());
        assert!(next("0 0 30 2 *", "UTC", Utc::now()).is_err());
    }
}
