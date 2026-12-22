//! Uma descrição e até duas reformulações, no mesmo escopo da busca literal.

use super::*;
use std::collections::HashMap;

pub(super) struct Consulta {
    pista: String,
    pub(super) termos: String,
}

pub(super) fn consultas(pedido: &mut Pedido) -> Result<Vec<Consulta>, String> {
    let valor = pedido.valor.as_deref().and_then(pistas::Valor::ler);
    let consulta = |pista: String| {
        let termos = if let Some(valor) = &valor {
            consulta_literal(&valor.retirar_da_consulta(&pista))
        } else {
            consulta_literal(&pista)
        };
        Consulta {
            pista,
            termos: normalizar_siglas_fiscais(&termos),
        }
    };
    let Some(original) = termo(pedido.significado.take())?.map(consulta) else {
        return Ok(Vec::new());
    };
    if original.termos.is_empty() {
        if valor.is_some() {
            return Ok(Vec::new());
        }
        return Err("informe uma descrição do assunto para buscar por significado".into());
    }
    if pedido.variantes.len() > 2 {
        return Err("informe até duas variantes de significado".into());
    }
    let mut vistos = HashSet::from([dobrar(&original.termos)]);
    let mut consultas = vec![original];
    for opcao in std::mem::take(&mut pedido.variantes) {
        if let Some(variante) = termo(Some(opcao))?.map(consulta) {
            if !variante.termos.is_empty() && vistos.insert(dobrar(&variante.termos)) {
                consultas.push(variante);
            }
        }
    }
    // Busca::new valida escopo, tipo e data da mesma forma que no modo literal.
    if pedido.conteudo.as_deref().and_then(nao_vazio).is_none() && pedido.valor.is_none() {
        pedido.conteudo = consultas.first().map(|c| c.termos.clone());
    }
    Ok(consultas)
}

pub(super) fn consulta_literal(texto: &str) -> String {
    // Mantém palavras e símbolos diacríticos, sem opções de CLI ou filtros
    // embutidos do Kensaku. Pasta, tipo e data vêm do pedido estruturado.
    texto
        .nfc()
        .collect::<String>()
        .split(|c: char| !c.is_alphanumeric() && !is_combining_mark(c))
        .filter(|palavra| !palavra.is_empty())
        .collect::<Vec<_>>()
        .join(" ")
}

const SIGLAS_FISCAIS_ELETRONICAS: &[(&str, &str)] = &[
    ("nfse", "nfs"),
    ("nfe", "nf"),
    ("nfce", "nfc"),
    ("cte", "ct"),
    ("mdfe", "mdf"),
];

pub(super) fn base_sigla_fiscal(palavra: &str) -> Option<&'static str> {
    SIGLAS_FISCAIS_ELETRONICAS
        .iter()
        .find_map(|&(sigla, base)| (palavra == sigla).then_some(base))
}

fn normalizar_siglas_fiscais(consulta: &str) -> String {
    let mut palavras = consulta.split_whitespace().peekable();
    let mut termos = Vec::new();
    while let Some(palavra) = palavras.next() {
        let sigla = SIGLAS_FISCAIS_ELETRONICAS
            .iter()
            .find_map(|&(sigla, base)| {
                (palavra.eq_ignore_ascii_case(base)
                    && palavras.peek().is_some_and(|p| p.eq_ignore_ascii_case("e")))
                .then_some(sigla)
            });
        if let Some(sigla) = sigla {
            palavras.next();
            termos.push(sigla);
        } else {
            termos.push(palavra);
        }
    }
    termos.join(" ")
}

fn ancora(palavra: &str) -> bool {
    !matches!(
        palavra,
        "a" | "ao"
            | "as"
            | "com"
            | "da"
            | "das"
            | "de"
            | "do"
            | "dos"
            | "e"
            | "em"
            | "na"
            | "nas"
            | "no"
            | "nos"
            | "o"
            | "os"
            | "para"
            | "por"
            | "um"
            | "uma"
            | "que"
            | "fala"
            | "diz"
            | "menciona"
            | "sobre"
            | "arquivo"
            | "documento"
            | "pdf"
    )
}

