//! Consulta ao índice local do Kensaku 1.0.20.

use super::*;
use std::process::Stdio;
use tokio::io::AsyncReadExt;
use tokio::process::Command;

const MAX_SAIDA: u64 = 512 * 1024;
const MAX_CONFIG: u64 = 64 * 1024;
const PRAZO_KENSAKU: Duration = Duration::from_secs(2);

pub(super) struct Local {
    cli: PathBuf,
    dados: PathBuf,
    pastas: Vec<PathBuf>,
    pub(super) cobre_escopo: bool,
    prazo: Duration,
}

#[derive(Deserialize)]
struct Resposta {
    results: Vec<Candidato>,
}

#[derive(Deserialize)]
struct Candidato {
    path: PathBuf,
    snippet: Option<String>,
    file_size: u64,
    modified: u64,
}

#[derive(Deserialize)]
struct ConfigIndice {
    watched_dirs: Vec<PathBuf>,
}

pub(super) fn caminho_configurado(var: &str) -> Option<PathBuf> {
    let caminho = PathBuf::from(std::env::var_os(var)?);
    if !caminho.is_absolute() {
        return None;
    }
    fs::canonicalize(caminho).ok()
}

pub(super) fn raiz_canonica(raiz: &Path) -> Option<PathBuf> {
    if !raiz.is_absolute() {
        return None;
    }
    let real = fs::canonicalize(raiz).ok()?;
    real.is_dir().then_some(real)
}

fn raizes_configuradas() -> Option<BTreeSet<PathBuf>> {
    let raizes = if let Some(lista) = std::env::var_os("NEO_KENSAKU_PASTAS") {
        std::env::split_paths(&lista)
            .map(|p| raiz_canonica(&p))
            .collect::<Option<BTreeSet<_>>>()?
    } else {
        BTreeSet::from([raiz_canonica(Path::new(&std::env::var_os(
            "NEO_KENSAKU_PASTA",
        )?))?])
    };
    (!raizes.is_empty()).then_some(raizes)
}

fn indice_nas_raizes(dados: &Path, raizes: &BTreeSet<PathBuf>) -> Option<()> {
    let arquivo = dados.join("config.json");
    let md = fs::symlink_metadata(&arquivo).ok()?;
    if !md.is_file() || md.len() > MAX_CONFIG {
        return None;
    }
    let leitor = abrir_regular(&arquivo, &md).ok()?.take(MAX_CONFIG);
    let config: ConfigIndice = serde_json::from_reader(leitor).ok()?;
    let indexadas = config
        .watched_dirs
        .iter()
        .map(|p| raiz_canonica(p))
        .collect::<Option<BTreeSet<_>>>()?;
    (indexadas == *raizes).then_some(())
}

pub(super) fn escopos_indexados(raizes: &BTreeSet<PathBuf>, pedido: &Path) -> (Vec<PathBuf>, bool) {
    if raizes.iter().any(|p| pedido.starts_with(p)) {
        return (vec![pedido.to_path_buf()], true);
    }
    (
        raizes
            .iter()
            .filter(|p| p.starts_with(pedido))
            .cloned()
            .collect(),
        false,
    )
}

impl Local {
    #[cfg(test)]
    pub(super) fn de_teste(
        cli: PathBuf,
        pastas: Vec<PathBuf>,
        cobre_escopo: bool,
        prazo: Duration,
    ) -> Self {
        Self {
            cli,
            dados: PathBuf::from("/"),
            pastas,
            cobre_escopo,
            prazo,
        }
    }

    pub(super) fn para_escopo(escopo: &Escopo) -> Option<Self> {
        let pasta = escopo.pasta.as_deref().unwrap_or(&escopo.home);
        let raizes = raizes_configuradas()?;
        let (pastas, cobre_escopo) = escopos_indexados(&raizes, pasta);
        if pastas.is_empty() {
            return None;
        }
        let cli = caminho_configurado("NEO_KENSAKU_CLI")?;
        let dados = caminho_configurado("NEO_KENSAKU_DATA_DIR")?;
        if !cli.is_file() {
            return None;
        }
        indice_nas_raizes(&dados, &raizes)?;
        Some(Self {
            cli,
            dados,
            pastas,
            cobre_escopo,
            prazo: PRAZO_KENSAKU,
        })
    }

    pub(super) async fn buscar(&self, busca: &Busca, deadline: Instant) -> Option<Achados> {
        let consulta = if let Some(conteudo) = busca.conteudo.as_deref() {
            significado::consulta_literal(conteudo)
        } else {
            significado::consulta_literal(busca.nome_normalizado.as_deref()?)
                .split_whitespace()
                .map(|palavra| format!("name:{palavra}"))
                .collect::<Vec<_>>()
                .join(" ")
        };
        if consulta.is_empty() {
            return None;
        }
        let fim = deadline.min(Instant::now() + self.prazo);
        let mut achados = Achados::default();
        let mut respondeu = false;
        for pasta in &self.pastas {
            if let Some(resultado) = self.buscar_na_pasta(busca, &consulta, pasta, fim).await {
                respondeu = true;
                achados.cortes.extend(resultado.cortes);
                achados.candidatos += resultado.candidatos;
                achados.verificados += resultado.verificados;
                for item in resultado.itens {
                    achados.adicionar(item);
                }
            } else {
                achados.cortes.insert("indice_kensaku_indisponivel");
            }
        }
        respondeu.then_some(achados)
    }

