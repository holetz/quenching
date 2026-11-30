//! The `cq portal serve` child: finding the app's `cq`, starting it, reading the JSON it prints
//! once bound, and restarting it when it exits. Nothing here touches Tauri, so it is tested alone.

use std::ffi::{OsStr, OsString};
use std::io::{BufRead, BufReader, Read};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdout, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;

use serde::Serialize;
use serde_json::Value;

use crate::childenv;
use crate::supervise::Backoff;

/// Overrides the `cq` the app runs (a path to the launcher).
pub const CQ_ENV: &str = "QUENCHING_CQ";

/// The arguments that start the portal over every registered project, bound to loopback.
pub const SERVE_ARGS: [&str; 5] = ["portal", "serve", "--json", "--host", "127.0.0.1"];

/// Where the service stands, as the local page shows it.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(tag = "state", rename_all = "lowercase")]
pub enum Status {
    Starting,
    Ready { url: String },
    Failed { code: String, message: String },
}

/// What `cq portal serve --json` printed: the bound URL, or a refusal.
#[derive(Debug, PartialEq, Eq)]
pub enum ServeOutput {
    Ready {
        url: String,
        raw: String,
    },
    Refused {
        code: String,
        message: String,
        raw: String,
    },
}

/// The `cq` to run: `QUENCHING_CQ` when set, else the first launcher on `PATH` —
/// `cq` on Unix, `cq.exe` then `cq.cmd` on Windows.
pub fn resolve_cq(
    env_override: Option<OsString>,
    path: Option<OsString>,
    windows: bool,
) -> Option<PathBuf> {
    if let Some(cq) = env_override.filter(|v| !v.is_empty()) {
        return Some(PathBuf::from(cq));
    }
    let names: &[&str] = if windows {
        &["cq.exe", "cq.cmd"]
    } else {
        &["cq"]
    };
    let path = path?;
    std::env::split_paths(&path).find_map(|dir| {
        names
            .iter()
            .map(|name| dir.join(name))
            .find(|candidate| candidate.is_file())
    })
}

/// The `cq` this process would run, looked up on the `PATH` its child gets — never inside an
/// AppImage.
pub fn current_cq() -> Option<PathBuf> {
    let path = match childenv::changed("PATH") {
        Some(cleaned) => cleaned.map(OsString::from),
        None => std::env::var_os("PATH"),
    };
    resolve_cq(std::env::var_os(CQ_ENV), path, cfg!(windows))
}

/// Reads one JSON value, possibly spread over several lines, from `cq`'s stdout. `None` when the
/// text so far is not yet a whole value.
pub fn parse_serve_output(text: &str) -> Option<ServeOutput> {
    let value: Value = serde_json::from_str(text.trim()).ok()?;
    let raw = text.trim().to_string();
    let field = |key: &str| value.get(key).and_then(Value::as_str).map(str::to_string);
    if value.get("ok") == Some(&Value::Bool(true)) {
        if let Some(url) = field("url") {
            return Some(ServeOutput::Ready { url, raw });
        }
    }
    Some(ServeOutput::Refused {
        code: field("code").unwrap_or_else(|| "portal-serve-unexpected".into()),
        message: field("message").unwrap_or_else(|| raw.clone()),
        raw,
    })
}

/// A running `cq portal serve`. Its stdout stays open for the child's whole life.
pub struct Running {
    pub child: Child,
    _stdout: BufReader<ChildStdout>,
}

fn command(cq: &Path) -> Command {
    let mut command = Command::new(cq);
    childenv::apply(&mut command)
        .args(SERVE_ARGS)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }
    crate::orphan::bind(&mut command);
    command
}

/// Starts `cq portal serve` and waits for what it prints: `Ready` keeps the child running,
/// anything else has already reaped it.
pub fn start(cq: &Path) -> Result<(Option<Running>, ServeOutput), String> {
    let mut child = command(cq)
        .spawn()
        .map_err(|err| format!("failed to run {}: {err}", cq.display()))?;
    crate::orphan::adopt(&child);
    let stdout = child.stdout.take().ok_or("the child has no stdout")?;
    let mut reader = BufReader::new(stdout);
    let mut text = String::new();
    loop {
        let mut line = String::new();
        let read = reader
            .read_line(&mut line)
            .map_err(|err| format!("failed to read {}: {err}", cq.display()))?;
        text.push_str(&line);
        if let Some(output) = parse_serve_output(&text) {
            if matches!(output, ServeOutput::Ready { .. }) {
                // Drain stderr for the child's life: a full pipe would block the server.
                if let Some(mut err) = child.stderr.take() {
                    std::thread::spawn(move || std::io::copy(&mut err, &mut std::io::sink()));
                }
                return Ok((
                    Some(Running {
                        child,
                        _stdout: reader,
                    }),
                    output,
                ));
            }
            let _ = child.wait();
            return Ok((None, output));
        }
        if read == 0 {
            let mut stderr = String::new();
            if let Some(mut err) = child.stderr.take() {
                let _ = err.read_to_string(&mut stderr);
            }
            let status = child.wait().map_err(|err| err.to_string())?;
            return Ok((
                None,
                ServeOutput::Refused {
                    code: "portal-serve-exited".into(),
                    message: format!("cq exited ({status}) without a URL: {}", stderr.trim()),
                    raw: text,
                },
            ));
        }
    }
}

