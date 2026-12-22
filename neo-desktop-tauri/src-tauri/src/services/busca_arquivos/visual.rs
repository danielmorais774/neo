use super::*;
use std::cmp::Reverse;
use std::io::{Seek, Write};
use std::process::Stdio;
use std::sync::OnceLock;
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};
use tokio::process::{Child, ChildStdin, ChildStdout, Command};

const MAX_LINHA_HELPER: u64 = 1024 * 1024;
const SANDBOX: &str = "/usr/bin/sandbox-exec";

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Opcoes {
    rotulos: Vec<String>,
    prazo_s: f64,
    max_imagens: usize,
    limiar_confirma: f32,
    #[serde(default)]
    limiar_por_rotulo: HashMap<String, f32>,
    limiar_descarta: f32,
    ocr_nivel: NivelOcr,
    modelo_max_imagens: usize,
    miniatura_lado_px: usize,
    miniaturas_max_bytes: usize,
}

#[derive(Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
enum NivelOcr {
    Rapido,
    Preciso,
}

#[derive(Default, Serialize)]
struct Cobertura {
    enumeracao_completa: bool,
    enumeradas: usize,
    verificadas: usize,
    confirmadas: usize,
    descartadas: usize,
    inconclusivas: usize,
    pendentes: usize,
    ilegiveis: usize,
    sem_suporte: usize,
    quadros_unicos: usize,
    rotulos_invalidos: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    fototeca: Option<&'static str>,
    #[serde(skip_serializing_if = "Option::is_none")]
    motivo: Option<&'static str>,
    enumeracao_ms: u128,
    scanner_ms: u128,
}

#[derive(Deserialize)]
struct Rotulo {
    id: String,
    confianca: f32,
}

#[derive(Deserialize)]
struct Leitura {
    revisao: String,
    rotulos: Option<Vec<Rotulo>>,
    texto: Option<String>,
    texto_truncado: Option<bool>,
    miniatura: Option<String>,
    quadro_unico: Option<bool>,
    erro: Option<String>,
}

struct Scanner {
    _processo: Child,
    entrada: ChildStdin,
    saida: BufReader<ChildStdout>,
    _scratch: tempfile::TempDir,
}

fn caminho_helper() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    let path = exe.parent()?.join("NeoImageScan");
    path.is_file()
        .then(|| fs::canonicalize(path).ok())
        .flatten()
}

fn perfil(helper: &Path, scratch: &Path, caminhos: impl IntoIterator<Item = PathBuf>) -> String {
    // O Vision lê a entrada do diretório do executável ao inicializar o modelo.
    // Cada imagem enumerada recebe permissão individual, inclusive em busca rasa.
    let mut perfil = format!(
        "(version 1) (allow default) (deny network*) (deny file-read-data) (deny file-write*) \
         (allow file-read-data (literal \"/\" \"/dev/null\" {} {}) \
         (subpath \"/System/Library\" \"/usr/lib\" \"/usr/share\" {})) \
         (allow file-write* (subpath {}))",
        json!(helper),
        json!(helper.parent()),
        json!(scratch),
        json!(scratch),
    );
    for caminho in caminhos {
        perfil.push_str(&format!(
            " (allow file-read-data (literal {}))",
            json!(caminho)
        ));
    }
    perfil
}

fn sondar_taxonomia(helper: &Path) -> Option<HashSet<String>> {
    let scratch = tempfile::tempdir().ok()?;
    let pasta = fs::canonicalize(scratch.path()).ok()?;
    let mut saida = tempfile::tempfile_in(&pasta).ok()?;
    let mut processo = std::process::Command::new(SANDBOX)
        .args(["-p", &perfil(helper, &pasta, [])])
        .arg(helper)
        .arg("--taxonomia")
        .env_clear()
        .env("TMPDIR", &pasta)
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .stdout(saida.try_clone().ok()?)
        .spawn()
        .ok()?;
    let prazo = Instant::now() + Duration::from_secs(2);
    loop {
        match processo.try_wait() {
            Ok(Some(status)) if status.success() => break,
            Ok(Some(_)) => return None,
            Ok(None) if Instant::now() < prazo => std::thread::sleep(Duration::from_millis(10)),
            _ => {
                let _ = processo.kill();
                let _ = processo.wait();
                return None;
            }
        }
    }
    saida.rewind().ok()?;
    let rotulos: HashSet<String> = serde_json::from_reader(saida.take(64 * 1024)).ok()?;
    (!rotulos.is_empty()).then_some(rotulos)
}

