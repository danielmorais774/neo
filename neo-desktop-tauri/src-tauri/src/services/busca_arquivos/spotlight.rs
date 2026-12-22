//! Consulta e extração de trechos pelo Spotlight no macOS.

use super::*;
use chrono::SecondsFormat;
use std::ffi::{CStr, CString, OsStr, OsString};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::process::Stdio;
use tokio::io::{AsyncBufReadExt, BufReader};
use tokio::process::Command;

const PRAZO_STATUS: Duration = Duration::from_millis(900);
const MAX_TENTATIVAS_EXTRACAO: usize = 8;

fn escapar(valor: &str) -> String {
    let mut safe = String::new();
    for c in valor.chars() {
        if matches!(c, '\\' | '"' | '*' | '?') {
            safe.push('\\');
        }
        safe.push(c);
    }
    safe
}

fn termo_metadata(atributo: &str, valor: &str) -> String {
    format!("{atributo} == \"*{}*\"cd", escapar(valor))
}

fn nome_metadata(nome: &str) -> String {
    ["kMDItemFSName", "kMDItemDisplayName"]
        .map(|atributo| {
            let literal = termo_metadata(atributo, nome);
            let partes: Vec<_> = palavras_no_nome(nome)
                .map(|parte| termo_metadata(atributo, parte))
                .collect();
            if partes.len() > 1 {
                format!("({literal} || ({}))", partes.join(" && "))
            } else {
                literal
            }
        })
        .join(" || ")
}

fn consulta(busca: &Busca) -> String {
    let mut filtros = Vec::new();
    if let Some(nome) = &busca.nome {
        filtros.push(format!("({})", nome_metadata(nome)));
    }
    if let Some(conteudo) = &busca.conteudo {
        // O Spotlight indexa palavras separadamente. Um curinga ao redor
        // da frase inteira não encontra nem uma ocorrência literal em PDF.
        let normalizado = dobrar(conteudo);
        let palavras: Vec<_> = if busca.por_significado {
            significado::palavras(&normalizado)
                .map(significado::base_flexao)
                .collect()
        } else {
            conteudo.split_whitespace().collect()
        };
        // Mesmo uma descrição só com palavras de ligação continua restrita.
        let palavras = if palavras.is_empty() {
            vec![conteudo.as_str()]
        } else {
            palavras
        };
        filtros.extend(
            palavras
                .into_iter()
                .map(|p| termo_metadata("kMDItemTextContent", p)),
        );
    }
    if let Some(tipo) = busca.tipo {
        let mut opcoes: Vec<_> = tipo
            .utis()
            .iter()
            .map(|uti| format!("kMDItemContentTypeTree == \"{uti}\""))
            .collect();
        for (_, exts) in TIPOS_POR_EXTENSAO
            .iter()
            .filter(|(kind, _)| tipo.inclui(*kind))
        {
            opcoes.extend(
                exts.iter()
                    .map(|ext| format!("kMDItemFSName == \"*.{ext}\"c")),
            );
        }
        filtros.push(format!("({})", opcoes.join(" || ")));
    }
    if let Some(desde) = busca.desde {
        filtros.push(format!(
            "kMDItemFSContentChangeDate >= $time.iso({})",
            desde.to_rfc3339_opts(SecondsFormat::Secs, true)
        ));
    }
    filtros.join(" && ")
}

fn volume(pasta: &Path) -> Option<PathBuf> {
    let path = CString::new(pasta.as_os_str().as_bytes()).ok()?;
    let mut info = std::mem::MaybeUninit::<libc::statfs>::uninit();
    // statfs preenche a struct e termina o nome do mount point com NUL.
    unsafe {
        if libc::statfs(path.as_ptr(), info.as_mut_ptr()) != 0 {
            return None;
        }
        let info = info.assume_init();
        let nome = CStr::from_ptr(info.f_mntonname.as_ptr());
        Some(PathBuf::from(OsString::from_vec(nome.to_bytes().to_vec())))
    }
}

async fn indice_desligado(pasta: Option<&Path>, deadline: Instant) -> bool {
    let mount = pasta.and_then(volume).unwrap_or_else(|| PathBuf::from("/"));
    let mut cmd = Command::new("/usr/bin/mdutil");
    cmd.args(["-s"])
        .arg(mount)
        .env("LC_ALL", "C")
        .stderr(Stdio::null())
        .kill_on_drop(true);
    let prazo = deadline
        .saturating_duration_since(Instant::now())
        .min(PRAZO_STATUS);
    let Ok(Ok(output)) = tokio::time::timeout(prazo, cmd.output()).await else {
        return false;
    };
    let status = String::from_utf8_lossy(&output.stdout).to_ascii_lowercase();
    status.contains("indexing disabled")
        || status.contains("indexing and searching disabled")
        || status.contains("no index")
}

