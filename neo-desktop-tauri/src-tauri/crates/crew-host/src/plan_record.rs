//! Gravação do plano entregue pelo Planejador (P4 de pln_20261216_wqba, D10; P6).
//!
//! O Core só pede esta operação com uma autorização derivada: a ação explícita do dono ou a gravação pedida na
//! mensagem que abriu o trabalho. O host confere a autorização de novo antes do efeito (ação, conteúdo, destinos,
//! validade e uso único), escreve o `.md` dentro da raiz Git cadastrada para a sala, sem seguir links e sem
//! sobrescrever um arquivo alterado fora da Oficina, e registra o mesmo conteúdo no Zion pelo token de escrita da
//! sala. O Core confere os dois hashes devolvidos.

use crate::paths::{known_domain, Config, Repo};
use crate::zion::Zion;
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::fs;
use std::io::Write;
use std::os::unix::fs::OpenOptionsExt;
use std::os::unix::fs::DirBuilderExt;
use std::path::{Component, Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};
use uuid::Uuid;

const MAX_CONTENT: usize = 200_000;
const MAX_DEPTH: usize = 6;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct PlanRecord {
    pub protocol: u8,
    pub record_id: Uuid,
    pub domain: String,
    pub repo: Option<Repo>,
    pub path: Option<String>,
    pub content: String,
    pub sha256: String,
    pub previous_sha256: Option<String>,
    pub zion: Option<ZionPlan>,
    pub grant: Grant,
}

/// Autorização derivada que o Core concedeu para esta gravação (P6). Só vale para o conteúdo e os destinos exatos,
/// até `expires_at`, e uma vez: repetir o mesmo conteúdo depois de perder a confirmação é idempotente.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Grant {
    pub id: Uuid,
    pub action: String,
    pub targets: Vec<String>,
    pub sha256: String,
    pub expires_at: i64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct ZionPlan {
    pub title: String,
    pub plan: Option<String>,
}

fn digest(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

/// Caminho relativo do plano: só pastas e nomes simples, sem ponto inicial, terminando em `.md`.
fn relative(path: &str) -> Result<PathBuf, String> {
    let candidate = Path::new(path);
    let mut parts = 0;
    for component in candidate.components() {
        let Component::Normal(name) = component else {
            return Err("Caminho do plano inválido".into());
        };
        let name = name.to_str().ok_or("Caminho do plano inválido")?;
        if name.is_empty()
            || name.starts_with('.')
            || !name
                .bytes()
                .all(|ch| ch.is_ascii_alphanumeric() || matches!(ch, b'.' | b'_' | b'-'))
        {
            return Err("Caminho do plano inválido".into());
        }
        parts += 1;
    }
    if parts == 0 || parts > MAX_DEPTH || candidate.extension().and_then(|ext| ext.to_str()) != Some("md") {
        return Err("O plano precisa de um caminho .md dentro do repositório".into());
    }
    Ok(candidate.to_path_buf())
}

/// Escreve o plano sob `root` sem atravessar links. Mesmo conteúdo é idempotente; conteúdo diferente só substitui
/// o arquivo que a Oficina gravou antes (`previous`).
pub(super) fn write_plan(
    root: &Path,
    path: &str,
    content: &str,
    previous: Option<&str>,
    record: Uuid,
) -> Result<Value, String> {
    let relative = relative(path)?;
    let mut current = root.to_path_buf();
    let parent = relative.parent().unwrap_or(Path::new(""));
    for component in parent.components() {
        current.push(component);
        match fs::symlink_metadata(&current) {
            Ok(meta) if meta.file_type().is_symlink() || !meta.is_dir() => {
                return Err("A pasta do plano não pode ser link nem arquivo".into());
            }
            Ok(_) => (),
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                fs::create_dir(&current).map_err(|_| "Pasta do plano indisponível")?;
            }
            Err(_) => return Err("Pasta do plano indisponível".into()),
        }
    }
    if current.canonicalize().map_err(|_| "Pasta do plano indisponível")? != current {
        return Err("A pasta do plano saiu da raiz do repositório".into());
    }
    let target = root.join(&relative);
    let expected = digest(content.as_bytes());
    match fs::symlink_metadata(&target) {
        Ok(meta) if meta.file_type().is_symlink() || !meta.is_file() => {
            return Err("O plano não pode substituir um link ou uma pasta".into());
        }
        Ok(_) => {
            let existing = digest(&fs::read(&target).map_err(|_| "Plano existente ilegível")?);
            if existing == expected {
                return Ok(json!({"path": path, "sha256": existing}));
            }
            if previous != Some(existing.as_str()) {
                return Err("O arquivo do plano mudou fora da Oficina; confira antes de gravar".into());
            }
        }
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => (),
        Err(_) => return Err("Plano existente ilegível".into()),
    }
    let name = target.file_name().and_then(|name| name.to_str()).ok_or("Caminho do plano inválido")?;
    let temporary = current.join(format!(".{name}.{record}.tmp"));
    let mut file = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o644)
        .open(&temporary)
        .map_err(|_| "Não consegui preparar o arquivo do plano")?;
    let written = file
        .write_all(content.as_bytes())
        .and_then(|_| file.sync_all())
        .and_then(|_| fs::rename(&temporary, &target));
    if written.is_err() {
        let _ = fs::remove_file(&temporary);
        return Err("Não consegui gravar o arquivo do plano".into());
    }
    let stored = digest(&fs::read(&target).map_err(|_| "Plano gravado ilegível")?);
    Ok(json!({"path": path, "sha256": stored}))
}