fn taxonomia() -> Option<&'static HashSet<String>> {
    static ROTULOS: OnceLock<Option<HashSet<String>>> = OnceLock::new();
    ROTULOS
        .get_or_init(|| sondar_taxonomia(&caminho_helper()?))
        .as_ref()
}

pub(in crate::services) fn disponivel() -> bool {
    caminho_helper().is_some() && taxonomia().is_some()
}

impl Scanner {
    fn iniciar(
        helper: &Path,
        caminhos: impl IntoIterator<Item = PathBuf>,
    ) -> std::io::Result<Self> {
        let scratch = tempfile::tempdir()?;
        let pasta = fs::canonicalize(scratch.path())?;
        let mut regras = tempfile::NamedTempFile::new_in(&pasta)?;
        regras.write_all(perfil(helper, &pasta, caminhos).as_bytes())?;
        let mut processo = Command::new(SANDBOX)
            .arg("-f")
            .arg(regras.path())
            .arg(helper)
            .env_clear()
            .env("TMPDIR", &pasta)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .kill_on_drop(true)
            .spawn()?;
        // sandbox-exec abre o perfil no próprio processo, depois de spawn().
        regras.keep().map_err(|erro| erro.error)?;
        let entrada = processo.stdin.take().expect("stdin do scanner");
        let saida = BufReader::new(processo.stdout.take().expect("stdout do scanner"));
        Ok(Self {
            _processo: processo,
            entrada,
            saida,
            _scratch: scratch,
        })
    }

    async fn ler(&mut self, pedido: Value, revisao: &str) -> Option<Leitura> {
        let mut linha = serde_json::to_vec(&pedido).ok()?;
        linha.push(b'\n');
        self.entrada.write_all(&linha).await.ok()?;
        linha.clear();
        (&mut self.saida)
            .take(MAX_LINHA_HELPER)
            .read_until(b'\n', &mut linha)
            .await
            .ok()?;
        if linha.last() != Some(&b'\n') {
            return None;
        }
        let leitura: Leitura = serde_json::from_slice(&linha).ok()?;
        (leitura.revisao == revisao).then_some(leitura)
    }
}

fn pacote(path: &Path) -> bool {
    path.extension()
        .and_then(|ext| ext.to_str())
        .is_some_and(|ext| {
            matches!(
                ext.to_ascii_lowercase().as_str(),
                "photoslibrary"
                    | "photolibrary"
                    | "aplibrary"
                    | "app"
                    | "bundle"
                    | "framework"
                    | "plugin"
                    | "appex"
                    | "pages"
                    | "key"
                    | "numbers"
                    | "rtfd"
                    | "xcodeproj"
                    | "xcworkspace"
                    | "pkg"
                    | "sparsebundle"
                    | "imovielibrary"
                    | "fcpbundle"
            )
        })
}

fn raizes(busca: &Busca) -> Vec<PathBuf> {
    if let Some(pasta) = &busca.escopo.pasta {
        return vec![pasta.clone()];
    }
    let mut raizes = file_ops::allowed_roots();
    if let Some(imagens) = dirs::picture_dir() {
        raizes.push(file_ops::real_path(&imagens));
    }
    raizes.sort();
    raizes.dedup();
    raizes
}

