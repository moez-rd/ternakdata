//! The `docker` launcher: one container per run, made through the Docker Engine API.
//!
//! A run's container is made from the runner image, with none of the orchestrator's
//! environment, with CPU, memory and process limits, no Linux capabilities and no way to
//! gain privileges. The spec goes to its stdin through an attached stream: it never
//! touches the container's disk or its environment. Containers are never reused: each is
//! removed once its run ends.
//!
//! Every run starts on the runs network with the internet. A run that may reach it only
//! to fetch its code (Internet::Fetch) is moved to the one without, once its runner says
//! it is done.
//!
//! An environment is a Docker volume, filled by a build container of the runner image (its
//! Python) on the builds network, which reaches the internet and nothing of the platform,
//! and mounted read-only into runs. Both are named by the environment's hash and the
//! deployment's scope.

use std::collections::HashMap;
use std::pin::Pin;
use std::time::Duration;

use anyhow::{Context, Result, anyhow};
use bollard::Docker;
use bollard::container::LogOutput;
use bollard::errors::Error as DockerError;
use bollard::models::{
    ContainerCreateBody, HostConfig, HostConfigLogConfig, Mount, MountType, MountVolumeOptions,
    NetworkConnectRequest, NetworkCreateRequest, NetworkDisconnectRequest, VolumeCreateRequest,
};
use bollard::query_parameters::{
    AttachContainerOptionsBuilder, CreateContainerOptionsBuilder, InspectContainerOptions,
    InspectImageOptions, InspectNetworkOptions, KillContainerOptions, ListContainersOptionsBuilder,
    ListVolumesOptionsBuilder, RemoveContainerOptionsBuilder, RemoveVolumeOptionsBuilder,
    StopContainerOptionsBuilder, WaitContainerOptionsBuilder,
};
use futures_util::{Stream, StreamExt};
use tokio::io::AsyncWriteExt;
use tokio::sync::{mpsc, oneshot};
use tokio::task::JoinHandle;
use tokio::time::timeout;
use tracing::warn;
use uuid::Uuid;

use crate::config::Containers;
use crate::launcher::{
    Build, ENVIRONMENT_PATH, Exit, Internet, Launch, Launcher, Sandbox, is_fetched, is_hash,
    take_lines,
};

/// Labels every run container with its run's id.
const RUN_LABEL: &str = "ternakdata.run";
/// Labels every run container with its deployment (Containers::scope).
const SCOPE_LABEL: &str = "ternakdata.scope";
/// Labels an environment's volume and its build container with its hash.
const ENVIRONMENT_LABEL: &str = "ternakdata.environment";
/// Seconds a stopped runner gets to end before it is killed.
const STOP_GRACE: i32 = 10;
/// Processes and threads in one container: Spark runs many threads, a fork bomb more.
const PIDS_LIMIT: i64 = 4096;
/// How long to wait for the output to end once the runner has.
const OUTPUT_GRACE: Duration = Duration::from_secs(5);
/// Only the end of stdout is kept: the result is its last line.
const MAX_STDOUT: usize = 1024 * 1024;

type Output = Pin<Box<dyn Stream<Item = Result<LogOutput, DockerError>> + Send>>;

pub struct DockerLauncher {
    docker: Docker,
    containers: Containers,
}

impl DockerLauncher {
    /// Connects to the Docker Engine as the Docker CLI does: DOCKER_HOST, or the local
    /// socket.
    pub async fn connect(containers: Containers) -> Result<Self> {
        let docker =
            Docker::connect_with_defaults().context("cannot connect to the Docker Engine")?;
        docker.ping().await.context(
            "the Docker Engine does not answer (its socket, /var/run/docker.sock, or DOCKER_HOST)",
        )?;
        Ok(Self { docker, containers })
    }

    /// Whether the runner image is there to make containers from.
    pub async fn has_image(&self) -> bool {
        self.docker
            .inspect_image(&self.containers.image, None::<InspectImageOptions>)
            .await
            .is_ok()
    }

    /// Makes a container, mapping a missing image to how to get it.
    async fn create(&self, name: &str, body: ContainerCreateBody) -> Result<()> {
        let options = CreateContainerOptionsBuilder::new().name(name).build();
        self.docker
            .create_container(Some(options), body)
            .await
            .map(|_| ())
            .map_err(|error| match error {
                DockerError::DockerResponseServerError { message, .. }
                    if message.starts_with("No such image") =>
                {
                    anyhow!(
                        "the runner image {} is not there: pull or build it \
                        (docker compose pull runner, or docker compose build runner)",
                        self.containers.image
                    )
                }
                error => engine_error(error),
            })
    }

    /// Starts the container made as `name`, removing it if it cannot.
    async fn start_made(
        &self,
        name: &str,
        input: Vec<u8>,
        internet: Internet,
        logs: mpsc::Sender<String>,
    ) -> Result<DockerSandbox> {
        match self.attach_and_start(name, input, internet, logs).await {
            Ok(sandbox) => Ok(sandbox),
            Err(error) => {
                if let Err(error) = remove(&self.docker, name).await {
                    warn!(%error, "cannot remove a container that did not start");
                }
                Err(error)
            }
        }
    }

    /// Fails when the environment's volume is not there: Docker would make an empty one.
    async fn check_environment(&self, hash: &str) -> Result<()> {
        match self
            .docker
            .inspect_volume(&environment_volume(&self.containers, hash))
            .await
        {
            Ok(_) => Ok(()),
            Err(DockerError::DockerResponseServerError {
                status_code: 404, ..
            }) => Err(anyhow!(
                "the environment of its version is not there: it is built again within a \
                minute, so run it again once it is ready"
            )),
            Err(error) => Err(engine_error(error)),
        }
    }