    async fn buscar_na_pasta(
        &self,
        busca: &Busca,
        consulta: &str,
        pasta: &Path,
        deadline: Instant,
    ) -> Option<Achados> {
        if Instant::now() >= deadline {
            return None;
        }
        let limite = busca.limite.max(LIMITE_PADRAO);
        let mut processo = Command::new(&self.cli)
            .arg("search")
            .arg(consulta)
            .arg("--path")
            .arg(pasta)
            .args(["--json", "--limit"])
            .arg(limite.to_string())
            .env_clear()
            .env("KENSAKU_DATA_DIR", &self.dados)
            .stdin(Stdio::null())
            .stderr(Stdio::null())
            .stdout(Stdio::piped())
            .kill_on_drop(true)
            .spawn()
            .ok()?;
        let mut stdout = processo.stdout.take()?.take(MAX_SAIDA + 1);
        let prazo = deadline.saturating_duration_since(Instant::now());
        let resposta = tokio::time::timeout(prazo, async {
            let mut bytes = Vec::new();
            stdout.read_to_end(&mut bytes).await.ok()?;
            if bytes.len() as u64 > MAX_SAIDA || !processo.wait().await.ok()?.success() {
                return None;
            }
            serde_json::from_slice::<Resposta>(&bytes).ok()
        })
        .await
        .ok()??;

        let mut achados = Achados::default();
        achados.candidatos = resposta.results.len();
        if resposta.results.len() >= limite {
            achados.cortes.insert("teto_kensaku");
        }
        for resultado in resposta.results.into_iter().take(limite) {
            // O índice pode estar desatualizado ou conter caminhos de outros
            // escopos. Reaplicar a política, o nome, o tipo e a data no Neo.
            if !resultado.path.starts_with(pasta) {
                continue;
            }
            if let Some((mut item, _)) = busca.item(&resultado.path, false) {
                if !item.caminho.starts_with(pasta) {
                    continue;
                }
                let modificado = item
                    .modificado
                    .and_then(|data| u64::try_from(data.timestamp()).ok());
                if item.tamanho == resultado.file_size && modificado == Some(resultado.modified) {
                    if let Some(texto) = resultado.snippet.as_deref() {
                        achados.verificados += usize::from(
                            busca.verificar_trecho_do_indice(&mut item, texto, "kensaku"),
                        );
                    }
                }
                // Candidato sem trecho segue: a etapa principal reaproveita o
                // trecho de outro índice ou confere o arquivo (fai_20261210_zxad).
                achados.adicionar(item);
            }
        }
        Some(achados)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn usa_de_um_indice_so_as_pastas_inclusas_no_pedido() {
        let docs = PathBuf::from("/Users/teste/Documents");
        let downloads = PathBuf::from("/Users/teste/Downloads");
        let indice = BTreeSet::from([docs.clone(), downloads.clone()]);
        assert_eq!(
            escopos_indexados(&indice, Path::new("/Users/teste")),
            (vec![docs.clone(), downloads], false)
        );
        let subpasta = docs.join("projeto");
        assert_eq!(
            escopos_indexados(&indice, &subpasta),
            (vec![subpasta.clone()], true)
        );
        assert_eq!(
            escopos_indexados(&indice, Path::new("/Users/teste/Desktop")),
            (vec![], false)
        );
    }

    #[tokio::test]
    #[ignore = "Requer Kensaku 1.0.20 com duas raízes em uma bancada isolada"]
    async fn busca_mista_une_indice_e_disco_e_preserva_modo_explicito() {
        let raizes = raizes_configuradas().unwrap();
        let docs = raizes.iter().find(|p| p.ends_with("documentos")).unwrap();
        let pasta = docs.parent().unwrap();
        let termo = "calcita violeta";
        let indice =
            run(json!({"nome":"oficio", "conteudo": termo, "pasta":docs, "sem_indice":false}))
                .await
                .unwrap();
        assert_eq!(indice["motor"], "kensaku", "{indice}");
        assert_eq!(indice["total"], 1, "{indice}");
        let mista = run(json!({"conteudo": termo, "pasta":pasta, "sem_indice":false}))
            .await
            .unwrap();
        assert_eq!(mista["motor"], "kensaku+varredura_local", "{mista}");
        assert_eq!(mista["total"], 3, "{mista}");
        let apenas_disco = run(json!({"conteudo": termo, "pasta":docs, "sem_indice":true}))
            .await
            .unwrap();
        assert_eq!(apenas_disco["motor"], "varredura_local", "{apenas_disco}");
        assert_eq!(apenas_disco["total"], 1, "{apenas_disco}");
    }
}
