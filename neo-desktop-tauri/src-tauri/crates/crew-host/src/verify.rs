use crate::{create_dir, paths, write_private};
use serde_json::Value;
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::Stdio;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;
use tokio::io::{self, AsyncReadExt};
use tokio::process::{ChildStderr, Command};
use tokio::time::{sleep, timeout, Instant};

const COMMAND_LINE_TOOLS: &str = "/Library/Developer/CommandLineTools";
const STDERR_BYTES: u64 = 16_384;

pub enum SuiteResult {
    Passed(Vec<String>),
    Failed { command: usize, exit_code: i32, stderr: String, toolchain_unavailable: bool },
}

async fn capture_stderr(mut stderr: ChildStderr) -> Vec<u8> {
    let mut bytes = Vec::new();
    let _ = (&mut stderr).take(STDERR_BYTES).read_to_end(&mut bytes).await;
    // Drene o restante enquanto o comando roda para não bloquear o processo no pipe.
    let _ = io::copy(&mut stderr, &mut io::sink()).await;
    bytes
}

pub async fn run(
    work: &Path,
    head: &str,
    journal: &Path,
    commands: &Value,
    stop: &AtomicBool,
) -> Result<Vec<String>, String> {
    match run_suite(work, head, journal, commands, stop).await? {
        SuiteResult::Passed(evidence) => Ok(evidence),
        SuiteResult::Failed { command, exit_code, stderr, .. } => {
            let detail = if stderr.is_empty() { String::new() } else { format!(": {stderr}") };
            Err(format!("O comando de verificação {command} falhou (saída {exit_code}){detail}"))
        }
    }
}

pub async fn run_suite(
    work: &Path,
    head: &str,
    journal: &Path,
    commands: &Value,
    stop: &AtomicBool,
) -> Result<SuiteResult, String> {
    run_at(journal, commands, stop, |snapshot| paths::export_commit(work, head, snapshot)).await
}

pub async fn run_at(
    journal: &Path,
    commands: &Value,
    stop: &AtomicBool,
    export: impl FnOnce(&Path) -> Result<(), String>,
) -> Result<SuiteResult, String> {
    let commands = commands
        .as_array()
        .filter(|items| !items.is_empty() && items.len() <= 20)
        .ok_or("O checkpoint precisa indicar de 1 a 20 comandos de verificação")?;
    let verify = journal.join("verify");
    create_dir(&verify)?;
    let policy = verify.join("sandbox.sb");
    let snapshot = verify.join("snapshot");
    create_dir(&snapshot)?;
    export(&snapshot)?;
    write_private(
        &policy,
        br#"(version 1)
(deny default)
(allow process-fork)
(allow process-exec)
(allow signal (target same-sandbox))
(allow sysctl-read)
(allow file-read-data (literal "/"))
(allow file-read-metadata (literal "/") (literal "/Library") (literal "/Library/Developer"))
(allow file-read* (subpath (param "WORK")) (subpath "/System") (subpath "/usr")
    (subpath "/bin") (subpath "/Library/Developer/CommandLineTools")
    (subpath "/private/var/db/dyld") (literal "/dev/null") (literal "/dev/urandom")
    (literal "/private/etc/localtime"))
(allow file-write* (subpath (param "WORK")) (literal "/dev/null"))
"#,
    )?;
    let limit = Instant::now() + Duration::from_secs(300);
    let mut evidence = Vec::new();
    for (i, item) in commands.iter().enumerate() {
        let cmd = item
            .as_str()
            .filter(|line| {
                !line.trim().is_empty() && line.len() <= 950 && !line.contains(['\0', '\n', '\r'])
            })
            .ok_or("Comando de verificação inválido")?;
        let mut process = std::process::Command::new("/usr/bin/sandbox-exec");
        process
            .arg("-D")
            .arg(format!("WORK={}", snapshot.display()))
            .arg("-f")
            .arg(&policy)
            .args(["/bin/sh", "-ec", cmd])
            .env_clear()
            .env("HOME", &snapshot)
            .env("TMPDIR", &snapshot)
            .env("PATH", "/usr/bin:/bin")
            .current_dir(&snapshot)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::piped())
            .process_group(0);
        // Os shims em /usr/bin podem procurar o Xcode ativo fora do sandbox.
        // A instalação das Command Line Tools já é legível pela política acima.
        if Path::new(COMMAND_LINE_TOOLS).join("usr/bin/python3").is_file() {
            process.env("DEVELOPER_DIR", COMMAND_LINE_TOOLS);
        }
        let mut child = Command::from(process)
            .kill_on_drop(true)
            .spawn()
            .map_err(|_| "O executor confinado do Mac não iniciou")?;
        let group = child.id().ok_or("Processo de verificação indisponível")? as i32;
        let mut stderr_task = tokio::spawn(capture_stderr(
            child.stderr.take().ok_or("Saída de diagnóstico indisponível")?,
        ));
        let status = loop {
            if stop.load(Ordering::Acquire) || Instant::now() >= limit {
                break None;
            }
            match child.try_wait() {
                Ok(Some(status)) => break status.code(),
                Ok(None) => {}
                Err(_) => break None,
            }
            sleep(Duration::from_millis(100)).await;
        };
        // A árvore inteira fica no grupo do comando, inclusive processos em segundo plano.
        unsafe { libc::kill(-group, libc::SIGKILL) };
        let _ = child.wait().await;
        let bytes = match timeout(Duration::from_secs(1), &mut stderr_task).await {
            Ok(output) => output.unwrap_or_default(),
            Err(_) => {
                stderr_task.abort();
                Vec::new()
            }
        };
        match status {
            Some(0) => evidence.push(format!("exit 0: {cmd}")),
            Some(exit_code) => {
                let stderr = String::from_utf8_lossy(&bytes);
                let toolchain_unavailable = stderr.lines().any(|line| line.starts_with("xcode-select: error:"));
                // Se o limite cortou a última linha, descarte o fragmento antes da redação.
                let output = if bytes.len() as u64 == STDERR_BYTES {
                    stderr.rsplit_once('\n').map_or("", |(lines, _)| lines)
                } else {
                    &stderr
                };
                return Ok(SuiteResult::Failed { command: i + 1, exit_code,
                    stderr: crate::activity::visible(output, 800), toolchain_unavailable });
            }
            None => return Err(format!("O comando de verificação {} foi interrompido", i + 1)),
        }
    }
    Ok(SuiteResult::Passed(evidence))
}

