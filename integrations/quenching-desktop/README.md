# quenching-desktop

An optional tray app for Linux and Windows that keeps the quenching portal one click away. The app
is a thin [Tauri 2](https://v2.tauri.app/) shell with no interface of its own: it runs
`cq portal serve` as a child process and shows the portal in its window.

- **Tray icon** with **Open quenching**, **Start at login** and **Quit** (**Abrir quenching**,
  **Iniciar com o sistema**, **Sair** when the system locale is Portuguese). On Windows a left
  click opens the window; on Linux (AppIndicator) a click opens the menu.
- **Recent projects** (**Projetos recentes**): a submenu with the eight projects used last, then the
  rest of the registry in order. It reads `~/.config/quenching/recent.json` and `projects.json`
  every five seconds and rebuilds only when the list changed (the AppIndicator closes an open menu
  on every change). Choosing one shows the window and switches the page in place. In the window,
  **Ctrl+K** (⌘K) opens the same switcher with search, worktrees and **Adicionar pasta**; the app
  keeps the two most recent projects' indexes warm (`cq portal serve --warm N`).
- **Window created at startup, hidden**: opening it from the tray only shows it. Closing the
  window hides it; the app stays in the tray.
- **Single instance**: launching the app again shows the running instance's window. With
  `--project <name>` (a registered project) it switches that window to the project instead, and on
  the first launch it opens the window on that project; this is how `cq app open` and
  `/quenching-specs board` open it.
- **`desktop.json`**: every release start records the app's executable (the AppImage path when
  `$APPIMAGE` is set) and version beside `projects.json`, so `cq app open` finds the installed app.
  Development builds write nothing. `cq app open --project <folder>` registers the repository,
  launches the app on it and exits 2 with `app-not-installed` when no app is found; the board flow
  then falls back to `cq portal serve --json --open` in the browser.
- **Start at login, per user, no admin**: `HKCU\…\Run` on Windows, `~/.config/autostart` on Linux.
  It is on by default. The choice is kept in `settings.json` in the app's config directory, and a
  login start keeps the window hidden. Development builds never register a login entry.
- **No-tray mode**: on Linux, when no tray host owns `org.kde.StatusNotifierWatcher` on the session
  bus (GNOME without the *AppIndicator and KStatusNotifierItem Support* extension), the app opens
  its window at once with that instruction. Closing the window then quits the app.

## Installing

Every quenching release tag attaches the app to its GitHub release, at the same version. Every
format installs per user, with no administrator rights:

| Format | File | Installs to | Updates |
| --- | --- | --- | --- |
| Windows installer (NSIS) | `quenching_<version>_x64-setup.exe` | `%LOCALAPPDATA%\quenching` | by itself |
| Windows portable zip | `quenching_<version>_x64-portable.zip` | any folder you unzip it into | by hand |
| Linux AppImage | `quenching_<version>_amd64.AppImage` | anywhere you keep it, executable | by itself |
| Debian/Ubuntu package | `quenching_<version>_amd64.deb` | `/usr/bin` (installing a `.deb` needs `sudo`) | through the package manager |

The NSIS installer asks for no elevation. When WebView2 is missing (Windows 10/11 already ship
it), the installer downloads the Evergreen bootstrapper and installs it per user. The portable
zip carries a `portable` file beside `quenching-desktop.exe`; that file keeps the copy from
updating itself.

The deploy's bootstrap installs the app for you: `.quenching/bootstrap/bootstrap.sh --write
--desktop` (`bootstrap.cmd` on Windows) downloads the installer of the deployed version, checks
it against the release's `SHA256SUMS`, and installs it per user. Without `--desktop` it only
mentions the app.

## Automatic updates

A release build checks `https://github.com/holetz/quenching/releases/latest/download/latest.json`
30 s after it starts and then every 6 h. It installs a newer version only where that needs no
administrator rights: the NSIS install, which runs the new installer in passive mode, and the
AppImage, which is replaced in place and then restarted. Packages are verified against the
minisign public key built into the app.

The key belongs to the maintainer. Generate it once with `npx tauri signer generate`, then put
the public key in the `QUENCHING_DESKTOP_UPDATER_PUBKEY` repository variable and the private key
(and its password) in the `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`
secrets. Without them the release workflow warns and builds the installers with no updater, and
those apps never check for updates.

Publishing is a third switch, off by default: the workflow's `publish` job runs only when the
`QUENCHING_DESKTOP_PUBLISH` repository variable is `true`. Without it a release tag still builds
and proves the app, and the files stay on the run as artifacts; set the variable to `true` when
the maintainer decides a tag should attach them to its release.