fn enumerar(busca: &Busca, raizes: &[PathBuf], prazo: Instant) -> (Achados, Vec<Value>) {
    let mut achados = Achados::default();
    let mut cobertura = Vec::new();
    let projeto_excluido = busca
        .escopo
        .pasta
        .is_none()
        .then(|| dirs::document_dir().map(|docs| file_ops::real_path(&docs).join("projects")))
        .flatten();
    let mut entradas = 0;
    for raiz in raizes {
        let mut corte = None;
        if !busca.escopo.permite(raiz, false) || !raiz.is_dir() || raiz.ancestors().any(pacote) {
            corte = Some("raiz_indisponivel");
        } else {
            let mut walker = WalkBuilder::new(raiz);
            let escopo = busca.escopo.clone();
            let projeto = projeto_excluido.clone();
            walker
                .max_depth((!busca.recursivo).then_some(1))
                .follow_links(false)
                .require_git(false)
                .filter_entry(move |e| {
                    e.depth() == 0
                        || (escopo.permite(e.path(), false)
                            && projeto.as_deref() != Some(e.path())
                            && !(e.file_type().is_some_and(|kind| kind.is_dir())
                                && pacote(e.path())))
                });
            for entrada in walker.build() {
                if busca.cancelada() || Instant::now() >= prazo || entradas >= MAX_ENTRADAS {
                    corte = Some(if busca.cancelada() {
                        "cancelada"
                    } else if entradas >= MAX_ENTRADAS {
                        "teto_entradas"
                    } else {
                        "tempo"
                    });
                    break;
                }
                entradas += 1;
                let Ok(entrada) = entrada else {
                    corte = Some("itens_inacessiveis");
                    continue;
                };
                if !entrada.file_type().is_some_and(|kind| kind.is_file())
                    || !busca.nome_permite(entrada.path())
                {
                    continue;
                }
                if let Some((item, _)) = busca.item(entrada.path(), false) {
                    if item.caminho == entrada.path() && item.caminho.starts_with(raiz) {
                        achados.adicionar(item);
                    }
                }
            }
        }
        if let Some(motivo) = corte {
            achados.cortes.insert(motivo);
        }
        cobertura.push(json!({
            "pasta": raiz, "outcome": if corte.is_none() { "completed" } else { "truncated" },
            "stop_reason": corte, "escopo": {"pasta": raiz, "recursivo": busca.recursivo},
        }));
    }
    if raizes.is_empty() {
        achados.cortes.insert("raiz_indisponivel");
    }
    (achados, cobertura)
}

fn corresponde_ao_assunto(rotulo: &str, assunto: &str) -> bool {
    rotulo.replace('_', " ") == assunto
        || match rotulo {
            "cat" => matches!(assunto, "gato" | "gatos" | "gata" | "gatas"),
            "dog" => matches!(
                assunto,
                "cao" | "caes" | "cachorro" | "cachorros" | "cadela" | "cadelas"
            ),
            "penguin" => matches!(assunto, "pinguim" | "pinguins"),
            _ => false,
        }
}

async fn interrupcao(cancel: Option<tokio::sync::watch::Receiver<bool>>) {
    if let Some(mut cancel) = cancel {
        let _ = cancel.wait_for(|parar| *parar).await;
    } else {
        std::future::pending::<()>().await;
    }
}

async fn ler_ate(
    scanner: &mut Scanner,
    pedido: Value,
    revisao: &str,
    busca: &Busca,
    prazo: Instant,
) -> Result<Leitura, &'static str> {
    tokio::select! {
        biased;
        _ = interrupcao(busca.cancelamento.clone()) => Err("cancelada"),
        leitura = tokio::time::timeout_at(prazo.into(), scanner.ler(pedido, revisao)) => {
            leitura.map_err(|_| "tempo")?.ok_or("scanner_indisponivel")
        }
    }
}

pub(super) async fn buscar(
    pedido: Pedido,
    opcoes: Opcoes,
    cancelamento: Option<tokio::sync::watch::Receiver<bool>>,
) -> Result<Value, String> {
    let helper = caminho_helper().ok_or("scanner de imagens indisponível")?;
    let taxonomia = taxonomia().ok_or("taxonomia do scanner indisponível")?;
    buscar_com(pedido, opcoes, cancelamento, &helper, taxonomia).await
}