    /// Makes the builds network when it is not there: the internet, and between builds
    /// nothing.
    async fn ensure_builds_network(&self) -> Result<()> {
        let network = &self.containers.builds_network;
        match self
            .docker
            .inspect_network(network, None::<InspectNetworkOptions>)
            .await
        {
            Ok(_) => return Ok(()),
            Err(DockerError::DockerResponseServerError {
                status_code: 404, ..
            }) => {}
            Err(error) => return Err(engine_error(error)),
        }
        let request = NetworkCreateRequest {
            name: network.clone(),
            driver: Some("bridge".to_owned()),
            labels: Some(HashMap::from([(
                SCOPE_LABEL.to_owned(),
                self.containers.scope.clone(),
            )])),
            options: Some(HashMap::from([(
                "com.docker.network.bridge.enable_icc".to_owned(),
                "false".to_owned(),
            )])),
            ..Default::default()
        };
        match self.docker.create_network(request).await {
            // 409: another orchestrator made it meanwhile.
            Ok(_)
            | Err(DockerError::DockerResponseServerError {
                status_code: 409, ..
            }) => Ok(()),
            Err(error) => Err(engine_error(error)),
        }
    }

    async fn attach_and_start(
        &self,
        name: &str,
        input: Vec<u8>,
        internet: Internet,
        logs: mpsc::Sender<String>,
    ) -> Result<DockerSandbox> {
        let options = AttachContainerOptionsBuilder::new()
            .stdin(true)
            .stdout(true)
            .stderr(true)
            .stream(true)
            .build();
        let attached = self
            .docker
            .attach_container(name, Some(options))
            .await
            .context("cannot attach to the run's container")?;
        self.docker
            .start_container(name, None)
            .await
            .map_err(engine_error)?;
        let mut stdin = attached.input;
        let writer = tokio::spawn(async move {
            // A runner that never reads its stdin must not hold the orchestrator up.
            let _ = stdin.write_all(&input).await;
            // The runner sees the end of its input.
            let _ = stdin.shutdown().await;
        });
        let (fetched, offline) = match internet {
            Internet::Run => (None, None),
            Internet::Fetch => {
                let (fetched, said) = oneshot::channel();
                let offline = tokio::spawn(take_offline(
                    self.docker.clone(),
                    name.to_owned(),
                    self.containers.clone(),
                    said,
                    logs.clone(),
                ));
                (Some(fetched), Some(offline))
            }
        };
        Ok(DockerSandbox {
            docker: self.docker.clone(),
            name: name.to_owned(),
            output: tokio::spawn(pump(attached.output, logs, fetched)),
            writer,
            offline,
        })
    }
}

impl Launcher for DockerLauncher {
    type Sandbox = DockerSandbox;

    async fn start(&self, launch: Launch, logs: mpsc::Sender<String>) -> Result<DockerSandbox> {
        if let Some(hash) = &launch.environment {
            self.check_environment(hash).await?;
        }
        let name = container_name(launch.run_id);
        self.create(&name, container(&self.containers, &launch))
            .await?;
        self.start_made(&name, launch.input, launch.internet, logs)
            .await
    }

    async fn leftovers(&self) -> Result<Vec<Uuid>> {
        let scope = format!("{SCOPE_LABEL}={}", self.containers.scope);
        let filters = HashMap::from([("label", vec![RUN_LABEL.to_owned(), scope])]);
        let options = ListContainersOptionsBuilder::new()
            .all(true)
            .filters(&filters)
            .build();
        let containers = self
            .docker
            .list_containers(Some(options))
            .await
            .map_err(engine_error)?;
        Ok(containers
            .into_iter()
            .filter_map(|container| container.labels?.get(RUN_LABEL)?.parse().ok())
            .collect())
    }

    async fn remove(&self, run_id: Uuid) -> Result<()> {
        remove(&self.docker, &container_name(run_id)).await
    }

    async fn build(&self, build: Build, logs: mpsc::Sender<String>) -> Result<DockerSandbox> {
        self.ensure_builds_network().await?;
        // What an earlier build of it left, a half-filled volume say.
        self.remove_environment(&build.hash).await?;
        let volume = VolumeCreateRequest {
            name: Some(environment_volume(&self.containers, &build.hash)),
            labels: Some(labels(&self.containers, ENVIRONMENT_LABEL, &build.hash)),
            ..Default::default()
        };
        self.docker
            .create_volume(volume)
            .await
            .map_err(engine_error)?;
        let name = build_name(&self.containers, &build.hash);
        self.create(&name, build_container(&self.containers, &build))
            .await?;
        // Online the whole build: it downloads the wheels.
        self.start_made(&name, build.input, Internet::Run, logs)
            .await
    }

    async fn environments(&self) -> Result<Vec<String>> {
        let scope = format!("{SCOPE_LABEL}={}", self.containers.scope);
        let filters = HashMap::from([("label", vec![ENVIRONMENT_LABEL.to_owned(), scope])]);
        let options = ListVolumesOptionsBuilder::new().filters(&filters).build();
        let listed = self
            .docker
            .list_volumes(Some(options))
            .await
            .map_err(engine_error)?;
        Ok(listed
            .volumes
            .unwrap_or_default()
            .into_iter()
            .filter_map(|volume| volume.labels.get(ENVIRONMENT_LABEL).cloned())
            .filter(|hash| is_hash(hash))
            .collect())
    }