/// Confere a autorização contra o pedido e a consome uma vez. O registro fica no diário privado do host.
pub(super) fn check_grant(journal: &Path, request: &PlanRecord, now: i64) -> Result<(), String> {
    let grant = &request.grant;
    let mut expected: Vec<String> = request.repo.iter().map(|repo| repo.name.clone()).collect();
    if request.zion.is_some() {
        expected.push("zion".into());
    }
    let mut targets = grant.targets.clone();
    targets.sort();
    expected.sort();
    if grant.action != "gravar_plano" || grant.sha256 != request.sha256 || targets != expected || expected.is_empty() {
        return Err("A autorização não cobre esta gravação".into());
    }
    if grant.expires_at <= now {
        return Err("A autorização da gravação venceu".into());
    }
    let folder = journal.join("grants");
    match fs::symlink_metadata(&folder) {
        Ok(meta) if meta.file_type().is_symlink() || !meta.is_dir() => {
            return Err("Diário de autorizações inválido".into());
        }
        Ok(_) => (),
        Err(_) => fs::DirBuilder::new()
            .mode(0o700)
            .create(&folder)
            .map_err(|_| "Diário de autorizações indisponível")?,
    }
    let path = folder.join(grant.id.to_string());
    match fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&path) {
        Ok(mut file) => file
            .write_all(grant.sha256.as_bytes())
            .and_then(|_| file.sync_all())
            .map_err(|_| "Não consegui registrar o uso da autorização".into()),
        Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {
            // Reenvio depois de perder a confirmação: só o mesmo conteúdo passa de novo.
            if fs::read_to_string(&path).map_err(|_| "Diário de autorizações ilegível")? == grant.sha256 {
                Ok(())
            } else {
                Err("Esta autorização já foi usada para outro conteúdo".into())
            }
        }
        Err(_) => Err("Diário de autorizações indisponível".into()),
    }
}