/// The supervised service: one child at a time, restarted with a growing wait until `stop`.
#[derive(Default)]
pub struct Service {
    status: Mutex<Option<Status>>,
    child: Mutex<Option<Running>>,
    stopping: AtomicBool,
}

impl Service {
    pub fn status(&self) -> Status {
        self.status
            .lock()
            .ok()
            .and_then(|s| s.clone())
            .unwrap_or(Status::Starting)
    }

    fn set(&self, status: Status, on_change: &impl Fn(&Status)) {
        if let Ok(mut current) = self.status.lock() {
            *current = Some(status.clone());
        }
        on_change(&status);
    }

    /// Runs until `stop`: starts the child, reports each change, waits for it to exit, and
    /// starts it again after the backoff.
    pub fn supervise(&self, on_change: impl Fn(&Status)) {
        let mut backoff = Backoff::default();
        while !self.stopping.load(Ordering::SeqCst) {
            self.set(Status::Starting, &on_change);
            let result = match current_cq() {
                Some(cq) => start(&cq),
                None => Err(format!(
                    "no `cq` on PATH; install quenching or set {CQ_ENV} to its launcher"
                )),
            };
            match result {
                Ok((Some(running), ServeOutput::Ready { url, .. })) => {
                    backoff.succeeded();
                    if let Ok(mut slot) = self.child.lock() {
                        *slot = Some(running);
                    }
                    self.set(Status::Ready { url }, &on_change);
                    self.wait_child();
                }
                Ok((_, ServeOutput::Refused { code, message, .. })) => {
                    self.set(Status::Failed { code, message }, &on_change);
                }
                Ok((None, ServeOutput::Ready { .. })) => {}
                Err(message) => self.set(
                    Status::Failed {
                        code: "portal-serve-spawn".into(),
                        message,
                    },
                    &on_change,
                ),
            }
            if !self.stopping.load(Ordering::SeqCst) {
                std::thread::sleep(backoff.failed());
            }
        }
    }

    /// Polls the child until it exits, without holding the lock across the wait, so `stop` can kill it.
    fn wait_child(&self) {
        loop {
            let exited = match self.child.lock() {
                Ok(mut slot) => match slot.as_mut().map(|r| r.child.try_wait()) {
                    Some(Ok(None)) => false,
                    _ => {
                        *slot = None;
                        true
                    }
                },
                Err(_) => true,
            };
            if exited {
                return;
            }
            std::thread::sleep(std::time::Duration::from_millis(250));
        }
    }

    /// Stops supervising and kills the child, waiting for it so no server outlives the app.
    pub fn stop(&self) {
        self.stopping.store(true, Ordering::SeqCst);
        if let Ok(mut slot) = self.child.lock() {
            if let Some(mut running) = slot.take() {
                let _ = running.child.kill();
                let _ = running.child.wait();
            }
        }
    }
}

/// `--check-service`: start the child once, print what `cq` printed, stop it. Exit 0 on a URL.
pub fn check(cq: Option<PathBuf>) -> i32 {
    let Some(cq) = cq else {
        eprintln!("no `cq` on PATH; install quenching or set {CQ_ENV}");
        return 2;
    };
    match start(&cq) {
        Ok((running, output)) => {
            if let Some(mut running) = running {
                let _ = running.child.kill();
                let _ = running.child.wait();
            }
            match output {
                ServeOutput::Ready { raw, .. } => {
                    println!("{raw}");
                    0
                }
                ServeOutput::Refused { raw, message, .. } => {
                    eprintln!("{message}");
                    println!("{raw}");
                    1
                }
            }
        }
        Err(message) => {
            eprintln!("{message}");
            2
        }
    }
}

