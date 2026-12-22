//! Busca de arquivos no desktop. Spotlight consulta o índice do Mac. A
//! varredura local usa os componentes do ripgrep e aplica a política de acesso
//! antes de abrir um arquivo.

use chrono::{DateTime, Local, NaiveDate, TimeZone, Utc};
use grep_regex::{RegexMatcher, RegexMatcherBuilder};
use grep_searcher::{sinks::Lossy, BinaryDetection, Searcher, SearcherBuilder};
use ignore::WalkBuilder;
use serde::{Deserialize, Deserializer, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap, HashSet};
use std::fs::{self, File, Metadata, OpenOptions};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use unicode_normalization::{char::is_combining_mark, UnicodeNormalization};

use super::file_ops::{self, Access};

const LIMITE_PADRAO: usize = 20;
const LIMITE_MAX: usize = 100;
const MAX_ENTRADAS: usize = 20_000;
const MAX_RESULTADO_BYTES: usize = 11_000; // Dentro do orçamento do passo mais recente no core.
const MAX_TEXTO_BYTES: u64 = 2 * 1024 * 1024;
const MAX_TERMO_CHARS: usize = 300;
const MAX_TRECHO_CHARS: usize = 200;
const PRAZO_BUSCA: Duration = Duration::from_secs(6);
const PRAZO_SPOTLIGHT: Duration = Duration::from_millis(1400);
/// Arquivos que a etapa principal pode conferir no disco por pedido, somando
/// motores, raízes e variantes, quando um índice devolve o caminho sem trecho.
const MAX_VERIFICACOES: usize = 4;

#[derive(Deserialize, Default)]
#[serde(deny_unknown_fields)]
struct Pedido {
    nome: Option<String>,
    conteudo: Option<String>,
    #[serde(default)]
    conteudo_exato: bool,
    significado: Option<String>,
    valor: Option<String>,
    #[serde(default)]
    variantes: Vec<String>,
    #[serde(default)]
    sem_indice: Option<bool>,
    #[serde(default, deserialize_with = "tipo_opcional")]
    tipo: Option<Tipo>,
    pasta: Option<String>,
    recursivo: Option<bool>,
    modificado_desde: Option<String>,
    limite: Option<usize>,
    idade_indice_max_segundos: Option<u64>,
    #[cfg(target_os = "macos")]
    visual: Option<visual::Opcoes>,
}

#[derive(Clone, Copy, Deserialize, Serialize, PartialEq, Eq, Debug)]
#[serde(rename_all = "snake_case")]
enum Tipo {
    Pdf,
    Planilha,
    Documento,
    Imagem,
    Video,
    Audio,
    App,
    Pasta,
    Codigo,
    #[serde(skip_deserializing)]
    Arquivo,
}

fn tipo_opcional<'de, D: Deserializer<'de>>(deserializer: D) -> Result<Option<Tipo>, D::Error> {
    let raw = Option::<String>::deserialize(deserializer)?;
    raw.as_deref()
        .and_then(nao_vazio)
        .map(|tipo| Tipo::deserialize(serde::de::value::StrDeserializer::new(tipo)))
        .transpose()
}

const TIPOS_POR_EXTENSAO: &[(Tipo, &[&str])] = &[
    (Tipo::Pdf, &["pdf"]),
    (
        Tipo::Planilha,
        &[
            "xlsx", "xls", "xlsm", "xlsb", "numbers", "ods", "csv", "tsv",
        ],
    ),
    (
        Tipo::Documento,
        &[
            "txt", "rtf", "rtfd", "doc", "docx", "odt", "pages", "md", "markdown", "pptx", "ppt",
            "keynote", "odp", "epub",
        ],
    ),
    (
        Tipo::Imagem,
        &[
            "jpg", "jpeg", "png", "gif", "tif", "tiff", "heic", "webp", "svg", "avif", "bmp",
            "raw", "dng",
        ],
    ),
    (
        Tipo::Video,
        &[
            "mov", "mp4", "mkv", "avi", "m4v", "webm", "mpeg", "mpg", "mts",
        ],
    ),
    (
        Tipo::Audio,
        &[
            "mp3", "m4a", "aac", "wav", "flac", "aiff", "aif", "ogg", "opus",
        ],
    ),
    (
        Tipo::Codigo,
        &[
            "rs", "py", "js", "jsx", "ts", "tsx", "c", "h", "cpp", "hpp", "go", "swift", "m", "mm",
            "java", "kt", "sh", "zsh", "rb", "php", "sql", "dart", "lua", "cs", "html", "css",
            "json", "toml", "yaml", "yml",
        ],
    ),
];

impl Tipo {
    fn inclui(self, tipo: Self) -> bool {
        self == tipo || (self == Self::Documento && tipo == Self::Pdf)
    }

    #[cfg(target_os = "macos")]
    fn utis(self) -> &'static [&'static str] {
        match self {
            Self::Pdf => &["com.adobe.pdf"],
            Self::Planilha => &[
                "public.spreadsheet",
                "com.apple.iwork.numbers.numbers",
                "org.openxmlformats.spreadsheetml.sheet",
                "com.microsoft.excel.xls",
            ],
            Self::Documento => &[
                "com.adobe.pdf",
                "public.text",
                "public.presentation",
                "com.apple.iwork.pages.pages",
                "com.microsoft.word.doc",
                "org.openxmlformats.wordprocessingml.document",
            ],
            Self::Imagem => &["public.image"],
            Self::Video => &["public.movie"],
            Self::Audio => &["public.audio"],
            Self::App => &["com.apple.application-bundle"],
            Self::Pasta => &["public.folder"],
            Self::Codigo => &["public.source-code", "public.script"],
            Self::Arquivo => &[],
        }
    }
}

fn tipo_local(path: &Path, metadata: &Metadata) -> Tipo {
    let ext = path
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    if metadata.is_dir() {
        return match ext.as_str() {
            "app" => Tipo::App,
            "numbers" => Tipo::Planilha,
            "pages" | "rtfd" => Tipo::Documento,
            _ => Tipo::Pasta,
        };
    }
    TIPOS_POR_EXTENSAO
        .iter()
        .find(|(_, exts)| exts.contains(&ext.as_str()))
        .map_or(Tipo::Arquivo, |(tipo, _)| *tipo)
}

#[derive(Clone)]
struct Escopo {
    pasta: Option<PathBuf>,
    home: PathBuf,
    library: PathBuf,
    library_pedida: bool,
    temporario: Option<PathBuf>,
    #[cfg(target_os = "macos")]
    argus_raiz: Option<argus::Root>,
}

impl Escopo {
    fn new(pasta: Option<&str>) -> Result<Self, String> {
        let home = dirs::home_dir().ok_or("não consegui localizar a pasta pessoal")?;
        let home = fs::canonicalize(&home).unwrap_or(home);
        let library = home.join("Library");
        let temporario = fs::canonicalize(std::env::temp_dir()).ok();
        let mut escopo = Self {
            pasta: None,
            home,
            library,
            library_pedida: false,
            temporario,
            #[cfg(target_os = "macos")]
            argus_raiz: None,
        };
        if let Some(raw) = pasta {
            let path = file_ops::resolve_path(raw)?;
            let real = fs::canonicalize(&path).map_err(|_| "não consegui abrir a pasta pedida")?;
            escopo.library_pedida =
                path.starts_with(&escopo.library) && real.starts_with(&escopo.library);
            escopo.pasta = Some(real.clone());
            let pasta_de_apps = path == Path::new("/Applications") && real == path;
            if !pasta_de_apps
                && (!escopo.permite(&path, false)
                    || !escopo.permite(&real, false)
                    || !real.is_dir())
            {
                return Err(
                    "a pasta pedida está fora do escopo da busca local ou não é uma pasta".into(),
                );
            }
        }
        Ok(escopo)
    }

    fn permite(&self, path: &Path, app: bool) -> bool {
        #[cfg(target_os = "macos")]
        if self.argus_raiz.as_ref().is_some_and(|root| root.denies(path)) {
            return false;
        }
        if !path.is_absolute()
            || path.starts_with("/workspace")
            || file_ops::sensitive_for_search(path)
        {
            return false;
        }
        if path.starts_with(&self.library) && !self.library_pedida {
            return false;
        }
        if file_ops::in_system_root(path) {
            // Busca de apps retorna bundles instalados. A pasta e os arquivos
            // internos dos bundles ficam fora da busca.
            if app && path.parent() == Some(Path::new("/Applications")) {
                return true;
            }
            return self
                .pasta
                .as_ref()
                .zip(self.temporario.as_ref())
                .is_some_and(|(scope, tmp)| {
                    scope.starts_with(tmp)
                        && (path.starts_with(tmp) || path.starts_with(std::env::temp_dir()))
                });
        }
        true
    }

    fn resolver_item(&self, path: &Path) -> Option<(PathBuf, Metadata)> {
        if !self.permite(path, bundle_de_app(path)) {
            return None;
        }
        let real = fs::canonicalize(path).ok()?;
        if !self.permite(&real, bundle_de_app(&real))
            || self
                .pasta
                .as_ref()
                .is_some_and(|scope| real == *scope || !real.starts_with(scope))
            || !matches!(file_ops::access_for(&real, false), Access::Allow)
            || real.to_str()?.chars().any(char::is_control)
        {
            return None;
        }
        let metadata = fs::metadata(&real).ok()?;
        if !(metadata.is_file() || metadata.is_dir())
            || (real.starts_with("/Applications") && tipo_local(&real, &metadata) != Tipo::App)
        {
            return None;
        }
        Some((real, metadata))
    }

    fn projeto(&self) -> bool {
        self.pasta.as_deref().is_some_and(|pasta| {
            pasta
                .ancestors()
                .take_while(|p| *p != self.home && p.parent().is_some())
                .any(|p| {
                    [
                        ".git",
                        "Cargo.toml",
                        "pyproject.toml",
                        "package.json",
                        "go.mod",
                    ]
                    .iter()
                    .any(|name| p.join(name).exists())
                })
        })
    }
}

fn bundle_de_app(path: &Path) -> bool {
    path.extension()
        .and_then(|ext| ext.to_str())
        .is_some_and(|ext| ext.eq_ignore_ascii_case("app"))
}

fn dobrar(texto: &str) -> String {
    texto
        .nfd()
        .filter(|c| !is_combining_mark(*c))
        .flat_map(char::to_lowercase)
        .collect()
}

fn nao_vazio(raw: &str) -> Option<&str> {
    let raw = raw.trim();
    (!raw.is_empty()).then_some(raw)
}

fn termo(raw: Option<String>) -> Result<Option<String>, String> {
    let Some(raw) = raw.as_deref().and_then(nao_vazio) else {
        return Ok(None);
    };
    if raw.chars().any(char::is_control) || raw.chars().count() > MAX_TERMO_CHARS {
        return Err("os termos precisam caber em uma linha curta".into());
    }
    Ok(Some(raw.to_owned()))
}

fn desde(raw: Option<&str>) -> Result<Option<DateTime<Utc>>, String> {
    let Some(raw) = raw.and_then(nao_vazio) else {
        return Ok(None);
    };
    if let Ok(instant) = DateTime::parse_from_rfc3339(raw) {
        return Ok(Some(instant.to_utc()));
    }
    NaiveDate::parse_from_str(raw, "%Y-%m-%d")
        .ok()
        .and_then(|date| date.and_hms_opt(0, 0, 0))
        .and_then(|time| Local.from_local_datetime(&time).earliest())
        .map(|time| Some(time.to_utc()))
        .ok_or_else(|| "modificado_desde precisa ser uma data ISO ou instante RFC 3339".into())
}

#[derive(Clone)]
struct Busca {
    nome: Option<String>,
    nome_normalizado: Option<String>,
    conteudo: Option<String>,
    conteudo_exato: bool,
    por_significado: bool,
    pistas: Option<pistas::Pistas>,
    sem_indice: bool,
    disco_primeiro: bool,
    tipo: Option<Tipo>,
    escopo: Escopo,
    recursivo: bool,
    raizes_rasas: Vec<PathBuf>,
    cancelamento: Option<tokio::sync::watch::Receiver<bool>>,
    desde: Option<DateTime<Utc>>,
    limite: usize,
    inicio: Instant,
    verificacao: Option<Arc<Verificacao>>,
    limite_verificacoes: usize,
    #[cfg_attr(not(target_os = "macos"), allow(dead_code))]
    idade_indice_max_segundos: u64,
}

/// Conferência no disco de candidatos sem trecho (B2 do plano do Recoll). O
/// texto extraído de cada arquivo é compartilhado entre motores e variantes.
#[derive(Default)]
#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
struct Verificacao {
    textos: Mutex<HashMap<PathBuf, Arc<tokio::sync::OnceCell<Option<String>>>>>,
}

