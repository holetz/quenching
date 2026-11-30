//! quenching desktop shell: a tray icon over the local `cq portal serve`, which runs as a child
//! process and fills the app's one window. The shell has no interface of its own; `ui/index.html`
//! is only the page shown while the service starts, when it fails, and when there is no tray.

/// Name shown in the window and the tray.
pub const APP_NAME: &str = "quenching";

/// Runs the app and returns the process exit code.
pub fn run() -> i32 {
    tauri::Builder::default()
        .run(tauri::generate_context!())
        .expect("failed to start the quenching desktop app");
    0
}
