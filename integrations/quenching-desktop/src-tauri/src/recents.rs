//! The recent projects the tray lists: `recent.json` (written by `cq portal`) filtered by the
//! registry `projects.json`, read as plain files so the tray needs neither a token nor the server.

use std::path::{Path, PathBuf};

use serde::Deserialize;

/// How many projects the submenu lists.
pub const MAX_SHOWN: usize = 8;

/// Prefix of a recent project's menu item id: `recent:<name>`.
pub const MENU_PREFIX: &str = "recent:";

#[derive(Deserialize)]
struct RecentFile {
    #[serde(rename = "schemaVersion")]
    schema_version: u32,
    #[serde(default)]
    recent: Vec<RecentEntry>,
}

#[derive(Deserialize)]
struct RecentEntry {
    name: String,
}

#[derive(Deserialize)]
struct RegistryFile {
    #[serde(rename = "schemaVersion")]
    schema_version: u32,
    #[serde(default)]
    projects: Vec<RegistryEntry>,
}

#[derive(Deserialize)]
struct RegistryEntry {
    name: String,
}

/// `~/.config/quenching`, the registry directory on every platform (`cq` uses `expanduser("~")`).
pub fn config_dir() -> Option<PathBuf> {
    let home = std::env::var_os("HOME")
        .or_else(|| std::env::var_os("USERPROFILE"))
        .filter(|value| !value.is_empty())?;
    Some(PathBuf::from(home).join(".config").join("quenching"))
}

/// The projects to list, from the two files' text: the registered ones by recent use, newest
/// first, then the rest in registry order, at most [`MAX_SHOWN`]. A file that is missing,
/// unreadable or of another schema counts as empty, so a broken file shows fewer projects and
/// never breaks the menu.
pub fn parse(recent: Option<&str>, registry: Option<&str>) -> Vec<String> {
    let registered: Vec<String> = registry
        .and_then(|text| serde_json::from_str::<RegistryFile>(text).ok())
        .filter(|file| file.schema_version == 1)
        .map(|file| file.projects.into_iter().map(|p| p.name).collect())
        .unwrap_or_default();
    let used: Vec<String> = recent
        .and_then(|text| serde_json::from_str::<RecentFile>(text).ok())
        .filter(|file| file.schema_version == 1)
        .map(|file| file.recent.into_iter().map(|e| e.name).collect())
        .unwrap_or_default();
    let mut names: Vec<String> = Vec::new();
    for name in used.into_iter().chain(registered.iter().cloned()) {
        if registered.contains(&name) && !names.contains(&name) {
            names.push(name);
        }
    }
    names.truncate(MAX_SHOWN);
    names
}

/// Reads both files under `dir`.
pub fn read(dir: &Path) -> Vec<String> {
    let text = |file: &str| std::fs::read_to_string(dir.join(file)).ok();
    parse(
        text("recent.json").as_deref(),
        text("projects.json").as_deref(),
    )
}

/// The menu item id of a project.
pub fn menu_id(name: &str) -> String {
    format!("{MENU_PREFIX}{name}")
}

/// The project a menu item id names, when it is a recent project's.
pub fn name_from_menu_id(id: &str) -> Option<&str> {
    id.strip_prefix(MENU_PREFIX).filter(|name| !name.is_empty())
}

/// The script that opens a project in the page already shown: the name travels as a JSON string,
/// so no character of it can end the string or the call.
pub fn switch_script(name: &str) -> String {
    let literal = serde_json::to_string(name).unwrap_or_else(|_| "\"\"".into());
    format!("window.QUI && window.QUI.switchProject({literal});")
}

#[cfg(test)]
mod tests {
    use super::*;

    const REGISTRY: &str = r#"{"schemaVersion":1,"projects":[
        {"name":"alpha","path":"/a"},{"name":"beta","path":"/b"},{"name":"gamma","path":"/g"}]}"#;

    #[test]
    fn recent_use_comes_first_then_the_registry_order() {
        let recent =
            r#"{"schemaVersion":1,"recent":[{"name":"gamma","at":"x"},{"name":"alpha","at":"y"}]}"#;
        assert_eq!(
            parse(Some(recent), Some(REGISTRY)),
            ["gamma", "alpha", "beta"]
        );
    }

    #[test]
    fn a_project_no_longer_registered_is_dropped() {
        let recent =
            r#"{"schemaVersion":1,"recent":[{"name":"gone","at":"x"},{"name":"beta","at":"y"}]}"#;
        assert_eq!(
            parse(Some(recent), Some(REGISTRY)),
            ["beta", "alpha", "gamma"]
        );
    }

    #[test]
    fn missing_broken_or_foreign_files_show_what_is_left() {
        assert_eq!(parse(None, Some(REGISTRY)), ["alpha", "beta", "gamma"]);
        assert_eq!(
            parse(Some("{not json"), Some(REGISTRY)),
            ["alpha", "beta", "gamma"]
        );
        assert_eq!(
            parse(Some(r#"{"schemaVersion":2,"recent":[]}"#), Some(REGISTRY)),
            ["alpha", "beta", "gamma"]
        );
        assert!(parse(None, None).is_empty());
        assert!(parse(None, Some(r#"{"schemaVersion":9,"projects":[]}"#)).is_empty());
    }

    #[test]
    fn the_list_is_capped() {
        let many: Vec<String> = (0..20).map(|n| format!(r#"{{"name":"p{n}"}}"#)).collect();
        let registry = format!(r#"{{"schemaVersion":1,"projects":[{}]}}"#, many.join(","));
        assert_eq!(parse(None, Some(&registry)).len(), MAX_SHOWN);
    }

    #[test]
    fn reads_both_files_from_a_directory() {
        let dir = std::env::temp_dir().join(format!("quenching-recents-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("projects.json"), REGISTRY).unwrap();
        std::fs::write(
            dir.join("recent.json"),
            r#"{"schemaVersion":1,"recent":[{"name":"beta"}]}"#,
        )
        .unwrap();
        assert_eq!(read(&dir), ["beta", "alpha", "gamma"]);
        std::fs::remove_dir_all(&dir).unwrap();
        assert!(read(&dir).is_empty());
    }

    #[test]
    fn menu_ids_round_trip_and_other_ids_are_not_projects() {
        assert_eq!(name_from_menu_id(&menu_id("beta b")), Some("beta b"));
        assert_eq!(name_from_menu_id("open"), None);
        assert_eq!(name_from_menu_id("recent:"), None);
    }

    #[test]
    fn the_switch_script_quotes_the_name() {
        assert_eq!(
            switch_script("a\"b"),
            r#"window.QUI && window.QUI.switchProject("a\"b");"#
        );
        assert!(switch_script("x</script>").contains("switchProject(\"x</script>\")"));
    }
}
