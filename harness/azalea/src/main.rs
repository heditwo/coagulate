use std::{
    io::IsTerminal,
    process::ExitCode,
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    time::{Duration, Instant},
};

use azalea::{
    Client, DefaultPlugins, StartClientOpts,
    app::{App, Plugin, Update},
    auto_reconnect::AutoReconnectDelay,
    bot::DefaultBotPlugins,
    ecs::prelude::*,
    events::Event,
    join::ConnectOpts,
    packet::config::ReceiveConfigPacketEvent,
    protocol::{
        account::Account,
        address::{ResolvedAddr, ServerAddr},
        packets::{config::ClientboundConfigPacket, game::ClientboundGamePacket},
    },
    start_ecs_runner,
    swarm::DefaultSwarmPlugins,
};
use serde_json::{Value, json};
use tokio::sync::mpsc;
use tracing::{Event as TracingEvent, Level, Subscriber, field::Field};
use tracing_subscriber::{EnvFilter, Layer, layer::Context, prelude::*};

const USAGE: &str =
    "usage: azalea-join --host H --port P --username NAME --stay SECONDS [--timeout SECONDS]";

struct Args {
    host: String,
    port: u16,
    username: String,
    stay: Duration,
    timeout: Duration,
}

fn parse_args() -> Result<Args, String> {
    let mut host = None;
    let mut port = None;
    let mut username = None;
    let mut stay = None;
    let mut timeout = Duration::from_secs(60);
    let mut it = std::env::args().skip(1);
    while let Some(flag) = it.next() {
        let mut value = || it.next().ok_or_else(|| format!("missing value for {flag}"));
        match flag.as_str() {
            "--host" => host = Some(value()?),
            "--port" => {
                port = Some(
                    value()?
                        .parse::<u16>()
                        .map_err(|e| format!("--port: {e}"))?,
                )
            }
            "--username" => username = Some(value()?),
            "--stay" => {
                stay = Some(Duration::from_secs_f64(
                    value()?
                        .parse::<f64>()
                        .map_err(|e| format!("--stay: {e}"))?,
                ))
            }
            "--timeout" => {
                timeout = Duration::from_secs_f64(
                    value()?
                        .parse::<f64>()
                        .map_err(|e| format!("--timeout: {e}"))?,
                )
            }
            "-h" | "--help" => return Err(USAGE.to_owned()),
            other => return Err(format!("unknown argument {other}\n{USAGE}")),
        }
    }
    Ok(Args {
        host: host.ok_or(USAGE)?,
        port: port.unwrap_or(25565),
        username: username.ok_or(USAGE)?,
        stay: stay.ok_or(USAGE)?,
        timeout,
    })
}

/// Azalea only logs packet decode failures and keeps going, so the log stream is
/// the only place where we can see them.
#[derive(Clone, Default)]
struct ErrorCollector {
    recording: Arc<AtomicBool>,
    errors: Arc<Mutex<Vec<String>>>,
}

impl ErrorCollector {
    fn push(&self, message: String) {
        self.errors.lock().unwrap().push(message);
    }
    fn snapshot(&self) -> Vec<String> {
        self.errors.lock().unwrap().clone()
    }
}

struct MessageVisitor(String);
impl tracing::field::Visit for MessageVisitor {
    fn record_debug(&mut self, field: &Field, value: &dyn std::fmt::Debug) {
        if self.0.is_empty() || field.name() == "message" {
            if field.name() == "message" {
                self.0 = format!("{value:?}");
            } else {
                self.0 = format!("{}={value:?}", field.name());
            }
        }
    }
}

const DECODE_HINTS: &[&str] = &[
    "read", "decod", "pars", "invalid", "leftover", "unknown", "couldn't", "failed", "error",
];

impl<S: Subscriber> Layer<S> for ErrorCollector {
    fn on_event(&self, event: &TracingEvent<'_>, _ctx: Context<'_, S>) {
        if !self.recording.load(Ordering::SeqCst) {
            return;
        }
        let meta = event.metadata();
        if !meta.target().starts_with("azalea") {
            return;
        }
        let level = *meta.level();
        if level > Level::WARN {
            return;
        }
        let mut visitor = MessageVisitor(String::new());
        event.record(&mut visitor);
        let lower = visitor.0.to_lowercase();
        if level == Level::ERROR || DECODE_HINTS.iter().any(|h| lower.contains(h)) {
            self.push(format!("{} {}: {}", level, meta.target(), visitor.0));
        }
    }
}

struct RegistryCountPlugin(Arc<AtomicUsize>);
impl Plugin for RegistryCountPlugin {
    fn build(&self, app: &mut App) {
        let counter = self.0.clone();
        app.add_systems(
            Update,
            move |mut events: MessageReader<ReceiveConfigPacketEvent>| {
                for event in events.read() {
                    if matches!(&*event.packet, ClientboundConfigPacket::RegistryData(_)) {
                        counter.fetch_add(1, Ordering::SeqCst);
                    }
                }
            },
        );
    }
}

#[derive(Default)]
struct Report {
    spawned: bool,
    spawn_position: Option<[f64; 3]>,
    dimension: Option<String>,
    game_mode: Option<String>,
    chunks_received: usize,
    time_to_spawn_ms: Option<u128>,
    disconnect_reason: Option<String>,
    failures: Vec<String>,
}