/// True when `name` is one of the program's arguments.
pub fn has_flag<I, S>(args: I, name: &str) -> bool
where
    I: IntoIterator<Item = S>,
    S: AsRef<OsStr>,
{
    args.into_iter().any(|arg| arg.as_ref() == name)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_dir(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("qd-{tag}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn override_wins_over_path() {
        let found = resolve_cq(Some("/opt/cq".into()), Some("/usr/bin".into()), false);
        assert_eq!(found, Some(PathBuf::from("/opt/cq")));
    }

    #[test]
    fn finds_cq_on_path_in_order() {
        let (a, b) = (temp_dir("a"), temp_dir("b"));
        std::fs::write(b.join("cq"), "").unwrap();
        let path = std::env::join_paths([&a, &b]).unwrap();
        assert_eq!(
            resolve_cq(None, Some(path.clone()), false),
            Some(b.join("cq"))
        );
        assert_eq!(
            resolve_cq(Some(OsString::new()), Some(path), false),
            Some(b.join("cq"))
        );
        std::fs::remove_dir_all(&a).unwrap();
        std::fs::remove_dir_all(&b).unwrap();
    }

    #[test]
    fn windows_prefers_exe_then_cmd() {
        let dir = temp_dir("win");
        std::fs::write(dir.join("cq.cmd"), "").unwrap();
        let path = std::env::join_paths([&dir]).unwrap();
        assert_eq!(
            resolve_cq(None, Some(path.clone()), true),
            Some(dir.join("cq.cmd"))
        );
        assert_eq!(resolve_cq(None, Some(path), false), None);
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn no_path_no_cq() {
        assert_eq!(resolve_cq(None, None, false), None);
    }

    #[test]
    fn reads_indented_ready_json() {
        let text = "{\n  \"ok\": true,\n  \"url\": \"http://127.0.0.1:4000/?nonce=x\",\n  \"port\": 4000\n}\n";
        assert_eq!(parse_serve_output("{\n  \"ok\": true,\n"), None);
        match parse_serve_output(text) {
            Some(ServeOutput::Ready { url, .. }) => {
                assert_eq!(url, "http://127.0.0.1:4000/?nonce=x")
            }
            other => panic!("unexpected {other:?}"),
        }
    }

    #[test]
    fn reads_refusal() {
        let text = r#"{"ok": false, "code": "portal-no-projects", "message": "no project"}"#;
        match parse_serve_output(text) {
            Some(ServeOutput::Refused { code, message, .. }) => {
                assert_eq!(code, "portal-no-projects");
                assert_eq!(message, "no project");
            }
            other => panic!("unexpected {other:?}"),
        }
    }

    #[test]
    fn status_serializes_for_the_page() {
        let ready = serde_json::to_value(Status::Ready { url: "u".into() }).unwrap();
        assert_eq!(ready, serde_json::json!({"state": "ready", "url": "u"}));
        let starting = serde_json::to_value(Status::Starting).unwrap();
        assert_eq!(starting, serde_json::json!({"state": "starting"}));
    }

    #[test]
    fn flags() {
        assert!(has_flag(["app", "--check-service"], "--check-service"));
        assert!(!has_flag(["app", "--autostart"], "--check-service"));
    }

    #[cfg(unix)]
    #[test]
    fn start_reports_a_child_that_exits_without_url() {
        use std::os::unix::fs::PermissionsExt;
        let dir = temp_dir("fake");
        let fake = dir.join("cq");
        std::fs::write(&fake, "#!/bin/sh\necho broken >&2\nexit 3\n").unwrap();
        std::fs::set_permissions(&fake, std::fs::Permissions::from_mode(0o755)).unwrap();
        let (running, output) = start(&fake).unwrap();
        assert!(running.is_none());
        match output {
            ServeOutput::Refused { code, message, .. } => {
                assert_eq!(code, "portal-serve-exited");
                assert!(message.contains("broken"), "{message}");
            }
            other => panic!("unexpected {other:?}"),
        }
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn start_keeps_a_ready_child_running() {
        use std::os::unix::fs::PermissionsExt;
        let dir = temp_dir("ready");
        let fake = dir.join("cq");
        std::fs::write(
            &fake,
            "#!/bin/sh\nprintf '{\\n  \"ok\": true,\\n  \"url\": \"http://127.0.0.1:9/\"\\n}\\n'\nexec sleep 30\n",
        )
        .unwrap();
        std::fs::set_permissions(&fake, std::fs::Permissions::from_mode(0o755)).unwrap();
        let (running, output) = start(&fake).unwrap();
        let mut running = running.expect("a ready child keeps running");
        assert!(matches!(output, ServeOutput::Ready { .. }));
        assert!(running.child.try_wait().unwrap().is_none());
        running.child.kill().unwrap();
        running.child.wait().unwrap();
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