pub(super) fn palavras(consulta: &str) -> impl Iterator<Item = &str> {
    consulta.split_whitespace().filter(|p| ancora(&dobrar(p)))
}

pub(super) fn base_flexao(palavra: &str) -> &str {
    // Cobre plurais regulares de palavras como despesa/despesas e viagem/viagens.
    if let Some(base) = palavra
        .strip_suffix("ns")
        .or_else(|| palavra.strip_suffix('m'))
    {
        if base.ends_with('e') && base.chars().count() >= 4 {
            return base;
        }
    }
    palavra
        .strip_suffix('s')
        .filter(|base| base.chars().count() >= 4 && base.ends_with(['a', 'e', 'i', 'o', 'u']))
        .unwrap_or(palavra)
}

pub(super) fn ancora_no_texto(termos: &[&str], texto: &str) -> bool {
    let texto = dobrar(texto);
    let palavras: Vec<_> = texto
        .split(|c: char| !c.is_alphanumeric())
        .filter(|p| !p.is_empty())
        .map(base_flexao)
        .collect();
    let distintas: HashSet<_> = palavras.iter().copied().collect();
    !termos.is_empty()
        && termos.iter().all(|p| {
            distintas.contains(base_flexao(p))
                || base_sigla_fiscal(p)
                    .is_some_and(|base| palavras.windows(2).any(|par| par == [base, "e"]))
        })
}

/// Âncoras compiladas uma vez por varredura. A janela aceita flexão e outra
/// ordem, e só devolve um trecho quando todas as pistas cabem nele.
pub(super) struct Assunto {
    termos: Vec<String>,
    ancora_distintiva: Option<usize>,
}

impl Assunto {
    pub(super) fn new(consulta: &str) -> Self {
        let normalizada = dobrar(consulta);
        let termos: Vec<_> = palavras(&normalizada)
            .map(base_flexao)
            .collect::<BTreeSet<_>>()
            .into_iter()
            .map(str::to_owned)
            .collect();
        let ancora_distintiva = palavras(consulta)
            .skip(1)
            .filter(|p| p.starts_with(char::is_uppercase) && p.chars().count() >= 4)
            .filter_map(|p| {
                let p = dobrar(p);
                termos.iter().position(|termo| termo == base_flexao(&p))
            })
            .last();
        Self {
            termos,
            ancora_distintiva,
        }
    }

    pub(super) fn procurar(&self, texto: &str) -> Option<String> {
        self.procurar_na_janela(texto, false)
    }

    pub(super) fn procurar_com_pistas_parciais(&self, texto: &str) -> Option<String> {
        self.procurar_na_janela(texto, true)
    }