## The release workflow

`.github/workflows/desktop-release.yml` builds AppImage and `.deb` on Ubuntu 24.04, and the NSIS
installer and the portable zip on Windows. It then writes `SHA256SUMS` and, when the build signed
the updater packages, `latest.json` (`scripts/release_manifests.py`). A tag attaches everything to
its release when `QUENCHING_DESKTOP_PUBLISH` is `true`. A pull request that touches this directory or the workflow, or a manual dispatch,
builds without publishing; the files stay on the run as artifacts.

## Proving it without administrator rights

`scripts/prove-no-admin.ps1` installs the NSIS installer silently, checks that it landed in
`%LOCALAPPDATA%\quenching` with its uninstall entry under `HKCU` and none under `HKLM`, starts the
app, and uninstalls it. It then runs the portable zip from a plain folder:

```powershell
powershell -NoProfile -File integrations/quenching-desktop/scripts/prove-no-admin.ps1 `
  -Installer quenching_<version>_x64-setup.exe -Portable quenching_<version>_x64-portable.zip
```

The Windows job of the workflow runs it on every build. That runner is an administrator, so the
proof that counts is a run on a corporate machine without administrator rights. A non-zero exit
there names the blocked step, and it decides whether the installer needs Authenticode signing.
The installers are not signed today.

## The `cq` it runs

The app runs `QUENCHING_CQ` when that is set, else the first `cq` on `PATH` (`cq.exe`, then
`cq.cmd`, on Windows, started without a console). It starts
`cq portal serve --json --host 127.0.0.1` and reads the JSON that command prints once it is bound.
It then points the window at the `url`, which carries the one-use nonce. When the child exits,
the app starts it again after 1 s, doubling up to 60 s. A refusal such as `portal-no-projects`
shows on the app's local page until a start succeeds, so register a project first:

```bash
cq portal add <folder>
```

Inside the AppImage, the `AppRun` exports the bundle's `PYTHONHOME`, `PYTHONPATH`,
`LD_LIBRARY_PATH`, GTK and GStreamer paths, and puts the image first on `PATH`. The app keeps them
for itself, but never hands them to the `cq` (or `gdbus`) it starts. Each child gets the value the
`AppRun` saved, when it saved one (`APPIMAGE_ORIGINAL_<VAR>` or `<VAR>_ORIG`). Otherwise the entries
under `$APPDIR` are dropped, and the system `python3` behind `cq` starts as it would from a terminal.
The `.deb` and Windows builds have no `AppRun`, so nothing changes there.

Quitting the app stops the child, and so does SIGTERM, SIGINT or SIGHUP: the signal handler takes
the same path as the tray's Quit. If the app dies with no chance to clean up (SIGKILL, a crash),
the child still goes: on Linux it is spawned with `PR_SET_PDEATHSIG`, and on Windows it joins a
Job Object that kills it when the app's last handle closes.

## Building

Prerequisites: Rust 1.88 or newer. On Linux you also need the WebKitGTK 4.1, GTK 3 and
AppIndicator development packages (Debian/Ubuntu: `libwebkit2gtk-4.1-dev libgtk-3-dev
libayatana-appindicator3-dev librsvg2-dev`). On Windows you need WebView2, which ships with
Windows 10/11.

```bash
cargo build --manifest-path integrations/quenching-desktop/src-tauri/Cargo.toml
cargo test --manifest-path integrations/quenching-desktop/src-tauri/Cargo.toml
cargo clippy --manifest-path integrations/quenching-desktop/src-tauri/Cargo.toml --all-targets -- -D warnings
cargo fmt --manifest-path integrations/quenching-desktop/src-tauri/Cargo.toml --check
```

The installers are built by the Tauri CLI, pinned in `package.json`:

```bash
npm --prefix integrations/quenching-desktop ci --ignore-scripts
cd integrations/quenching-desktop/src-tauri && npx --no-install tauri build --bundles appimage,deb
```

`--check-service` starts the child once, prints what `cq` printed and exits: 0 with a URL, 1 on
a refusal, 2 when no `cq` was found. It proves that the shell finds the `cq` and can talk to it,
without opening a window:

```bash
cargo run --manifest-path integrations/quenching-desktop/src-tauri/Cargo.toml -- --check-service
```

The icons are generated by `src-tauri/icons/make_icons.py`, using the standard library only.

## Scope

Rust and Node are confined to this directory
([ADR 0026](../../docs/decisions/0026-quenching-desktop-rust-tauri.md)). The `cq` core and the
repository gate stay standard-library Python, and `scripts/verify_repo.sh` does not build this
crate.
