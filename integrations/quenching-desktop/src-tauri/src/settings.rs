//! The user's choices, kept in `settings.json` in the app's config directory.

use std::path::Path;

use serde::{Deserialize, Serialize};

pub const FILE: &str = "settings.json";

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct Settings {
    /// Start with the session (per user, no admin). On by default.
    pub autostart: bool,
}

impl Default for Settings {
    fn default() -> Self {
        Self { autostart: true }
    }
}

impl Settings {
    /// The saved settings, or `None` when there is no file yet (the first run).
    pub fn load(dir: &Path) -> Option<Self> {
        let text = std::fs::read_to_string(dir.join(FILE)).ok()?;
        Some(serde_json::from_str(&text).unwrap_or_default())
    }

    pub fn save(&self, dir: &Path) -> std::io::Result<()> {
        std::fs::create_dir_all(dir)?;
        let text = serde_json::to_string_pretty(self).map_err(std::io::Error::other)?;
        std::fs::write(dir.join(FILE), text + "\n")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn first_run_has_no_file_and_defaults_to_autostart() {
        let dir = std::env::temp_dir().join(format!("qd-settings-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        assert_eq!(Settings::load(&dir), None);
        assert!(Settings::default().autostart);

        Settings { autostart: false }.save(&dir).unwrap();
        assert_eq!(Settings::load(&dir), Some(Settings { autostart: false }));

        std::fs::write(dir.join(FILE), "not json").unwrap();
        assert_eq!(Settings::load(&dir), Some(Settings::default()));
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
