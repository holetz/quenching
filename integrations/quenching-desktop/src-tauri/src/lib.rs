//! quenching desktop shell: a tray icon over the local `cq portal serve`, which runs as a child
//! process and fills the app's one window. The shell has no interface of its own; `ui/index.html`
//! is only the page shown while the service starts, when it fails, and when there is no tray.

mod childenv;
mod i18n;
mod launch;
mod orphan;
mod platform;
mod recents;
mod service;
mod settings;
mod supervise;
mod tray;
mod updater;

use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use serde::Serialize;
use tauri::{AppHandle, Manager, RunEvent, WindowEvent};
use tauri_plugin_autostart::ManagerExt as _;

use crate::service::{Service, Status};
use crate::settings::Settings;

/// Name shown in the window and the tray.
pub const APP_NAME: &str = "quenching";

/// How often the tray rereads the recent projects.
const RECENTS_POLL: std::time::Duration = std::time::Duration::from_secs(5);

/// How this run of the app presents itself.
#[derive(Clone, Copy, Debug, Serialize)]
struct Mode {
    /// No tray host on the session (GNOME without AppIndicator): the window is the app.
    trayless: bool,
    lang: &'static str,
}

/// The project the first launch named with `--project`, waiting for the portal's address.
struct Launch(Mutex<Option<String>>);

/// The saved settings and where they live.
struct Prefs {
    dir: PathBuf,
    current: Mutex<Settings>,
}

/// The service's state, for the local page.
#[tauri::command]
fn service_status(service: tauri::State<'_, Arc<Service>>) -> Status {
    service.status()
}

/// Whether the app runs without a tray, and in which language, for the local page.
#[tauri::command]
fn shell_mode(mode: tauri::State<'_, Mode>) -> Mode {
    *mode
}

/// Shows and focuses the main window, which exists from the start, hidden.
pub(crate) fn show_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

/// Shows the window on a project: the page already open switches in place. While the local page
/// still stands in for the portal, the page has no `QUI` and the call does nothing.
pub(crate) fn open_project(app: &AppHandle, name: &str) {
    show_window(app);
    if let Some(window) = app.get_webview_window("main") {
        if let Err(err) = window.eval(recents::switch_script(name)) {
            eprintln!("failed to open project {name}: {err}");
        }
    }
}

/// Keeps the tray's recent-projects submenu current: the files are read every few seconds and the
/// menu is only touched when the list changed. Runs for the life of the app.
fn watch_recents(app: AppHandle) {
    let Some(dir) = recents::config_dir() else {
        return;
    };
    let mut last: Option<Vec<String>> = None;
    loop {
        std::thread::sleep(RECENTS_POLL);
        let names = recents::read(&dir);
        if last.as_ref() == Some(&names) {
            continue;
        }
        last = Some(names.clone());
        let handle = app.clone();
        if app
            .run_on_main_thread(move || tray::set_recents(&handle, names))
            .is_err()
        {
            return;
        }
    }
}

/// The user's start-at-login choice.
pub(crate) fn autostart_wanted(app: &AppHandle) -> bool {
    app.state::<Prefs>()
        .current
        .lock()
        .map(|s| s.autostart)
        .unwrap_or(true)
}

/// Saves the start-at-login choice and applies it.
pub(crate) fn set_autostart(app: &AppHandle, wanted: bool) {
    let prefs = app.state::<Prefs>();
    if let Ok(mut current) = prefs.current.lock() {
        current.autostart = wanted;
        if let Err(err) = current.save(&prefs.dir) {
            eprintln!("failed to save {}: {err}", settings::FILE);
        }
    }
    reconcile_autostart(app);
}

/// Registers or removes the per-user login entry to match the choice. A development build
/// registers nothing: it would put the `target/` binary in the session's start.
fn reconcile_autostart(app: &AppHandle) {
    if cfg!(debug_assertions) {
        return;
    }
    let launcher = app.autolaunch();
    let result = match autostart_action(autostart_wanted(app), launcher.is_enabled().ok()) {
        Some(AutostartAction::Enable) => launcher.enable(),
        Some(AutostartAction::Disable) => launcher.disable(),
        None => Ok(()),
    };
    if let Err(err) = result {
        eprintln!("failed to reconcile the login entry: {err}");
    }
}

/// What to do with the login entry.
#[derive(Debug, PartialEq, Eq)]
enum AutostartAction {
    Enable,
    Disable,
}

/// Decides the login entry's fate. When wanted it is always rewritten, even if already enabled:
/// the plugin cannot read back the registered executable, and the entry would otherwise keep
/// pointing at a replaced AppImage. `enabled` is `None` when the state could not be read.
fn autostart_action(wanted: bool, enabled: Option<bool>) -> Option<AutostartAction> {
    match (wanted, enabled) {
        (true, _) => Some(AutostartAction::Enable),
        (false, Some(true)) => Some(AutostartAction::Disable),
        (false, _) => None,
    }
}