#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
impl Verificacao {
    /// Ligada por padrão; `NEO_BUSCA_VERIFICACAO=0` desliga.
    fn do_ambiente() -> Option<Arc<Self>> {
        let desligada = std::env::var("NEO_BUSCA_VERIFICACAO")
            .is_ok_and(|v| matches!(v.trim(), "0" | "false" | "off" | "nao" | "não"));
        (!desligada).then(|| Arc::new(Self::default()))
    }

    /// A célula do arquivo, ou `None` quando o teto do pedido já foi usado.
    fn reservar(
        &self,
        caminho: &Path,
        limite: usize,
    ) -> Option<Arc<tokio::sync::OnceCell<Option<String>>>> {
        let mut textos = self.textos.lock().ok()?;
        if let Some(celula) = textos.get(caminho) {
            return Some(celula.clone());
        }
        if textos.len() >= limite {
            return None;
        }
        let celula = Arc::new(tokio::sync::OnceCell::new());
        textos.insert(caminho.to_path_buf(), celula.clone());
        Some(celula)
    }
}

/// Uma consulta a um motor, com tempos relativos ao início do pedido. Vai no
/// resultado para o diário do Core mostrar a ordem, a duração e o desfecho.
#[derive(Serialize, Clone, Debug)]
struct Tentativa {
    motor: &'static str,
    inicio_ms: u64,
    duracao_ms: u64,
    desfecho: &'static str,
    itens: usize,
    com_trecho: usize,
    candidatos: usize,
    verificados: usize,
    cortes: BTreeSet<&'static str>,
    #[serde(skip_serializing_if = "Option::is_none")]
    indice: Option<SaudeRecoll>,
}

#[derive(Serialize, Clone, Debug)]
struct SaudeRecoll {
    idade_segundos: Option<u64>,
    documentos_total: Option<u64>,
    documentos_por_raiz: std::collections::BTreeMap<PathBuf, Option<u64>>,
}

impl Busca {
    fn new(p: Pedido) -> Result<Self, String> {
        let nome = termo(p.nome)?;
        let conteudo = termo(p.conteudo)?;
        let valor = termo(p.valor)?
            .map(|v| pistas::Valor::ler(&v).ok_or("valor de busca inválido"))
            .transpose()?;
        if nome.is_none() && conteudo.is_none() && p.tipo.is_none() && valor.is_none() {
            return Err("informe nome, conteudo, valor ou tipo para fazer a busca".into());
        }
        let pistas = valor.map(|valor| pistas::Pistas {
            conteudo: conteudo.clone(),
            valor: Some(valor),
            assunto: None,
        });
        let conteudo = conteudo.or_else(|| {
            pistas
                .as_ref()?
                .valor
                .as_ref()?
                .grafias()
                .into_iter()
                .next()
        });
        let escopo = Escopo::new(p.pasta.as_deref().and_then(nao_vazio))?;
        let recursivo = p.recursivo.unwrap_or(true);
        let mut raizes_rasas = Vec::new();
        if !recursivo {
            if let Some(pasta) = &escopo.pasta {
                raizes_rasas.push(pasta.clone());
            } else {
                raizes_rasas = file_ops::allowed_roots();
                if cfg!(target_os = "macos") && p.tipo == Some(Tipo::App) {
                    raizes_rasas.push(PathBuf::from("/Applications"));
                }
                raizes_rasas.sort();
                raizes_rasas.dedup();
            }
            if raizes_rasas.is_empty() {
                return Err("não consegui localizar as pastas padrão da busca".into());
            }
        }
        Ok(Self {
            nome_normalizado: nome.as_deref().map(dobrar),
            nome,
            conteudo,
            conteudo_exato: p.conteudo_exato,
            por_significado: false,
            pistas,
            sem_indice: !recursivo || p.sem_indice == Some(true),
            disco_primeiro: p.sem_indice.is_none(),
            tipo: p.tipo,
            escopo,
            recursivo,
            raizes_rasas,
            cancelamento: None,
            desde: desde(p.modificado_desde.as_deref())?,
            limite: p.limite.unwrap_or(LIMITE_PADRAO).clamp(1, LIMITE_MAX),
            inicio: Instant::now(),
            verificacao: Verificacao::do_ambiente(),
            limite_verificacoes: MAX_VERIFICACOES,
            // Mantém o padrão do contrato em chamadas ao Desktop sem o Core.
            idade_indice_max_segundos: p.idade_indice_max_segundos.unwrap_or(30 * 60),
        })
    }

    #[cfg_attr(not(target_os = "macos"), allow(dead_code))]
    fn tentativa(
        &self,
        motor: &'static str,
        comeco: Instant,
        achados: Option<&Achados>,
    ) -> Tentativa {
        let ms = |d: Duration| u64::try_from(d.as_millis()).unwrap_or(u64::MAX);
        let tentativa = Tentativa {
            motor,
            inicio_ms: ms(comeco.saturating_duration_since(self.inicio)),
            duracao_ms: ms(comeco.elapsed()),
            desfecho: match achados {
                None => "indisponivel",
                Some(a) if a.itens.is_empty() => "sem_resultados",
                Some(_) => "com_resultados",
            },
            itens: achados.map_or(0, |a| a.itens.len()),
            com_trecho: achados
                .map_or(0, |a| a.itens.iter().filter(|i| i.trecho.is_some()).count()),
            candidatos: achados.map_or(0, |a| a.candidatos),
            verificados: achados.map_or(0, |a| a.verificados),
            cortes: achados.map_or_else(BTreeSet::new, |a| a.cortes.clone()),
            indice: achados.and_then(|a| a.saude_recoll.clone()),
        };
        log::info!(
            "[busca_arquivos] {} {} em {} ms (início {} ms, {} itens, {} com trecho)",
            tentativa.motor,
            tentativa.desfecho,
            tentativa.duracao_ms,
            tentativa.inicio_ms,
            tentativa.itens,
            tentativa.com_trecho
        );
        tentativa
    }

    fn ripgrep(&self) -> bool {
        self.conteudo.is_some()
            && self.pistas.is_none()
            && self.escopo.pasta.is_some()
            && (self.tipo == Some(Tipo::Codigo) || (self.tipo.is_none() && self.escopo.projeto()))
    }

    #[cfg(target_os = "macos")]
    fn verificar_trecho_do_indice(
        &self,
        item: &mut Item,
        texto: &str,
        origem: &'static str,
    ) -> bool {
        if texto.trim().is_empty() {
            return false;
        }
        if let Some(pistas) = &self.pistas {
            if pistas
                .valor
                .as_ref()
                .is_some_and(pistas::Valor::somente_local)
            {
                return false;
            }
            pistas.aplicar(item, texto, origem);
        } else if let Some(termo) = self.conteudo.as_deref() {
            item.trecho = documentos::procurar(texto, termo, self.por_significado);
            item.origem = item.trecho.as_ref().map(|_| origem);
        } else {
            return false;
        }
        true
    }

    fn nome_permite(&self, caminho: &Path) -> bool {
        let Some(nome) = &self.nome_normalizado else {
            return true;
        };
        let basename = nome_item(caminho);
        let mut partes = palavras_no_nome(nome).peekable();
        basename.contains(nome) || (partes.peek().is_some() && partes.all(|p| basename.contains(p)))
    }

    fn aceita_profundidade(&self, caminho_real: &Path) -> bool {
        self.recursivo
            || caminho_real.parent().is_some_and(|pai| {
                self.raizes_rasas.iter().any(|raiz| raiz == pai)
            })
    }

    fn cancelada(&self) -> bool {
        self.cancelamento.as_ref().is_some_and(|cancel| {
            *cancel.borrow() || cancel.has_changed().is_err()
        })
    }

    fn registrar_escopo(&self, mut resposta: Value) -> Value {
        resposta["escopo"] = json!({"pasta": self.escopo.pasta, "recursivo": self.recursivo});
        if self.recursivo {
            return resposta;
        }
        // Reconfere o pai real mesmo que outro motor passe a fornecer candidatos.
        if let Some(resultados) = resposta["resultados"].as_array_mut() {
            let antes = resultados.len();
            resultados.retain(|item| {
                item["caminho"].as_str()
                    .and_then(|caminho| fs::canonicalize(caminho).ok())
                    .is_some_and(|real| self.aceita_profundidade(&real))
            });
            if resultados.len() != antes {
                resposta["total"] = json!(resultados.len());
                resposta["parcial"] = json!(true);
                if let Some(cortes) = resposta["cortes"].as_array_mut() {
                    cortes.push(json!("referencia_fora_do_escopo"));
                }
            }
        }
        let cortes = resposta["cortes"].as_array();
        let cortou = |motivo: &str| cortes.is_some_and(|cortes| cortes.iter().any(|c| c == motivo));
        let (outcome, stop_reason) = if cortou("cancelada") {
            ("cancelled", Some("cancelled"))
        } else if cortou("tempo") {
            ("truncated", Some("timeout"))
        } else if resposta["parcial"] == true {
            ("truncated", None)
        } else {
            ("completed", None)
        };
        if let Some(reason) = stop_reason {
            resposta["stop_reason"] = json!(reason);
        }
        resposta["cobertura"] = json!(self.raizes_rasas.iter().map(|raiz| json!({
            "pasta": raiz, "outcome": outcome, "escopo": {"pasta": raiz, "recursivo": false},
        })).collect::<Vec<_>>());
        resposta
    }

    fn item(&self, path: &Path, indexado: bool) -> Option<(Item, Metadata)> {
        let (caminho, md) = self.escopo.resolver_item(path)?;
        if !self.aceita_profundidade(&caminho) {
            return None;
        }
        let tipo = tipo_local(&caminho, &md);
        let tipo = match self.tipo {
            Some(esperado) if esperado.inclui(tipo) => tipo,
            Some(esperado)
                if indexado
                    && tipo == Tipo::Arquivo
                    && !matches!(esperado, Tipo::Pasta | Tipo::App) =>
            {
                esperado
            }
            Some(_) => return None,
            None => tipo,
        };
        let modificado = md.modified().ok().map(DateTime::<Utc>::from);
        if let Some(de) = self.desde {
            if modificado.map_or(true, |t| t < de) {
                return None;
            }
        }
        if !indexado && !self.nome_permite(&caminho) {
            return None;
        }
        Some((
            Item {
                caminho,
                tipo,
                tamanho: md.len(),
                modificado,
                trecho: None,
                evidencia: None,
                origem: None,
                evidencias: Vec::new(),
            },
            md,
        ))
    }
}

fn palavras_no_nome(nome: &str) -> impl Iterator<Item = &str> {
    nome.split(|c: char| c.is_whitespace() || matches!(c, '-' | '_'))
        .filter(|parte| !parte.is_empty())
}

fn nome_item(path: &Path) -> String {
    dobrar(
        path.file_name()
            .and_then(|name| name.to_str())
            .unwrap_or(""),
    )
}

fn texto_direto(item: &Item) -> bool {
    let extensao = item
        .caminho
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or("");
    match item.tipo {
        Tipo::Codigo | Tipo::Arquivo => true,
        Tipo::Documento => ["txt", "md", "markdown"]
            .iter()
            .any(|e| extensao.eq_ignore_ascii_case(e)),
        Tipo::Planilha => ["csv", "tsv"]
            .iter()
            .any(|e| extensao.eq_ignore_ascii_case(e)),
        _ => false,
    }
}

#[derive(Serialize, Clone)]
struct Item {
    caminho: PathBuf,
    tipo: Tipo,
    tamanho: u64,
    modificado: Option<DateTime<Utc>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    trecho: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    evidencia: Option<&'static str>,
    /// Motor que forneceu o trecho aceito.
    #[serde(skip_serializing_if = "Option::is_none")]
    origem: Option<&'static str>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    evidencias: Vec<pistas::Evidencia>,
}

#[derive(Default)]
struct Achados {
    #[cfg(test)]
    entradas_visitadas: usize,
    itens: Vec<Item>,
    vistos: HashSet<PathBuf>,
    cortes: BTreeSet<&'static str>,
    tentativas: Vec<Tentativa>,
    candidatos: usize,
    verificados: usize,
    saude_recoll: Option<SaudeRecoll>,
}

impl Achados {
    fn adicionar(&mut self, item: Item) {
        if self.vistos.insert(item.caminho.clone()) {
            self.itens.push(item);
        }
    }