    async fn remove_environment(&self, hash: &str) -> Result<()> {
        remove(&self.docker, &build_name(&self.containers, hash)).await?;
        let options = RemoveVolumeOptionsBuilder::new().force(false).build();
        match self
            .docker
            .remove_volume(&environment_volume(&self.containers, hash), Some(options))
            .await
        {
            Ok(())
            | Err(DockerError::DockerResponseServerError {
                status_code: 404, ..
            }) => Ok(()),
            Err(error) => Err(engine_error(error)),
        }
    }
}

pub struct DockerSandbox {
    docker: Docker,
    name: String,
    /// Collects stdout and sends stderr to the log, until the container ends.
    output: JoinHandle<Vec<u8>>,
    writer: JoinHandle<()>,
    /// Takes the run off the internet once its runner has fetched its code.
    offline: Option<JoinHandle<()>>,
}

impl Sandbox for DockerSandbox {
    async fn wait(&mut self) -> Result<Exit> {
        let options = WaitContainerOptionsBuilder::new()
            .condition("not-running")
            .build();
        let code = match self
            .docker
            .wait_container(&self.name, Some(options))
            .next()
            .await
        {
            Some(Ok(response)) => response.status_code,
            // bollard reports an exit code other than 0 as an error.
            Some(Err(DockerError::DockerContainerWaitError { code, .. })) => code,
            Some(Err(error)) => return Err(engine_error(error)),
            None => return Err(anyhow!("the Docker Engine stopped answering")),
        };
        let out_of_memory = self
            .docker
            .inspect_container(&self.name, None::<InspectContainerOptions>)
            .await
            .ok()
            .and_then(|container| container.state?.oom_killed)
            .unwrap_or(false);
        Ok(Exit {
            code,
            out_of_memory,
        })
    }

    async fn stop(&mut self) {
        let options = StopContainerOptionsBuilder::new().t(STOP_GRACE).build();
        if let Err(error) = self.docker.stop_container(&self.name, Some(options)).await {
            warn!(error = %engine_error(error), "cannot stop the run's container");
        }
    }

    async fn finish(mut self) -> Vec<u8> {
        let stdout = match timeout(OUTPUT_GRACE, &mut self.output).await {
            Ok(Ok(stdout)) => stdout,
            _ => {
                self.output.abort();
                Vec::new()
            }
        };
        self.writer.abort();
        if let Some(offline) = &self.offline {
            offline.abort();
        }
        if let Err(error) = remove(&self.docker, &self.name).await {
            // Removed later, when the orchestrator looks for leftovers.
            warn!(%error, "cannot remove the run's container");
        }
        stdout
    }
}

fn container_name(run_id: Uuid) -> String {
    format!("ternakdata-run-{run_id}")
}

fn build_name(containers: &Containers, hash: &str) -> String {
    format!("{}-build-{hash}", containers.scope)
}

fn environment_volume(containers: &Containers, hash: &str) -> String {
    format!("{}-environment-{hash}", containers.scope)
}

/// A sandbox's labels: what it is for, and its deployment.
fn labels(containers: &Containers, label: &str, value: &str) -> HashMap<String, String> {
    HashMap::from([
        (label.to_owned(), value.to_owned()),
        (SCOPE_LABEL.to_owned(), containers.scope.clone()),
    ])
}

/// The environment's volume at ENVIRONMENT_PATH.
fn environment_mount(containers: &Containers, hash: &str, read_only: bool) -> Mount {
    Mount {
        target: Some(ENVIRONMENT_PATH.to_owned()),
        source: Some(environment_volume(containers, hash)),
        typ: Some(MountType::VOLUME),
        read_only: Some(read_only),
        // A build's empty volume takes the image's empty folder, so its owner: the runner
        // image's user, who installs into it.
        volume_options: Some(MountVolumeOptions {
            no_copy: Some(read_only),
            ..Default::default()
        }),
        ..Default::default()
    }
}

/// The container of one run.
fn container(containers: &Containers, launch: &Launch) -> ContainerCreateBody {
    let mut body = sandbox(
        containers,
        launch.command.clone(),
        labels(containers, RUN_LABEL, &launch.run_id.to_string()),
        // Every run starts online: see take_offline.
        &containers.internet_network,
    );
    if let (Some(host), Some(hash)) = (&mut body.host_config, &launch.environment) {
        host.mounts = Some(vec![environment_mount(containers, hash, true)]);
    }
    body
}

/// The container of one environment's build.
fn build_container(containers: &Containers, build: &Build) -> ContainerCreateBody {
    let mut body = sandbox(
        containers,
        build.command.clone(),
        labels(containers, ENVIRONMENT_LABEL, &build.hash),
        &containers.builds_network,
    );
    if let Some(host) = &mut body.host_config {
        host.mounts = Some(vec![environment_mount(containers, &build.hash, false)]);
    }
    body
}

/// A container of the runner image that runs `command` on `network`: its input on stdin,
/// none of the orchestrator's environment, limited and unprivileged.
fn sandbox(
    containers: &Containers,
    command: Vec<String>,
    labels: HashMap<String, String>,
    network: &str,
) -> ContainerCreateBody {
    ContainerCreateBody {
        image: Some(containers.image.clone()),
        cmd: Some(command),
        // Nothing of the orchestrator's: only the image's own variables (PATH, JAVA_HOME).
        env: Some(Vec::new()),
        labels: Some(labels),
        // The spec goes in on stdin, once; stdout and stderr stay apart.
        attach_stdin: Some(true),
        attach_stdout: Some(true),
        attach_stderr: Some(true),
        open_stdin: Some(true),
        stdin_once: Some(true),
        tty: Some(false),
        host_config: Some(HostConfig {
            network_mode: Some(network.to_owned()),
            nano_cpus: Some((containers.cpus * 1e9) as i64),
            memory: Some(containers.memory),
            // The same as memory: no swap.
            memory_swap: Some(containers.memory),
            pids_limit: Some(PIDS_LIMIT),
            cap_drop: Some(vec!["ALL".to_owned()]),
            security_opt: Some(vec!["no-new-privileges".to_owned()]),
            // The orchestrator reads the output as it comes: Docker keeps no copy on disk.
            log_config: Some(HostConfigLogConfig {
                typ: Some("none".to_owned()),
                config: None,
            }),
            ..Default::default()
        }),
        ..Default::default()
    }
}

