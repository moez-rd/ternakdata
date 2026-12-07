//! A runner's process: the spec goes in on stdin, the result comes out on stdout, and
//! what it writes to stderr is the run's log.

use std::io;
use std::process::{ExitStatus, Stdio};
use std::time::Duration;

use tokio::io::{AsyncRead, AsyncReadExt, AsyncWriteExt};
use tokio::process::{Child, Command};
use tokio::sync::mpsc;
use tokio::task::JoinHandle;
use tokio::time::timeout;

/// How long to wait for the pipes to close once the runner has ended: a process it
/// started may still hold them.
const PIPE_GRACE: Duration = Duration::from_secs(5);
/// A line longer than this is sent on without waiting for its end.
const MAX_LINE: usize = 64 * 1024;

pub struct Process {
    child: Child,
    stdout: JoinHandle<Vec<u8>>,
    stderr: JoinHandle<()>,
}

/// Starts `command` with `input` on its stdin. Its stderr goes to `logs`, line by line.
pub fn spawn(
    command: &[String],
    input: Vec<u8>,
    logs: mpsc::Sender<String>,
) -> io::Result<Process> {
    let (program, args) = command
        .split_first()
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "the command is empty"))?;
    let mut command = Command::new(program);
    command
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .kill_on_drop(true);
    // A group of its own, so that stopping the run stops what the runner started too.
    #[cfg(unix)]
    command.process_group(0);
    let mut child = command.spawn()?;

    let mut stdin = child.stdin.take().expect("stdin is piped");
    tokio::spawn(async move {
        // A runner that never reads its stdin must not hold the orchestrator up.
        let _ = stdin.write_all(&input).await;
        // Dropped here: the runner sees the end of its input.
    });
    let mut stdout = child.stdout.take().expect("stdout is piped");
    let stdout = tokio::spawn(async move {
        let mut output = Vec::new();
        let _ = stdout.read_to_end(&mut output).await;
        output
    });
    let stderr = tokio::spawn(pump(child.stderr.take().expect("stderr is piped"), logs));
    Ok(Process {
        child,
        stdout,
        stderr,
    })
}

impl Process {
    /// Waits for the runner to end. Safe to cancel.
    pub async fn wait(&mut self) -> io::Result<ExitStatus> {
        self.child.wait().await
    }

    /// Stops the runner and every process it started.
    pub async fn kill(&mut self) {
        kill_tree(&mut self.child).await;
    }

    /// Once the runner has ended: what it wrote to stdout. Its log has been sent.
    pub async fn finish(mut self) -> Vec<u8> {
        let stdout = match timeout(PIPE_GRACE, &mut self.stdout).await {
            Ok(Ok(output)) => output,
            _ => {
                self.stdout.abort();
                Vec::new()
            }
        };
        if timeout(PIPE_GRACE, &mut self.stderr).await.is_err() {
            self.stderr.abort();
        }
        stdout
    }
}

async fn pump(mut pipe: impl AsyncRead + Unpin, logs: mpsc::Sender<String>) {
    let mut pending = Vec::new();
    let mut buffer = vec![0; 8192];
    loop {
        match pipe.read(&mut buffer).await {
            Ok(0) | Err(_) => break,
            Ok(read) => pending.extend_from_slice(&buffer[..read]),
        }
        if let Some(text) = take_lines(&mut pending, false) {
            // Without a writer the rest is dropped, but the pipe is still drained: a
            // runner must never block on a full stderr.
            let _ = logs.send(text).await;
        }
    }
    if let Some(text) = take_lines(&mut pending, true) {
        let _ = logs.send(text).await;
    }
}

/// The complete lines at the start of `pending`, as text, taken out of it. With `all`,
/// or when a line has grown longer than MAX_LINE, everything.
fn take_lines(pending: &mut Vec<u8>, all: bool) -> Option<String> {
    let end = if all || pending.len() > MAX_LINE {
        pending.len()
    } else {
        pending
            .iter()
            .rposition(|&byte| byte == b'\n')
            .map_or(0, |at| at + 1)
    };
    if end == 0 {
        return None;
    }
    let bytes: Vec<u8> = pending.drain(..end).collect();
    Some(String::from_utf8_lossy(&bytes).into_owned())
}

#[cfg(windows)]
async fn kill_tree(child: &mut Child) {
    if let Some(pid) = child.id() {
        let _ = Command::new("taskkill")
            .args(["/T", "/F", "/PID", &pid.to_string()])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .await;
    }
    // In case taskkill could not.
    let _ = child.kill().await;
}

#[cfg(unix)]
async fn kill_tree(child: &mut Child) {
    const GRACE: Duration = Duration::from_secs(10);
    if let Some(pid) = child.id() {
        let group = -(pid as i32);
        // SAFETY: kill(2) takes no pointers; a negative pid names the process group the
        // runner leads (process_group(0) at spawn).
        unsafe { libc::kill(group, libc::SIGTERM) };
        let _ = timeout(GRACE, child.wait()).await;
        // SAFETY: as above. What is still running after the grace period is stopped.
        unsafe { libc::kill(group, libc::SIGKILL) };
    }
    let _ = child.kill().await;
}

#[cfg(test)]
mod tests {
    use super::*;

    fn bun(script: &str) -> Vec<String> {
        vec!["bun".into(), "--eval".into(), script.into()]
    }

    #[test]
    fn lines_are_taken_whole() {
        let mut pending = b"one\ntwo\nthr".to_vec();

        assert_eq!(
            take_lines(&mut pending, false).as_deref(),
            Some("one\ntwo\n")
        );
        assert_eq!(take_lines(&mut pending, false), None);
        assert_eq!(take_lines(&mut pending, true).as_deref(), Some("thr"));
        assert!(pending.is_empty());
    }

    #[test]
    fn a_long_line_is_not_held_back() {
        let mut pending = vec![b'x'; MAX_LINE + 1];

        assert_eq!(
            take_lines(&mut pending, false).map(|text| text.len()),
            Some(MAX_LINE + 1)
        );
    }

    #[tokio::test]
    async fn the_spec_goes_in_and_the_result_and_log_come_out() {
        let (logs, mut received) = mpsc::channel(16);
        let script = "const spec = await Bun.stdin.json();\
            console.error('starting ' + spec.name);\
            console.log(JSON.stringify({status: 'succeeded', tables: []}));";

        let mut process = spawn(&bun(script), br#"{"name": "shop"}"#.to_vec(), logs).unwrap();
        let status = process.wait().await.unwrap();
        let stdout = process.finish().await;

        assert!(status.success());
        assert_eq!(
            String::from_utf8(stdout).unwrap().trim(),
            r#"{"status":"succeeded","tables":[]}"#
        );
        assert_eq!(received.recv().await.as_deref(), Some("starting shop\n"));
    }

    #[tokio::test]
    async fn a_run_can_be_stopped() {
        let (logs, _received) = mpsc::channel(16);
        let mut process = spawn(&bun("setInterval(() => {}, 1000)"), Vec::new(), logs).unwrap();

        process.kill().await;
        let status = timeout(Duration::from_secs(15), process.wait())
            .await
            .unwrap()
            .unwrap();

        assert!(!status.success());
    }

    #[test]
    fn a_missing_program_cannot_start() {
        let (logs, _received) = mpsc::channel(1);
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap();
        let _guard = runtime.enter();

        let error = spawn(&["no-such-runner-program".into()], Vec::new(), logs)
            .err()
            .unwrap();

        assert_eq!(error.kind(), io::ErrorKind::NotFound);
    }
}