    #[cfg(target_os = "macos")]
    fn unir(&mut self, outros: Self) {
        self.cortes.extend(outros.cortes);
        self.tentativas.extend(outros.tentativas);
        for item in outros.itens {
            if self.vistos.contains(&item.caminho) {
                if let Some(anterior) = self.itens.iter_mut().find(|a| a.caminho == item.caminho) {
                    if anterior.trecho.is_none() && item.trecho.is_some() {
                        anterior.trecho = item.trecho;
                        anterior.origem = item.origem;
                        anterior.evidencias = item.evidencias;
                    }
                }
            } else {
                self.adicionar(item);
            }
        }
    }

    fn ordenar(&mut self, nome: Option<&str>) {
        self.itens.sort_by_cached_key(|item| {
            let basename = nome_item(&item.caminho);
            let rank = nome.map_or(0, |nome| {
                if basename == nome {
                    0
                } else if basename
                    .rsplit_once('.')
                    .is_some_and(|(base, _)| base == nome)
                {
                    1
                } else if basename.starts_with(nome) {
                    2
                } else {
                    3
                }
            });
            (
                rank,
                item.caminho.components().count(),
                std::cmp::Reverse(item.modificado),
                item.caminho.clone(),
            )
        });
    }

    fn resposta(mut self, motor: &str, limite: usize, com_conteudo: bool) -> Value {
        let total = self.itens.len();
        if total > limite {
            self.cortes.insert("limite_resultados");
            self.itens.truncate(limite);
        }
        if com_conteudo && self.itens.iter().any(|item| item.trecho.is_none()) {
            self.cortes.insert("trecho_indisponivel");
        }
        let tentativas = json!(self.tentativas);
        let mut bytes = if self.tentativas.is_empty() {
            0
        } else {
            tentativas.to_string().len()
        };
        let mut resultados = Vec::new();
        for item in self.itens {
            let value = json!(item);
            bytes += value.to_string().len() + 1;
            if bytes > MAX_RESULTADO_BYTES {
                self.cortes.insert("limite_bytes");
                break;
            }
            resultados.push(value);
        }
        let parcial = self.cortes.iter().any(|c| {
            !matches!(
                *c,
                "limite_resultados" | "limite_bytes" | "trecho_indisponivel"
            )
        });
        let mut saida = json!({
            "status": "ok", "motor": motor, "resultados": resultados,
            "total": total, "parcial": parcial, "cortes": self.cortes,
        });
        if !self.tentativas.is_empty() {
            saida["tentativas"] = tentativas;
        }
        saida
    }
}

struct Texto {
    exato: bool,
    matcher: RegexMatcher,
    searcher: Searcher,
}

impl Texto {
    fn new(termo: &str, exato: bool) -> Result<Self, String> {
        let matcher = RegexMatcherBuilder::new()
            .fixed_strings(true)
            .case_insensitive(!exato)
            .build(termo)
            .map_err(|_| "texto de busca inválido")?;
        let searcher = SearcherBuilder::new()
            .binary_detection(BinaryDetection::quit(0))
            .build();
        Ok(Self { exato, matcher, searcher })
    }

    fn procurar(
        &mut self,
        reader: impl Read,
        termo: &str,
    ) -> Result<Option<String>, std::io::Error> {
        let mut match_text = None;
        self.searcher.search_reader(
            &self.matcher,
            reader.take(MAX_TEXTO_BYTES + 1),
            Lossy(|_, line| {
                match_text = if self.exato {
                    trecho_exato(line, termo)
                } else {
                    Some(trecho(line, termo))
                };
                Ok(false)
            }),
        )?;
        Ok(match_text)
    }
}

fn abrir_regular(path: &Path, md: &Metadata) -> std::io::Result<File> {
    let mut options = OpenOptions::new();
    options.read(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
        options.custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK);
        let file = options.open(path)?;
        let aberto = file.metadata()?;
        if aberto.is_file() && (aberto.dev(), aberto.ino()) == (md.dev(), md.ino()) {
            return Ok(file);
        }
        return Err(std::io::Error::other("arquivo mudou durante a busca"));
    }
    #[cfg(not(unix))]
    {
        let file = options.open(path)?;
        if md.is_file() && file.metadata()?.is_file() {
            Ok(file)
        } else {
            Err(std::io::Error::other("arquivo mudou durante a busca"))
        }
    }
}

fn ler_texto_direto(path: &Path, md: &Metadata) -> std::io::Result<Option<String>> {
    if !md.is_file() || md.len() > MAX_TEXTO_BYTES {
        return Ok(None);
    }
    let mut bytes = Vec::new();
    abrir_regular(path, md)?
        .take(MAX_TEXTO_BYTES + 1)
        .read_to_end(&mut bytes)?;
    Ok(
        (bytes.len() as u64 <= MAX_TEXTO_BYTES && !bytes.contains(&0))
            .then(|| String::from_utf8_lossy(&bytes).into_owned()),
    )
}

fn trecho(line: &str, termo: &str) -> String {
    let line = line.trim();
    let antes = line
        .to_lowercase()
        .find(&termo.to_lowercase())
        .and_then(|i| line.get(..i))
        .map_or(0, |prefix| prefix.chars().count());
    trecho_na_posicao(line, antes)
}

fn trecho_exato(texto: &str, termo: &str) -> Option<String> {
    texto.find(termo).map(|inicio| trecho_na_posicao(texto, texto[..inicio].chars().count()))
}

fn trecho_na_posicao(line: &str, antes: usize) -> String {
    let inicio = antes.saturating_sub(MAX_TRECHO_CHARS / 4);
    let mut chars = line.chars().skip(inicio);
    let texto: String = chars
        .by_ref()
        .take(MAX_TRECHO_CHARS)
        .map(|c| if c.is_control() { ' ' } else { c })
        .collect();
    format!(
        "{}{}{}",
        if inicio > 0 { "…" } else { "" },
        texto,
        if chars.next().is_some() { "…" } else { "" }
    )
}

fn varrer(
    busca: &Busca,
    deadline: Instant,
    reserva: Option<&'static str>,
) -> Result<Achados, String> {
    let escopo = &busca.escopo;
    let raiz = escopo.pasta.as_deref().unwrap_or(&escopo.home);
    let mut achados = Achados::default();
    if let Some(motivo) = reserva {
        achados.cortes.insert(motivo);
        if busca.conteudo.is_some() || busca.pistas.is_some() {
            achados.cortes.insert("somente_conteudo_de_texto");
        }
    }
    let assunto = busca
        .conteudo
        .as_deref()
        .filter(|_| busca.por_significado && busca.pistas.is_none())
        .map(significado::Assunto::new);
    let mut texto = busca
        .conteudo
        .as_deref()
        .filter(|_| busca.pistas.is_none() && assunto.is_none())
        .map(|termo| Texto::new(termo, busca.conteudo_exato))
        .transpose()?;
    #[cfg(target_os = "macos")]
    let permitir_pistas_parciais = escopo.argus_raiz.is_some();
    #[cfg(not(target_os = "macos"))]
    let permitir_pistas_parciais = false;
    let escopo = escopo.clone();
    let mut walker = if let Some((primeira, demais)) = busca.raizes_rasas.split_first() {
        let mut walker = WalkBuilder::new(primeira);
        for raiz in demais {
            walker.add(raiz);
        }
        walker.max_depth(Some(1));
        walker
    } else if cfg!(target_os = "macos")
        && busca.sem_indice
        && busca.tipo == Some(Tipo::App)
        && escopo.pasta.is_none()
    {
        let mut apps = WalkBuilder::new("/Applications");
        apps.add(raiz);
        apps
    } else {
        WalkBuilder::new(raiz)
    };
    // O sort do walker carrega as entradas de uma pasta antes de checar a
    // profundidade. Na busca rasa a ordem final é aplicada só aos achados.
    if busca.recursivo && busca.sem_indice && escopo.pasta.is_none() {
        let ordem = |path: &Path| match path.file_name().and_then(|s| s.to_str()) {
            Some("Downloads") => 0,
            Some("Desktop") => 1,
            Some("Documents") => 2,
            _ => 3,
        };
        walker.sort_by_file_path(move |a, b| ordem(a).cmp(&ordem(b)).then_with(|| a.cmp(b)));
    }
    // Pastas ocultas e o que o .gitignore declara (dependências, builds, caches)
    // consomem o teto de entradas sem guardar arquivo do usuário. A busca por um
    // nome oculto (".algo") é a única que entra nelas.
    let nome_oculto = busca
        .nome
        .as_deref()
        .is_some_and(|nome| nome.trim_start().starts_with('.'));
    let poda = busca.conteudo.is_some() || busca.pistas.is_some() || !nome_oculto;
    let cancelamento = busca.cancelamento.clone();
    walker
        .follow_links(false)
        .hidden(poda)
        .git_ignore(poda)
        .git_global(poda)
        .git_exclude(poda)
        .ignore(poda)
        .require_git(false)
        .filter_entry(move |e| {
            Instant::now() < deadline
                && !cancelamento.as_ref().is_some_and(|cancel| {
                    *cancel.borrow() || cancel.has_changed().is_err()
                })
                && (e.depth() == 0 || escopo.permite(e.path(), bundle_de_app(e.path())))
        });

    #[cfg(target_os = "macos")]
    let mut documentos = documentos::Lote::new(busca, deadline);

    for (n, entry) in walker.build().enumerate() {
        if busca.cancelada() {
            break;
        }
        #[cfg(test)]
        {
            achados.entradas_visitadas += 1;
        }
        if Instant::now() >= deadline || n >= MAX_ENTRADAS {
            achados.cortes.insert(if n >= MAX_ENTRADAS {
                "teto_entradas"
            } else {
                "tempo"
            });
            break;
        }
        let entry = match entry {
            Ok(entry) => entry,
            Err(_) => {
                achados.cortes.insert("itens_inacessiveis");
                continue;
            }
        };
        if !entry
            .file_type()
            .is_some_and(|kind| kind.is_file() || kind.is_dir())
        {
            continue;
        }
        // A poda por nome só pula este item. O walker continua nos filhos.
        if !busca.nome_permite(entry.path()) {
            continue;
        }
        let Some((mut item, md)) = busca.item(entry.path(), false) else {
            continue;
        };
        if let Some(pistas) = &busca.pistas {
            if !md.is_file() {
                continue;
            }
            if !texto_direto(&item) {
                #[cfg(target_os = "macos")]
                if busca.sem_indice && documentos::suporta(item.tipo) {
                    documentos.adicionar(item, &mut achados);
                }
                continue;
            }
            achados.candidatos += 1;
            if md.len() > MAX_TEXTO_BYTES {
                achados.cortes.insert("teto_tamanho_de_arquivo");
                continue;
            }
            let Ok(texto) = ler_texto_direto(&item.caminho, &md) else {
                achados.cortes.insert("itens_inacessiveis");
                continue;
            };
            achados.verificados += 1;
            if !texto.as_deref().is_some_and(|t| {
                (!busca.conteudo_exato || busca.conteudo.as_deref().is_none_or(|termo| t.contains(termo)))
                    && pistas.aplicar(&mut item, t, "varredura_local")
            })
            {
                continue;
            }
        } else if let Some(termo) = &busca.conteudo {
            let nome_literal = !busca.recursivo && busca.por_significado
                && significado::evidencia(&item, termo) == Some("nome");
            if !md.is_file() || !texto_direto(&item) {
                if nome_literal {
                    achados.adicionar(item.clone());
                }
                #[cfg(target_os = "macos")]
                if busca.sem_indice && md.is_file() && documentos::suporta(item.tipo) {
                    documentos.adicionar(item, &mut achados);
                }
                continue;
            }
            achados.candidatos += 1;
            if md.len() > MAX_TEXTO_BYTES {
                achados.cortes.insert("teto_tamanho_de_arquivo");
                continue;
            }
            let resultado = if let Some(assunto) = &assunto {
                ler_texto_direto(&item.caminho, &md).map(|texto| {
                    texto.as_deref().and_then(|t| {
                        if permitir_pistas_parciais {
                            assunto.procurar_com_pistas_parciais(t)
                        } else {
                            assunto.procurar(t)
                        }
                    })
                })
            } else if let Some(texto) = &mut texto {
                abrir_regular(&item.caminho, &md).and_then(|file| texto.procurar(file, termo))
            } else {
                continue;
            };
            match resultado {
                Ok(encontrado) => {
                    achados.verificados += 1;
                    if let Some(trecho) = encontrado {
                        item.trecho = Some(trecho);
                        item.origem = Some("varredura_local");
                    } else if !nome_literal {
                        continue;
                    }
                }
                Err(_) => {
                    achados.cortes.insert("itens_inacessiveis");
                    if !nome_literal {
                        continue;
                    }
                }
            }
        } else {
            achados.candidatos += 1;
        }
        achados.adicionar(item);
    }
    #[cfg(target_os = "macos")]
    documentos.concluir(&mut achados);
    if busca.cancelada() {
        achados.cortes.insert("cancelada");
    } else if Instant::now() >= deadline {
        achados.cortes.insert("tempo");
    }
    Ok(achados)
}

