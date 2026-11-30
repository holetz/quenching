//! Automatic updates from the GitHub releases, through the Tauri updater: the release workflow
//! injects `plugins.updater` (endpoint and minisign public key) into the build, and the package is
//! checked against that key before installing. Without the injected block the app ships with no
//! updater at all.
//!
//! The app only replaces itself where that needs no administrator: the per-user NSIS install on
//! Windows and the AppImage on Linux. The .deb follows the package manager, and the portable zip
//! (a `portable` file beside the executable) is replaced by hand.

use std::ffi::OsStr;
use std::path::Path;
use std::sync::Arc;
use std::time::Duration;

use tauri::utils::config::PluginConfig;
use tauri::{AppHandle, Manager};
use tauri_plugin_updater::UpdaterExt;

use crate::service::Service;

/// Wait after opening the app, so the check does not compete with the start.
const FIRST_CHECK: Duration = Duration::from_secs(30);
/// Interval between checks.
const INTERVAL: Duration = Duration::from_secs(6 * 60 * 60);
/// The file beside the executable that marks the portable zip.
pub const PORTABLE_MARKER: &str = "portable";

/// How this copy of the app was installed.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Install {
    /// The per-user NSIS installer (Windows).
    Nsis,
    /// An AppImage (Linux), which the updater replaces in place.
    AppImage,
    /// The portable zip (Windows).
    Portable,
    /// The .deb, or any other copy the package manager or the user owns.
    Package,
}

impl Install {
    /// Whether the app may install a new version by itself, without administrator rights.
    pub fn self_updates(self) -> bool {
        matches!(self, Install::Nsis | Install::AppImage)
    }
}

/// The install kind, from the executable's directory, the `APPIMAGE` variable the AppImage
/// runtime sets, and the platform.
pub fn install_kind(exe_dir: Option<&Path>, appimage: Option<&OsStr>, windows: bool) -> Install {
    if exe_dir.is_some_and(|dir| dir.join(PORTABLE_MARKER).is_file()) {
        return Install::Portable;
    }
    if windows {
        return Install::Nsis;
    }
    if appimage.is_some_and(|path| !path.is_empty()) {
        return Install::AppImage;
    }
    Install::Package
}

/// This run's install kind.
pub fn current() -> Install {
    let exe = std::env::current_exe().ok();
    install_kind(
        exe.as_deref().and_then(Path::parent),
        std::env::var_os("APPIMAGE").as_deref(),
        cfg!(windows),
    )
}

/// Whether the build carries the updater configuration the release workflow injects.
pub fn configured(plugins: &PluginConfig) -> bool {
    plugins.0.contains_key("updater")
}

/// Checks for a new version and installs it. Returns whether one was installed.
async fn check_and_install(app: &AppHandle) -> tauri_plugin_updater::Result<bool> {
    let Some(update) = app.updater()?.check().await? else {
        return Ok(false);
    };
    let bytes = update.download(|_, _| {}, || {}).await?;
    // The installer replaces the executable: stop the `cq` child first, so it is not orphaned.
    app.state::<Arc<Service>>().stop();
    // On Windows the installer runs in passive mode and exits the app.
    update.install(bytes)?;
    Ok(true)
}

/// Checks 30 s after the start and every 6 h. Debug builds and installs that cannot replace
/// themselves without an administrator never check.
pub fn spawn(app: AppHandle) {
    if cfg!(debug_assertions) || !current().self_updates() {
        return;
    }
    std::thread::spawn(move || {
        std::thread::sleep(FIRST_CHECK);
        loop {
            match tauri::async_runtime::block_on(check_and_install(&app)) {
                // Linux: the new AppImage takes effect on a restart.
                Ok(true) => app.restart(),
                Ok(false) => {}
                Err(err) => eprintln!("update check failed: {err}"),
            }
            std::thread::sleep(INTERVAL);
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;
    use std::ffi::OsString;

    fn temp_dir(name: &str) -> std::path::PathBuf {
        let dir =
            std::env::temp_dir().join(format!("quenching-updater-{name}-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn the_portable_marker_wins_on_every_platform() {
        let dir = temp_dir("portable");
        std::fs::write(dir.join(PORTABLE_MARKER), "").unwrap();
        assert_eq!(install_kind(Some(&dir), None, true), Install::Portable);
        assert_eq!(
            install_kind(Some(&dir), Some(&OsString::from("/x.AppImage")), false),
            Install::Portable
        );
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn windows_without_the_marker_is_the_nsis_install() {
        let dir = temp_dir("nsis");
        assert_eq!(install_kind(Some(&dir), None, true), Install::Nsis);
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn linux_is_an_appimage_only_when_the_runtime_says_so() {
        let appimage = OsString::from("/home/u/.local/bin/quenching.AppImage");
        assert_eq!(
            install_kind(None, Some(&appimage), false),
            Install::AppImage
        );
        assert_eq!(
            install_kind(None, Some(OsStr::new("")), false),
            Install::Package
        );
        assert_eq!(install_kind(None, None, false), Install::Package);
    }

    #[test]
    fn only_nsis_and_appimage_update_themselves() {
        assert!(Install::Nsis.self_updates());
        assert!(Install::AppImage.self_updates());
        assert!(!Install::Portable.self_updates());
        assert!(!Install::Package.self_updates());
    }

    #[test]
    fn the_updater_is_configured_only_by_the_injected_block() {
        assert!(!configured(&PluginConfig(HashMap::new())));
        let block = serde_json::json!({"pubkey": "k", "endpoints": ["https://example.invalid/latest.json"]});
        assert!(configured(&PluginConfig(HashMap::from([(
            "updater".to_string(),
            block
        )]))));
    }
}
