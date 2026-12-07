//! A run's log: what its runner wrote to stderr, kept in run_logs in pieces.

use std::mem;
use std::time::Duration;

use sqlx::PgPool;
use tokio::sync::mpsc;
use tokio::time::{MissedTickBehavior, interval};
use tracing::warn;
use uuid::Uuid;

use crate::db;

/// At most this much of a run's log is kept.
pub const LIMIT: usize = 5 * 1024 * 1024;
/// A piece is written once it is this long, or FLUSH_EVERY after the last one.
const PIECE: usize = 64 * 1024;
const FLUSH_EVERY: Duration = Duration::from_secs(1);

/// The log not written yet, and how much has been.
pub struct LogBuffer {
    pending: String,
    taken: usize,
    limit: usize,
    cut: bool,
}

impl LogBuffer {
    pub fn new(limit: usize) -> Self {
        Self {
            pending: String::new(),
            taken: 0,
            limit,
            cut: false,
        }
    }

    pub fn push(&mut self, text: &str) {
        if self.cut {
            return;
        }
        // PostgreSQL's text cannot hold NUL.
        let text = text.replace('\0', "\u{FFFD}");
        let room = self.limit - self.taken - self.pending.len();
        if text.len() <= room {
            self.pending.push_str(&text);
        } else {
            self.pending
                .push_str(&text[..text.floor_char_boundary(room)]);
            self.pending.push_str(&format!(
                "\n[The log stops here: it reached its limit of {} MB]\n",
                self.limit / (1024 * 1024)
            ));
            self.cut = true;
        }
    }

    /// Whether a piece is ready to be written now.
    pub fn is_full(&self) -> bool {
        self.pending.len() >= PIECE || (self.cut && !self.pending.is_empty())
    }

    /// The next piece to write, if there is anything.
    pub fn take(&mut self) -> Option<String> {
        if self.pending.is_empty() {
            return None;
        }
        self.taken += self.pending.len();
        Some(mem::take(&mut self.pending))
    }
}

/// Writes what comes from `received` to the run's log, until every sender is gone.
pub async fn write(pool: PgPool, run_id: Uuid, mut received: mpsc::Receiver<String>) {
    let mut buffer = LogBuffer::new(LIMIT);
    let mut seq = 0;
    let mut every = interval(FLUSH_EVERY);
    every.set_missed_tick_behavior(MissedTickBehavior::Delay);
    loop {
        tokio::select! {
            text = received.recv() => match text {
                Some(text) => {
                    buffer.push(&text);
                    if buffer.is_full() {
                        flush(&pool, run_id, &mut seq, &mut buffer).await;
                    }
                }
                None => break,
            },
            _ = every.tick() => flush(&pool, run_id, &mut seq, &mut buffer).await,
        }
    }
    flush(&pool, run_id, &mut seq, &mut buffer).await;
}

async fn flush(pool: &PgPool, run_id: Uuid, seq: &mut i32, buffer: &mut LogBuffer) {
    if let Some(text) = buffer.take() {
        *seq += 1;
        if let Err(error) = db::append_log(pool, run_id, *seq, &text).await {
            warn!(run = %run_id, %error, "cannot write the run's log");
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pieces_come_in_order() {
        let mut buffer = LogBuffer::new(LIMIT);
        buffer.push("one\n");
        buffer.push("two\n");

        assert!(!buffer.is_full());
        assert_eq!(buffer.take().as_deref(), Some("one\ntwo\n"));
        assert_eq!(buffer.take(), None);
    }

    #[test]
    fn the_log_is_cut_at_its_limit() {
        let mut buffer = LogBuffer::new(1024 * 1024);
        buffer.push(&"x".repeat(1024 * 1024 - 2));
        let first = buffer.take().unwrap();
        buffer.push("é and more");
        buffer.push("dropped");

        let last = buffer.take().unwrap();

        assert_eq!(first.len(), 1024 * 1024 - 2);
        // Never in the middle of a character: é is two bytes.
        assert_eq!(
            last,
            "é\n[The log stops here: it reached its limit of 1 MB]\n"
        );
        assert_eq!(buffer.take(), None);
    }

    #[test]
    fn nul_is_replaced() {
        let mut buffer = LogBuffer::new(LIMIT);
        buffer.push("a\0b");

        assert_eq!(buffer.take().as_deref(), Some("a\u{FFFD}b"));
    }
}
