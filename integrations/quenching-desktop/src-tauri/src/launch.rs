//! What a launch asks of the app and what the app leaves for `cq app open`: the `--project <name>`
//! argument, and `desktop.json`, the file that tells `cq` where the installed app is.

use std::ffi::OsStr;
use std::path::Path;

/// The file `cq app open` reads, beside the registry in the quenching config directory.
pub const FILE: &str = "desktop.json";

/// Its schema; `cq` ignores a file of another one.
const SCHEMA: u32 = 1;

/// The project a launch names: `--project <name>` or `--project=<name>`. Empty names count as none.
pub fn project_arg<I, S>(args: I) -> Option<String>
where
    I: IntoIterator<Item = S>,
    S: AsRef<OsStr>,
{
    let mut args = args.into_iter();
    while let Some(arg) = args.next() {
        let arg = arg.as_ref().to_string_lossy().into_owned();
        let name = match arg.strip_prefix("--project=") {
            Some(value) => Some(value.to_string()),
            None if arg == "--project" => args
                .next()
                .map(|value| value.as_ref().to_string_lossy().into_owned()),
            None => continue,
        };
        return name.filter(|value| !value.is_empty());
    }
    None
}

/// The portal address with `p=<name>` added to its query, the name percent-encoded.
pub fn with_project(url: &str, name: &str) -> String {
    let mut encoded = String::new();
    for byte in name.bytes() {
        if byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'.' | b'_' | b'~') {
            encoded.push(char::from(byte));
        } else {
            encoded.push_str(&format!("%{byte:02X}"));
        }
    }
    let joiner = if url.contains('?') { '&' } else { '?' };
    format!("{url}{joiner}p={encoded}")
}

/// The text of `desktop.json` for an app at `exe`.
pub fn discovery_json(exe: &Path, version: &str) -> String {
    let body = serde_json::json!({
        "schemaVersion": SCHEMA,
        "exe": exe.to_string_lossy(),
        "version": version,
    });
    format!("{body:#}\n")
}

/// Writes `desktop.json` into `dir`. An AppImage runs from a temporary mount, so the file it was
/// started from (`APPIMAGE`) is recorded when present.
pub fn write_discovery(
    dir: &Path,
    exe: &Path,
    appimage: Option<&OsStr>,
    version: &str,
) -> std::io::Result<()> {
    let recorded = appimage
        .filter(|value| !value.is_empty())
        .map_or(exe, |value| Path::new(value));
    std::fs::create_dir_all(dir)?;
    let target = dir.join(FILE);
    let temp = dir.join(format!("{FILE}.tmp"));
    std::fs::write(&temp, discovery_json(recorded, version))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&temp, std::fs::Permissions::from_mode(0o600))?;
    }
    std::fs::rename(temp, target)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_the_project_in_both_spellings() {
        assert_eq!(
            project_arg(["app", "--project", "alpha"]),
            Some("alpha".to_string())
        );
        assert_eq!(
            project_arg(["app", "--project=beta"]),
            Some("beta".to_string())
        );
    }

    #[test]
    fn no_project_or_an_empty_one_is_none() {
        assert_eq!(project_arg(["app", "--autostart"]), None);
        assert_eq!(project_arg(["app", "--project"]), None);
        assert_eq!(project_arg(["app", "--project="]), None);
        assert_eq!(project_arg(["app", "--project", ""]), None);
    }

    #[test]
    fn the_project_joins_the_query_encoded() {
        assert_eq!(
            with_project("http://127.0.0.1:9/?nonce=abc", "a b/é"),
            "http://127.0.0.1:9/?nonce=abc&p=a%20b%2F%C3%A9"
        );
        assert_eq!(
            with_project("http://127.0.0.1:9/", "alpha"),
            "http://127.0.0.1:9/?p=alpha"
        );
    }

    #[test]
    fn the_discovery_file_names_the_executable_and_the_schema() {
        let text = discovery_json(Path::new("/opt/q/quenching-desktop"), "0.1.0");
        let value: serde_json::Value = serde_json::from_str(&text).unwrap();
        assert_eq!(value["schemaVersion"], 1);
        assert_eq!(value["exe"], "/opt/q/quenching-desktop");
        assert_eq!(value["version"], "0.1.0");
    }

    #[test]
    fn the_appimage_path_wins_over_the_mounted_executable() {
        let dir = std::env::temp_dir().join(format!("qd-launch-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        write_discovery(
            &dir,
            Path::new("/tmp/.mount_x/usr/bin/app"),
            Some(OsStr::new("/home/u/Q.AppImage")),
            "0.1.0",
        )
        .unwrap();
        let text = std::fs::read_to_string(dir.join(FILE)).unwrap();
        assert!(text.contains("/home/u/Q.AppImage"));
        assert!(!text.contains(".mount_x"));
        write_discovery(&dir, Path::new("/opt/app"), None, "0.2.0").unwrap();
        assert!(std::fs::read_to_string(dir.join(FILE))
            .unwrap()
            .contains("/opt/app"));
        let _ = std::fs::remove_dir_all(&dir);
    }
}
