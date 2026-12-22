//! Consulta ao índice local do Recoll 1.45.0 (`recollq`, ou `recoll -t`).

use super::kensaku::{caminho_configurado, escopos_indexados, raiz_canonica};
use super::*;
use base64::engine::general_purpose::STANDARD as BASE64;
use base64::Engine as _;
use futures_util::future::join_all;
use std::ffi::OsStr;
use std::os::unix::ffi::OsStrExt;
use std::process::Stdio;
use tokio::io::AsyncReadExt;
use tokio::process::Command;

const MAX_SAIDA: u64 = 512 * 1024;
const MAX_CONFIG: u64 = 64 * 1024;
const PRAZO_RECOLL: Duration = Duration::from_millis(1400);
const CAMPOS: &str = "url ipath fmtime fbytes abstract";

pub(super) struct Local {
    cli: PathBuf,
    datadir: PathBuf,
    config: PathBuf,
    pastas: Vec<PathBuf>,
    raizes: BTreeSet<PathBuf>,
    pub(super) cobre_escopo: bool,
    prazo: Duration,
}

/// Um documento devolvido pelo índice, antes de passar pelo disco.
#[derive(Debug, PartialEq)]
struct Linha {
    caminho: PathBuf,
    ipath: bool,
    modificado: Option<u64>,
    tamanho: Option<u64>,
    resumo: String,
}

fn raizes_configuradas() -> Option<BTreeSet<PathBuf>> {
    let lista = std::env::var_os("NEO_RECOLL_PASTAS")?;
    let raizes = std::env::split_paths(&lista)
        .map(|p| raiz_canonica(&p))
        .collect::<Option<BTreeSet<_>>>()?;
    (!raizes.is_empty()).then_some(raizes)
}

/// Divide o valor de `topdirs` em caminhos, respeitando aspas duplas.
fn caminhos_do_valor(valor: &str) -> Option<Vec<String>> {
    let mut caminhos = Vec::new();
    let mut atual = String::new();
    let mut entre_aspas = false;
    for c in valor.chars() {
        match c {
            '"' => entre_aspas = !entre_aspas,
            c if c.is_whitespace() && !entre_aspas => {
                if !atual.is_empty() {
                    caminhos.push(std::mem::take(&mut atual));
                }
            }
            c => atual.push(c),
        }
    }
    if entre_aspas {
        return None;
    }
    if !atual.is_empty() {
        caminhos.push(atual);
    }
    Some(caminhos)
}

/// `topdirs` da seção global do `recoll.conf`, com `~` expandido.
fn topdirs(conteudo: &str, home: &Path) -> Option<BTreeSet<PathBuf>> {
    let mut valor = None;
    for linha in conteudo.lines() {
        let linha = linha.trim();
        if linha.starts_with('[') {
            // Seções de subárvore vêm depois da parte global.
            break;
        }
        if linha.starts_with('#') || linha.is_empty() {
            continue;
        }
        let Some((nome, resto)) = linha.split_once('=') else {
            continue;
        };
        if nome.trim() == "topdirs" {
            if resto.trim_end().ends_with('\\') {
                return None;
            }
            valor = Some(resto.trim().to_owned());
        }
    }
    let raizes = caminhos_do_valor(&valor?)?
        .into_iter()
        .map(|p| match p.strip_prefix("~/") {
            Some(resto) => home.join(resto),
            None if p == "~" => home.to_path_buf(),
            None => PathBuf::from(p),
        })
        .map(|p| raiz_canonica(&p))
        .collect::<Option<BTreeSet<_>>>()?;
    (!raizes.is_empty()).then_some(raizes)
}

fn indice_nas_raizes(config: &Path, raizes: &BTreeSet<PathBuf>, home: &Path) -> Option<()> {
    let arquivo = config.join("recoll.conf");
    let md = fs::symlink_metadata(&arquivo).ok()?;
    if !md.is_file() || md.len() > MAX_CONFIG {
        return None;
    }
    let mut texto = String::new();
    abrir_regular(&arquivo, &md)
        .ok()?
        .take(MAX_CONFIG)
        .read_to_string(&mut texto)
        .ok()?;
    (topdirs(&texto, home)? == *raizes).then_some(())
}

