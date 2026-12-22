//! Tema da ilha da notch (NeoNotchHost): cyberpunk | zen | minimal.
//!
//! Preferência local do aparelho, gravada em disco como a do microfone
//! (`audio_route.rs`): quem desenha a ilha é o processo Swift, que não lê o
//! localStorage do webview. O Rust lê daqui e manda `{"type":"island_theme"}`
//! ao notch quando ele sobe e a cada troca no painel.
//!
//! Cyberpunk é o padrão (a ilha que já existia). Zen e Minimal seguem o
//! "modelo A" do protótipo de música: a faixa tocando fica acoplada numa barra
//! na base da ilha expandida.

/// Os temas que a ilha sabe desenhar. O primeiro é o padrão.
pub const THEMES: [&str; 3] = ["cyberpunk", "zen", "minimal"];

fn preference_path() -> std::path::PathBuf {
    dirs::config_dir()
        .unwrap_or_else(|| std::path::PathBuf::from("."))
        .join(crate::profile::STORAGE_DIR)
        .join("island-theme.json")
}

/// Só aceita um tema conhecido; qualquer outra coisa vira `None`.
pub fn normalize(raw: &str) -> Option<&'static str> {
    let raw = raw.trim().to_ascii_lowercase();
    THEMES.iter().copied().find(|t| *t == raw)
}

/// Tema escolhido (o padrão quando não há arquivo ou ele está corrompido).
pub fn current() -> &'static str {
    std::fs::read_to_string(preference_path())
        .ok()
        .and_then(|raw| serde_json::from_str::<serde_json::Value>(&raw).ok())
        .and_then(|v| v.get("theme").and_then(|t| t.as_str()).and_then(normalize))
        .unwrap_or(THEMES[0])
}

/// Grava a escolha. Tema desconhecido é recusado (não grava lixo que o Swift
/// teria de adivinhar).
pub fn set(theme: &str) -> Result<&'static str, String> {
    let theme = normalize(theme).ok_or_else(|| format!("tema da ilha desconhecido: {theme}"))?;
    let path = preference_path();
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    std::fs::write(&path, serde_json::json!({ "theme": theme }).to_string())
        .map_err(|e| e.to_string())?;
    Ok(theme)
}

#[cfg(test)]
mod tests {
    use super::normalize;

    #[test]
    fn so_aceita_tema_conhecido() {
        assert_eq!(normalize("zen"), Some("zen"));
        assert_eq!(normalize(" Minimal "), Some("minimal"));
        assert_eq!(normalize("cyberpunk"), Some("cyberpunk"));
        assert_eq!(normalize("aurora"), None);
        assert_eq!(normalize(""), None);
    }
}
