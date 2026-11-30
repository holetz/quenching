//! Tray labels: Brazilian Portuguese when the system locale is Portuguese, else English.

use serde::Serialize;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
pub struct Texts {
    pub lang: &'static str,
    pub open: &'static str,
    pub recents: &'static str,
    pub no_recents: &'static str,
    pub autostart: &'static str,
    pub quit: &'static str,
}

const PT: Texts = Texts {
    lang: "pt-BR",
    open: "Abrir quenching",
    recents: "Projetos recentes",
    no_recents: "Nenhum projeto registrado",
    autostart: "Iniciar com o sistema",
    quit: "Sair",
};

const EN: Texts = Texts {
    lang: "en",
    open: "Open quenching",
    recents: "Recent projects",
    no_recents: "No project registered",
    autostart: "Start at login",
    quit: "Quit",
};

/// The texts for a POSIX locale value such as `pt_BR.UTF-8`.
pub fn for_locale(locale: Option<&str>) -> Texts {
    match locale {
        Some(value) if value.to_ascii_lowercase().starts_with("pt") => PT,
        _ => EN,
    }
}

/// The texts for this process, from `LC_ALL`, `LC_MESSAGES` or `LANG`, the first that is set.
pub fn current() -> Texts {
    let locale = ["LC_ALL", "LC_MESSAGES", "LANG"]
        .iter()
        .find_map(|key| std::env::var(key).ok().filter(|v| !v.is_empty()));
    for_locale(locale.as_deref())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn portuguese_locale_picks_portuguese() {
        assert_eq!(for_locale(Some("pt_BR.UTF-8")).open, "Abrir quenching");
        assert_eq!(for_locale(Some("PT")).quit, "Sair");
    }

    #[test]
    fn the_recent_projects_submenu_is_translated() {
        assert_eq!(for_locale(Some("pt_BR")).recents, "Projetos recentes");
        assert_eq!(for_locale(Some("en_US")).recents, "Recent projects");
        assert_ne!(
            for_locale(Some("pt")).no_recents,
            for_locale(None).no_recents
        );
    }

    #[test]
    fn anything_else_is_english() {
        assert_eq!(for_locale(Some("en_US.UTF-8")).open, "Open quenching");
        assert_eq!(for_locale(Some("C")).lang, "en");
        assert_eq!(for_locale(None).autostart, "Start at login");
    }
}