async fn session(args: &Args, report: &mut Report, registries: Arc<AtomicUsize>, started: Instant) {
    let socket = match tokio::net::lookup_host((args.host.as_str(), args.port)).await {
        Ok(mut addrs) => match addrs.next() {
            Some(a) => a,
            None => {
                report
                    .failures
                    .push(format!("no address found for {}", args.host));
                return;
            }
        },
        Err(e) => {
            report
                .failures
                .push(format!("cannot resolve {}: {e}", args.host));
            return;
        }
    };
    let address = ResolvedAddr {
        server: ServerAddr {
            host: args.host.clone(),
            port: args.port,
        },
        socket,
    };

    let mut app = App::new();
    app.add_plugins((
        DefaultPlugins,
        DefaultBotPlugins,
        DefaultSwarmPlugins,
        RegistryCountPlugin(registries),
    ));
    // A reconnect would hide the first failure from us.
    app.world_mut().remove_resource::<AutoReconnectDelay>();
    let (ecs_lock, start_running_systems, _appexit_rx) = start_ecs_runner(app.main_mut());
    start_running_systems();

    let (tx, mut rx) = mpsc::unbounded_channel();
    let client = Client::start_client(StartClientOpts {
        ecs_lock,
        account: Account::offline(&args.username),
        connect_opts: ConnectOpts {
            address,
            server_proxy: None,
            sessionserver_proxy: None,
        },
        event_sender: Some(tx),
    })
    .await;

    let mut stay_deadline: Option<tokio::time::Instant> = None;
    loop {
        let event = match stay_deadline {
            Some(deadline) => match tokio::time::timeout_at(deadline, rx.recv()).await {
                Ok(e) => e,
                Err(_) => break,
            },
            None => rx.recv().await,
        };
        let Some(event) = event else {
            report.failures.push("event channel closed".to_owned());
            return;
        };
        match event {
            Event::Packet(packet) => match &*packet {
                ClientboundGamePacket::Login(p) => {
                    report.dimension = Some(p.common.dimension.to_string());
                    report.game_mode = Some(p.common.game_type.name().to_owned());
                }
                ClientboundGamePacket::Respawn(p) => {
                    report.dimension = Some(p.common.dimension.to_string());
                    report.game_mode = Some(p.common.game_type.name().to_owned());
                }
                _ => {}
            },
            Event::ReceiveChunk(_) => report.chunks_received += 1,
            Event::Spawn if !report.spawned => {
                report.spawned = true;
                report.time_to_spawn_ms = Some(started.elapsed().as_millis());
                match client.position() {
                    Ok(p) => report.spawn_position = Some([p.x, p.y, p.z]),
                    Err(e) => report.failures.push(format!("no position at spawn: {e}")),
                }
                tracing::info!("spawned; staying for {:?}", args.stay);
                stay_deadline = Some(tokio::time::Instant::now() + args.stay);
            }
            Event::Disconnect(reason) => {
                report.disconnect_reason = Some(
                    reason
                        .map(|r| r.to_string())
                        .unwrap_or_else(|| "connection closed".to_owned()),
                );
                return;
            }
            Event::ConnectionFailed(e) => {
                report.failures.push(format!("connection failed: {e}"));
                return;
            }
            _ => {}
        }
    }

    client.disconnect();
    tokio::time::sleep(Duration::from_millis(300)).await;
}

fn main() -> ExitCode {
    let args = match parse_args() {
        Ok(a) => a,
        Err(e) => {
            eprintln!("{e}");
            return ExitCode::from(2);
        }
    };

    let collector = ErrorCollector::default();
    collector.recording.store(true, Ordering::SeqCst);
    let filter = EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info"));
    tracing_subscriber::registry()
        .with(
            tracing_subscriber::fmt::layer()
                .with_writer(std::io::stderr)
                .with_ansi(std::io::stderr().is_terminal())
                .with_filter(filter),
        )
        .with(collector.clone())
        .init();

    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .expect("tokio runtime");
    let local = tokio::task::LocalSet::new();

    let registries = Arc::new(AtomicUsize::new(0));
    let started = Instant::now();
    let mut report = Report::default();
    let timed_out = local.block_on(&runtime, async {
        tokio::time::timeout(
            args.timeout,
            session(&args, &mut report, registries.clone(), started),
        )
        .await
        .is_err()
    });
    collector.recording.store(false, Ordering::SeqCst);

    let mut errors: Vec<String> = report.failures.clone();
    if timed_out {
        errors.push(format!("timeout after {:?}", args.timeout));
    }
    errors.extend(collector.snapshot());

    let ok =
        report.spawned && !timed_out && report.disconnect_reason.is_none() && errors.is_empty();
    let registry_count = registries.load(Ordering::SeqCst);
    let output = json!({
        "client": "azalea",
        "ok": ok,
        "spawned": report.spawned,
        "spawn_position": report.spawn_position.map(|p| json!(p)).unwrap_or(Value::Null),
        "dimension": report.dimension,
        "game_mode": report.game_mode,
        "chunks_received": report.chunks_received,
        "registries_received": if registry_count > 0 { json!(registry_count) } else { Value::Null },
        "time_to_spawn_ms": report.time_to_spawn_ms,
        "disconnect_reason": report.disconnect_reason,
        "errors": errors,
    });
    println!("{output}");
    // The ECS runner task never ends by itself; exit instead of waiting for it.
    std::process::exit(if ok { 0 } else { 1 });
}