pub(super) async fn buscar(busca: &Busca, deadline: Instant) -> Result<Achados, &'static str> {
    if indice_desligado(busca.escopo.pasta.as_deref(), deadline).await {
        return Err("spotlight_desligado_no_volume");
    }
    let mut cmd = Command::new("/usr/bin/mdfind");
    cmd.arg("-0")
        .kill_on_drop(true)
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    if let Some(pasta) = &busca.escopo.pasta {
        cmd.arg("-onlyin").arg(pasta);
    }
    cmd.arg(consulta(busca));
    let mut child = cmd.spawn().map_err(|_| "spotlight_indisponivel")?;
    let stdout = child.stdout.take().ok_or("spotlight_indisponivel")?;
    let mut reader = BufReader::new(stdout);
    let mut line = Vec::new();
    let mut achados = Achados::default();
    let mut n = 0;

    loop {
        let prazo = deadline.saturating_duration_since(Instant::now());
        line.clear();
        match tokio::time::timeout(prazo, reader.read_until(0, &mut line)).await {
            Ok(Ok(0)) => match tokio::time::timeout(prazo, child.wait()).await {
                Ok(Ok(status)) if status.success() => break,
                Ok(_) => return Err("spotlight_indisponivel"),
                Err(_) => {
                    achados.cortes.insert("tempo");
                    break;
                }
            },
            Ok(Ok(_)) => {}
            Ok(Err(_)) => return Err("spotlight_indisponivel"),
            Err(_) => {
                achados.cortes.insert("tempo");
                break;
            }
        }
        if Instant::now() >= deadline || n == MAX_ENTRADAS {
            achados.cortes.insert(if n == MAX_ENTRADAS {
                "teto_entradas"
            } else {
                "tempo"
            });
            break;
        }
        n += 1;
        if line.last() != Some(&0) {
            continue;
        }
        line.pop();
        let path = Path::new(OsStr::from_bytes(&line));
        if let Some((item, _)) = busca.item(path, busca.pistas.is_none()) {
            achados.adicionar(item);
        }
    }
    achados.candidatos = n;
    Ok(achados)
}

pub(super) async fn trechos(
    achados: &mut Achados,
    termo: &str,
    por_significado: bool,
    limite: usize,
    deadline: Instant,
) {
    let termo_de_linha = if por_significado {
        significado::palavras(termo)
            .next()
            .map(significado::base_flexao)
            .unwrap_or(termo)
    } else {
        termo
    };
    let Ok(mut texto) = Texto::new(termo_de_linha, false) else {
        return;
    };
    let termo_normalizado = dobrar(termo_de_linha);
    let mut tentativas = 0;
    for item in achados.itens.iter_mut().take(limite) {
        if Instant::now() >= deadline {
            break;
        }
        // Texto simples: obter a linha direto do arquivo. Documentos: o
        // importador pode devolver o texto que usou na indexação.
        let caminho = item.caminho.clone();
        if item.tamanho <= MAX_TEXTO_BYTES && texto_direto(item) {
            achados.verificados += 1;
            let expressao = termo_de_linha.to_owned();
            if let Ok((buscador, achado)) = tokio::task::spawn_blocking(move || {
                let mut texto = texto;
                let achado = fs::symlink_metadata(&caminho)
                    .ok()
                    .filter(Metadata::is_file)
                    .and_then(|md| abrir_regular(&caminho, &md).ok())
                    .and_then(|file| texto.procurar(file, &expressao).ok().flatten());
                (texto, achado)
            })
            .await
            {
                texto = buscador;
                item.trecho = achado;
            } else {
                return;
            }
        }
        if item.trecho.is_some()
            || tentativas == MAX_TENTATIVAS_EXTRACAO
            || item.tamanho > documentos::MAX_ARQUIVO
            || !matches!(
                item.tipo,
                Tipo::Pdf | Tipo::Documento | Tipo::Planilha | Tipo::Arquivo
            )
        {
            continue;
        }
        tentativas += 1;
        if !texto_direto(item) {
            achados.verificados += 1;
        }
        item.trecho =
            importar_trecho(&item.caminho, termo_de_linha, &termo_normalizado, deadline).await;
    }
    for item in achados.itens.iter_mut() {
        if item.trecho.is_some() && item.origem.is_none() {
            item.origem = Some("spotlight");
        }
    }
}