pub async fn run_desktop(
    mut args: Value,
    app: &tauri::AppHandle,
    cancel: tokio::sync::watch::Receiver<bool>,
    on_argus: impl Fn(bool) + Send + Sync,
) -> Result<Value, String> {
    #[cfg(target_os = "macos")]
    {
        let argus = Some(ArgusRun { app, cancel: cancel.clone(), on_argus: &on_argus });
        if let Some(selection) = args.as_object_mut().and_then(|fields| fields.remove("fontes")) {
            let sources = argus::drive::SelectedSources::parse(selection)?;
            let drive_request = args.clone();
            let search_local = async {
                if sources.local {
                    Some(run_with(args, argus, Some(cancel.clone())).await)
                } else {
                    None
                }
            };
            let search_drive = argus::drive::search(app, &sources, drive_request, cancel.clone(), &on_argus);
            let (local, drive) = tokio::join!(search_local, search_drive);
            return argus::drive::combine(local, drive);
        }
        run_with(args, argus, Some(cancel)).await
    }
    #[cfg(not(target_os = "macos"))]
    {
        let _ = (app, on_argus);
        if args.get("fontes").is_some() {
            return Err("a seleção de Drives está disponível no Neo Desktop para macOS".into());
        }
        run_with(args, None, Some(cancel)).await
    }
}

#[cfg(test)]
async fn run(args: Value) -> Result<Value, String> {
    run_with(args, None, None).await
}

struct ArgusRun<'a> {
    app: &'a tauri::AppHandle,
    cancel: tokio::sync::watch::Receiver<bool>,
    on_argus: &'a (dyn Fn(bool) + Sync),
}

async fn run_with(
    args: Value,
    argus: Option<ArgusRun<'_>>,
    cancelamento: Option<tokio::sync::watch::Receiver<bool>>,
) -> Result<Value, String> {
    let deadline = Instant::now() + PRAZO_BUSCA;
    let mut pedido: Pedido =
        serde_json::from_value(args).map_err(|_| "filtros de busca inválidos")?;
    #[cfg(target_os = "macos")]
    if let Some(opcoes) = pedido.visual.take() {
        return visual::buscar(pedido, opcoes, cancelamento).await;
    }
    let literal = pedido.conteudo.as_deref().and_then(nao_vazio).is_some();
    // The Desktop route is index-free, including compatibility searches. The
    // historical route remains available to the local comparison tests.
    if argus.is_some() {
        pedido.sem_indice = Some(true);
    }
    let consultas = significado::consultas(&mut pedido)?;
    let mut busca = Busca::new(pedido)?;
    if !busca.recursivo {
        busca.cancelamento = cancelamento;
    }
    if !consultas.is_empty() && busca.pistas.is_none() && literal {
        busca.pistas = Some(pistas::Pistas {
            conteudo: busca.conteudo.clone(),
            ..Default::default()
        });
    }
    #[cfg(target_os = "macos")]
    if let Some(run) = argus.filter(|_| busca.recursivo) {
        if let Some(resposta) = argus::buscar(run, &busca, &consultas, deadline).await? {
            return Ok(busca.registrar_escopo(resposta));
        }
    }
    let resposta = if consultas.is_empty() {
        let com_conteudo = busca.conteudo.is_some() || busca.pistas.is_some();
        let (achados, motor) = buscar_uma(busca.clone(), deadline).await?;
        achados.resposta(motor, busca.limite, com_conteudo)
    } else {
        significado::buscar(busca.clone(), &consultas, deadline).await?
    };
    Ok(busca.registrar_escopo(resposta))
}

async fn buscar_uma(busca: Busca, deadline: Instant) -> Result<(Achados, &'static str), String> {
    let fim = prazo_principal(&busca, deadline);
    if !busca.recursivo {
        return buscar_principal(busca, fim).await;
    }
    #[cfg(target_os = "macos")]
    {
        let mut primeiro = buscar_principal(busca.clone(), fim).await;
        if !precisa_do_ultimo_recurso(&primeiro) {
            return primeiro;
        }
        let (reserva, tentativa) = buscar_ultimo_recurso(&busca, deadline).await;
        let Some(mut reserva) = reserva else {
            if let (Ok((achados, _)), Some(tentativa)) = (&mut primeiro, tentativa) {
                achados.tentativas.push(tentativa);
            }
            return primeiro;
        };
        reserva.tentativas.extend(tentativa);
        Ok(juntar_com_spotlight(
            primeiro,
            reserva,
            busca.nome_normalizado.as_deref(),
        ))
    }
    #[cfg(not(target_os = "macos"))]
    buscar_principal(busca, fim).await
}

