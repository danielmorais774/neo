use super::*;

pub(super) const VERSION: &str = "zion-read-4";
pub(super) const ZION_SKILL: &str = include_str!("zion-skill.md");
const CLAUDE_PLUGIN: &str = r#"{"name":"neo-zion","version":"1.2.0"}"#;
pub(super) const CLAUDE_SKILL: &str = "neo-zion:zion";
pub(super) const ZION_TOOLS: [&str; 3] = ["domain_list", "memory_search", "record_get"];
const CATALOG_PLUGIN: &str = "neo-catalog";
const CATALOG_LIMIT: usize = 8;
pub(super) const CATALOG_BODY_LIMIT: usize = 64 * 1024;

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct CatalogSkill {
    name: String,
    description: String,
    body: String,
}

pub(super) fn valid_catalog(items: &[CatalogSkill]) -> bool {
    let mut names = std::collections::HashSet::new();
    items.len() <= CATALOG_LIMIT && items.iter().all(|item| {
        let name = item.name.as_str();
        name.len() <= 64 && name != "zion" && names.insert(name)
            && name.split('-').all(|word| !word.is_empty()
                && word.bytes().all(|byte| byte.is_ascii_lowercase() || byte.is_ascii_digit()))
            && !item.description.trim().is_empty() && item.description.chars().count() <= 1024
            && !item.description.chars().any(char::is_control)
            && !item.body.trim().is_empty() && item.body.len() <= CATALOG_BODY_LIMIT
            && !item.body.contains('\0')
    })
}

pub(super) struct CatalogProfile {
    directory: delegation::Snapshot,
    pub allowed: Vec<String>,
}

impl CatalogProfile {
    pub fn path(&self) -> &Path {
        &self.directory.0
    }

    pub fn create(
        host: &Path, items: &[CatalogSkill], claude: bool, zion: bool,
    ) -> Result<Option<Self>, String> {
        if items.is_empty() {
            return Ok(None);
        }
        if !valid_catalog(items) {
            return Err("O catálogo do bot contém uma skill inválida".into());
        }
        let managed = directory(host, "skills")?;
        let path = directory(&managed, &format!("catalog-{}", Uuid::new_v4()))?;
        let mut profile = Self { directory: delegation::Snapshot(path), allowed: Vec::new() };
        let parent = if claude {
            let metadata = directory(profile.path(), ".claude-plugin")?;
            let plugin = json!({"name": CATALOG_PLUGIN, "version": "1.0.0"});
            write_private(&metadata.join("plugin.json"), plugin.to_string().as_bytes())?;
            profile.path().to_path_buf()
        } else {
            let agents = directory(profile.path(), ".agents")?;
            if zion {
                install_skill(&agents)?;
            }
            agents
        };
        let skills = directory(&parent, "skills")?;
        for item in items {
            let path = directory(&skills, &item.name)?.join("SKILL.md");
            // Build fresh frontmatter. Only the name, description and Markdown instructions travel from the catalog.
            let contents = format!(
                "---\nname: {}\ndescription: {}\n---\n\n{}\n",
                json!(item.name), json!(item.description), item.body,
            );
            write_private(&path, contents.as_bytes())?;
            if claude {
                profile.allowed.push(format!("{CATALOG_PLUGIN}:{}", item.name));
            }
        }
        if claude {
            write_private(&profile.path().join("allowed-skills"), profile.allowed.join("\n").as_bytes())?;
        }
        Ok(Some(profile))
    }
}

fn directory(parent: &Path, name: &str) -> Result<PathBuf, String> {
    let path = parent.join(name);
    match DirBuilder::new().mode(0o700).create(&path) {
        Ok(()) => {}
        Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {}
        Err(_) => return Err("Não foi possível preparar as skills da Oficina".into()),
    }
    if paths::private_dir(&path)? != path {
        return Err("O diretório de skills da Oficina foi redirecionado".into());
    }
    Ok(path)
}