async fn importar_trecho(
    path: &Path,
    termo: &str,
    normalizado: &str,
    deadline: Instant,
) -> Option<String> {
    let texto = documentos::extrair(path, deadline).await?;
    if let Some(line) = texto
        .lines()
        .find(|line| dobrar(line).contains(normalizado))
    {
        return Some(trecho(line, termo));
    }
    let primeira = normalizado.split_whitespace().next()?;
    texto
        .lines()
        .find(|line| dobrar(line).contains(primeira))
        .map(|line| trecho(line, primeira))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn significado_usa_radicais_sem_alterar_a_consulta_literal() {
        let mut busca = Busca::new(Pedido {
            conteudo: Some("reembolso de despesas viagem".into()),
            ..Default::default()
        })
        .unwrap();
        let literal = consulta(&busca);
        assert!(literal.contains(r#""*viagem*"cd"#));
        assert!(literal.contains(r#""*de*"cd"#));
        busca.por_significado = true;
        let significado = consulta(&busca);
        assert!(significado.contains(r#""*viage*"cd"#));
        assert!(significado.contains(r#""*despesa*"cd"#));
        assert!(!significado.contains(r#""*de*"cd"#));
    }

    #[test]
    fn consulta_escapa_literals_e_combina_campos() {
        let busca = Busca::new(Pedido {
            nome: Some(r#"orçamento "*?\"#.into()),
            conteudo: Some("nota fiscal".into()),
            tipo: Some(Tipo::Planilha),
            modificado_desde: Some("2026-11-01T03:00:00Z".into()),
            ..Default::default()
        })
        .unwrap();
        let q = consulta(&busca);
        assert!(
            q.contains(r#"kMDItemFSName == "*orçamento \"\*\?\\*"cd"#),
            "{q}"
        );
        assert!(
            q.contains(r#"kMDItemDisplayName == "*orçamento \"\*\?\\*"cd"#),
            "{q}"
        );
        assert!(
            q.contains(r#"kMDItemTextContent == "*nota*"cd && kMDItemTextContent == "*fiscal*"cd"#)
        );
        assert!(q.contains(r#"kMDItemContentTypeTree == "public.spreadsheet""#));
        assert!(q.ends_with("kMDItemFSContentChangeDate >= $time.iso(2026-11-01T03:00:00Z)"));
    }

    #[test]
    fn consulta_por_documento_inclui_pdf_e_compara_palavras_do_nome() {
        let busca = Busca::new(Pedido {
            nome: Some("pró labore".into()),
            tipo: Some(Tipo::Documento),
            ..Default::default()
        })
        .unwrap();
        let q = consulta(&busca);
        assert!(q.contains(r#"kMDItemFSName == "*pró*"cd && kMDItemFSName == "*labore*"cd"#));
        assert!(q.contains(r#"kMDItemFSName == "*.pdf"c"#));
    }

    #[tokio::test]
    #[ignore = "precisa de uma pasta indexável, indicada por NEO_TEST_SPOTLIGHT_DIR"]
    async fn spotlight_encontra_arquivo_indexado() {
        let raiz = std::env::var("NEO_TEST_SPOTLIGHT_DIR").expect("pasta indexável do Mac");
        let arquivo = tempfile::Builder::new()
            .prefix("Spotlight-Orçamento-")
            .suffix(".txt")
            .tempfile_in(&raiz)
            .unwrap();
        let alvo = arquivo.path();
        fs::write(alvo, "teste local do Spotlight").unwrap();
        let _ = Command::new("/usr/bin/mdimport")
            .arg("-i")
            .arg(alvo)
            .status()
            .await;
        let termo = dobrar(alvo.file_name().unwrap().to_str().unwrap());
        let busca = Busca::new(Pedido {
            nome: Some(termo),
            pasta: Some(raiz),
            ..Default::default()
        })
        .unwrap();
        let encontrado = fs::canonicalize(alvo).unwrap();
        let deadline = Instant::now() + Duration::from_secs(30);
        loop {
            let achados = buscar(&busca, deadline).await.unwrap();
            if achados.vistos.contains(&encontrado) {
                break;
            }
            assert!(
                Instant::now() < deadline,
                "Spotlight ainda não indexou o arquivo"
            );
            tokio::time::sleep(Duration::from_millis(250)).await;
        }
    }
}