/// Splits a multiplexed stream that bollard passed on undivided, as Console chunks: Kiri
/// labels it raw, and bollard believes the label. A run's container has no terminal, so
/// its stream is always multiplexed: frames of [stream, 0, 0, 0, size (u32 BE)] and that
/// many bytes, cut into chunks anywhere.
#[derive(Default)]
struct Frames {
    /// What has come of the frame that is not whole yet.
    buffer: Vec<u8>,
}

impl Frames {
    /// The frames that `chunk` completes.
    fn push(&mut self, chunk: &[u8]) -> Vec<LogOutput> {
        self.buffer.extend_from_slice(chunk);
        let mut frames = Vec::new();
        let mut read = 0;
        while let Some((&[stream, a, b, c, size @ ..], rest)) =
            self.buffer[read..].split_first_chunk::<8>()
        {
            if stream > 2 || [a, b, c] != [0, 0, 0] {
                warn!("dropped container output that is not multiplexed");
                read = self.buffer.len();
                break;
            }
            let size = u32::from_be_bytes(size) as usize;
            let Some(payload) = rest.get(..size) else {
                break;
            };
            let message = payload.to_vec().into();
            match stream {
                1 => frames.push(LogOutput::StdOut { message }),
                2 => frames.push(LogOutput::StdErr { message }),
                // Stdin is not echoed back.
                _ => {}
            }
            read += 8 + size;
        }
        self.buffer.drain(..read);
        frames
    }
}

/// Reads stdout for the line in which the runner says it has fetched its code.
struct FetchWatch {
    /// Gone once the runner has said so, or when no one waits for it.
    fetched: Option<oneshot::Sender<()>>,
    /// The line that has not ended yet.
    unread: Vec<u8>,
}

impl FetchWatch {
    fn new(fetched: Option<oneshot::Sender<()>>) -> Self {
        Self {
            fetched,
            unread: Vec::new(),
        }
    }

    fn read(&mut self, stdout: &[u8]) {
        if self.fetched.is_none() {
            return;
        }
        self.unread.extend_from_slice(stdout);
        let said = take_lines(&mut self.unread, false)
            .is_some_and(|lines| lines.lines().any(|line| is_fetched(line.as_bytes())));
        if said && let Some(fetched) = self.fetched.take() {
            let _ = fetched.send(());
        }
    }
}

/// Stdout, its end kept, and stderr sent to `logs` line by line, until the output ends.
/// Tells `fetched` when the runner says it has fetched its code.
async fn pump(
    mut output: Output,
    logs: mpsc::Sender<String>,
    fetched: Option<oneshot::Sender<()>>,
) -> Vec<u8> {
    let mut stdout = Vec::new();
    let mut stderr = Vec::new();
    let mut watch = FetchWatch::new(fetched);
    let mut frames = Frames::default();
    while let Some(Ok(chunk)) = output.next().await {
        let parts = match chunk {
            LogOutput::Console { message } => frames.push(&message),
            chunk => vec![chunk],
        };
        for part in parts {
            match part {
                LogOutput::StdOut { message } => {
                    watch.read(&message);
                    stdout.extend_from_slice(&message);
                    let extra = stdout.len().saturating_sub(MAX_STDOUT);
                    stdout.drain(..extra);
                }
                LogOutput::StdErr { message } => {
                    stderr.extend_from_slice(&message);
                    if let Some(text) = take_lines(&mut stderr, false) {
                        // Without a writer the rest is dropped, but the stream is still
                        // drained: a runner must never block on a full stderr.
                        let _ = logs.send(text).await;
                    }
                }
                _ => {}
            }
        }
    }
    if let Some(text) = take_lines(&mut stderr, true) {
        let _ = logs.send(text).await;
    }
    stdout
}

/// Takes a run off the internet once its runner has fetched its code: joins the network
/// without the internet first, so the platform stays in reach, then leaves the other.
/// Stops the run when that fails: none of its code may run online.
async fn take_offline(
    docker: Docker,
    name: String,
    containers: Containers,
    fetched: oneshot::Receiver<()>,
    logs: mpsc::Sender<String>,
) {
    if fetched.await.is_err() {
        // The runner ended without fetching.
        return;
    }
    let joined = NetworkConnectRequest {
        container: name.clone(),
        endpoint_config: None,
    };
    let left = NetworkDisconnectRequest {
        container: name.clone(),
        force: Some(true),
    };
    let moved = match docker.connect_network(&containers.network, joined).await {
        Ok(()) => {
            docker
                .disconnect_network(&containers.internet_network, left)
                .await
        }
        Err(error) => Err(error),
    };
    if let Err(error) = moved {
        let error = engine_error(error);
        warn!("cannot take a run off the internet: {error:#}");
        let note = format!(
            "\n[orchestrator] The run could not be taken off the internet, so it was stopped: \
            {error:#}\n"
        );
        let _ = logs.send(note).await;
        let _ = docker
            .kill_container(&name, None::<KillContainerOptions>)
            .await;
    }
}