/// Um índice pode acrescentar arquivos mesmo quando o disco parou antes do fim.
#[cfg(target_os = "macos")]
fn juntar_com_spotlight(
    primeiro: Result<(Achados, &'static str), String>,
    mut reserva: Achados,
    nome: Option<&str>,
) -> (Achados, &'static str) {
    match primeiro {
        Ok((mut achados, motor)) if !achados.itens.is_empty() => {
            achados.unir(reserva);
            achados.ordenar(nome);
            (achados, com_spotlight(motor))
        }
        Ok((mut achados, _)) => {
            reserva.cortes.extend(achados.cortes);
            achados.tentativas.append(&mut reserva.tentativas);
            reserva.tentativas = achados.tentativas;
            (reserva, "spotlight")
        }
        Err(_) => {
            reserva.cortes.insert("varredura_indisponivel");
            (reserva, "spotlight")
        }
    }
}

/// A busca principal parou no teto de entradas ou no prazo sem cobrir o escopo.
#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
fn cobertura_parcial(cortes: &BTreeSet<&'static str>) -> bool {
    cortes.contains("teto_entradas") || cortes.contains("tempo")
}

/// Resultado vazio não prova ausência, e o achado de uma varredura cortada pode
/// ser só o que vinha antes do corte: nos dois casos o Spotlight completa.
#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
fn precisa_do_ultimo_recurso(primeiro: &Result<(Achados, &'static str), String>) -> bool {
    match primeiro {
        Ok((achados, _)) => achados.itens.is_empty() || cobertura_parcial(&achados.cortes),
        Err(_) => true,
    }
}

#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
fn com_spotlight(motor: &'static str) -> &'static str {
    match motor {
        "kensaku" => "kensaku+spotlight",
        "kensaku+varredura_local" => "kensaku+varredura_local+spotlight",
        "recoll" => "recoll+spotlight",
        "recoll+varredura_local" => "recoll+varredura_local+spotlight",
        "kensaku+recoll" => "kensaku+recoll+spotlight",
        "kensaku+recoll+varredura_local" => "kensaku+recoll+varredura_local+spotlight",
        "ripgrep" => "ripgrep+spotlight",
        "ignore" => "ignore+spotlight",
        _ => "varredura_local+spotlight",
    }
}

fn prazo_principal(busca: &Busca, deadline: Instant) -> Instant {
    if cfg!(target_os = "macos") && !busca.sem_indice {
        deadline.checked_sub(PRAZO_SPOTLIGHT).unwrap_or(deadline)
    } else {
        deadline
    }
}

#[cfg(target_os = "macos")]
async fn buscar_ultimo_recurso(
    busca: &Busca,
    deadline: Instant,
) -> (Option<Achados>, Option<Tentativa>) {
    if busca.sem_indice || Instant::now() >= deadline {
        return (None, None);
    }
    let comeco = Instant::now();
    let achados = consultar_spotlight(busca, deadline).await;
    let tentativa = busca.tentativa("spotlight", comeco, achados.as_ref());
    (achados.filter(|a| !a.itens.is_empty()), Some(tentativa))
}

#[cfg(target_os = "macos")]
async fn consultar_spotlight(busca: &Busca, deadline: Instant) -> Option<Achados> {
    if busca.pistas.is_some() && busca.conteudo.is_none() {
        return None;
    }
    let mut achados = spotlight::buscar(busca, deadline).await.ok()?;
    if achados.itens.is_empty() {
        return Some(achados);
    }
    achados.ordenar(busca.nome_normalizado.as_deref());
    if busca.pistas.is_some() {
        confirmar_candidatos(busca, &mut achados, deadline).await;
    } else if let Some(termo) = &busca.conteudo {
        spotlight::trechos(
            &mut achados,
            termo,
            busca.por_significado,
            busca.limite,
            deadline,
        )
        .await;
    }
    Some(achados)
}

async fn buscar_principal(
    busca: Busca,
    deadline: Instant,
) -> Result<(Achados, &'static str), String> {
    #[cfg(target_os = "macos")]
    if !busca.sem_indice
        && (busca.conteudo.is_some() || (busca.nome.is_some() && busca.pistas.is_none()))
    {
        let kensaku = kensaku::Local::para_escopo(&busca.escopo);
        let recoll = busca
            .conteudo
            .as_deref()
            .filter(|c| !recoll::termos(c).is_empty())
            .filter(|_| !matches!(busca.tipo, Some(Tipo::Pasta | Tipo::App)))
            .and_then(|_| recoll::Local::para_escopo(&busca.escopo));
        if kensaku.is_some() || recoll.is_some() {
            return buscar_com_indices(busca, kensaku, recoll, deadline).await;
        }
    }
    let inicio = Instant::now();
    let (mut achados, motor) = buscar_no_disco(busca.clone(), deadline).await?;
    achados
        .tentativas
        .push(busca.tentativa(motor, inicio, Some(&achados)));
    Ok((achados, motor))
}

/// Cortes que dizem respeito a um índice só, e não à cobertura do pedido.
#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
const CORTES_DE_INDICE: [&str; 5] = [
    "indice_kensaku_indisponivel",
    "indice_recoll_indisponivel",
    "teto_kensaku",
    "teto_recoll",
    "indice_recoll_desatualizado",
];

/// Nome do motor a partir de quem contribuiu com candidatos.
#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
fn nome_dos_indices(kensaku: bool, recoll: bool, disco: bool) -> &'static str {
    match (kensaku, recoll, disco) {
        (true, false, false) => "kensaku",
        (false, true, false) => "recoll",
        (true, false, true) => "kensaku+varredura_local",
        (false, true, true) => "recoll+varredura_local",
        (true, true, true) => "kensaku+recoll+varredura_local",
        (false, false, true) => "varredura_local",
        _ => "kensaku+recoll",
    }
}

/// Etapa principal com índices: Kensaku e Recoll começam juntos, com o mesmo
/// prazo. Sem cobertura completa, a varredura do disco roda em paralelo; com
/// cobertura, ela só complementa quando os índices não trazem evidência.
#[cfg(target_os = "macos")]
async fn buscar_com_indices(
    busca: Busca,
    kensaku: Option<kensaku::Local>,
    recoll: Option<recoll::Local>,
    deadline: Instant,
) -> Result<(Achados, &'static str), String> {
    // Com índices disponíveis, o automático reserva metade da etapa principal
    // para complementos. O resultado da primeira passada segue até a fusão.
    let primeira_varredura = if busca.disco_primeiro {
        let agora = Instant::now();
        let prazo = agora + deadline.saturating_duration_since(agora) / 2;
        let (mut disco, tentativa) = varrer_com_tentativa(&busca, prazo).await;
        if let Ok((achados, _)) = &mut disco {
            if !achados.itens.is_empty() && achados.cortes.is_empty() {
                achados.tentativas.push(tentativa);
                return disco;
            }
        }
        Some((disco, tentativa))
    } else {
        None
    };
    let app_sem_pasta = busca.escopo.pasta.is_none() && busca.tipo == Some(Tipo::App);
    let cobre_kensaku = kensaku.as_ref().is_some_and(|k| k.cobre_escopo) && !app_sem_pasta;
    let cobre_recoll = recoll.as_ref().is_some_and(|r| r.cobre_escopo);
    let algum_cobre = cobre_kensaku || cobre_recoll;
    let prazo_indices = if busca.pistas.is_some() {
        // Reserve uma parte do prazo para abrir os documentos quando o
        // valor ou as pistas não puderem ser confirmados no trecho nativo.
        deadline - deadline.saturating_duration_since(Instant::now()) / 3
    } else {
        deadline
    };

    let consultar_kensaku = async {
        let k = kensaku.as_ref()?;
        let comeco = Instant::now();
        let achados = k.buscar(&busca, prazo_indices).await;
        let tentativa = busca.tentativa("kensaku", comeco, achados.as_ref());
        Some((achados, tentativa))
    };
    let consultar_recoll = async {
        let r = recoll.as_ref()?;
        let comeco = Instant::now();
        let achados = r.buscar(&busca, prazo_indices).await;
        let tentativa = busca.tentativa("recoll", comeco, achados.as_ref());
        Some((achados, tentativa))
    };
    let disco_em_paralelo = async {
        if primeira_varredura.is_some() {
            return primeira_varredura;
        }
        if algum_cobre {
            return None;
        }
        Some(varrer_com_tentativa(&busca, deadline).await)
    };
    // A conferência dos candidatos sem trecho começa assim que os índices
    // respondem, enquanto a varredura (quando há) ainda percorre o disco.
    let indices = async {
        let (do_kensaku, do_recoll) = tokio::join!(consultar_kensaku, consultar_recoll);
        let mut indice = Achados::default();
        let mut cobertura_ok = false;
        let mut contribuiu = [false, false];
        let mut respostas = [
            (0, "indice_kensaku_indisponivel", do_kensaku, cobre_kensaku),
            (1, "indice_recoll_indisponivel", do_recoll, cobre_recoll),
        ];
        if busca.pistas.is_some() && busca.por_significado {
            // A consulta textual do Recoll exige todas as âncoras. Confira
            // esses candidatos antes dos resultados mais amplos do Kensaku.
            respostas.swap(0, 1);
        }
        for (n, motor, resposta, cobre) in respostas {
            let Some((achados, tentativa)) = resposta else {
                continue;
            };
            indice.tentativas.push(tentativa);
            match achados {
                Some(achados) => {
                    cobertura_ok |= cobre && achados.cortes.is_empty();
                    contribuiu[n] = !achados.itens.is_empty();
                    indice.unir(achados);
                }
                None => {
                    indice.cortes.insert(motor);
                }
            }
        }
        // Falha ou teto de um índice ficam na tentativa dele. O corte só limita
        // a cobertura se nenhum outro índice cobriu o escopo inteiro sem corte.
        if cobertura_ok {
            for corte in CORTES_DE_INDICE {
                indice.cortes.remove(corte);
            }
        }
        confirmar_candidatos(&busca, &mut indice, deadline).await;
        (indice, cobertura_ok, contribuiu)
    };
    let ((mut indice, cobertura_ok, contribuiu), disco) = tokio::join!(indices, disco_em_paralelo);

    let disco = match disco {
        Some(disco) => Some(disco),
        None if !(cobertura_ok && !indice.itens.is_empty()) => {
            Some(varrer_com_tentativa(&busca, deadline).await)
        }
        None => None,
    };
    let [kensaku_usado, recoll_usado] = contribuiu;
    let Some((do_disco, tentativa)) = disco else {
        indice.ordenar(busca.nome_normalizado.as_deref());
        return Ok((indice, nome_dos_indices(kensaku_usado, recoll_usado, false)));
    };
    if busca.disco_primeiro {
        indice.tentativas.insert(0, tentativa);
    } else {
        indice.tentativas.push(tentativa);
    }
    match do_disco {
        Ok((mut achados, motor)) => {
            // Uma varredura completa cobre o que o índice deixou pendente.
            if !cobertura_parcial(&achados.cortes) {
                indice.cortes.clear();
            }
            if indice.itens.is_empty() {
                achados.cortes.append(&mut indice.cortes);
                indice.tentativas.append(&mut achados.tentativas);
                achados.tentativas = indice.tentativas;
                return Ok((achados, motor));
            }
            let disco_contribuiu = !achados.itens.is_empty();
            indice.unir(achados);
            indice.ordenar(busca.nome_normalizado.as_deref());
            Ok((
                indice,
                nome_dos_indices(kensaku_usado, recoll_usado, disco_contribuiu),
            ))
        }
        Err(erro) if indice.itens.is_empty() => Err(erro),
        Err(_) => {
            indice.cortes.insert("varredura_indisponivel");
            indice.ordenar(busca.nome_normalizado.as_deref());
            Ok((indice, nome_dos_indices(kensaku_usado, recoll_usado, false)))
        }
    }
}

#[cfg(target_os = "macos")]
async fn varrer_com_tentativa(
    busca: &Busca,
    deadline: Instant,
) -> (Result<(Achados, &'static str), String>, Tentativa) {
    let comeco = Instant::now();
    let resultado = buscar_no_disco(busca.clone(), deadline).await;
    let tentativa = busca.tentativa(
        "varredura_local",
        comeco,
        resultado.as_ref().ok().map(|(a, _)| a),
    );
    (resultado, tentativa)
}

/// Candidatos dos índices sem evidência: reaproveita o trecho de outro motor
/// (já unido) ou confere o arquivo no disco, até MAX_VERIFICACOES por pedido.
/// O que não pôde ser conferido sai do resultado e deixa um corte.
#[cfg(target_os = "macos")]
async fn confirmar_candidatos(busca: &Busca, achados: &mut Achados, deadline: Instant) {
    use futures_util::future::join_all;

    if busca.conteudo.is_none() && busca.pistas.is_none() {
        return;
    }
    let termo = busca.conteudo.as_deref().unwrap_or_default();
    let tem_evidencia = |item: &Item| {
        if busca.pistas.is_some() {
            !item.evidencias.is_empty()
        } else if busca.por_significado {
            significado::evidencia(item, termo).is_some()
        } else {
            item.trecho.is_some()
        }
    };
    let (aceitos, pendentes): (Vec<_>, Vec<_>) = std::mem::take(&mut achados.itens)
        .into_iter()
        .partition(tem_evidencia);
    achados.vistos = aceitos.iter().map(|i| i.caminho.clone()).collect();
    achados.itens = aceitos;
    if pendentes.is_empty() {
        return;
    }
    let comeco = Instant::now();
    let candidatos = pendentes.len();
    let Some(verificacao) = busca.verificacao.as_ref() else {
        achados.cortes.insert("candidatos_pendentes");
        return;
    };
    let mut confirmados = Achados {
        candidatos,
        ..Default::default()
    };
    let mut conferir = Vec::new();
    for item in pendentes {
        if item.tamanho > documentos::MAX_ARQUIVO || item.tipo == Tipo::Pasta {
            confirmados.cortes.insert("candidatos_pendentes");
            continue;
        }
        match verificacao.reservar(&item.caminho, busca.limite_verificacoes) {
            Some(celula) => conferir.push((item, celula)),
            None => {
                confirmados.cortes.insert("candidatos_pendentes");
            }
        }
    }
    let conferidos = join_all(conferir.into_iter().map(|(mut item, celula)| async move {
        let caminho = item.caminho.clone();
        let direto = texto_direto(&item);
        let texto = celula
            .get_or_init(|| texto_do_arquivo(caminho, direto, deadline))
            .await;
        if let Some(texto) = texto.as_deref() {
            if let Some(pistas) = &busca.pistas {
                pistas.aplicar(&mut item, texto, "extracao_local");
            } else {
                item.trecho = documentos::procurar(texto, termo, busca.por_significado);
                item.origem = item.trecho.as_ref().map(|_| "extracao_local");
            }
        }
        (item, texto.is_some())
    }))
    .await;
    confirmados.verificados = conferidos.iter().filter(|(_, extraido)| *extraido).count();
    for (item, extraido) in conferidos {
        if item.trecho.is_some() && tem_evidencia(&item) {
            confirmados.adicionar(item);
        } else if !extraido {
            confirmados.cortes.insert(if Instant::now() >= deadline {
                "candidatos_pendentes"
            } else {
                "documentos_sem_texto_extraivel"
            });
        }
    }
    achados.cortes.extend(&confirmados.cortes);
    achados
        .tentativas
        .push(busca.tentativa("extracao_local", comeco, Some(&confirmados)));
    for item in confirmados.itens {
        achados.adicionar(item);
    }
}

#[cfg(target_os = "macos")]
async fn texto_do_arquivo(caminho: PathBuf, direto: bool, deadline: Instant) -> Option<String> {
    if !direto {
        return documentos::extrair(&caminho, deadline).await;
    }
    tokio::task::spawn_blocking(move || {
        let md = fs::symlink_metadata(&caminho).ok()?;
        ler_texto_direto(&caminho, &md).ok().flatten()
    })
    .await
    .ok()?
}

async fn buscar_no_disco(
    busca: Busca,
    deadline: Instant,
) -> Result<(Achados, &'static str), String> {
    #[cfg(target_os = "macos")]
    let (busca, reserva) = {
        let mut busca = busca;
        busca.sem_indice |=
            !busca.ripgrep() || (busca.disco_primeiro && busca.tipo != Some(Tipo::Codigo));
        (busca, None)
    };
    #[cfg(not(target_os = "macos"))]
    let reserva = (!busca.ripgrep()).then_some("spotlight_indisponivel");

    tokio::task::spawn_blocking(move || {
        let mut achados = varrer(&busca, deadline, reserva)?;
        achados.ordenar(busca.nome_normalizado.as_deref());
        let motor = if busca.sem_indice {
            "varredura_local"
        } else if busca.conteudo.is_some() {
            "ripgrep"
        } else {
            "ignore"
        };
        Ok((achados, motor))
    })
    .await
    .map_err(|_| "a busca local foi interrompida")?
}

#[cfg(target_os = "macos")]
mod argus;

#[tauri::command]
pub(crate) async fn argus_local_accounts(window: tauri::WebviewWindow) -> Result<Value, String> {
    #[cfg(target_os = "macos")]
    if window.label() == "main" {
        use tauri::Manager;
        return argus::drive::local_accounts(window.app_handle()).await;
    }
    let _ = window;
    Err("Contas locais do Argus indisponíveis nesta janela.".into())
}

#[tauri::command]
pub(crate) async fn argus_set_local_account(
    window: tauri::WebviewWindow,
    id: String,
    binding: String,
    allowed: bool,
) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    if window.label() == "main" {
        use tauri::Manager;
        return argus::drive::set_local_account(window.app_handle(), id, binding, allowed).await;
    }
    let _ = (window, id, binding, allowed);
    Err("Contas locais do Argus indisponíveis nesta janela.".into())
}

#[tauri::command]
pub(crate) async fn argus_open_hosted_drive(window: tauri::WebviewWindow) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    if window.label() == "main" {
        return argus::drive::open_hosted_drive().await;
    }
    let _ = window;
    Err("Integrações do Argus indisponíveis nesta janela.".into())
}

#[cfg(target_os = "macos")]
pub(super) mod visual;
mod pistas;
mod significado;

#[cfg(target_os = "macos")]
mod documentos;

#[cfg(target_os = "macos")]
mod kensaku;

#[cfg(target_os = "macos")]
mod recoll;

#[cfg(target_os = "macos")]
mod spotlight;

#[cfg(all(test, target_os = "macos"))]
mod indices_tests {
    use super::*;
    use base64::engine::general_purpose::STANDARD as BASE64;
    use base64::Engine as _;
    use std::os::unix::fs::PermissionsExt;

    /// Prazo dos adaptadores nos testes que não medem timeout: a carga da
    /// suíte em paralelo atrasa o primeiro exec de cada script.
    const FOLGA: Duration = Duration::from_secs(4);
    const CURTO: Duration = Duration::from_millis(600);

    fn script(dir: &Path, nome: &str, corpo: &str) -> PathBuf {
        let p = dir.join(nome);
        fs::write(&p, format!("#!/bin/sh\n{corpo}\n")).unwrap();
        fs::set_permissions(&p, fs::Permissions::from_mode(0o755)).unwrap();
        p
    }

    /// Marca o início e só responde depois de ver a outra CLI começar.
    fn corpo_paralelo(minha: &Path, outra: &Path, saida: &Path) -> String {
        format!(
            "/usr/bin/touch '{m}'\ni=0\nwhile [ ! -f '{o}' ] && [ $i -lt 150 ]; do /bin/sleep 0.02; i=$((i+1)); done\n[ -f '{o}' ] || exit 1\n/bin/cat '{s}'",
            m = minha.display(),
            o = outra.display(),
            s = saida.display()
        )
    }

    fn segundos(md: &Metadata) -> u64 {
        DateTime::<Utc>::from(md.modified().unwrap()).timestamp() as u64
    }

    fn linha_recoll(path: &Path, resumo: &str) -> String {
        let md = fs::metadata(path).unwrap();
        [
            format!("file://{}", path.display()),
            String::new(),
            format!("0{}", segundos(&md)),
            md.len().to_string(),
            resumo.to_owned(),
        ]
        .iter()
        .map(|c| format!("{} ", BASE64.encode(c)))
        .collect()
    }

    fn json_kensaku(itens: &[(&Path, Option<&str>)]) -> String {
        let results: Vec<_> = itens
            .iter()
            .map(|(path, snippet)| {
                let md = fs::metadata(path).unwrap();
                json!({"path": path, "snippet": snippet, "file_size": md.len(), "modified": segundos(&md)})
            })
            .collect();
        json!({ "results": results }).to_string()
    }

    fn bancada() -> (tempfile::TempDir, PathBuf, PathBuf) {
        let raiz = tempfile::tempdir().unwrap();
        let base = fs::canonicalize(raiz.path()).unwrap();
        let pasta = base.join("indexada");
        let ferramentas = base.join("ferramentas");
        fs::create_dir(&pasta).unwrap();
        fs::create_dir(&ferramentas).unwrap();
        (raiz, pasta, ferramentas)
    }

    fn busca(pasta: &Path, conteudo: &str) -> Busca {
        let mut busca = Busca::new(Pedido {
            conteudo: Some(conteudo.into()),
            pasta: Some(pasta.to_string_lossy().into_owned()),
            sem_indice: Some(false),
            ..Default::default()
        })
        .unwrap();
        busca.verificacao = None;
        busca
    }

    fn tentativa<'a>(achados: &'a Achados, motor: &str) -> &'a Tentativa {
        achados
            .tentativas
            .iter()
            .find(|t| t.motor == motor)
            .unwrap_or_else(|| panic!("sem tentativa de {motor}: {:?}", achados.tentativas))
    }

    #[tokio::test]
    async fn indices_comecam_juntos_e_o_trecho_do_recoll_vale_sem_verificacao() {
        let (_raiz, pasta, ferramentas) = bancada();
        let pdf = pasta.join("NFS-e novembro.pdf");
        fs::write(&pdf, "%PDF-1.4 sem texto legível").unwrap();
        let fora = fs::canonicalize("/etc/hosts").unwrap();
        fs::write(ferramentas.join("k.json"), json_kensaku(&[(&pdf, None)])).unwrap();
        fs::write(
            ferramentas.join("r.out"),
            format!(
                "Recoll query: x\n2 results\n{}\n{}\n",
                linha_recoll(&pdf, "Valor do serviço R$ 2.537,42...Tomador: Empresa"),
                linha_recoll(&fora, "2.537,42"),
            ),
        )
        .unwrap();
        let (km, rm) = (ferramentas.join("k.inicio"), ferramentas.join("r.inicio"));
        let k = script(
            &ferramentas,
            "kensaku",
            &corpo_paralelo(&km, &rm, &ferramentas.join("k.json")),
        );
        let r = script(
            &ferramentas,
            "recollq",
            &corpo_paralelo(&rm, &km, &ferramentas.join("r.out")),
        );
        let busca = busca(&pasta, "2.537,42");
        let (achados, motor) = buscar_com_indices(
            busca.clone(),
            Some(kensaku::Local::de_teste(
                k,
                vec![pasta.clone()],
                true,
                FOLGA,
            )),
            Some(recoll::Local::de_teste(r, vec![pasta.clone()], true, FOLGA)),
            Instant::now() + PRAZO_BUSCA,
        )
        .await
        .unwrap();
        assert_eq!(motor, "kensaku+recoll");
        assert_eq!(achados.itens.len(), 1, "{:?}", achados.tentativas);
        assert_eq!(achados.itens[0].caminho, pdf);
        assert_eq!(achados.itens[0].origem, Some("recoll"));
        assert!(achados.itens[0]
            .trecho
            .as_deref()
            .unwrap()
            .contains("2.537,42"));
        let (tk, tr) = (
            tentativa(&achados, "kensaku"),
            tentativa(&achados, "recoll"),
        );
        assert_eq!(
            (tk.desfecho, tr.desfecho),
            ("com_resultados", "com_resultados")
        );
        assert!(tk.inicio_ms <= tr.inicio_ms + tr.duracao_ms);
        assert!(tr.inicio_ms <= tk.inicio_ms + tk.duracao_ms);
        assert!(achados.cortes.is_empty(), "{:?}", achados.cortes);
        assert!(achados
            .tentativas
            .iter()
            .all(|t| t.motor != "varredura_local"));
    }

    #[tokio::test]
    async fn indice_lento_ou_ausente_preserva_o_resultado_do_outro() {
        let (_raiz, pasta, ferramentas) = bancada();
        let pdf = pasta.join("contrato.pdf");
        fs::write(&pdf, "%PDF").unwrap();
        fs::write(
            ferramentas.join("r.out"),
            linha_recoll(&pdf, "cláusula de reajuste anual"),
        )
        .unwrap();
        fs::write(
            ferramentas.join("k.json"),
            json_kensaku(&[(&pdf, Some("cláusula de reajuste anual"))]),
        )
        .unwrap();
        let lento = script(&ferramentas, "lento", "/bin/sleep 5");
        let recoll_ok = script(
            &ferramentas,
            "recollq",
            &format!("/bin/cat '{}'", ferramentas.join("r.out").display()),
        );
        let kensaku_ok = script(
            &ferramentas,
            "kensaku",
            &format!("/bin/cat '{}'", ferramentas.join("k.json").display()),
        );
        let ausente = ferramentas.join("nao-existe");

        // Kensaku lento (estoura o prazo dele) e depois ausente: o Recoll entrega.
        for cli in [lento.clone(), ausente] {
            let (achados, motor) = buscar_com_indices(
                busca(&pasta, "reajuste anual"),
                Some(kensaku::Local::de_teste(
                    cli,
                    vec![pasta.clone()],
                    true,
                    CURTO,
                )),
                Some(recoll::Local::de_teste(
                    recoll_ok.clone(),
                    vec![pasta.clone()],
                    true,
                    FOLGA,
                )),
                Instant::now() + PRAZO_BUSCA,
            )
            .await
            .unwrap();
            assert_eq!(motor, "recoll");
            assert_eq!(achados.itens.len(), 1);
            assert_eq!(achados.itens[0].origem, Some("recoll"));
            assert_eq!(tentativa(&achados, "kensaku").desfecho, "indisponivel");
            assert!(achados.cortes.is_empty(), "{:?}", achados.cortes);
        }
        // Recoll lento: o prazo próprio dele (1,4 s) não segura o Kensaku.
        let comeco = Instant::now();
        let (achados, motor) = buscar_com_indices(
            busca(&pasta, "reajuste anual"),
            Some(kensaku::Local::de_teste(
                kensaku_ok,
                vec![pasta.clone()],
                true,
                FOLGA,
            )),
            Some(recoll::Local::de_teste(
                lento,
                vec![pasta.clone()],
                true,
                CURTO,
            )),
            Instant::now() + PRAZO_BUSCA,
        )
        .await
        .unwrap();
        // O processo lento é morto no prazo do Recoll; o `sleep 5` não é esperado.
        assert!(comeco.elapsed() < Duration::from_millis(4900));
        assert!(tentativa(&achados, "recoll").duracao_ms < CURTO.as_millis() as u64 + 400);
        assert!(achados.cortes.is_empty(), "{:?}", achados.cortes);
        assert_eq!(motor, "kensaku");
        assert_eq!(achados.itens[0].origem, Some("kensaku"));
        assert_eq!(tentativa(&achados, "recoll").desfecho, "indisponivel");
    }

    #[tokio::test]
    async fn teto_de_um_indice_nao_limita_quando_o_outro_cobriu_tudo() {
        let (_raiz, pasta, ferramentas) = bancada();
        let pdf = pasta.join("nota.pdf");
        fs::write(&pdf, "%PDF").unwrap();
        let outros: Vec<_> = (0..LIMITE_PADRAO)
            .map(|n| {
                let p = pasta.join(format!("ruido{n}.txt"));
                fs::write(&p, "sem o valor").unwrap();
                p
            })
            .collect();
        let mut pares: Vec<_> = outros.iter().map(|p| (p.as_path(), None)).collect();
        pares.push((pdf.as_path(), None));
        fs::write(ferramentas.join("k.json"), json_kensaku(&pares)).unwrap();
        fs::write(
            ferramentas.join("r.out"),
            linha_recoll(&pdf, "Valor R$ 2.537,42"),
        )
        .unwrap();
        let k = script(
            &ferramentas,
            "kensaku",
            &format!("/bin/cat '{}'", ferramentas.join("k.json").display()),
        );
        let r = script(
            &ferramentas,
            "recollq",
            &format!("/bin/cat '{}'", ferramentas.join("r.out").display()),
        );
        for recoll_cobre in [true, false] {
            let (achados, _) = buscar_com_indices(
                busca(&pasta, "2.537,42"),
                Some(kensaku::Local::de_teste(
                    k.clone(),
                    vec![pasta.clone()],
                    true,
                    FOLGA,
                )),
                Some(recoll::Local::de_teste(
                    r.clone(),
                    vec![pasta.clone()],
                    recoll_cobre,
                    FOLGA,
                )),
                Instant::now() + PRAZO_BUSCA,
            )
            .await
            .unwrap();
            assert_eq!(achados.itens.len(), 1, "{:?}", achados.cortes);
            assert!(
                !achados.cortes.contains("teto_kensaku"),
                "{:?}",
                achados.cortes
            );
            // Com o Recoll cobrindo o escopo, o teto do Kensaku não deixa o
            // resultado parcial nem chama a varredura; sem essa cobertura, é a
            // varredura completa que tira o corte.
            let varreu = achados
                .tentativas
                .iter()
                .any(|t| t.motor == "varredura_local");
            assert_eq!(varreu, !recoll_cobre, "{:?}", achados.tentativas);
        }
    }

    #[test]
    fn mesmo_caminho_nos_dois_indices_guarda_o_trecho_em_qualquer_ordem() {
        let item = |trecho: Option<&str>, origem| Item {
            caminho: PathBuf::from("/x/nota.pdf"),
            tipo: Tipo::Pdf,
            tamanho: 1,
            modificado: None,
            trecho: trecho.map(str::to_owned),
            evidencia: None,
            origem,
            evidencias: Vec::new(),
        };
        let achados = |i: Item| {
            let mut a = Achados::default();
            a.adicionar(i);
            a
        };
        for recoll_primeiro in [true, false] {
            let com = achados(item(Some("valor 2.537,42"), Some("recoll")));
            let sem = achados(item(None, None));
            let (mut a, b) = if recoll_primeiro {
                (com, sem)
            } else {
                (sem, com)
            };
            a.unir(b);
            assert_eq!(a.itens.len(), 1);
            assert_eq!(a.itens[0].trecho.as_deref(), Some("valor 2.537,42"));
            assert_eq!(a.itens[0].origem, Some("recoll"));
        }
    }

    #[tokio::test]
    async fn verificacao_confere_ate_quatro_candidatos_sem_trecho() {
        let (_raiz, pasta, ferramentas) = bancada();
        let arquivos: Vec<_> = (1..=6)
            .map(|n| {
                let p = pasta.join(format!("doc{n}.txt"));
                let texto = if n == 3 {
                    "linha\nTotal R$ 2.537,42 pago\n"
                } else {
                    "outro valor 1.633,33"
                };
                fs::write(&p, texto).unwrap();
                p
            })
            .collect();
        let pares: Vec<_> = arquivos.iter().map(|p| (p.as_path(), None)).collect();
        fs::write(ferramentas.join("k.json"), json_kensaku(&pares)).unwrap();
        let k = script(
            &ferramentas,
            "kensaku",
            &format!("/bin/cat '{}'", ferramentas.join("k.json").display()),
        );
        let mut com_verificacao = busca(&pasta, "2.537,42");
        com_verificacao.verificacao = Some(Arc::new(Verificacao::default()));
        let (achados, _) = buscar_com_indices(
            com_verificacao.clone(),
            Some(kensaku::Local::de_teste(
                k.clone(),
                vec![pasta.clone()],
                true,
                FOLGA,
            )),
            None,
            Instant::now() + PRAZO_BUSCA,
        )
        .await
        .unwrap();
        assert_eq!(achados.itens.len(), 1, "{:?}", achados.tentativas);
        assert_eq!(achados.itens[0].caminho, arquivos[2]);
        assert_eq!(achados.itens[0].origem, Some("extracao_local"));
        assert!(achados.cortes.contains("candidatos_pendentes"));
        assert_eq!(
            com_verificacao
                .verificacao
                .unwrap()
                .textos
                .lock()
                .unwrap()
                .len(),
            4
        );
        assert_eq!(tentativa(&achados, "extracao_local").itens, 1);

        // Desligada: nenhum candidato sem trecho é aceito e o corte avisa.
        let (achados, _) = buscar_com_indices(
            busca(&pasta, "2.537,42"),
            Some(kensaku::Local::de_teste(
                k,
                vec![pasta.clone()],
                true,
                FOLGA,
            )),
            None,
            Instant::now() + PRAZO_BUSCA,
        )
        .await
        .unwrap();
        assert!(achados
            .tentativas
            .iter()
            .all(|t| t.motor != "extracao_local"));
        assert!(achados
            .tentativas
            .iter()
            .any(|t| t.motor == "varredura_local"));
        assert_eq!(achados.itens.len(), 1);
        assert_eq!(achados.itens[0].origem, Some("varredura_local"));
    }

    #[tokio::test]
    async fn escopo_parcial_junta_indice_e_varredura_e_reaplica_o_nome() {
        let (_raiz, pasta, ferramentas) = bancada();
        let base = pasta.parent().unwrap().to_path_buf();
        let fora = base.join("solta");
        fs::create_dir(&fora).unwrap();
        let dentro = pasta.join("recibo.txt");
        let outro_nome = pasta.join("lista.txt");
        let descoberto = fora.join("recibo-2.txt");
        for p in [&dentro, &outro_nome, &descoberto] {
            fs::write(p, "aluguel de dezembro pago").unwrap();
        }
        fs::write(
            ferramentas.join("r.out"),
            format!(
                "{}\n{}\n",
                linha_recoll(&dentro, "aluguel de dezembro pago"),
                linha_recoll(&outro_nome, "aluguel de dezembro pago")
            ),
        )
        .unwrap();
        let args = ferramentas.join("args");
        let cli = script(
            &ferramentas,
            "recollq",
            &format!(
                "echo \"$@\" > '{}'\n/bin/cat '{}'",
                args.display(),
                ferramentas.join("r.out").display()
            ),
        );
        let mut pedido = busca(&base, "dezembro pago");
        pedido.nome_normalizado = Some("recibo".into());
        pedido.nome = Some("recibo".into());
        let (achados, motor) = buscar_com_indices(
            pedido,
            None,
            Some(recoll::Local::de_teste(
                cli,
                vec![pasta.clone()],
                false,
                FOLGA,
            )),
            Instant::now() + PRAZO_BUSCA,
        )
        .await
        .unwrap();
        assert_eq!(motor, "recoll+varredura_local");
        let caminhos: BTreeSet<_> = achados.itens.iter().map(|i| i.caminho.clone()).collect();
        assert_eq!(caminhos, BTreeSet::from([dentro.clone(), descoberto]));
        assert!(
            tentativa(&achados, "recoll").inicio_ms
                <= tentativa(&achados, "varredura_local").inicio_ms + 50
        );
        let args = fs::read_to_string(args).unwrap();
        assert!(
            args.contains(&format!("\"dezembro pago\" dir:\"{}\"", pasta.display())),
            "{args}"
        );
    }

    /// Única que mexe em NEO_RECOLL_*: as raízes ficam numa pasta temporária
    /// própria, fora do escopo dos outros testes. Não depende de tempo.
    #[tokio::test]
    async fn configuracao_por_ambiente_confere_raizes_e_sem_indice_nao_chama() {
        let (_raiz, pasta, ferramentas) = bancada();
        let base = pasta.parent().unwrap().to_path_buf();
        fs::write(pasta.join("recibo.txt"), "aluguel de dezembro pago").unwrap();
        let marca = ferramentas.join("chamado");
        let cli = script(
            &ferramentas,
            "recollq",
            &format!(": > '{}'", marca.display()),
        );
        fs::write(
            ferramentas.join("recoll.conf"),
            format!("topdirs = {}\n", pasta.display()),
        )
        .unwrap();
        std::env::set_var("NEO_RECOLL_CLI", &cli);
        std::env::set_var("NEO_RECOLL_DATADIR", &ferramentas);
        std::env::set_var("NEO_RECOLL_CONFIG_DIR", &ferramentas);
        std::env::set_var("NEO_RECOLL_PASTAS", &pasta);

        let escopo = |p: &Path| Escopo::new(p.to_str()).unwrap();
        let coberto = recoll::Local::para_escopo(&escopo(&pasta)).unwrap();
        assert!(coberto.cobre_escopo);
        let parcial = recoll::Local::para_escopo(&escopo(&base)).unwrap();
        assert!(!parcial.cobre_escopo);
        assert!(recoll::Local::para_escopo(&escopo(&ferramentas)).is_none());

        let r = run(json!({"conteudo": "dezembro pago", "pasta": pasta, "sem_indice": true}))
            .await
            .unwrap();
        assert_eq!(r["motor"], "varredura_local", "{r}");
        assert!(!marca.exists());

        let automatico = run(json!({"conteudo": "dezembro pago", "pasta": pasta}))
            .await
            .unwrap();
        assert_eq!(automatico["resultados"][0]["origem"], "varredura_local");
        assert_eq!(automatico["tentativas"].as_array().unwrap().len(), 1);
        assert!(
            !marca.exists(),
            "o arquivo recém-criado já foi encontrado no disco"
        );

        let ausente = run(json!({"conteudo": "termo inexistente", "pasta": pasta}))
            .await
            .unwrap();
        let tentativas = ausente["tentativas"].as_array().unwrap();
        assert!(marca.exists());
        assert_eq!(tentativas[0]["motor"], "varredura_local");
        assert_eq!(
            tentativas
                .iter()
                .filter(|t| t["motor"] == "varredura_local")
                .count(),
            1
        );
        assert!(tentativas.iter().any(|t| t["motor"] == "recoll"));
        assert_eq!(ausente["total"], 0);

        // topdirs diferente das raízes desliga o Recoll.
        fs::write(
            ferramentas.join("recoll.conf"),
            format!("topdirs = {}\n", base.display()),
        )
        .unwrap();
        assert!(recoll::Local::para_escopo(&escopo(&pasta)).is_none());
        for var in [
            "NEO_RECOLL_CLI",
            "NEO_RECOLL_DATADIR",
            "NEO_RECOLL_CONFIG_DIR",
            "NEO_RECOLL_PASTAS",
        ] {
            std::env::remove_var(var);
        }
    }

    #[tokio::test]
    #[ignore = "Requer o índice real do Recoll com NEO_RECOLL_* e NEO_RECOLL_TESTE_TERMO"]
    async fn recoll_real_devolve_trecho() {
        let termo = std::env::var("NEO_RECOLL_TESTE_TERMO").unwrap();
        let pasta = std::env::var("NEO_RECOLL_TESTE_PASTA").unwrap();
        let r = run(json!({"conteudo": termo, "pasta": pasta, "tipo": "pdf", "sem_indice": false}))
            .await
            .unwrap();
        assert!(r["motor"].as_str().unwrap().contains("recoll"), "{r}");
        assert!(
            r["resultados"]
                .as_array()
                .unwrap()
                .iter()
                .any(|i| i["origem"] == "recoll"),
            "{r}"
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn atributo_do_indice_nao_muda_tipo_conhecido_do_arquivo() {
        let pasta = tempfile::tempdir().unwrap();
        let codigo = pasta.path().join("config.yml");
        let pdf = pasta.path().join("manual.pdf");
        fs::write(&codigo, "texto: assunto").unwrap();
        fs::write(&pdf, "%PDF-1.0").unwrap();
        let busca = Busca::new(Pedido {
            tipo: Some(Tipo::Documento),
            pasta: Some(pasta.path().to_string_lossy().into_owned()),
            ..Default::default()
        })
        .unwrap();
        assert!(busca.item(&codigo, true).is_none());
        assert_eq!(busca.item(&pdf, true).unwrap().0.tipo, Tipo::Pdf);
    }

    #[tokio::test]
    async fn ripgrep_literal_respeita_gitignore_filtros_e_caminhos_sensiveis() {
        let raiz = tempfile::tempdir().unwrap();
        let pasta = raiz.path();
        fs::create_dir(pasta.join(".git")).unwrap();
        fs::write(pasta.join(".gitignore"), "ignorado.rs\n").unwrap();
        fs::write(
            pasta.join("Orçamento.rs"),
            "linhas antes\nconst TOTAL: &str = \"saldo.+\";\n",
        )
        .unwrap();
        fs::write(pasta.join("ignorado.rs"), "saldo.+").unwrap();
        fs::write(pasta.join("outra.rs"), "saldoXYZ").unwrap();
        fs::write(pasta.join(".env"), "saldo.+").unwrap();
        fs::write(pasta.join("chave.pem"), "saldo.+").unwrap();
        #[cfg(unix)]
        std::os::unix::fs::symlink(pasta.join("chave.pem"), pasta.join("atalho.rs")).unwrap();

        let args = json!({
            "nome": "ORCAMENTO",
            "conteudo": "saldo.+",
            "tipo": "codigo",
            "pasta": pasta,
            "modificado_desde": "2001-01-01",
        });
        let resultado = run(args).await.unwrap();
        assert_eq!(resultado["motor"], "ripgrep");
        assert_eq!(resultado["total"], 1);
        let item = &resultado["resultados"][0];
        assert!(
            item["caminho"].as_str().unwrap().ends_with("Orçamento.rs")
                || dobrar(item["caminho"].as_str().unwrap()).ends_with("orcamento.rs")
        );
        assert_eq!(item["trecho"], "const TOTAL: &str = \"saldo.+\";");
        assert_eq!(item["tipo"], "codigo");

        let resultado = run(json!({"conteudo": "saldo.+", "pasta": pasta}))
            .await
            .unwrap();
        assert_eq!(resultado["total"], 1, "{resultado}");
    }

    #[test]
    fn reserva_limita_resultados_e_informa_busca_parcial() {
        let raiz = tempfile::tempdir().unwrap();
        let pasta = raiz.path();
        fs::write(pasta.join("notas-1.pdf"), "teste").unwrap();
        fs::write(pasta.join("notas-2.pdf"), "teste").unwrap();
        let busca = Busca::new(Pedido {
            tipo: Some(Tipo::Pdf),
            pasta: Some(pasta.to_string_lossy().into_owned()),
            limite: Some(1),
            ..Default::default()
        })
        .unwrap();
        let achados = varrer(
            &busca,
            Instant::now() + PRAZO_BUSCA,
            Some("spotlight_desligado_no_volume"),
        )
        .unwrap();
        let resultado = achados.resposta("ignore", busca.limite, false);
        assert_eq!(resultado["total"], 2);
        assert_eq!(resultado["resultados"].as_array().unwrap().len(), 1);
        assert_eq!(resultado["parcial"], true);
        assert_eq!(
            resultado["cortes"],
            json!(["limite_resultados", "spotlight_desligado_no_volume"])
        );
        let expirado = varrer(&busca, Instant::now(), None).unwrap();
        assert!(expirado.cortes.contains("tempo"));
        assert!(expirado.itens.is_empty());
    }

    #[test]
    fn checa_biblioteca_sistema_e_alvo_canonico() {
        let raiz = tempfile::tempdir().unwrap();
        let escopo = Escopo::new(None).unwrap();
        assert!(!escopo.permite(&escopo.library.join("cache.txt"), false));
        assert!(!escopo.permite(&escopo.library.join("Keychains/cache.txt"), false));
        assert!(!escopo.permite(Path::new("/System/Library/cache.txt"), false));
        assert!(!escopo.permite(&raiz.path().join(".env.segredos/a.txt"), false));
        assert!(!escopo.permite(&raiz.path().join(".ssh/config"), false));
        #[cfg(unix)]
        {
            let base = raiz.path().join("projeto");
            fs::create_dir(&base).unwrap();
            fs::write(raiz.path().join("fora.md"), "teste").unwrap();
            std::os::unix::fs::symlink(raiz.path().join("fora.md"), base.join("link.md")).unwrap();
            let escopo = Escopo::new(base.to_str()).unwrap();
            assert!(escopo.resolver_item(&base.join("link.md")).is_none());
        }
    }

    #[test]
    fn valida_consulta_e_teto_do_desktop() {
        assert!(Busca::new(Pedido::default()).is_err());
        assert!(desde(Some("2026-99-01")).is_err());
        let busca = Busca::new(Pedido {
            nome: Some("nota".into()),
            limite: Some(999),
            ..Default::default()
        })
        .unwrap();
        assert_eq!(busca.limite, LIMITE_MAX);
    }

    #[test]
    fn filtros_opcionais_vazios_equivalem_a_ausentes() {
        let pedido = serde_json::from_value(json!({
            "nome": "Zion", "conteudo": " ", "tipo": "", "pasta": " ",
            "modificado_desde": "", "limite": 20,
        }))
        .unwrap();
        let busca = Busca::new(pedido).unwrap();
        assert_eq!(busca.nome.as_deref(), Some("Zion"));
        assert!(busca.conteudo.is_none() && busca.tipo.is_none());
        assert!(busca.escopo.pasta.is_none() && busca.desde.is_none());
        assert!(serde_json::from_value::<Pedido>(json!({"tipo": "outro"})).is_err());
    }

    #[test]
    fn varredura_cortada_ou_vazia_chama_o_ultimo_recurso() {
        let item = |nome: &str| Item {
            caminho: PathBuf::from("/tmp").join(nome),
            tipo: Tipo::Arquivo,
            tamanho: 0,
            modificado: None,
            trecho: None,
            evidencia: None,
            origem: None,
            evidencias: Vec::new(),
        };
        let achados = |cortes: &[&'static str], itens: usize| {
            let mut a = Achados::default();
            (0..itens).for_each(|n| a.adicionar(item(&format!("a{n}"))));
            a.cortes.extend(cortes.iter().copied());
            Ok((a, "varredura_local"))
        };
        assert!(precisa_do_ultimo_recurso(&achados(&[], 0)));
        assert!(precisa_do_ultimo_recurso(&Err("falhou".into())));
        assert!(precisa_do_ultimo_recurso(&achados(&["teto_entradas"], 3)));
        assert!(precisa_do_ultimo_recurso(&achados(&["tempo"], 1)));
        assert!(!precisa_do_ultimo_recurso(&achados(&[], 2)));
        assert!(!precisa_do_ultimo_recurso(&achados(
            &["limite_resultados", "itens_inacessiveis"],
            2
        )));
        assert_eq!(
            com_spotlight("varredura_local"),
            "varredura_local+spotlight"
        );
        assert_eq!(
            com_spotlight("kensaku+varredura_local"),
            "kensaku+varredura_local+spotlight"
        );
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn spotlight_une_achados_e_preserva_o_corte_da_varredura() {
        let item = |caminho: &str| Item {
            caminho: PathBuf::from(caminho),
            tipo: Tipo::Pasta,
            tamanho: 0,
            modificado: None,
            trecho: None,
            evidencia: None,
            origem: None,
            evidencias: Vec::new(),
        };
        let varredura = |cortes: &[&'static str]| {
            let mut a = Achados::default();
            a.adicionar(item("/Users/x/Documents/projetos/site/Studeo_files"));
            a.cortes.extend(cortes.iter().copied());
            Ok((a, "varredura_local"))
        };
        let indice = |cortes: &[&'static str]| {
            let mut a = Achados::default();
            a.adicionar(item("/Users/x/Documents/studeo"));
            a.adicionar(item("/Users/x/Documents/projetos/site/Studeo_files"));
            a.cortes.extend(cortes.iter().copied());
            a
        };

        let (achados, motor) = juntar_com_spotlight(
            varredura(&["teto_entradas", "itens_inacessiveis"]),
            indice(&[]),
            Some("studeo"),
        );
        assert_eq!(motor, "varredura_local+spotlight");
        assert_eq!(achados.itens.len(), 2);
        assert_eq!(
            achados.itens[0].caminho,
            Path::new("/Users/x/Documents/studeo")
        );
        assert_eq!(
            achados.cortes.iter().copied().collect::<Vec<_>>(),
            ["itens_inacessiveis", "teto_entradas"]
        );

        let (achados, _) =
            juntar_com_spotlight(varredura(&["teto_entradas"]), indice(&["tempo"]), None);
        assert!(achados.cortes.contains("teto_entradas") && achados.cortes.contains("tempo"));

        let mut vazia = Achados::default();
        vazia.cortes.insert("teto_entradas");
        let (achados, motor) =
            juntar_com_spotlight(Ok((vazia, "varredura_local")), indice(&[]), None);
        assert_eq!(motor, "spotlight");
        assert!(achados.cortes.contains("teto_entradas"));
    }

    #[tokio::test]
    async fn nome_exato_sem_extensao_supera_prefixo_em_pasta_mais_rasa() {
        let pasta = tempfile::tempdir().unwrap();
        let sub = pasta.path().join("dezembro");
        fs::create_dir(&sub).unwrap();
        fs::write(sub.join("Balanço.pdf"), "").unwrap();
        fs::write(pasta.path().join("balanco-antigo.pdf"), "").unwrap();
        let r =
            run(json!({"pasta": pasta.path(), "nome": "balanço", "limite": 1, "sem_indice": true}))
                .await
                .unwrap();
        assert_eq!(r["total"], 2);
        assert!(dobrar(r["resultados"][0]["caminho"].as_str().unwrap())
            .ends_with("/dezembro/balanco.pdf"));
    }

    #[test]
    fn busca_por_nome_pula_pastas_ocultas_e_ignoradas() {
        let raiz = tempfile::tempdir().unwrap();
        let pasta = raiz.path();
        for dir in [".build", "node_modules", "docs"] {
            fs::create_dir(pasta.join(dir)).unwrap();
        }
        fs::write(pasta.join(".gitignore"), "node_modules/\n").unwrap();
        fs::write(pasta.join(".build/alvo-cache.txt"), "x").unwrap();
        fs::write(pasta.join("node_modules/alvo-dep.txt"), "x").unwrap();
        fs::write(pasta.join("docs/alvo-real.txt"), "x").unwrap();
        let buscar = |nome: &str| {
            let busca = Busca::new(Pedido {
                nome: Some(nome.into()),
                pasta: Some(pasta.to_string_lossy().into_owned()),
                ..Default::default()
            })
            .unwrap();
            varrer(&busca, Instant::now() + PRAZO_BUSCA, None).unwrap()
        };
        let achados = buscar("alvo");
        let nomes: Vec<_> = achados
            .itens
            .iter()
            .map(|i| nome_item(&i.caminho))
            .collect();
        assert_eq!(nomes, ["alvo-real.txt"]);

        let oculta = buscar(".build");
        assert_eq!(oculta.itens.len(), 1);
        assert_eq!(nome_item(&oculta.itens[0].caminho), ".build");
    }

    #[test]
    fn documento_abrange_pdf_e_nome_combina_palavras_com_separadores_distintos() {
        let raiz = tempfile::tempdir().unwrap();
        let pdf = raiz.path().join("Guia_Completo_Prolabore.pdf");
        let outro = raiz.path().join("Guia_de_Notas.md");
        fs::write(&pdf, "teste").unwrap();
        fs::write(outro, "teste").unwrap();
        let pedido = Busca::new(Pedido {
            nome: Some("guia pró labore".into()),
            tipo: Some(Tipo::Documento),
            pasta: Some(raiz.path().to_string_lossy().into_owned()),
            ..Default::default()
        })
        .unwrap();
        let achados = varrer(&pedido, Instant::now() + PRAZO_BUSCA, None).unwrap();
        assert_eq!(achados.itens.len(), 1);
        assert_eq!(achados.itens[0].caminho, fs::canonicalize(pdf).unwrap());
        assert_eq!(achados.itens[0].tipo, Tipo::Pdf);
    }
}

#[cfg(test)]
mod profundidade_tests {
    use super::*;

    #[tokio::test]
    async fn raiz_limita_as_entradas_do_walker_e_o_resultado() {
        let pasta = tempfile::tempdir().unwrap();
        let raiz = fs::canonicalize(pasta.path()).unwrap();
        let sub = raiz.join("sub");
        fs::create_dir(&sub).unwrap();
        fs::write(raiz.join("direto.png"), b"fixture").unwrap();
        for n in 0..12 {
            fs::write(sub.join(format!("imagem-{n}.png")), b"fixture").unwrap();
        }
        let busca = Busca::new(Pedido {
            pasta: Some(raiz.to_str().unwrap().into()),
            tipo: Some(Tipo::Imagem),
            recursivo: Some(false),
            ..Default::default()
        })
        .unwrap();
        let achados = varrer(&busca, Instant::now() + PRAZO_BUSCA, None).unwrap();
        assert_eq!(achados.entradas_visitadas, 3);
        assert_eq!(achados.itens.len(), 1);

        let rasa = run(json!({"pasta": raiz, "tipo": "imagem", "recursivo": false}))
            .await
            .unwrap();
        assert_eq!(rasa["motor"], "varredura_local");
        assert_eq!(rasa["cobertura"][0]["outcome"], "completed");
        assert_eq!(rasa["cobertura"][0]["escopo"], json!({"pasta": raiz, "recursivo": false}));
        assert_eq!(rasa["resultados"][0]["caminho"], json!(raiz.join("direto.png")));
        assert_eq!(rasa["total"], 1);
        let recursiva = run(json!({"pasta": raiz, "tipo": "imagem", "sem_indice": true}))
            .await
            .unwrap();
        assert_eq!(recursiva["total"], 13);
        assert_eq!(recursiva["escopo"]["recursivo"], true);
    }

    #[tokio::test]
    async fn prazo_e_cancelamento_da_busca_rasa_deixam_cobertura_parcial() {
        let pasta = tempfile::tempdir().unwrap();
        let mut busca = Busca::new(Pedido {
            pasta: Some(pasta.path().to_str().unwrap().into()),
            tipo: Some(Tipo::Imagem),
            recursivo: Some(false),
            ..Default::default()
        })
        .unwrap();
        let achados = varrer(&busca, Instant::now(), None).unwrap();
        let expirou = busca.registrar_escopo(achados.resposta("varredura_local", busca.limite, false));
        assert_eq!(expirou["parcial"], true);
        assert_eq!(expirou["stop_reason"], "timeout");

        let (cancelar, cancelamento) = tokio::sync::watch::channel(false);
        cancelar.send(true).unwrap();
        busca.cancelamento = Some(cancelamento.clone());
        let interrompida = varrer(&busca, Instant::now() + PRAZO_BUSCA, None).unwrap();
        assert_eq!(interrompida.entradas_visitadas, 0);
        let saiu = run_with(
            json!({"pasta": pasta.path(), "tipo": "imagem", "significado": "gato", "recursivo": false}),
            None,
            Some(cancelamento),
        )
        .await
        .unwrap();
        assert_eq!(saiu["stop_reason"], "cancelled");
        assert_eq!(saiu["cobertura"][0]["outcome"], "cancelled");
        assert_eq!(saiu["total"], 0);
    }

    #[cfg(unix)]
    #[tokio::test]
    async fn evidencia_de_nome_e_pai_real_respeitam_a_raiz() {
        use std::os::unix::fs::symlink;

        let pasta = tempfile::tempdir().unwrap();
        let raiz = fs::canonicalize(pasta.path()).unwrap();
        let sub = raiz.join("imagens");
        fs::create_dir(&sub).unwrap();
        let fora = sub.join("gato-falso.png");
        let link = raiz.join("gato-link.png");
        let direto = raiz.join("gato.png");
        fs::write(&fora, b"fixture").unwrap();
        fs::write(&direto, b"fixture").unwrap();
        symlink(&fora, &link).unwrap();

        let resultado = run(json!({
            "pasta": raiz, "tipo": "imagem",
            "significado": "gato", "recursivo": false,
        }))
        .await
        .unwrap();
        assert_eq!(resultado["total"], 1);
        assert_eq!(resultado["resultados"][0]["caminho"], json!(direto));
        assert_eq!(resultado["resultados"][0]["evidencia"], "nome");

        let busca = Busca::new(Pedido {
            pasta: Some(raiz.to_str().unwrap().into()),
            tipo: Some(Tipo::Imagem),
            recursivo: Some(false),
            ..Default::default()
        })
        .unwrap();
        let projetado = busca.registrar_escopo(json!({
            "total": 3, "cortes": [], "resultados": [
                {"caminho": direto}, {"caminho": fora}, {"caminho": link},
            ],
        }));
        assert_eq!(projetado["total"], 1);
        assert_eq!(projetado["parcial"], true);
    }

    #[tokio::test]
    async fn busca_rasa_com_texto_exato_respeita_caixa_e_acentos() {
        let pasta = tempfile::tempdir().unwrap();
        for (nome, texto) in [
            ("certo.txt", "Termo: Rescisão antecipada"),
            ("caixa.txt", "Termo: rescisão antecipada"),
            ("acento.txt", "Termo: Rescisao antecipada"),
        ] {
            fs::write(pasta.path().join(nome), texto).unwrap();
        }
        let resultado = run(json!({
            "pasta": pasta.path(), "tipo": "documento", "recursivo": false,
            "conteudo": "Rescisão antecipada", "conteudo_exato": true,
        }))
        .await
        .unwrap();
        assert_eq!(resultado["total"], 1);
        assert!(resultado["resultados"][0]["caminho"]
            .as_str()
            .unwrap()
            .ends_with("/certo.txt"));
    }
}
