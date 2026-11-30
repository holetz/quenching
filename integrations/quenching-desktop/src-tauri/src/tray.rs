//! The tray icon and its menu: open the window, start at login, quit.
//!
//! On Windows a left click opens the window and a right click the menu; on Linux (AppIndicator) a
//! click only opens the menu, so its first item opens the window.

use tauri::menu::{CheckMenuItem, Menu, MenuEvent, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, Wry};

use crate::i18n::Texts;

const TRAY_ID: &str = "quenching";
const MENU_OPEN: &str = "open";
const MENU_AUTOSTART: &str = "autostart";
const MENU_QUIT: &str = "quit";

/// The start-at-login check item, kept so a toggle can show the state it reached.
struct AutostartItem(CheckMenuItem<Wry>);

/// Creates the tray icon and its menu.
pub fn build(app: &AppHandle, texts: Texts, autostart: bool) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, MENU_OPEN, texts.open, true, None::<&str>)?;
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
    let menu = Menu::with_items(app, &[&open, &start, &separator, &quit])?;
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
    Ok(())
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
        _ => {}
    }
}