fn install(path: &Path, contents: &str) -> Result<(), String> {
    if path.symlink_metadata().is_err_and(|error| error.kind() == std::io::ErrorKind::NotFound) {
        let staged = path.with_extension(Uuid::new_v4().to_string());
        let result = write_private(&staged, contents.as_bytes()).and_then(|()| {
            match fs::hard_link(&staged, path) {
                Ok(()) => Ok(()),
                Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => Ok(()),
                Err(_) => Err("Não foi possível instalar a skill do Zion".into()),
            }
        });
        let _ = fs::remove_file(staged);
        result?;
    }
    if paths::private_file(path)? != contents {
        return Err("O pacote da skill do Zion não corresponde ao perfil da Oficina".into());
    }
    Ok(())
}

pub(super) fn claude(host: &Path) -> Result<PathBuf, String> {
    let managed = directory(host, "skills")?;
    let plugin = directory(&managed, VERSION)?;
    let metadata = directory(&plugin, ".claude-plugin")?;
    install(&metadata.join("plugin.json"), CLAUDE_PLUGIN)?;
    install_skill(&plugin)?;
    Ok(plugin)
}

pub(super) fn codex_home(host: &Path) -> Result<PathBuf, String> {
    let managed = directory(host, "skills")?;
    let home = directory(&managed, &format!("codex-{VERSION}"))?;
    let agents = directory(&home, ".agents")?;
    install_skill(&agents)?;
    Ok(home)
}

pub(super) fn install_skill(profile: &Path) -> Result<(), String> {
    let skills = directory(profile, "skills")?;
    let skill = directory(&skills, "zion")?;
    install(&skill.join("SKILL.md"), ZION_SKILL)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn installs_the_same_skill_in_the_two_isolated_layouts() -> Result<(), String> {
        let parent = std::env::temp_dir().canonicalize().map_err(|error| error.to_string())?;
        let root = directory(&parent, &format!("neo-panel-skills-{}", Uuid::new_v4()))?;
        let _cleanup = delegation::Snapshot(root.clone());
        let plugin = claude(&root)?;
        let codex = codex_home(&root)?;
        assert_eq!(codex_home(&root)?, codex);
        assert_eq!(paths::private_file(&plugin.join("skills/zion/SKILL.md"))?, ZION_SKILL);
        assert_eq!(paths::private_file(&codex.join(".agents/skills/zion/SKILL.md"))?, ZION_SKILL);
        assert_eq!(paths::private_file(&plugin.join(".claude-plugin/plugin.json"))?, CLAUDE_PLUGIN);
        Ok(())
    }

    #[test]
    fn renders_catalog_markdown_for_each_adapter_and_cleans_up() -> Result<(), String> {
        let parent = std::env::temp_dir().canonicalize().map_err(|error| error.to_string())?;
        let root = directory(&parent, &format!("neo-catalog-test-{}", Uuid::new_v4()))?;
        let _cleanup = delegation::Snapshot(root.clone());
        let mut catalog = [CatalogSkill {
            name: "review-outline".into(),
            description: "Review an outline: check each section.".into(),
            body: "Check the outline.".into(),
        }];
        let claude = CatalogProfile::create(&root, &catalog, true, false)?.unwrap();
        let codex = CatalogProfile::create(&root, &catalog, false, true)?.unwrap();
        let relative = "skills/review-outline/SKILL.md";
        let markdown = paths::private_file(&claude.path().join(relative))?;
        assert_eq!(markdown, paths::private_file(&codex.path().join(".agents").join(relative))?);
        assert_eq!(claude.allowed, ["neo-catalog:review-outline"]);
        assert!(markdown.ends_with("\n\nCheck the outline.\n"));
        assert_eq!(paths::private_file(&codex.path().join(".agents/skills/zion/SKILL.md"))?, ZION_SKILL);
        assert!(!claude.path().join("skills/zion").exists());
        let plugin_path = claude.path().to_owned();
        drop(claude);
        assert!(!plugin_path.exists());
        catalog[0].body = "a".repeat(36 * 1024);
        assert!(valid_catalog(&catalog));
        catalog[0].body = "a".repeat(CATALOG_BODY_LIMIT + 1);
        assert!(!valid_catalog(&catalog));
        catalog[0].body = "Check the outline.".into();
        catalog[0].name = "../outside".into();
        assert!(CatalogProfile::create(&root, &catalog, true, false).is_err());
        Ok(())
    }
}