#[cfg(all(test, target_os = "macos"))]
mod tests {
    use super::*;
    use crate::paths::git;
    use serde_json::json;
    use std::{fs, path::PathBuf};

    #[tokio::test]
    async fn verify_reads_the_commit_and_cannot_read_outside_the_snapshot() -> Result<(), String> {
        struct Fixture(PathBuf);
        impl Drop for Fixture {
            fn drop(&mut self) {
                let _ = fs::remove_dir_all(&self.0);
            }
        }
        let root = Fixture(std::env::temp_dir().join(uuid::Uuid::new_v4().to_string()));
        create_dir(&root.0)?;
        let root_path = root.0.canonicalize().map_err(|error| error.to_string())?;
        let work = root_path.join("repo");
        create_dir(&work)?;
        git(&work, &["init", "-q"])?;
        fs::write(work.join("test.txt"), "committed\n").map_err(|error| error.to_string())?;
        git(&work, &["add", "test.txt"])?;
        git(&work, &["commit", "-qm", "fixture"])?;
        let head = git(&work, &["rev-parse", "HEAD"])?;
        fs::write(work.join("test.txt"), "uncommitted\n").map_err(|error| error.to_string())?;
        let sentinel = root_path.join("outside.txt");
        fs::write(&sentinel, "outside\n").map_err(|error| error.to_string())?;
        let commands = json!([
            "/usr/bin/grep -Fx committed test.txt",
            format!("! /bin/cat '{}'", sentinel.display()),
        ]);
        let evidence = run(&work, &head, &root_path, &commands, &AtomicBool::new(false)).await?;
        assert_eq!(evidence.len(), 2);

        let diagnostics = root_path.join("diagnostics");
        create_dir(&diagnostics)?;
        let output = run_suite(&work, &head, &diagnostics,
            &json!(["printf 'falha: api_key=segredo-de-teste\\n' >&2; exit 2"]),
            &AtomicBool::new(false)).await?;
        assert!(matches!(output, SuiteResult::Failed { exit_code: 2, stderr, .. }
            if stderr.contains("falha: «oculto»") && !stderr.contains("segredo-de-teste")));

        if Path::new(COMMAND_LINE_TOOLS).join("usr/bin/python3").is_file() {
            let python = root_path.join("python");
            create_dir(&python)?;
            let evidence = run(&work, &head, &python, &json!(["/usr/bin/python3 -c 'print(1)'"]),
                &AtomicBool::new(false)).await?;
            assert_eq!(evidence.len(), 1);
        }
        Ok(())
    }
}
