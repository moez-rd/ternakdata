//! Hears what the control plane notifies (PostgreSQL's LISTEN), connecting again when it
//! has to. A notification only wakes the orchestrator early: it also looks on its own.

use std::time::Duration;

use sqlx::PgPool;
use sqlx::postgres::PgListener;
use tokio::sync::mpsc;
use tokio::time::sleep;
use tracing::warn;

/// How long to wait before connecting again.
const AGAIN_AFTER: Duration = Duration::from_secs(5);

/// Passes on each notification of `channels` as (channel, payload), until `events` is
/// closed.
pub async fn listen(
    pool: PgPool,
    channels: &'static [&'static str],
    events: mpsc::Sender<(String, String)>,
) {
    loop {
        let mut listener = match PgListener::connect_with(&pool).await {
            Ok(listener) => listener,
            Err(error) => {
                warn!(%error, "cannot listen for notifications");
                sleep(AGAIN_AFTER).await;
                continue;
            }
        };
        if let Err(error) = listener.listen_all(channels.iter().copied()).await {
            warn!(%error, "cannot listen for notifications");
            sleep(AGAIN_AFTER).await;
            continue;
        }
        loop {
            let notification = match listener.recv().await {
                Ok(notification) => notification,
                Err(error) => {
                    warn!(%error, "stopped listening for notifications; listening again");
                    sleep(AGAIN_AFTER).await;
                    break;
                }
            };
            let event = (
                notification.channel().to_owned(),
                notification.payload().to_owned(),
            );
            if events.send(event).await.is_err() {
                return;
            }
        }
    }
}