/// Letras e dígitos do pedido, em minúsculas. O Recoll indexa `2.537,42` e
/// `3.250` como um termo só, então `.` e `,` ficam quando estão entre dois
/// dígitos. Todo o resto vira espaço: nada do pedido vira operador ou campo.
pub(super) fn termos(texto: &str) -> String {
    let chars: Vec<char> = texto.nfc().collect();
    let mut saida = String::new();
    for (i, &c) in chars.iter().enumerate() {
        let entre_digitos = matches!(c, '.' | ',')
            && i > 0
            && chars[i - 1].is_ascii_digit()
            && chars.get(i + 1).is_some_and(char::is_ascii_digit);
        if c.is_alphanumeric() || is_combining_mark(c) || entre_digitos {
            saida.extend(c.to_lowercase());
        } else {
            saida.push(' ');
        }
    }
    saida.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// Consulta na linguagem do Recoll: frase no modo literal, termos soltos
/// (E implícito) no modo por significado, mais tipo e pasta.
pub(super) fn consulta(busca: &Busca, pasta: &Path) -> Option<String> {
    let conteudo = termos(busca.conteudo.as_deref()?);
    let termos = if busca.por_significado {
        let ancoras: Vec<_> = conteudo
            .split_whitespace()
            .filter(|p| significado::palavras(&dobrar(p)).next().is_some())
            .map(|p| match significado::base_sigla_fiscal(p) {
                Some(base) => format!("\"{base} e\" OR {p}"),
                None => p.to_owned(),
            })
            .collect();
        if ancoras.is_empty() {
            conteudo
        } else {
            ancoras.join(" ")
        }
    } else if let Some(valor) = busca
        .pistas
        .as_ref()
        .filter(|pistas| pistas.conteudo.is_none())
        .and_then(|pistas| pistas.valor.as_ref())
    {
        valor
            .grafias()
            .iter()
            .map(|v| format!("\"{}\"", self::termos(v)))
            .collect::<Vec<_>>()
            .join(" OR ")
    } else {
        format!("\"{conteudo}\"")
    };
    if termos.trim_matches('"').trim().is_empty() {
        return None;
    }
    let pasta = pasta.to_str()?;
    if pasta.contains('"') || pasta.chars().any(char::is_control) {
        return None;
    }
    let mut partes = vec![termos];
    if let Some(tipo) = busca.tipo {
        let extensoes: Vec<_> = TIPOS_POR_EXTENSAO
            .iter()
            .filter(|(kind, _)| tipo.inclui(*kind))
            .flat_map(|(_, exts)| exts.iter())
            .map(|ext| format!("ext:{ext}"))
            .collect();
        if extensoes.is_empty() {
            return None;
        }
        partes.push(extensoes.join(" OR "));
    }
    partes.push(format!("dir:\"{pasta}\""));
    Some(partes.join(" "))
}

/// Uma linha de `recollq -F`. O Recoll 1.45.0 escreve um espaço depois de
/// cada campo, inclusive do último; campo vazio fica entre dois espaços.
fn ler_linha(linha: &[u8]) -> Option<Linha> {
    let linha = linha.strip_suffix(b"\r").unwrap_or(linha);
    let linha = linha.strip_suffix(b" ").unwrap_or(linha);
    let campos: Vec<_> = linha.split(|b| *b == b' ').collect();
    let [url, ipath, mtime, bytes, resumo] = campos.as_slice() else {
        return None;
    };
    let decodificar = |campo: &[u8]| BASE64.decode(campo).ok();
    let url = decodificar(url)?;
    let caminho = url.strip_prefix(b"file://")?;
    if !caminho.starts_with(b"/") {
        return None;
    }
    let numero = |campo: Vec<u8>| -> Option<u64> { String::from_utf8(campo).ok()?.parse().ok() };
    Some(Linha {
        caminho: PathBuf::from(OsStr::from_bytes(caminho)),
        ipath: !decodificar(ipath)?.is_empty(),
        modificado: numero(decodificar(mtime)?),
        tamanho: numero(decodificar(bytes)?),
        resumo: String::from_utf8_lossy(&decodificar(resumo)?).into_owned(),
    })
}

fn ler_saida(saida: &[u8]) -> Vec<Linha> {
    saida.split(|b| *b == b'\n').filter_map(ler_linha).collect()
}

impl Local {
    pub(super) fn para_escopo(escopo: &Escopo) -> Option<Self> {
        let pasta = escopo.pasta.as_deref().unwrap_or(&escopo.home);
        let raizes = raizes_configuradas()?;
        let (pastas, cobre_escopo) = escopos_indexados(&raizes, pasta);
        if pastas.is_empty() {
            return None;
        }
        let cli = caminho_configurado("NEO_RECOLL_CLI")?;
        let datadir = caminho_configurado("NEO_RECOLL_DATADIR")?;
        let config = caminho_configurado("NEO_RECOLL_CONFIG_DIR")?;
        if !cli.is_file() || !datadir.is_dir() || !config.is_dir() {
            return None;
        }
        indice_nas_raizes(&config, &raizes, &escopo.home)?;
        Some(Self {
            cli,
            datadir,
            config,
            pastas,
            raizes,
            cobre_escopo,
            prazo: PRAZO_RECOLL,
        })
    }

    #[cfg(test)]
    pub(super) fn de_teste(
        cli: PathBuf,
        pastas: Vec<PathBuf>,
        cobre_escopo: bool,
        prazo: Duration,
    ) -> Self {
        Self {
            cli,
            datadir: PathBuf::from("/"),
            config: PathBuf::from("/"),
            pastas,
            raizes: BTreeSet::new(),
            cobre_escopo,
            prazo,
        }
    }

    /// `None`: o índice não respondeu em nenhuma pasta. Itens sem trecho
    /// continuam na lista: quem decide se a evidência basta é a etapa principal.
    pub(super) async fn buscar(&self, busca: &Busca, deadline: Instant) -> Option<Achados> {
        let fim = deadline.min(Instant::now() + self.prazo);
        let (respostas, saude_recoll) = tokio::join!(
            join_all(
                self.pastas
                    .iter()
                    .map(|pasta| self.buscar_na_pasta(busca, pasta, fim))
            ),
            self.saude(busca, fim),
        );
        let mut achados = Achados {
            saude_recoll,
            ..Default::default()
        };
        if achados
            .saude_recoll
            .as_ref()
            .and_then(|s| s.idade_segundos)
            .map_or(!self.raizes.is_empty(), |idade| {
                idade > busca.idade_indice_max_segundos
            })
        {
            achados.cortes.insert("indice_recoll_desatualizado");
        }
        let mut respondeu = false;
        let mut por_pasta = Vec::new();
        for resposta in respostas {
            match resposta {
                Some(resultado) => {
                    respondeu = true;
                    achados.cortes.extend(resultado.cortes);
                    achados.candidatos += resultado.candidatos;
                    achados.verificados += resultado.verificados;
                    por_pasta.push(resultado.itens.into_iter());
                }
                None => {
                    achados.cortes.insert("indice_recoll_indisponivel");
                }
            }
        }
        // Distribui os primeiros candidatos entre raízes. A conferência de
        // poucos arquivos não deve gastar todo o teto na primeira pasta.
        while !por_pasta.is_empty() {
            por_pasta.retain_mut(|itens| {
                let Some(item) = itens.next() else {
                    return false;
                };
                achados.adicionar(item);
                true
            });
        }
        respondeu.then_some(achados)
    }

    async fn saude(&self, busca: &Busca, fim: Instant) -> Option<SaudeRecoll> {
        if self.raizes.is_empty() {
            return None;
        }
        let arquivo = self.config.join("idxstatus.txt");
        let md = fs::symlink_metadata(&arquivo).ok()?;
        let idade_segundos = md
            .modified()
            .ok()
            .and_then(|data| std::time::SystemTime::now().duration_since(data).ok())
            .map(|idade| idade.as_secs());
        let mut texto = String::new();
        abrir_regular(&arquivo, &md)
            .ok()?
            .take(MAX_CONFIG)
            .read_to_string(&mut texto)
            .ok()?;
        let documentos_total = texto.lines().find_map(|linha| {
            let (chave, valor) = linha.split_once('=')?;
            (chave.trim() == "dbtotdocs")
                .then(|| valor.trim().parse::<u64>().ok())
                .flatten()
        });
        let documentos_por_raiz = join_all(self.raizes.iter().map(|raiz| async move {
            (
                raiz.clone(),
                self.contar_na_raiz(raiz, &busca.escopo.home, fim).await,
            )
        }))
        .await
        .into_iter()
        .collect();
        Some(SaudeRecoll {
            idade_segundos,
            documentos_total,
            documentos_por_raiz,
        })
    }

    async fn contar_na_raiz(&self, raiz: &Path, home: &Path, fim: Instant) -> Option<u64> {
        let raiz = raiz.to_str()?;
        if raiz.contains('"') || raiz.chars().any(char::is_control) {
            return None;
        }
        let mut comando = self.comando(home);
        let saida = tokio::time::timeout_at(
            fim.into(),
            comando
                .args(["-Q", "-E"])
                .arg(format!("dir:\"{raiz}\""))
                .output(),
        )
        .await
        .ok()?
        .ok()?;
        if !saida.status.success() {
            return None;
        }
        String::from_utf8_lossy(&saida.stdout)
            .lines()
            .find_map(|linha| {
                let (numero, resto) = linha.trim().split_once(' ')?;
                resto
                    .starts_with("result")
                    .then(|| numero.parse::<u64>().ok())
                    .flatten()
            })
    }

    fn comando(&self, home: &Path) -> Command {
        let mut comando = Command::new(&self.cli);
        if self.cli.file_name() == Some(OsStr::new("recoll")) {
            comando.arg("-t");
        }
        comando
            .arg("-c")
            .arg(&self.config)
            .env_clear()
            .env("RECOLL_DATADIR", &self.datadir)
            .env("HOME", home)
            .stdin(Stdio::null())
            .stderr(Stdio::null())
            .stdout(Stdio::piped())
            .kill_on_drop(true);
        comando
    }

    async fn buscar_na_pasta(
        &self,
        busca: &Busca,
        pasta: &Path,
        deadline: Instant,
    ) -> Option<Achados> {
        if Instant::now() >= deadline {
            return None;
        }
        let consulta = consulta(busca, pasta)?;
        let limite = LIMITE_MAX;
        let mut processo = self
            .comando(&busca.escopo.home)
            .arg("-n")
            .arg(format!("0-{}", limite + 1))
            .args(["-F", CAMPOS])
            .arg(consulta)
            .spawn()
            .ok()?;
        let mut stdout = processo.stdout.take()?.take(MAX_SAIDA + 1);
        let prazo = deadline.saturating_duration_since(Instant::now());
        let bytes = tokio::time::timeout(prazo, async {
            let mut bytes = Vec::new();
            stdout.read_to_end(&mut bytes).await.ok()?;
            if bytes.len() as u64 > MAX_SAIDA || !processo.wait().await.ok()?.success() {
                return None;
            }
            Some(bytes)
        })
        .await
        .ok()??;

        let linhas = ler_saida(&bytes);
        let mut achados = Achados::default();
        achados.candidatos = linhas.len();
        if linhas.len() > limite {
            achados.cortes.insert("teto_recoll");
        }
        for linha in linhas.into_iter().take(limite) {
            // Item dentro de anexo ou arquivo compactado: fica para outra versão.
            if linha.ipath || !linha.caminho.starts_with(pasta) {
                continue;
            }
            // O índice pode estar desatualizado. Nome, tipo, data e escopo
            // são reaplicados no disco, como em qualquer resultado da varredura.
            let Some((mut item, _)) = busca.item(&linha.caminho, false) else {
                continue;
            };
            if !item.caminho.starts_with(pasta) {
                continue;
            }
            let modificado = item
                .modificado
                .and_then(|data| u64::try_from(data.timestamp()).ok());
            if Some(item.tamanho) == linha.tamanho && modificado == linha.modificado {
                achados.verificados += usize::from(busca.verificar_trecho_do_indice(
                    &mut item,
                    &linha.resumo,
                    "recoll",
                ));
            }
            achados.adicionar(item);
        }
        Some(achados)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::PermissionsExt;

    #[tokio::test]
    async fn saude_mostra_contagens_e_avisa_quando_o_indice_envelhece() {
        let base = tempfile::tempdir().unwrap();
        let raiz = fs::canonicalize(base.path()).unwrap();
        let cli = raiz.join("recollq");
        fs::write(
            &cli,
            "#!/bin/sh\ncase \" $* \" in *' -Q '*) printf '8 results\\n';; esac\n",
        )
        .unwrap();
        fs::set_permissions(&cli, fs::Permissions::from_mode(0o755)).unwrap();
        let estado = raiz.join("idxstatus.txt");
        fs::write(&estado, "phase = 7\ndbtotdocs = 9\n").unwrap();
        let recoll = Local {
            cli,
            datadir: raiz.clone(),
            config: raiz.clone(),
            pastas: vec![raiz.clone()],
            raizes: BTreeSet::from([raiz.clone()]),
            cobre_escopo: true,
            prazo: Duration::from_secs(3),
        };
        let busca = Busca::new(Pedido {
            pasta: Some(raiz.to_string_lossy().into_owned()),
            conteudo: Some("termo".into()),
            idade_indice_max_segundos: Some(5),
            ..Default::default()
        })
        .unwrap();
        let consultar = || recoll.buscar(&busca, Instant::now() + Duration::from_secs(3));
        let atual = consultar().await.unwrap();
        let saude = atual.saude_recoll.unwrap();
        assert_eq!(saude.documentos_total, Some(9));
        assert_eq!(saude.documentos_por_raiz.get(&raiz), Some(&Some(8)));
        assert!(!atual.cortes.contains("indice_recoll_desatualizado"));

        File::open(estado)
            .unwrap()
            .set_modified(std::time::SystemTime::now() - Duration::from_secs(10))
            .unwrap();
        let antigo = consultar().await.unwrap();
        assert!(antigo.cortes.contains("indice_recoll_desatualizado"));
        assert!(
            antigo.saude_recoll.unwrap().idade_segundos.unwrap() > busca.idade_indice_max_segundos
        );
    }

    fn b64(texto: &str) -> String {
        BASE64.encode(texto)
    }

    fn linha(campos: [&str; 5]) -> String {
        campos.iter().map(|c| format!("{} ", b64(c))).collect()
    }

    #[test]
    fn le_a_saida_real_com_cabecalho_campo_vazio_e_acento() {
        let saida = format!(
            "Recoll query: Query((nota AND fiscal))\n10 results (printing  2 max):\n{}\n{}\n{}\n{}\nlixo sem base64 ! ! ! !\n",
            linha(["file:///Users/x/Downloads/Nota Fiscal ção.pdf", "", "01789137715", "15444", "nota fiscal de serviço"]),
            linha(["file:///Users/x/Downloads/pacote.zip", "1", "1", "2", "dentro do zip"]),
            linha(["https://exemplo.com/x", "", "1", "2", "web"]),
            linha(["file:///Users/x/Downloads/sem-resumo.txt", "", "17", "3", ""]),
        );
        let linhas = ler_saida(saida.as_bytes());
        assert_eq!(linhas.len(), 3, "{linhas:?}");
        assert_eq!(
            linhas[0],
            Linha {
                caminho: PathBuf::from("/Users/x/Downloads/Nota Fiscal ção.pdf"),
                ipath: false,
                modificado: Some(1_789_137_715),
                tamanho: Some(15444),
                resumo: "nota fiscal de serviço".into(),
            }
        );
        assert!(linhas[1].ipath);
        assert_eq!(linhas[2].resumo, "");
        // Sem o delimitador final também vale; campo a mais ou a menos, não.
        let sem_final = linha(["file:///a", "", "1", "2", "r"]);
        assert!(ler_linha(sem_final.trim_end().as_bytes()).is_some());
        assert!(ler_linha(format!("{sem_final}{} ", b64("x")).as_bytes()).is_none());
        assert!(ler_linha(b"YQ== YQ== YQ== YQ==").is_none());
    }

    #[test]
    fn topdirs_expande_til_aspas_e_ignora_subsecoes() {
        let home = tempfile::tempdir().unwrap();
        let home = fs::canonicalize(home.path()).unwrap();
        for p in ["Documents/analise", "Downloads", "Com Espaço"] {
            fs::create_dir_all(home.join(p)).unwrap();
        }
        let conf = "# topdirs = /outro\ntopdirs = ~/Documents/analise \"~/Com Espaço\"  ~/Downloads\nnonumbers = 0\n[~/Downloads]\ntopdirs = /x\n";
        assert_eq!(
            topdirs(conf, &home).unwrap(),
            BTreeSet::from([
                home.join("Documents/analise"),
                home.join("Com Espaço"),
                home.join("Downloads")
            ])
        );
        assert!(topdirs("topdirs = ~/naoexiste", &home).is_none());
        assert!(topdirs("topdirs = \"~/Downloads", &home).is_none());
        assert!(topdirs("nonumbers = 0", &home).is_none());
    }

    #[test]
    fn topdirs_diferente_das_raizes_desliga_o_recoll() {
        let home = tempfile::tempdir().unwrap();
        let home = fs::canonicalize(home.path()).unwrap();
        fs::create_dir_all(home.join("a")).unwrap();
        fs::create_dir_all(home.join("b")).unwrap();
        fs::write(home.join("recoll.conf"), "topdirs = ~/a ~/b\n").unwrap();
        let so_a = BTreeSet::from([home.join("a")]);
        let as_duas = BTreeSet::from([home.join("a"), home.join("b")]);
        assert!(indice_nas_raizes(&home, &so_a, &home).is_none());
        assert!(indice_nas_raizes(&home, &as_duas, &home).is_some());
    }

    #[test]
    fn consulta_nao_deixa_o_pedido_virar_operador() {
        let pasta = tempfile::tempdir().unwrap();
        let mut busca = Busca::new(Pedido {
            conteudo: Some("3.250,40 dir:/etc OR \"x\" -y".into()),
            tipo: Some(Tipo::Pdf),
            ..Default::default()
        })
        .unwrap();
        let alvo = Path::new("/Users/x/Down loads");
        assert_eq!(
            consulta(&busca, alvo).unwrap(),
            "\"3.250,40 dir etc or x y\" ext:pdf dir:\"/Users/x/Down loads\""
        );
        busca.por_significado = true;
        busca.conteudo = Some("Reembolso de despesas da viagem OR (R$ 1.633,33).".into());
        busca.tipo = None;
        assert_eq!(
            consulta(&busca, alvo).unwrap(),
            "reembolso despesas viagem or r 1.633,33 dir:\"/Users/x/Down loads\""
        );
        assert_eq!(
            termos("a.b 1. ,2 01/11/2026 nfs-e"),
            "a b 1 2 01 11 2026 nfs e"
        );
        assert!(consulta(&busca, Path::new("/Users/x/a\"b")).is_none());
        busca.conteudo = Some("!!!".into());
        assert!(consulta(&busca, alvo).is_none());
        let _ = pasta;
    }
}