async fn buscar_com(
    mut pedido: Pedido,
    opcoes: Opcoes,
    cancelamento: Option<tokio::sync::watch::Receiver<bool>>,
    helper: &Path,
    taxonomia: &HashSet<String>,
) -> Result<Value, String> {
    let inicio = Instant::now();
    let prazo = Duration::try_from_secs_f64(opcoes.prazo_s)
        .ok()
        .filter(|tempo| !tempo.is_zero() && *tempo <= Duration::from_secs(60))
        .ok_or("prazo visual inválido")?;
    let fim = inicio + prazo;
    let assunto = termo(pedido.significado.take())?.unwrap_or_default();
    if pedido.tipo != Some(Tipo::Imagem)
        || (assunto.is_empty() && pedido.conteudo.as_deref().and_then(nao_vazio).is_none())
    {
        return Err("a conferência visual precisa de tipo imagem e assunto ou texto".into());
    }
    // A busca visual recebe o literal diretamente, sem interpretar valor como texto.
    pedido.valor = None;
    let mut busca = Busca::new(pedido)?;
    busca.cancelamento = cancelamento;
    let raizes = raizes(&busca);
    if !busca.recursivo {
        busca.raizes_rasas = raizes.clone();
    }
    let no_disco = busca.clone();
    let raizes_disco = raizes.clone();
    let (enumerados, por_raiz) =
        tokio::task::spawn_blocking(move || enumerar(&no_disco, &raizes_disco, inicio + prazo / 2))
            .await
            .map_err(|_| "não consegui enumerar as imagens")?;
    let inicio_scanner = Instant::now();
    let mut cobertura = Cobertura {
        enumeradas: enumerados.itens.len(),
        enumeracao_completa: enumerados.cortes.is_empty(),
        fototeca: busca.escopo.pasta.is_none().then_some("nao_pesquisada"),
        enumeracao_ms: inicio_scanner.duration_since(inicio).as_millis(),
        ..Default::default()
    };
    let mut achados = Achados {
        cortes: enumerados.cortes,
        ..Default::default()
    };
    let mut validos = Vec::new();
    let dobrado = dobrar(&assunto);
    let rotulo_calibrado = ["cat", "dog", "penguin"]
        .into_iter()
        .find(|rotulo| taxonomia.contains(*rotulo) && corresponde_ao_assunto(rotulo, &dobrado));
    if let Some(rotulo) = rotulo_calibrado {
        validos.push(rotulo);
    }
    for rotulo in opcoes
        .rotulos
        .iter()
        .take(3)
        .filter(|_| !assunto.is_empty() && rotulo_calibrado.is_none())
    {
        if taxonomia.contains(rotulo) {
            validos.push(rotulo.as_str());
        } else {
            cobertura
                .rotulos_invalidos
                .push(rotulo.chars().take(60).collect());
        }
    }
    let palavras: Vec<_> = palavras_no_nome(&dobrado).collect();
    let assunto_reconhecido = validos
        .as_slice()
        .first()
        .is_some_and(|rotulo| validos.len() == 1 && corresponde_ao_assunto(rotulo, &dobrado));
    let limiar_confirma = validos
        .first()
        .and_then(|rotulo| opcoes.limiar_por_rotulo.get(*rotulo))
        .copied()
        .unwrap_or(opcoes.limiar_confirma);
    let mut itens = enumerados.itens;
    itens.sort_by_cached_key(|item| {
        let nome = nome_item(&item.caminho);
        (
            Reverse(palavras.iter().any(|p| nome.contains(p))),
            Reverse(item.modificado),
            item.caminho.clone(),
        )
    });
    let max_imagens = opcoes.max_imagens.clamp(1, 2000);
    let mut scanner = if itens.is_empty() || Instant::now() >= fim || busca.cancelada() {
        None
    } else {
        Scanner::iniciar(
            helper,
            itens
                .iter()
                .take(max_imagens)
                .map(|item| item.caminho.clone()),
        )
        .ok()
    };
    let max_bytes = opcoes.miniaturas_max_bytes.min(900_000);
    let max_modelo = opcoes.modelo_max_imagens.min(20);
    let tem_modelo = max_bytes > 0 && max_modelo > 0;
    let fim_analise = if tem_modelo { fim - prazo / 5 } else { fim };
    let mut inconclusivas = Vec::new();
    let nomes: Vec<_> = itens
        .iter()
        .filter_map(|item| {
            let nome = nome_item(&item.caminho);
            (validos.is_empty()
                && cobertura.rotulos_invalidos.is_empty()
                && busca.conteudo.is_none()
                && !palavras.is_empty()
                && palavras.iter().all(|p| nome.contains(p)))
            .then(|| {
                let mut pelo_nome = item.clone();
                pelo_nome.evidencia = Some("nome");
                pelo_nome
            })
        })
        .take(busca.limite)
        .collect();
    let mut scanner_utilizavel = true;
    for (indice, mut item) in itens.into_iter().take(max_imagens).enumerate() {
        if !inconclusivas.is_empty() && Instant::now() >= fim_analise {
            cobertura.motivo = Some("tempo");
            break;
        }
        let Some(scanner) = scanner.as_mut() else {
            cobertura.motivo = Some(if busca.cancelada() {
                "cancelada"
            } else if Instant::now() >= fim {
                "tempo"
            } else {
                "scanner_indisponivel"
            });
            break;
        };
        let revisao = indice.to_string();
        let pedido = json!({
            "caminho": item.caminho, "revisao": revisao, "classificar": !validos.is_empty(),
            "ocr": (validos.is_empty() || busca.conteudo.is_some()).then_some(opcoes.ocr_nivel),
        });
        let leitura = match ler_ate(scanner, pedido, &revisao, &busca, fim).await {
            Ok(leitura) => leitura,
            Err(motivo) => {
                cobertura.motivo = Some(motivo);
                scanner_utilizavel = false;
                break;
            }
        };
        cobertura.verificadas += 1;
        let quadro_unico = leitura.quadro_unico == Some(true);
        cobertura.quadros_unicos += usize::from(quadro_unico);
        let texto = leitura.texto.as_deref().map(dobrar);
        let palavra_no_texto = |palavra: &str| {
            texto.as_ref().is_some_and(|t| {
                t.split(|c: char| !c.is_alphanumeric())
                    .any(|p| p == palavra)
            })
        };
        let literal_encontrado = busca.conteudo.as_deref().is_some_and(|literal| {
            if busca.conteudo_exato {
                leitura
                    .texto
                    .as_deref()
                    .is_some_and(|t| t.contains(literal))
            } else {
                texto.as_ref().is_some_and(|t| t.contains(&dobrar(literal)))
            }
        });
        let rotulo_encontrado = |rotulo: &str, teste: &dyn Fn(f32) -> bool| {
            leitura
                .rotulos
                .as_ref()
                .is_some_and(|lista| lista.iter().any(|r| r.id == rotulo && teste(r.confianca)))
        };
        let texto_confirma = literal_encontrado
            || (busca.conteudo.is_none()
                && !palavras.is_empty()
                && palavras.iter().all(|p| palavra_no_texto(p)));
        if assunto_reconhecido
            && cobertura.rotulos_invalidos.is_empty()
            && rotulo_encontrado(validos[0], &|c| c >= limiar_confirma)
            && (busca.conteudo.is_none() || literal_encontrado)
        {
            cobertura.confirmadas += 1;
            item.evidencia = Some("visual_local");
            achados.adicionar(item);
        } else if validos.is_empty() && cobertura.rotulos_invalidos.is_empty() && texto_confirma {
            cobertura.confirmadas += 1;
            item.evidencia = Some("texto_na_imagem");
            achados.adicionar(item);
        } else if !quadro_unico
            && leitura.erro.is_none()
            && ((busca.conteudo.is_some()
                && !literal_encontrado
                && leitura.texto_truncado == Some(false))
                || (opcoes.limiar_descarta > 0.0
                    && assunto_reconhecido
                    && cobertura.rotulos_invalidos.is_empty()
                    && rotulo_encontrado(validos[0], &|c| c < opcoes.limiar_descarta)))
        {
            cobertura.descartadas += 1;
        } else if leitura.erro.as_deref() == Some("ilegivel") {
            cobertura.ilegiveis += 1;
        } else if leitura.erro.as_deref() == Some("grande_demais")
            || (leitura.erro.as_deref() == Some("formato") && leitura.quadro_unico.is_none())
        {
            cobertura.sem_suporte += 1;
        } else {
            cobertura.inconclusivas += 1;
            let palavras_no_texto = palavras.iter().filter(|p| palavra_no_texto(p)).count();
            inconclusivas.push((Reverse(palavras_no_texto), indice, item, quadro_unico));
        }
    }
    cobertura.pendentes = cobertura.enumeradas - cobertura.verificadas;
    if cobertura.pendentes > 0 && cobertura.motivo.is_none() {
        cobertura.motivo = Some("limite_imagens");
    }
    if let Some(motivo) = cobertura.motivo {
        achados.cortes.insert(motivo);
    }
    let mut miniaturas = Vec::new();
    let mut bytes = 0;
    if scanner_utilizavel && tem_modelo {
        if let Some(scanner) = scanner.as_mut() {
            inconclusivas.sort_by_key(|(palavras, indice, _, _)| (*palavras, *indice));
            for (_, indice, item, quadro_unico) in inconclusivas.into_iter().take(max_modelo) {
                let revisao = indice.to_string();
                let pedido = json!({
                    "caminho": item.caminho, "revisao": revisao, "classificar": false,
                    "miniatura": {"lado_px": opcoes.miniatura_lado_px.clamp(32, 1024), "qualidade": 0.75},
                });
                let Ok(leitura) = ler_ate(scanner, pedido, &revisao, &busca, fim).await else {
                    break;
                };
                if let Some(jpeg) = leitura.miniatura.filter(|jpeg| jpeg.starts_with("/9j/")) {
                    let entrada = json!({"item": item, "jpeg": jpeg, "quadro_unico": quadro_unico});
                    let tamanho = entrada.to_string().len() + 1;
                    if bytes + tamanho <= max_bytes {
                        bytes += tamanho;
                        miniaturas.push(entrada);
                    }
                }
            }
        }
    }
    drop(scanner);
    for item in nomes {
        achados.adicionar(item);
    }
    cobertura.scanner_ms = inicio_scanner.elapsed().as_millis();
    let mut resposta = achados.resposta("visual", busca.limite, false);
    resposta["escopo"] = json!({
        "pasta": busca.escopo.pasta, "recursivo": busca.recursivo, "raizes": raizes,
    });
    resposta["cobertura"] = json!(por_raiz);
    resposta["cobertura_visual"] = json!(cobertura);
    if resposta.to_string().len() > MAX_RESULTADO_BYTES {
        resposta["cortes"]
            .as_array_mut()
            .expect("cortes da busca")
            .push(json!("limite_bytes"));
        while resposta.to_string().len() > MAX_RESULTADO_BYTES {
            if resposta["resultados"]
                .as_array_mut()
                .and_then(Vec::pop)
                .is_none()
            {
                break;
            }
        }
    }
    if !miniaturas.is_empty() {
        resposta["miniaturas"] = json!(miniaturas);
    }
    Ok(resposta)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::{symlink, PermissionsExt};

    fn opcoes() -> Opcoes {
        Opcoes {
            rotulos: vec!["cat".into()],
            prazo_s: 5.0,
            max_imagens: 300,
            limiar_confirma: 0.6,
            limiar_por_rotulo: HashMap::new(),
            limiar_descarta: 0.0,
            ocr_nivel: NivelOcr::Rapido,
            modelo_max_imagens: 6,
            miniatura_lado_px: 512,
            miniaturas_max_bytes: 600_000,
        }
    }

    fn pedido(pasta: &Path, assunto: &str, recursivo: bool) -> Pedido {
        Pedido {
            pasta: Some(pasta.to_str().unwrap().into()),
            tipo: Some(Tipo::Imagem),
            significado: Some(assunto.into()),
            recursivo: Some(recursivo),
            ..Default::default()
        }
    }

    fn auxiliar(dir: &Path, corpo: &str) -> PathBuf {
        let caminho = dir.join("scanner");
        fs::write(&caminho, format!("#!/bin/sh\n{corpo}")).unwrap();
        fs::set_permissions(&caminho, fs::Permissions::from_mode(0o700)).unwrap();
        caminho
    }

    const FAKE: &str = r#"
if [ "$1" = --taxonomia ]; then printf '["cat","dog"]\n'; exit; fi
while IFS= read -r pedido; do
    fim=${pedido#*\"revisao\":\"}
    revisao=${fim%%\"*}
    case "$pedido" in
        *'"miniatura":'*) campos='"miniatura":"/9j/2Q=="';;
        *'corrompida.jpg'*) campos='"erro":"ilegivel"';;
        *'gato-alvo.jpg'*) campos='"rotulos":[{"id":"cat","confianca":0.95}]';;
        *) campos='"rotulos":[{"id":"cat","confianca":0.02}]';;
    esac
    printf '{"revisao":"%s",%s}\n' "$revisao" "$campos"