    fn procurar_na_janela(&self, texto: &str, permitir_parcial: bool) -> Option<String> {
        if self.termos.is_empty() {
            return None;
        }
        let mut posicoes = vec![None; self.termos.len()];
        let mut anterior = (String::new(), 0);
        let mut melhor = None;
        for palavra in texto
            .split(|c: char| !c.is_alphanumeric() && !is_combining_mark(c))
            .filter(|p| !p.is_empty())
        {
            let inicio = palavra.as_ptr().addr() - texto.as_ptr().addr();
            let fim = inicio + palavra.len();
            let normalizada = dobrar(palavra);
            let base = base_flexao(&normalizada);
            let mut casou = false;
            for (termo, posicao) in self.termos.iter().zip(&mut posicoes) {
                if termo == base {
                    *posicao = Some(inicio);
                    casou = true;
                } else if base == "e" && base_sigla_fiscal(termo) == Some(anterior.0.as_str()) {
                    *posicao = Some(anterior.1);
                    casou = true;
                }
            }
            anterior = (normalizada, inicio);
            if !casou {
                continue;
            }
            if let Some(Some(primeiro)) = posicoes.iter().min().copied() {
                if let Some(trecho) = trecho_das_ancoras(texto, primeiro, fim) {
                    return Some(trecho);
                }
            }
            if permitir_parcial {
                let ultima_posicao = fim.saturating_sub(MAX_TRECHO_CHARS * 4);
                let ancora = self.ancora_distintiva.and_then(|i| posicoes[i]);
                if ancora.is_some_and(|p| p >= ultima_posicao) {
                    let recentes = posicoes
                        .iter()
                        .flatten()
                        .copied()
                        .filter(|p| *p >= ultima_posicao);
                    let quantidade = recentes.clone().count();
                    if quantidade >= 2 && melhor.as_ref().is_none_or(|(n, _)| quantidade > *n) {
                        if let Some(primeiro) = recentes.min() {
                            if let Some(trecho) = trecho_das_ancoras(texto, primeiro, fim) {
                                melhor = Some((quantidade, trecho));
                            }
                        }
                    }
                }
            }
        }
        melhor.map(|(_, trecho)| trecho)
    }
}

fn trecho_das_ancoras(texto: &str, primeiro: usize, fim: usize) -> Option<String> {
    if fim - primeiro > MAX_TRECHO_CHARS * 4 {
        return None;
    }
    let largura = texto[primeiro..fim].chars().count();
    if largura > MAX_TRECHO_CHARS {
        return None;
    }
    let contexto = (MAX_TRECHO_CHARS - largura).min(MAX_TRECHO_CHARS / 4);
    let comeco = texto[..primeiro]
        .char_indices()
        .rev()
        .take(contexto)
        .last()
        .map_or(primeiro, |(i, _)| i);
    let mut trecho = trecho_na_posicao(&texto[comeco..], 0);
    if comeco > 0 {
        trecho.insert(0, '…');
    }
    Some(trecho)
}

pub(super) fn evidencia(item: &Item, consulta: &str) -> Option<&'static str> {
    let normalizada = dobrar(consulta);
    let termos: Vec<_> = normalizada
        .split_whitespace()
        .filter(|p| ancora(p))
        .collect();
    let nome = item
        .caminho
        .file_stem()
        .and_then(|s| s.to_str())
        .map(dobrar)
        .unwrap_or_default();
    if !termos.is_empty() && termos.iter().all(|termo| nome.contains(termo)) {
        Some("nome")
    } else if item
        .trecho
        .as_deref()
        .is_some_and(|t| ancora_no_texto(&termos, t))
    {
        Some("trecho")
    } else {
        None
    }
}

struct Respostas {
    achados: Achados,
    posicoes: HashMap<PathBuf, usize>,
    motores: BTreeSet<&'static str>,
    executadas: usize,
    pistas_tentadas: Vec<String>,
    com_evidencia: bool,
}

impl Respostas {
    fn new() -> Self {
        Self {
            achados: Achados::default(),
            posicoes: HashMap::new(),
            motores: BTreeSet::new(),
            executadas: 0,
            pistas_tentadas: Vec::new(),
            com_evidencia: false,
        }
    }