/// Points the main window at the portal once the service is bound.
fn on_service_change(app: &AppHandle, status: &Status) {
    let Status::Ready { url } = status else {
        return;
    };
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    let wanted = app
        .try_state::<Launch>()
        .and_then(|launch| launch.0.lock().ok().and_then(|mut slot| slot.take()));
    let address = match wanted {
        Some(name) => launch::with_project(url, &name),
        None => url.clone(),
    };
    match address.parse() {
        Ok(url) => {
            if let Err(err) = window.navigate(url) {
                eprintln!("failed to open the portal in the window: {err}");
            }
        }
        Err(err) => eprintln!("cq printed an invalid URL {address}: {err}"),
    }
}

/// Leaves `desktop.json` where `cq app open` looks for the installed app. A development build
/// records nothing: it would point `cq` at the `target/` binary.
fn record_discovery(app: &AppHandle) {
    if cfg!(debug_assertions) {
        return;
    }
    let (Some(dir), Ok(exe)) = (recents::config_dir(), std::env::current_exe()) else {
        return;
    };
    let version = app.package_info().version.to_string();
    let appimage = std::env::var_os("APPIMAGE");
    if let Err(err) = launch::write_discovery(&dir, &exe, appimage.as_deref(), &version) {
        eprintln!("failed to write {}: {err}", launch::FILE);
    }
}

/// Runs the app and returns the process exit code.
pub fn run() -> i32 {
    if service::has_flag(std::env::args_os(), "--check-service") {
        return service::check(service::current_cq());
    }
    let texts = i18n::current();
    let mode = Mode {
        trayless: !platform::tray_available(),
        lang: texts.lang,
    };
    let service = Arc::new(Service::default());
    let context = tauri::generate_context!();
    let updates = updater::configured(&context.config().plugins);
    let mut builder = tauri::Builder::default()
        // First plugin: a second launch shows this instance's window and exits.
        .plugin(tauri_plugin_single_instance::init(
            |app, argv, _cwd| match launch::project_arg(argv) {
                Some(name) => open_project(app, &name),
                None => show_window(app),
            },
        ))
        .plugin(tauri_plugin_autostart::init(
            tauri_plugin_autostart::MacosLauncher::LaunchAgent,
            Some(vec![platform::AUTOSTART_ARG]),
        ));
    // Only when the release build injected its configuration: the plugin refuses to start
    // without the public key.
    if updates {
        builder = builder.plugin(tauri_plugin_updater::Builder::new().build());
    }
    let app = builder
        .manage(service.clone())
        .manage(mode)
        .setup(move |app| {
            app.manage(Launch(Mutex::new(launch::project_arg(std::env::args_os()))));
            record_discovery(app.handle());
            let dir = app.path().app_config_dir()?;
            let current = Settings::load(&dir).unwrap_or_else(|| {
                let first = Settings::default();
                if let Err(err) = first.save(&dir) {
                    eprintln!("failed to save {}: {err}", settings::FILE);
                }
                first
            });
            let autostart = current.autostart;
            app.manage(Prefs {
                dir,
                current: Mutex::new(current),
            });
            reconcile_autostart(app.handle());
            if mode.trayless {
                show_window(app.handle());
            } else {
                tray::build(app.handle(), texts, autostart)?;
                let watched = app.handle().clone();
                std::thread::spawn(move || watch_recents(watched));
                if !platform::launched_at_login(std::env::args_os()) {
                    show_window(app.handle());
                }
            }
            let handle = app.handle().clone();
            let supervised = service.clone();
            std::thread::spawn(move || {
                supervised.supervise(|status| on_service_change(&handle, status));
            });
            if updates {
                updater::spawn(app.handle().clone());
            }
            Ok(())
        })
        .on_window_event(move |window, event| {
            // With a tray, closing only hides the window; without one, it ends the app.
            if let WindowEvent::CloseRequested { api, .. } = event {
                if !mode.trayless {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .invoke_handler(tauri::generate_handler![service_status, shell_mode])
        .build(context)
        .expect("failed to start the quenching desktop app");
    orphan::exit_on_signal(app.handle().clone());
    app.run(|app, event| {
        if let RunEvent::Exit = event {
            app.state::<Arc<Service>>().stop();
        }
    });
    0
}

#[cfg(test)]
mod autostart_tests {
    use super::*;

    #[test]
    fn autostart_rewrites_an_enabled_entry_when_wanted() {
        assert_eq!(
            autostart_action(true, Some(true)),
            Some(AutostartAction::Enable)
        );
        assert_eq!(autostart_action(true, None), Some(AutostartAction::Enable));
    }

    #[test]
    fn autostart_removes_only_an_existing_entry_when_unwanted() {
        assert_eq!(
            autostart_action(false, Some(true)),
            Some(AutostartAction::Disable)
        );
        assert_eq!(autostart_action(false, Some(false)), None);
        assert_eq!(autostart_action(false, None), None);
    }
}