done
"#;

    #[tokio::test]
    async fn escopo_ordem_ilegivel_e_tetos() {
        let tmp = tempfile::tempdir().unwrap();
        let raiz = fs::canonicalize(tmp.path()).unwrap();
        let helper = auxiliar(&raiz, FAKE);
        let labels = sondar_taxonomia(&helper).expect("taxonomia do helper falso");
        let fotos = raiz.join("fotos");
        fs::create_dir_all(fotos.join("sub")).unwrap();
        fs::create_dir_all(fotos.join("Copia.photoslibrary")).unwrap();
        for nome in [
            "a.jpg",
            "corrompida.jpg",
            "gato-alvo.jpg",
            "sub/gato-alvo.jpg",
            "Copia.photoslibrary/falsa.png",
        ] {
            fs::write(fotos.join(nome), b"fixture").unwrap();
        }
        symlink(fotos.join("sub/gato-alvo.jpg"), fotos.join("atalho.jpg")).unwrap();

        let mut opts = opcoes();
        opts.max_imagens = 1;
        let resultado = buscar_com(pedido(&fotos, "gato", false), opts, None, &helper, &labels)
            .await
            .unwrap();
        assert_eq!(
            resultado["resultados"][0]["caminho"],
            json!(fotos.join("gato-alvo.jpg"))
        );
        assert_eq!(resultado["cobertura_visual"]["enumeradas"], 3);
        assert_eq!(resultado["cobertura_visual"]["pendentes"], 2);
        assert_eq!(resultado["cobertura_visual"]["motivo"], "limite_imagens");

        let mut opts = opcoes();
        opts.miniaturas_max_bytes = 10;
        let resultado = buscar_com(pedido(&fotos, "gato", true), opts, None, &helper, &labels)
            .await
            .unwrap();
        assert_eq!(resultado["cobertura_visual"]["enumeradas"], 4);
        assert_eq!(resultado["cobertura_visual"]["confirmadas"], 2);
        assert_eq!(resultado["cobertura_visual"]["ilegiveis"], 1);
        assert_eq!(resultado["cobertura_visual"]["descartadas"], 0);
        assert_eq!(resultado["cobertura_visual"]["inconclusivas"], 1);
        assert!(resultado.get("miniaturas").is_none());

        let resultado = buscar_com(
            pedido(&fotos, "gato preto", true),
            opcoes(),
            None,
            &helper,
            &labels,
        )
        .await
        .unwrap();
        assert_eq!(resultado["cobertura_visual"]["confirmadas"], 0);
        assert_eq!(resultado["miniaturas"].as_array().unwrap().len(), 3);
    }

    #[tokio::test]
    async fn viagem_de_gramado_e_canela_tem_evidencia_de_nome() {
        let tmp = tempfile::tempdir().unwrap();
        let raiz = fs::canonicalize(tmp.path()).unwrap();
        let helper = auxiliar(&raiz, FAKE);
        let foto = raiz.join("foto-viagem-gramado-canela.jpg");
        fs::write(&foto, b"fixture").unwrap();
        let mut opts = opcoes();
        opts.rotulos.clear();
        opts.modelo_max_imagens = 0;
        let resultado = buscar_com(
            pedido(&raiz, "viagem Gramado Canela", false),
            opts,
            None,
            &helper,
            &HashSet::new(),
        )
        .await
        .unwrap();
        assert_eq!(resultado["resultados"][0]["caminho"], json!(foto));
        assert_eq!(resultado["resultados"][0]["evidencia"], "nome");
        assert_eq!(resultado["cobertura_visual"]["confirmadas"], 0);
        assert!(resultado.get("miniaturas").is_none());
    }

    #[tokio::test]
    async fn prazo_e_cancelamento_encerram_o_helper() {
        let tmp = tempfile::tempdir().unwrap();
        let raiz = fs::canonicalize(tmp.path()).unwrap();
        fs::write(raiz.join("foto.jpg"), b"fixture").unwrap();
        let helper = auxiliar(&raiz, "while :; do :; done");
        let labels = HashSet::from(["cat".into()]);
        let mut opts = opcoes();
        opts.prazo_s = 0.25;
        let resultado = buscar_com(pedido(&raiz, "gato", false), opts, None, &helper, &labels)
            .await
            .unwrap();
        assert_eq!(resultado["cobertura_visual"]["motivo"], "tempo");
        assert_eq!(resultado["cobertura_visual"]["pendentes"], 1);

        let (tx, rx) = tokio::sync::watch::channel(false);
        let (resultado, ()) = tokio::join!(
            buscar_com(
                pedido(&raiz, "gato", false),
                opcoes(),
                Some(rx),
                &helper,
                &labels
            ),
            async {
                tokio::time::sleep(Duration::from_millis(150)).await;
                let _ = tx.send(true);
            },
        );
        assert_eq!(
            resultado.unwrap()["cobertura_visual"]["motivo"],
            "cancelada"
        );
    }

    #[tokio::test]
    #[ignore = "requer as fixtures locais do plano da busca visual"]
    async fn fixtures_com_vision_e_sandbox_reais() {
        let pasta = dirs::download_dir().unwrap().join("neo-teste-visual");
        let helper = fs::canonicalize(
            Path::new(env!("CARGO_MANIFEST_DIR")).join("target/debug/NeoImageScan"),
        )
        .unwrap();
        let labels = sondar_taxonomia(&helper).unwrap();
        for (assunto, literal, recursivo, esperado) in [
            ("gato", None, false, &["IMG_0001.jpg"][..]),
            (
                "gato",
                None,
                true,
                &["IMG_0001.jpg", "sub/IMG_0100.jpg"][..],
            ),
            ("pinguim", None, false, &["IMG_0002.heic"][..]),
            ("", Some("Fatura Enel"), false, &["print-0001.png"][..]),
        ] {
            let mut pedido = pedido(&pasta, assunto, recursivo);
            pedido.conteudo = literal.map(str::to_owned);
            let resultado = buscar_com(pedido, opcoes(), None, &helper, &labels)
                .await
                .unwrap();
            let caminhos = resultado["resultados"].as_array().unwrap();
            for nome in esperado {
                assert!(
                    caminhos
                        .iter()
                        .any(|i| i["caminho"] == json!(pasta.join(nome))),
                    "{assunto}: {}",
                    resultado["cobertura_visual"]
                );
            }
            assert!(caminhos.iter().all(|i| {
                !i["caminho"].as_str().unwrap().ends_with("/gato.png")
                    && !i["caminho"]
                        .as_str()
                        .unwrap()
                        .ends_with("/palavra-gato.png")
            }));
            assert_eq!(resultado["cobertura_visual"]["ilegiveis"], 1);
            if assunto == "gato" {
                assert!(resultado["miniaturas"]
                    .as_array()
                    .is_some_and(|is| !is.is_empty()));
            }
        }
        let mut scanner = Scanner::iniciar(&helper, [pasta.join("IMG_0001.jpg")]).unwrap();
        let pedido = json!({
            "revisao": "fora", "caminho": pasta.join("sub/IMG_0100.jpg"), "classificar": true
        });
        let leitura = scanner.ler(pedido, "fora").await.unwrap();
        assert!(leitura.erro.is_some());
        assert!(leitura.rotulos.is_none());
    }
}