    fn incluir(&mut self, resultado: Result<(Achados, &'static str), String>, consulta: &Consulta) {
        self.executadas += 1;
        if !self.pistas_tentadas.contains(&consulta.pista) {
            self.pistas_tentadas.push(consulta.pista.clone());
        }
        let Ok((achados, motor)) = resultado else {
            self.achados.cortes.insert("consulta_indisponivel");
            return;
        };
        self.motores.extend(motor.split('+'));
        self.achados.cortes.extend(achados.cortes);
        self.achados.tentativas.extend(achados.tentativas);
        for mut item in achados.itens {
            item.evidencia = if item.evidencias.is_empty() {
                evidencia(&item, &consulta.termos)
            } else {
                Some("trecho")
            };
            if item.evidencia.is_none() && item.trecho.is_some() {
                item.evidencia = Some("pistas_parciais");
            }
            self.com_evidencia |= matches!(item.evidencia, Some("nome" | "trecho"));
            if let Some(&indice) = self.posicoes.get(&item.caminho) {
                let anterior = &mut self.achados.itens[indice];
                if (!matches!(anterior.evidencia, Some("nome" | "trecho"))
                    && matches!(item.evidencia, Some("nome" | "trecho")))
                    || (anterior.evidencia.is_none() && item.evidencia.is_some())
                    || (anterior.trecho.is_none()
                        && item.trecho.is_some()
                        && anterior.evidencia == item.evidencia)
                {
                    *anterior = item;
                }
            } else {
                self.posicoes
                    .insert(item.caminho.clone(), self.achados.itens.len());
                self.achados.itens.push(item);
            }
        }
    }
}

pub(super) async fn buscar(
    busca: Busca,
    consultas: &[Consulta],
    deadline: Instant,
) -> Result<Value, String> {
    let fim = prazo_principal(&busca, deadline);
    let montar_busca = |consulta: &Consulta| {
        let mut busca = busca.clone();
        busca.conteudo = Some(consulta.termos.clone());
        busca.por_significado = true;
        if let Some(pistas) = &mut busca.pistas {
            pistas.assunto = Some(consulta.termos.clone());
        }
        busca
    };
    let executar = |consulta: &Consulta| buscar_principal(montar_busca(consulta), fim);

    let mut respostas = Respostas::new();
    let original = &consultas[0];
    #[cfg(target_os = "macos")]
    let escopo_argus = busca.escopo.argus_raiz.is_some();
    #[cfg(not(target_os = "macos"))]
    let escopo_argus = false;
    if busca.pistas.is_some() || escopo_argus {
        // Dê prazo próprio às variantes. Uma varredura parcial da primeira
        // consulta não pode consumir todo o tempo da próxima.
        for (i, consulta) in consultas[1..].iter().chain([original]).enumerate() {
            let agora = Instant::now();
            if busca.cancelada() {
                respostas.achados.cortes.insert("cancelada");
                break;
            }
            if agora >= fim {
                respostas.achados.cortes.insert("tempo");
                break;
            }
            let restantes = (consultas.len() - i) as u32;
            let prazo = agora + (fim - agora) / restantes;
            let mut tentativa = montar_busca(consulta);
            if i == 0 && consultas.len() > 1 {
                // Preserve parte do teto de arquivos para a próxima pista.
                tentativa.limite_verificacoes /= 2;
            }
            let resultado = buscar_principal(tentativa, prazo).await;
            let cobriu = resultado.as_ref().is_ok_and(|(achados, _)| {
                achados.itens.iter().any(|item| {
                    !item.evidencias.is_empty() || evidencia(item, &consulta.termos).is_some()
                }) && !cobertura_parcial(&achados.cortes)
            });
            respostas.incluir(resultado, consulta);
            if cobriu && (i > 0 || consultas.len() < 3) {
                break;
            }
        }
    } else if let Some(primeira) = consultas.get(1) {
        let (original_resultado, primeira_resultado) =
            tokio::join!(executar(original), executar(primeira));
        respostas.incluir(original_resultado, original);
        respostas.incluir(primeira_resultado, primeira);
    } else {
        respostas.incluir(executar(original).await, original);
    }
    if let Some(reserva) = consultas
        .get(2)
        .filter(|_| busca.pistas.is_none() && !respostas.com_evidencia && !busca.cancelada())
    {
        if Instant::now() < fim {
            respostas.incluir(executar(reserva).await, reserva);
        } else {
            respostas.achados.cortes.insert("tempo");
        }
    }
    #[cfg(target_os = "macos")]
    if busca.recursivo && (!respostas.com_evidencia || cobertura_parcial(&respostas.achados.cortes)) {
        let consulta = consultas.get(1).unwrap_or(original);
        let (reserva, tentativa) = buscar_ultimo_recurso(&montar_busca(consulta), deadline).await;
        respostas.achados.tentativas.extend(tentativa);
        if let Some(achados) = reserva {
            respostas.incluir(Ok((achados, "spotlight")), consulta);
        }
    }
    if respostas.motores.is_empty() {
        if busca.recursivo {
            return Err("não consegui executar as consultas por significado".into());
        }
        respostas.motores.insert("varredura_local");
    }

    respostas
        .achados
        .itens
        .sort_by_key(|item| match item.evidencia {
            Some("nome" | "trecho") => 0,
            Some("pistas_parciais") => 1,
            _ => 2,
        });
    let motor = respostas.motores.into_iter().collect::<Vec<_>>().join("+");
    let mut saida = respostas.achados.resposta(&motor, busca.limite, false);
    saida["modo"] = json!("significado");
    saida["consultas_executadas"] = json!(respostas.executadas);
    saida["pistas_tentadas"] = json!(respostas.pistas_tentadas);
    Ok(saida)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn consultas_sao_literais_deduplicadas_e_preservam_texto_explicito() {
        let mut pedido = Pedido {
            significado: Some("Pró-labore do sócio".into()),
            variantes: vec!["pro labore do socio".into(), "tipo:pdf remuneração".into()],
            ..Default::default()
        };
        assert_eq!(
            consultas(&mut pedido)
                .unwrap()
                .into_iter()
                .map(|c| c.termos)
                .collect::<Vec<_>>(),
            ["Pró labore do sócio", "tipo pdf remuneração"]
        );

        pedido.conteudo = Some("expressão.exata".into());
        pedido.significado = Some("outra coisa".into());
        assert_eq!(consultas(&mut pedido).unwrap()[0].termos, "outra coisa");
        assert_eq!(pedido.conteudo.as_deref(), Some("expressão.exata"));
    }

    #[test]
    fn trecho_aceita_a_flexao_mas_exige_todos_os_termos_da_consulta() {
        let termos = ["reembolso", "despesas", "viagem"];
        assert!(ancora_no_texto(
            &termos,
            "Reembolso de despesa para viagens corporativas"
        ));
        assert!(!ancora_no_texto(
            &termos,
            "Reembolso de despesa de trabalho remoto"
        ));
        assert_eq!(normalizar_siglas_fiscais("Empresa NFS e"), "Empresa nfse");
        assert!(ancora_no_texto(&["nfse"], "Nota Fiscal de Serviço (NFS-e)"));
        assert!(ancora_no_texto(&["nfce"], "Consulta de NFC‑e"));
        assert!(!ancora_no_texto(&["nfse"], "Recibo de serviço de NFS"));
    }

    #[tokio::test]
    async fn assunto_no_texto_exige_todas_as_ancoras_na_janela_de_evidencia() {
        let pasta = tempfile::tempdir().unwrap();
        let longe = "á".repeat(MAX_TRECHO_CHARS + 10);
        let frase = "Viagens e despesas.\nAutorizado o reembolso.";
        fs::write(pasta.path().join("alvo.txt"), format!("{longe} {frase}")).unwrap();
        fs::write(
            pasta.path().join("distante.txt"),
            format!("reembolso {longe} despesas de viagem"),
        )
        .unwrap();
        fs::write(pasta.path().join("parcial.txt"), "reembolso de viagem").unwrap();
        let r = run(json!({"pasta": pasta.path(), "sem_indice": true,
            "significado": "reembolso de despesa de viagem"}))
        .await
        .unwrap();
        assert_eq!(r["total"], 1, "{r}");
        let item = &r["resultados"][0];
        assert_eq!(item["evidencia"], "trecho");
        assert!(item["trecho"]
            .as_str()
            .unwrap()
            .contains("Viagens e despesas. Autorizado o reembolso."));
        let literal = run(json!({"pasta": pasta.path(), "sem_indice": true,
            "conteudo": "reembolso de despesa de viagem"}))
        .await
        .unwrap();
        assert_eq!(literal["total"], 0);
    }

    #[tokio::test]
    async fn combina_literal_assunto_e_valor_em_blocos_separados() {
        let pasta = tempfile::tempdir().unwrap();
        let arquivo = pasta.path().join("resultado.txt");
        fs::write(
            &arquivo,
            "Tomador: Empresa Exemplo\nCódigo P-1\nTotal: R$ 2.537,42",
        )
        .unwrap();
        fs::write(
            pasta.path().join("outro.txt"),
            "Tomador: Outra Empresa\nCódigo P-1\nTotal: R$ 2.537,42",
        )
        .unwrap();
        fs::write(
            pasta.path().join("valor_errado.txt"),
            "Tomador: Empresa Exemplo\nCódigo P-1\nTotal: R$ 12.537,42",
        )
        .unwrap();
        let resposta = run(json!({
            "pasta": pasta.path(), "conteudo": "Código P-1", "valor": "2537",
            "significado": "nota fiscal da Empresa Exemplo",
            "variantes": ["Empresa Exemplo R$ 2.537"], "sem_indice": true,
        }))
        .await
        .unwrap();
        assert_eq!(resposta["total"], 1, "{resposta}");
        assert_eq!(
            resposta["resultados"][0]["caminho"],
            json!(fs::canonicalize(arquivo).unwrap())
        );
        assert_eq!(
            resposta["resultados"][0]["evidencias"]
                .as_array()
                .unwrap()
                .len(),
            4,
            "{resposta}"
        );
        assert_eq!(
            resposta["pistas_tentadas"],
            json!(["Empresa Exemplo R$ 2.537"])
        );
    }

    #[tokio::test]
    async fn primeira_variante_com_evidencia_dispensa_reserva() {
        let pasta = tempfile::tempdir().unwrap();
        fs::write(pasta.path().join("politica.rs"), "reembolso de despesas").unwrap();
        fs::write(pasta.path().join("reserva.rs"), "ressarcimento de viagem").unwrap();
        let resultado = run(json!({
            "tipo": "codigo", "pasta": pasta.path(), "modificado_desde": "2000-01-01",
            "significado": "dinheiro que gastei", "variantes": ["reembolso de despesas", "ressarcimento de viagem"],
        })).await.unwrap();
        assert_eq!(resultado["modo"], "significado");
        assert_eq!(resultado["consultas_executadas"], 2);
        assert_eq!(resultado["total"], 1);
        assert_eq!(resultado["resultados"][0]["evidencia"], "trecho");
    }

    #[tokio::test]
    async fn ultima_variante_herda_filtros_e_consolida_o_mesmo_caminho() {
        let pasta = tempfile::tempdir().unwrap();
        fs::write(pasta.path().join("politica.rs"), "reembolso de despesas").unwrap();
        fs::write(pasta.path().join("politica.txt"), "reembolso de despesas").unwrap();
        let resultado = run(json!({
            "tipo": "codigo", "pasta": pasta.path(),
            "significado": "reembolso de despesas", "variantes": ["reembolso", "ressarcimento"],
        }))
        .await
        .unwrap();
        assert_eq!(resultado["consultas_executadas"], 2);
        assert_eq!(resultado["total"], 1);
        assert_eq!(resultado["resultados"][0]["tipo"], "codigo");

        let resultado = run(json!({
            "tipo": "codigo", "pasta": pasta.path(),
            "significado": "dinheiro que gastei", "variantes": ["ressarcimento", "reembolso de despesas"],
        })).await.unwrap();
        assert_eq!(resultado["consultas_executadas"], 3);
        assert_eq!(resultado["total"], 1);
        assert_eq!(resultado["resultados"][0]["tipo"], "codigo");
    }

    #[cfg(target_os = "macos")]
    #[tokio::test]
    #[ignore = "Requer Kensaku 1.0.20 e a bancada isolada da F2b"]
    async fn kensaku_indice_isolado_respeita_filtros_e_evidencia() {
        let raiz = std::env::var_os("NEO_KENSAKU_PASTA").unwrap();
        let pasta = PathBuf::from(raiz).join("escopo");
        let resposta = run(json!({
            "significado": "dinheiro que gastei quando viajei a trabalho",
            "variantes": ["reembolso de despesas", "ressarcimento de viagem"],
            "pasta": pasta, "tipo": "documento", "modificado_desde": "2020-01-01", "sem_indice": false,
        }))
        .await
        .unwrap();
        assert!(
            resposta["motor"].as_str().unwrap().contains("kensaku"),
            "{resposta}"
        );
        assert_eq!(resposta["consultas_executadas"], 2, "{resposta}");
        assert_eq!(
            resposta["resultados"][0]["evidencia"], "trecho",
            "{resposta}"
        );
        assert_eq!(resposta["total"], 1, "{resposta}");
        assert!(resposta["resultados"][0]["caminho"]
            .as_str()
            .unwrap()
            .ends_with("/politica.md"));

        let ausente = run(json!({
            "significado": "viajar com um cachorro para outro país",
            "variantes": ["transporte internacional de animais", "documentos para viagem com cachorro"],
            "pasta": pasta, "tipo": "documento", "modificado_desde": "2020-01-01", "sem_indice": false,
        })).await.unwrap();
        assert_eq!(ausente["motor"], "varredura_local", "{ausente}");
        assert_eq!(ausente["consultas_executadas"], 3, "{ausente}");
        assert!(ausente["resultados"]
            .as_array()
            .unwrap()
            .iter()
            .all(|item| item.get("evidencia").is_none()));
    }
}

#[cfg(test)]
mod bancada_direta {
    use super::*;

