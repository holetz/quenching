//! quenching desktop shell: a tray icon over the local `cq portal serve`, which runs as a child
//! process and fills the app's one window. The shell has no interface of its own; `ui/index.html`
//! is only the page shown while the service starts, when it fails, and when there is no tray.

mod service;
mod supervise;

use std::sync::Arc;

use tauri::{AppHandle, Manager, RunEvent};

use crate::service::{Service, Status};

/// Name shown in the window and the tray.
pub const APP_NAME: &str = "quenching";

/// The service's state, for the local page.
#[tauri::command]
fn service_status(service: tauri::State<'_, Arc<Service>>) -> Status {
    service.status()
}

/// Points the main window at the portal once the service is bound.
fn on_service_change(app: &AppHandle, status: &Status) {
    let Status::Ready { url } = status else {
        return;
    };
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    match url.parse() {
        Ok(url) => {
            if let Err(err) = window.navigate(url) {
                eprintln!("failed to open the portal in the window: {err}");
            }
        }
        Err(err) => eprintln!("cq printed an invalid URL {url}: {err}"),
    }
}

/// Runs the app and returns the process exit code.
pub fn run() -> i32 {
    if service::has_flag(std::env::args_os(), "--check-service") {
        return service::check(service::current_cq());
    }
    let service = Arc::new(Service::default());
    let app = tauri::Builder::default()
        .manage(service.clone())
        .setup(move |app| {
            let handle = app.handle().clone();
            let supervised = service.clone();
            std::thread::spawn(move || {
                supervised.supervise(|status| on_service_change(&handle, status));
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![service_status])
        .build(tauri::generate_context!())
        .expect("failed to start the quenching desktop app");
    app.run(|app, event| {
        if let RunEvent::Exit = event {
            app.state::<Arc<Service>>().stop();
        }
    });
    0
}