pub(super) async fn record(root: &Path, request: PlanRecord) -> Result<Value, String> {
    if request.content.is_empty()
        || request.content.len() > MAX_CONTENT
        || digest(request.content.as_bytes()) != request.sha256
        || !known_domain(&request.domain)
    {
        return Err("Gravação do plano incompatível".into());
    }
    let cfg = Config::load(root)?;
    let zion = if let Some(plan) = &request.zion {
        let token = cfg.token(root, &request.domain, false)?;
        Some((plan, Zion::plan_writer(&cfg.zion_url, token, &request.domain).await?))
    } else {
        None
    };
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| "Relógio do Mac inválido")?
        .as_secs() as i64;
    check_grant(root, &request, now)?;
    let mut result = json!({"file": null, "zion": null});
    if let Some(repo) = &request.repo {
        let path = request.path.as_deref().ok_or("Informe o caminho do plano")?;
        if repo.domain != request.domain || !cfg.repos.contains(repo) || !repo.path.is_absolute() {
            return Err("Repositório não consta no cadastro local da sala".into());
        }
        let canonical = repo.path.canonicalize().map_err(|_| "Repositório indisponível")?;
        if canonical != repo.path {
            return Err("A raiz Git precisa corresponder exatamente ao cadastro local".into());
        }
        result["file"] = write_plan(
            &canonical,
            path,
            &request.content,
            request.previous_sha256.as_deref(),
            request.record_id,
        )?;
    }
    if let Some((plan, mut zion)) = zion {
        let saved = zion
            .tool(
                "office_plan_save",
                json!({"content": request.content, "title": plan.title, "plan": plan.plan}),
            )
            .await?;
        result["zion"] = json!({
            "plan": saved["plan"], "status": saved["status"], "source_sha256": saved["source_sha256"],
        });
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Fixture(PathBuf);
    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn fixture() -> Result<Fixture, String> {
        let root = std::env::temp_dir().join(Uuid::new_v4().to_string());
        fs::create_dir(&root).map_err(|error| error.to_string())?;
        Ok(Fixture(root.canonicalize().map_err(|error| error.to_string())?))
    }

    #[test]
    fn writes_once_and_refuses_outside_changes() -> Result<(), String> {
        let root = fixture()?;
        let path = "docs/oficina-planos/plano.md";
        let first = write_plan(&root.0, path, "# Plano\n", None, Uuid::new_v4())?;
        assert_eq!(first["sha256"], digest(b"# Plano\n"));
        let again = write_plan(&root.0, path, "# Plano\n", None, Uuid::new_v4())?;
        assert_eq!(again, first);
        assert!(write_plan(&root.0, path, "# Outro\n", None, Uuid::new_v4()).is_err());
        let previous = digest(b"# Plano\n");
        let revised = write_plan(&root.0, path, "# Outro\n", Some(&previous), Uuid::new_v4())?;
        assert_eq!(revised["sha256"], digest(b"# Outro\n"));
        fs::write(root.0.join(path), "editado à mão").map_err(|error| error.to_string())?;
        assert!(write_plan(&root.0, path, "# Terceiro\n", Some(&previous), Uuid::new_v4()).is_err());
        Ok(())
    }

    fn request(grant: Grant, repo: bool, zion: bool) -> PlanRecord {
        PlanRecord {
            protocol: 1,
            record_id: Uuid::new_v4(),
            domain: "neo".into(),
            repo: repo.then(|| Repo {
                name: "neo".into(),
                path: PathBuf::from("/tmp/neo"),
                domain: "neo".into(),
            }),
            path: None,
            content: "# Plano\n".into(),
            sha256: digest(b"# Plano\n"),
            previous_sha256: None,
            zion: zion.then(|| ZionPlan { title: "Plano".into(), plan: None }),
            grant,
        }
    }

    fn grant(targets: &[&str], sha: &str, expires_at: i64) -> Grant {
        Grant {
            id: Uuid::new_v4(),
            action: "gravar_plano".into(),
            targets: targets.iter().map(|item| item.to_string()).collect(),
            sha256: sha.into(),
            expires_at,
        }
    }

    #[test]
    fn grant_covers_exact_content_targets_and_is_used_once() -> Result<(), String> {
        let journal = fixture()?;
        let sha = digest(b"# Plano\n");
        let valid = request(grant(&["zion", "neo"], &sha, 200), true, true);
        check_grant(&journal.0, &valid, 100)?;
        // Reenvio do mesmo conteúdo depois de perder a confirmação: idempotente.
        check_grant(&journal.0, &valid, 100)?;
        let mut reused = request(grant(&["neo", "zion"], &sha, 200), true, true);
        reused.grant.id = valid.grant.id;
        reused.content = "# Outro\n".into();
        reused.sha256 = digest(b"# Outro\n");
        reused.grant.sha256 = reused.sha256.clone();
        assert!(check_grant(&journal.0, &reused, 100).is_err(), "uso único por conteúdo");
        assert!(check_grant(&journal.0, &request(grant(&["neo", "zion"], &sha, 100), true, true), 100).is_err());
        assert!(check_grant(&journal.0, &request(grant(&["neo"], &sha, 200), true, true), 100).is_err());
        assert!(check_grant(&journal.0, &request(grant(&["neo", "zion"], &"0".repeat(64), 200), true, true), 100)
            .is_err());
        let mut other = request(grant(&["neo"], &sha, 200), true, false);
        other.grant.action = "escrever".into();
        assert!(check_grant(&journal.0, &other, 100).is_err());
        check_grant(&journal.0, &request(grant(&["neo"], &sha, 200), true, false), 100)?;
        Ok(())
    }

    #[test]
    fn refuses_escapes_links_and_hidden_paths() -> Result<(), String> {
        let root = fixture()?;
        for path in ["../fora.md", "/tmp/abs.md", ".git/plano.md", "docs/.oculto/p.md", "docs/plano.txt", ""] {
            assert!(write_plan(&root.0, path, "x", None, Uuid::new_v4()).is_err(), "{path}");
        }
        let outside = fixture()?;
        std::os::unix::fs::symlink(&outside.0, root.0.join("docs")).map_err(|error| error.to_string())?;
        assert!(write_plan(&root.0, "docs/plano.md", "x", None, Uuid::new_v4()).is_err());
        assert!(fs::read_dir(&outside.0).map_err(|error| error.to_string())?.next().is_none());
        Ok(())
    }
}