/// Removes a container, stopping it first if it runs. Gone already is fine.
async fn remove(docker: &Docker, name: &str) -> Result<()> {
    let options = RemoveContainerOptionsBuilder::new().force(true).build();
    match docker.remove_container(name, Some(options)).await {
        Ok(()) => Ok(()),
        // 404: gone; 409: being removed already.
        Err(DockerError::DockerResponseServerError {
            status_code: 404 | 409,
            ..
        }) => Ok(()),
        Err(error) => Err(engine_error(error)),
    }
}

/// The Docker Engine's own message, when it gave one.
fn engine_error(error: DockerError) -> anyhow::Error {
    match error {
        DockerError::DockerResponseServerError { message, .. } => {
            anyhow!("Docker Engine: {message}")
        }
        error => anyhow!(error),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn containers() -> Containers {
        Containers {
            image: "runner:test".to_owned(),
            network: "runs".to_owned(),
            internet_network: "runs-internet".to_owned(),
            builds_network: "builds".to_owned(),
            scope: "runs".to_owned(),
            cpus: 1.5,
            memory: 2 << 30,
        }
    }

    fn launch(internet: Internet) -> Launch {
        Launch {
            run_id: Uuid::nil(),
            command: vec!["dbt-runner".to_owned()],
            internet,
            input: b"{}".to_vec(),
            environment: None,
        }
    }

    const HASH: &str = "4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274";

    fn build() -> Build {
        Build {
            hash: HASH.to_owned(),
            command: vec!["uv".to_owned()],
            input: b"six==1.17.0".to_vec(),
        }
    }

    /// One frame of a multiplexed stream: 1 is stdout, 2 is stderr.
    fn frame(stream: u8, payload: &str) -> Vec<u8> {
        let size = (payload.len() as u32).to_be_bytes();
        [&[stream, 0, 0, 0], &size[..], payload.as_bytes()].concat()
    }

    /// What `pump` makes of `chunks`: stdout, the log, and whether the runner said it had
    /// fetched.
    async fn pumped(chunks: Vec<LogOutput>) -> (String, String, bool) {
        let output = futures_util::stream::iter(chunks.into_iter().map(Ok));
        let (logs, mut received) = mpsc::channel(64);
        let (fetched, mut said) = oneshot::channel();
        let stdout = pump(Box::pin(output), logs, Some(fetched)).await;
        let mut log = String::new();
        while let Ok(text) = received.try_recv() {
            log.push_str(&text);
        }
        let said = said.try_recv().is_ok();
        (String::from_utf8(stdout).unwrap(), log, said)
    }

    const FETCHED: &str = "{\"event\": \"fetched\"}\n";
    const RESULT: &str = "{\"status\": \"succeeded\"}\n";

    fn expected() -> (String, String, bool) {
        (
            format!("{FETCHED}{RESULT}"),
            "first\nsecond\n".to_owned(),
            true,
        )
    }

    #[tokio::test]
    async fn output_labelled_raw_is_put_together_from_chunks_cut_anywhere() {
        let stream = [
            frame(1, FETCHED),
            frame(2, "first\nsec"),
            frame(2, "ond\n"),
            frame(1, RESULT),
        ]
        .concat();

        for size in 1..=stream.len() {
            let chunks = stream
                .chunks(size)
                .map(|chunk| LogOutput::Console {
                    message: chunk.to_vec().into(),
                })
                .collect();

            assert_eq!(pumped(chunks).await, expected(), "chunks of {size}");
        }
    }

    #[tokio::test]
    async fn output_labelled_multiplexed_is_taken_as_it_comes() {
        let out = |text: &str| LogOutput::StdOut {
            message: text.as_bytes().to_vec().into(),
        };
        let err = |text: &str| LogOutput::StdErr {
            message: text.as_bytes().to_vec().into(),
        };
        let chunks = vec![out(FETCHED), err("first\nsec"), err("ond\n"), out(RESULT)];

        assert_eq!(pumped(chunks).await, expected());
    }

    #[test]
    fn a_run_gets_no_environment_and_its_spec_on_stdin() {
        let body = container(&containers(), &launch(Internet::Fetch));

        assert_eq!(body.env, Some(Vec::new()));
        assert_eq!(body.cmd, Some(vec!["dbt-runner".to_owned()]));
        assert_eq!(body.open_stdin, Some(true));
        assert_eq!(body.stdin_once, Some(true));
        assert_eq!(body.tty, Some(false));
        let labels = body.labels.unwrap();
        assert_eq!(labels[RUN_LABEL], "00000000-0000-0000-0000-000000000000");
        assert_eq!(labels[SCOPE_LABEL], "runs");
    }

    #[test]
    fn every_run_starts_online() {
        let network = |internet| {
            container(&containers(), &launch(internet))
                .host_config
                .unwrap()
                .network_mode
                .unwrap()
        };

        assert_eq!(network(Internet::Run), "runs-internet");
        // Taken off the internet before its code runs.
        assert_eq!(network(Internet::Fetch), "runs-internet");
    }

    #[test]
    fn a_run_is_limited_and_unprivileged() {
        let host = container(&containers(), &launch(Internet::Fetch))
            .host_config
            .unwrap();

        assert_eq!(host.nano_cpus, Some(1_500_000_000));
        assert_eq!(host.memory, Some(2 << 30));
        assert_eq!(host.memory_swap, host.memory);
        assert_eq!(host.pids_limit, Some(PIDS_LIMIT));
        assert_eq!(host.cap_drop, Some(vec!["ALL".to_owned()]));
        assert_eq!(
            host.security_opt,
            Some(vec!["no-new-privileges".to_owned()])
        );
        assert_eq!(host.privileged, None);
        assert_eq!(host.binds, None);
        assert_eq!(host.mounts, None);
    }

    #[test]
    fn a_run_gets_its_environment_read_only() {
        let launch = Launch {
            environment: Some(HASH.to_owned()),
            ..launch(Internet::Fetch)
        };

        let mounts = container(&containers(), &launch)
            .host_config
            .unwrap()
            .mounts
            .unwrap();

        assert_eq!(mounts.len(), 1);
        let mount = &mounts[0];
        assert_eq!(mount.typ, Some(MountType::VOLUME));
        assert_eq!(mount.source, Some(format!("runs-environment-{HASH}")));
        assert_eq!(mount.target.as_deref(), Some(ENVIRONMENT_PATH));
        assert_eq!(mount.read_only, Some(true));
    }

    #[test]
    fn a_build_fills_its_volume_from_the_builds_network() {
        let body = build_container(&containers(), &build());
        let host = body.host_config.unwrap();

        assert_eq!(host.network_mode.as_deref(), Some("builds"));
        let mount = &host.mounts.unwrap()[0];
        assert_eq!(mount.source, Some(format!("runs-environment-{HASH}")));
        assert_eq!(mount.read_only, Some(false));
        assert_eq!(body.env, Some(Vec::new()));
        assert_eq!(body.labels.unwrap()[ENVIRONMENT_LABEL], HASH);
        assert_eq!(host.cap_drop, Some(vec!["ALL".to_owned()]));
        assert_eq!(host.memory, Some(2 << 30));
        assert_eq!(
            build_name(&containers(), HASH),
            format!("runs-build-{HASH}")
        );
    }
}

/// Real run containers: these need the Docker Engine, the runner image and the compose
/// stack running (`bun run orchestrator:test:isolation`).
#[cfg(test)]
mod isolation {
    use std::collections::HashSet;
    use std::env;

    use bollard::query_parameters::InspectImageOptions;

    use super::*;

    const NEEDS: &str = "needs Docker, the runner image and the compose stack";

    fn containers() -> Containers {
        Containers {
            image: env::var("RUNNER_IMAGE")
                .unwrap_or_else(|_| "ghcr.io/moez-rd/ternakdata/runner:latest".to_owned()),
            network: env::var("RUNS_NETWORK").unwrap_or_else(|_| "ternakdata_runs".to_owned()),
            internet_network: env::var("RUNS_INTERNET_NETWORK")
                .unwrap_or_else(|_| "ternakdata_runs-internet".to_owned()),
            builds_network: env::var("BUILDS_NETWORK")
                .unwrap_or_else(|_| "ternakdata-builds".to_owned()),
            // Not the stack's: its orchestrator leaves these containers alone.
            scope: "ternakdata-isolation-tests".to_owned(),
            cpus: 1.0,
            memory: 1 << 30,
        }
    }

    async fn launcher(containers: Containers) -> DockerLauncher {
        DockerLauncher::connect(containers).await.unwrap()
    }

    fn launch(command: &[&str], internet: Internet, input: &str) -> Launch {
        Launch {
            run_id: Uuid::now_v7(),
            command: command.iter().map(|part| (*part).to_owned()).collect(),
            internet,
            input: input.as_bytes().to_vec(),
            environment: None,
        }
    }

    /// Runs `launch` to its end: how it exited, its stdout and its log.
    async fn run(launcher: &DockerLauncher, launch: Launch) -> (Exit, String, String) {
        let (logs, mut received) = mpsc::channel(64);
        let mut sandbox = launcher.start(launch, logs).await.unwrap();
        let exit = sandbox.wait().await.unwrap();
        let stdout = String::from_utf8(sandbox.finish().await).unwrap();
        let mut log = String::new();
        while let Ok(text) = received.try_recv() {
            log.push_str(&text);
        }
        (exit, stdout, log)
    }

    #[tokio::test]
    #[ignore = "needs Docker, the runner image and the compose stack"]
    async fn the_spec_goes_in_and_the_result_and_log_come_out() {
        let launcher = launcher(containers()).await;
        let script = "cat; echo starting >&2; echo '{\"status\": \"succeeded\"}'";
        let launch = launch(
            &["sh", "-c", script],
            Internet::Run,
            "{\"name\": \"shop\"}\n",
        );
        let run_id = launch.run_id;

        let (exit, stdout, log) = run(&launcher, launch).await;

        assert_eq!(exit.code, 0, "{NEEDS}");
        assert_eq!(
            stdout,
            "{\"name\": \"shop\"}\n{\"status\": \"succeeded\"}\n"
        );
        assert_eq!(log, "starting\n");
        assert!(!launcher.leftovers().await.unwrap().contains(&run_id));
    }

    #[tokio::test]
    #[ignore = "needs Docker, the runner image and the compose stack"]
    async fn a_run_sees_none_of_the_orchestrators_environment() {
        let containers = containers();
        let launcher = launcher(containers.clone()).await;
        let image = launcher
            .docker
            .inspect_image(&containers.image, None::<InspectImageOptions>)
            .await
            .unwrap();
        let name = |pair: &str| pair.split('=').next().unwrap_or_default().to_owned();
        let mut allowed: HashSet<String> = image
            .config
            .and_then(|config| config.env)
            .unwrap_or_default()
            .iter()
            .map(|pair| name(pair))
            .collect();
        // Docker's own.
        allowed.extend(["HOSTNAME".to_owned(), "HOME".to_owned()]);

        let (exit, stdout, _) = run(&launcher, launch(&["env"], Internet::Run, "")).await;

        assert_eq!(exit.code, 0);
        for line in stdout.lines() {
            assert!(allowed.contains(&name(line)), "unexpected variable: {line}");
        }
    }

    /// Says it has fetched, and waits to be taken off the internet, as a runner does.
    const FETCH: &str = "import os, sys, time\n\
        def interfaces():\n\
        \x20   return set(os.listdir('/sys/class/net')) - {'lo'}\n\
        before = interfaces()\n\
        print('{\"event\": \"fetched\"}', flush=True)\n\
        deadline = time.monotonic() + 30\n\
        while not (interfaces() and not interfaces() & before):\n\
        \x20   if time.monotonic() > deadline:\n\
        \x20       sys.exit('still online')\n\
        \x20   time.sleep(0.2)\n";

    /// Prints whether each of its arguments (host:port) is open or closed to it.
    const CHECK: &str = "import socket, sys\n\
        for target in sys.argv[1:]:\n\
        \x20   host, port = target.rsplit(':', 1)\n\
        \x20   try:\n\
        \x20       socket.create_connection((host, int(port)), timeout=3).close()\n\
        \x20       print(target, 'open')\n\
        \x20   except OSError:\n\
        \x20       print(target, 'closed')\n";

    /// Which of `targets` (host:port) the run can open a connection to.
    async fn reachable(launcher: &DockerLauncher, internet: Internet, targets: &[&str]) -> String {
        let script = match internet {
            Internet::Run => CHECK.to_owned(),
            Internet::Fetch => format!("{FETCH}{CHECK}"),
        };
        let mut command = vec!["python3", "-c", &script];
        command.extend(targets);
        let (exit, stdout, log) = run(launcher, launch(&command, internet, "")).await;
        assert_eq!(exit.code, 0, "{log}");
        stdout
    }

    /// A compose service's addresses, `ip:port`, on every network it is on.
    async fn addresses(docker: &Docker, service: &str, port: u16) -> Vec<String> {
        let filters = HashMap::from([(
            "label",
            vec![format!("com.docker.compose.service={service}")],
        )]);
        let options = ListContainersOptionsBuilder::new()
            .filters(&filters)
            .build();
        let found: Vec<String> = docker
            .list_containers(Some(options))
            .await
            .unwrap()
            .into_iter()
            .filter_map(|container| container.network_settings?.networks)
            .flat_map(HashMap::into_values)
            .filter_map(|endpoint| endpoint.ip_address)
            .filter(|ip| !ip.is_empty())
            .map(|ip| format!("{ip}:{port}"))
            .collect();
        assert!(!found.is_empty(), "{service} is not running");
        found
    }

    #[tokio::test]
    #[ignore = "needs Docker, the runner image and the compose stack"]
    async fn a_run_reaches_the_platform_and_nothing_else() {
        let launcher = launcher(containers()).await;
        let platform = ["control-plane:8000", "lakekeeper:8181", "rustfs:9000"];
        // By name, and by address: a name that does not resolve proves nothing alone.
        let mut hidden = vec![
            "postgres:5432".to_owned(),
            "openfga:8081".to_owned(),
            "spark-connect:15002".to_owned(),
        ];
        for (service, port) in [
            ("postgres", 5432),
            ("openfga", 8081),
            ("spark-connect", 15002),
        ] {
            hidden.extend(addresses(&launcher.docker, service, port).await);
        }

        for internet in [Internet::Run, Internet::Fetch] {
            let mut targets = platform.to_vec();
            targets.extend(hidden.iter().map(String::as_str));
            targets.push("1.1.1.1:443");
            let report = reachable(&launcher, internet, &targets).await;

            for target in platform {
                assert!(report.contains(&format!("{target} open")), "{report}");
            }
            for target in &hidden {
                assert!(report.contains(&format!("{target} closed")), "{report}");
            }
            if internet == Internet::Fetch {
                assert!(report.contains("1.1.1.1:443 closed"), "{report}");
            }
        }
    }

    #[tokio::test]
    #[ignore = "needs Docker, the runner image and the compose stack"]
    async fn runs_cannot_see_each_others_files_or_processes() {
        let launcher = launcher(containers()).await;
        let (logs, _received) = mpsc::channel(64);
        // The first run keeps its token in a file, its stdin and its command line.
        let first = launch(
            &[
                "sh",
                "-c",
                "cat > /tmp/token; exec sleep 300 token-of-first",
            ],
            Internet::Run,
            "token-of-first",
        );
        let mut first = launcher.start(first, logs).await.unwrap();
        let look = "cat /tmp/token 2>&1; \
            for process in /proc/[0-9]*; do tr '\\0' ' ' < $process/cmdline; echo; done";

        let (_, stdout, _) = run(&launcher, launch(&["sh", "-c", look], Internet::Run, "")).await;
        first.stop().await;
        first.finish().await;

        assert!(stdout.contains("No such file"), "{stdout}");
        assert!(!stdout.contains("token-of-first"), "{stdout}");
    }

    #[tokio::test]
    #[ignore = "needs Docker, the runner image and the compose stack"]
    async fn a_run_over_its_memory_is_stopped() {
        let containers = Containers {
            memory: 512 << 20,
            ..containers()
        };
        let launcher = launcher(containers).await;
        let grab = "x = bytearray(1024 ** 3); print('kept it all')";

        let (exit, stdout, _) = run(
            &launcher,
            launch(&["python3", "-c", grab], Internet::Run, ""),
        )
        .await;

        assert!(exit.out_of_memory, "{exit:?}");
        assert!(!stdout.contains("kept it all"));
    }

    #[tokio::test]
    #[ignore = "needs Docker, the runner image and the compose stack"]
    async fn a_stopped_or_left_container_is_removed() {
        let launcher = launcher(containers()).await;
        let (logs, _received) = mpsc::channel(64);
        let stopped = launch(&["sleep", "300"], Internet::Run, "");
        let stopped_id = stopped.run_id;
        let left = launch(&["sleep", "300"], Internet::Run, "");
        let left_id = left.run_id;

        let mut sandbox = launcher.start(stopped, logs.clone()).await.unwrap();
        sandbox.stop().await;
        let exit = sandbox.wait().await.unwrap();
        sandbox.finish().await;
        // As an orchestrator that stopped would leave it.
        let _left = launcher.start(left, logs).await.unwrap();
        assert!(launcher.leftovers().await.unwrap().contains(&left_id));
        launcher.remove(left_id).await.unwrap();

        let leftovers = launcher.leftovers().await.unwrap();
        assert_ne!(exit.code, 0);
        assert!(!leftovers.contains(&stopped_id));
        assert!(!leftovers.contains(&left_id));
    }

    /// six 1.17.0, a pure-Python package, as the control plane resolves it.
    const SIX: &str = "six==1.17.0 \\\n\
        \x20   --hash=sha256:4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274 \\\n\
        \x20   --hash=sha256:ff70335d468e7eb6ec65b95b99d3a2836546063f63acc5171de367e834932a81\n";

    /// An environment's hash no other test uses.
    fn fresh_hash() -> String {
        format!(
            "{:032x}{:032x}",
            Uuid::now_v7().as_u128(),
            Uuid::now_v7().as_u128()
        )
    }

    /// Builds an environment with `command` to its end: how it exited, its stdout and log.
    async fn build(
        launcher: &DockerLauncher,
        hash: &str,
        command: &[&str],
        input: &str,
    ) -> (Exit, String, String) {
        let (logs, mut received) = mpsc::channel(64);
        let build = Build {
            hash: hash.to_owned(),
            command: command.iter().map(|part| (*part).to_owned()).collect(),
            input: input.as_bytes().to_vec(),
        };
        let mut sandbox = launcher.build(build, logs).await.unwrap();
        let exit = sandbox.wait().await.unwrap();
        let stdout = String::from_utf8(sandbox.finish().await).unwrap();
        let mut log = String::new();
        while let Ok(text) = received.try_recv() {
            log.push_str(&text);
        }
        (exit, stdout, log)
    }

    #[tokio::test]
    #[ignore = "needs Docker, the runner image, the compose stack and the internet"]
    async fn a_run_imports_its_environment_without_the_internet() {
        let launcher = launcher(containers()).await;
        let hash = fresh_hash();
        let (built, _, log) = build(&launcher, &hash, crate::launcher::BUILD_COMMAND, SIX).await;
        assert_eq!(built.code, 0, "{log}");
        assert!(log.contains("+ six==1.17.0"), "{log}");
        let script = format!(
            "{FETCH}import socket, sys\n\
            sys.path.insert(0, '{ENVIRONMENT_PATH}')\n\
            import six\n\
            print('six', six.__version__)\n\
            try:\n\
            \x20   open('{ENVIRONMENT_PATH}/more.py', 'w')\n\
            except OSError:\n\
            \x20   print('read-only')\n\
            try:\n\
            \x20   socket.create_connection(('1.1.1.1', 443), timeout=3)\n\
            except OSError:\n\
            \x20   print('offline')\n"
        );
        let launch = Launch {
            environment: Some(hash.clone()),
            ..launch(&["python3", "-c", &script], Internet::Fetch, "")
        };

        let (exit, stdout, log) = run(&launcher, launch).await;
        let listed = launcher.environments().await.unwrap().contains(&hash);
        launcher.remove_environment(&hash).await.unwrap();

        assert_eq!(exit.code, 0, "{log}");
        assert_eq!(
            stdout.lines().skip(1).collect::<Vec<_>>(),
            ["six 1.17.0", "read-only", "offline"]
        );
        assert!(listed);
        assert!(!launcher.environments().await.unwrap().contains(&hash));
    }

    #[tokio::test]
    #[ignore = "needs Docker, the runner image, the compose stack and the internet"]
    async fn a_build_reaches_the_internet_and_nothing_of_the_platform() {
        let launcher = launcher(containers()).await;
        let hash = fresh_hash();
        let mut hidden = vec![
            "control-plane:8000".to_owned(),
            "lakekeeper:8181".to_owned(),
            "rustfs:9000".to_owned(),
            "postgres:5432".to_owned(),
        ];
        for (service, port) in [("control-plane", 8000), ("postgres", 5432)] {
            hidden.extend(addresses(&launcher.docker, service, port).await);
        }
        let mut command = vec!["python3", "-c", CHECK, "1.1.1.1:443"];
        command.extend(hidden.iter().map(String::as_str));

        let (exit, report, log) = build(&launcher, &hash, &command, "").await;
        launcher.remove_environment(&hash).await.unwrap();

        assert_eq!(exit.code, 0, "{log}");
        assert!(report.contains("1.1.1.1:443 open"), "{report}");
        for target in &hidden {
            assert!(report.contains(&format!("{target} closed")), "{report}");
        }
    }

    #[tokio::test]
    #[ignore = "needs Docker, the runner image and the compose stack"]
    async fn a_run_whose_environment_is_gone_does_not_start() {
        let launcher = launcher(containers()).await;
        let (logs, _received) = mpsc::channel(8);
        let launch = Launch {
            environment: Some(fresh_hash()),
            ..launch(&["true"], Internet::Run, "")
        };

        let error = launcher.start(launch, logs).await.err().unwrap();

        assert!(format!("{error:#}").contains("is not there"), "{error:#}");
    }
}
