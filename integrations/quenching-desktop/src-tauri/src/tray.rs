//! The tray icon and its menu: open the window, recent projects, start at login, quit.
//!
//! On Windows a left click opens the window and a right click the menu; on Linux (AppIndicator) a
//! click only opens the menu, so its first item opens the window.

use std::sync::Mutex;

use tauri::menu::{CheckMenuItem, Menu, MenuEvent, MenuItem, PredefinedMenuItem, Submenu};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, Wry};

use crate::i18n::Texts;
use crate::recents;

const TRAY_ID: &str = "quenching";
const MENU_OPEN: &str = "open";
const MENU_AUTOSTART: &str = "autostart";
const MENU_QUIT: &str = "quit";
const MENU_RECENTS: &str = "recents";
const MENU_NO_RECENTS: &str = "no-recents";

/// The start-at-login check item, kept so a toggle can show the state it reached.
struct AutostartItem(CheckMenuItem<Wry>);

/// The recent-projects submenu and what it shows now. `names` is `None` until the first fill, so an
/// empty list still gets its placeholder item.
struct RecentsMenu {
    submenu: Submenu<Wry>,
    texts: Texts,
    shown: Mutex<Shown>,
}

#[derive(Default)]
struct Shown {
    names: Option<Vec<String>>,
    items: Vec<MenuItem<Wry>>,
}

/// Creates the tray icon and its menu.
pub fn build(app: &AppHandle, texts: Texts, autostart: bool) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, MENU_OPEN, texts.open, true, None::<&str>)?;
    let submenu = Submenu::with_id(app, MENU_RECENTS, texts.recents, true)?;
    let start = CheckMenuItem::with_id(
        app,
        MENU_AUTOSTART,
        texts.autostart,
        true,
        autostart,
        None::<&str>,
    )?;
    let quit = MenuItem::with_id(app, MENU_QUIT, texts.quit, true, None::<&str>)?;
    let separator = PredefinedMenuItem::separator(app)?;
    let menu = Menu::with_items(app, &[&open, &submenu, &start, &separator, &quit])?;
    let mut builder = TrayIconBuilder::with_id(TRAY_ID)
        .tooltip(crate::APP_NAME)
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(on_menu_event)
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                crate::show_window(tray.app_handle());
            }
        });
    if let Some(icon) = app.default_window_icon() {
        builder = builder.icon(icon.clone());
    }
    builder.build(app)?;
    app.manage(AutostartItem(start));
    app.manage(RecentsMenu {
        submenu,
        texts,
        shown: Mutex::new(Shown::default()),
    });
    set_recents(
        app,
        recents::config_dir()
            .map(|dir| recents::read(&dir))
            .unwrap_or_default(),
    );
    Ok(())
}

/// Lists `names` in the submenu. Nothing happens when the list is what is already shown: the
/// AppIndicator closes an open menu on every change, so an unchanged list must not touch it.
/// Call on the main thread.
pub fn set_recents(app: &AppHandle, names: Vec<String>) {
    let Some(menu) = app.try_state::<RecentsMenu>() else {
        return;
    };
    let Ok(mut shown) = menu.shown.lock() else {
        return;
    };
    if shown.names.as_ref() == Some(&names) {
        return;
    }
    for item in shown.items.drain(..) {
        let _ = menu.submenu.remove(&item);
    }
    let mut items = Vec::new();
    if names.is_empty() {
        if let Ok(item) = MenuItem::with_id(
            app,
            MENU_NO_RECENTS,
            menu.texts.no_recents,
            false,
            None::<&str>,
        ) {
            items.push(item);
        }
    }
    for name in &names {
        if let Ok(item) = MenuItem::with_id(app, recents::menu_id(name), name, true, None::<&str>) {
            items.push(item);
        }
    }
    for item in &items {
        let _ = menu.submenu.append(item);
    }
    shown.items = items;
    shown.names = Some(names);
}

fn on_menu_event(app: &AppHandle, event: MenuEvent) {
    match event.id().as_ref() {
        MENU_OPEN => crate::show_window(app),
        MENU_AUTOSTART => {
            let wanted = !crate::autostart_wanted(app);
            crate::set_autostart(app, wanted);
            if let Some(item) = app.try_state::<AutostartItem>() {
                let _ = item.0.set_checked(crate::autostart_wanted(app));
            }
        }
        MENU_QUIT => app.exit(0),
        id => {
            if let Some(name) = recents::name_from_menu_id(id) {
                crate::open_project(app, name);
            }
        }
    }
}