    // O mesmo corpus e as mesmas consultas rodam na versão de referência e na atual.
    #[tokio::test]
    #[ignore = "bancada local sintética de qualidade e latência"]
    async fn bancada_de_busca_sem_indice() {
        let dir = tempfile::tempdir().unwrap();
        for i in 0..100 {
            fs::write(
                dir.path().join(format!("nota-{i}.txt")),
                "Calendário da viagem",
            )
            .unwrap();
        }
        fs::write(
            dir.path().join("decisao.md"),
            "A memória de trabalho\nsegue a arquitetura proposta.",
        )
        .unwrap();
        fs::write(
            dir.path().join("politica.txt"),
            "Pedido de REEMBOLSO para as despesas das viagens.",
        )
        .unwrap();
        fs::write(dir.path().join("handler.rs"), "fn parseHTTP_v2() {}").unwrap();
        let casos = [
            (json!({"nome": "DECISÃO.md"}), Some("decisao.md")),
            (json!({"conteudo": "parseHTTP_v2()"}), Some("handler.rs")),
            (
                json!({"significado": "arquitetura de memoria"}),
                Some("decisao.md"),
            ),
            (
                json!({"significado": "reembolso de despesa de viagem"}),
                Some("politica.txt"),
            ),
            (json!({"significado": "reembolso de hospedagem"}), None),
        ];
        let mut tempos = Vec::new();
        let mut acertos = 0;
        for _ in 0..10 {
            for (consulta, alvo) in &casos {
                let mut args = consulta.clone();
                args["pasta"] = json!(dir.path());
                args["sem_indice"] = json!(true);
                let inicio = Instant::now();
                let resposta = run(args).await.unwrap();
                tempos.push(inicio.elapsed().as_micros());
                let primeiro = resposta["resultados"][0]["caminho"]
                    .as_str()
                    .and_then(|p| Path::new(p).file_name()?.to_str());
                acertos += usize::from(primeiro == *alvo);
            }
        }
        tempos.sort_unstable();
        println!(
            "casos corretos {acertos}/50, p50={} µs, p95={} µs",
            tempos[24], tempos[47]
        );
    }
}
