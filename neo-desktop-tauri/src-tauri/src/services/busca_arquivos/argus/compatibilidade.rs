use super::*;

/// A busca direta e as sondagens por nome compartilham as raízes e o prazo.
pub(super) async fn compatibility(
    busca: &Busca,
    consultas: &[significado::Consulta],
    roots: &[Root],
    runtime: Option<&Path>,
    deadline: Instant,
    cancel: watch::Receiver<bool>,
    on_argus: &(dyn Fn(bool) + Sync),
) -> Result<Value, String> {
    let mut direct = Vec::with_capacity(roots.len());
    for root in roots {
        direct.push(async move {
            let mut scoped = busca.clone();
            let Some(scope) = root.clone().into_scope() else {
                return (root, Err("raiz indisponível".into()));
            };
            scoped.escopo = scope;
            scoped.limite = LIMITE_MAX;
            let result = if consultas.is_empty() {
                buscar_principal(scoped, deadline)
                    .await
                    .map(|(hits, motor)| hits.resposta(motor, LIMITE_MAX, busca.conteudo.is_some()))
            } else {
                significado::buscar(scoped, consultas, deadline).await
            };
            (root, result)
        });
    }
    let direct = futures_util::future::join_all(direct);

    let terms = name_terms(consultas);
    let names = async {
        let Some(runtime) = runtime.filter(|_| {
            !terms.is_empty() && busca.pistas.as_ref().is_none_or(|p| p.valor.is_none())
        }) else {
            return (Vec::new(), false);
        };
        if matches!(busca.tipo, Some(Tipo::Pasta | Tipo::App)) {
            return (Vec::new(), false);
        }
        let activity = std::sync::atomic::AtomicUsize::new(0);
        let activity_callback = |started| {
            use std::sync::atomic::Ordering::SeqCst;
            if started {
                if activity.fetch_add(1, SeqCst) == 0 {
                    on_argus(true);
                }
            } else if activity.fetch_sub(1, SeqCst) == 1 {
                on_argus(false);
            }
        };
        let mut name_search = busca.clone();
        name_search.limite = LIMITE_MAX;
        let mut probes = Vec::with_capacity(terms.len());
        for term in &terms {
            let search = &name_search;
            let cancel = cancel.clone();
            let callback = &activity_callback;
            probes.push(async move {
                let extensions = search
                    .tipo
                    .and_then(|tipo| {
                        TIPOS_POR_EXTENSAO.iter().find_map(|(kind, extensions)| {
                            (*kind == tipo && tipo != Tipo::Documento && tipo != Tipo::Codigo)
                                .then_some(*extensions)
                        })
                    })
                    .unwrap_or_default();
                let query = Query {
                    mode: "name",
                    literal: Some(term),
                    extensions,
                    extract: false,
                    filter_name: search.nome.is_some(),
                    filter_type: search.tipo.filter(|_| extensions.is_empty()),
                    limited_formats: false,
                    verify_value: false,
                };
                execute_cli(
                    runtime,
                    roots,
                    search,
                    &[],
                    &query,
                    deadline,
                    cancel,
                    callback,
                )
                .await
                .ok()
                .flatten()
                .map(|response| (term, response))
            });
        }
        let mut found = BTreeMap::new();
        let mut executed = false;
        for (term, response) in futures_util::future::join_all(probes)
            .await
            .into_iter()
            .flatten()
        {
            executed |= matches!(
                response["argus_status"].as_str(),
                Some("completed" | "partial")
            );
            for item in response["resultados"].as_array().into_iter().flatten() {
                if let Some(path) = item["caminho"].as_str() {
                    let title = nome_dobrado(path);
                    let Some(pair_is_literal) = verificar_sondagem(&title, term) else {
                        continue;
                    };
                    let candidate = found.entry(path.to_owned()).or_insert_with(|| item.clone());
                    if pair_is_literal {
                        candidate["evidencia"] = json!("nome");
                    }
                }
            }
        }
        let mut candidates = found.into_values().collect::<Vec<_>>();
        candidates.sort_by_cached_key(|item| std::cmp::Reverse(name_score(item, consultas)));
        let mut confirmation = Vec::new();
        for item in candidates.iter_mut().take(4) {
            confirmation.push(confirm_content(item, busca, consultas, roots, deadline));
        }
        futures_util::future::join_all(confirmation).await;
        (candidates, executed)
    };
    let mut stopped = cancel.clone();
    let direct = async {
        tokio::select! {
            biased;
            _ = stopped.changed() => None,
            responses = direct => Some(responses),
        }
    };
    let (direct, names) = tokio::join!(direct, names);
    let Some(direct) = direct else {
        return Ok(incomplete_argus(
            roots,
            "cancelled",
            "tempo_ou_cancelamento",
        ));
    };

    let mut coverage = Vec::with_capacity(direct.len());
    let mut found = BTreeMap::<String, Value>::new();
    let mut cuts = BTreeSet::new();
    let mut attempted = Vec::new();
    let mut available = false;
    for (root, result) in direct {
        let mut coverage_entry = json!({"connection_id": root.id, "pasta": root.label()});
        if let Ok(result) = result {
            available = true;
            coverage_entry["outcome"] = json!(if result["parcial"] == true {
                "truncated"
            } else {
                "completed"
            });
            if let Some(codes) = result["cortes"].as_array() {
                cuts.extend(codes.iter().filter_map(Value::as_str).map(str::to_owned));
                if result["parcial"] == true {
                    coverage_entry["error"] = json!({"code": if codes.iter().any(|code| code == "tempo") {
                        "prazo_argus"
                    } else { "varredura_incompleta" }, "retryable": false});
                }
            }
            if let Some(pistas) = result["pistas_tentadas"].as_array() {
                for pista in pistas {
                    if !attempted.contains(pista) {
                        attempted.push(pista.clone());
                    }
                }
            }
            for item in result["resultados"].as_array().into_iter().flatten() {
                if let Some(path) = item["caminho"].as_str() {
                    let existing = found.entry(path.to_owned()).or_insert_with(|| item.clone());
                    if evidence_rank(item) > evidence_rank(existing) {
                        *existing = item.clone();
                    }
                }
            }
        } else {
            cuts.insert("raiz_indisponivel".into());
            coverage_entry["outcome"] = json!("failed");
            coverage_entry["error"] = json!({"code": "source_unavailable", "retryable": false});
        }
        coverage.push(coverage_entry);
    }
    let (names, name_available) = names;
    for mut item in names {
        if item["trecho"].is_null() && name_score(&item, consultas).0 {
            item["evidencia"] = json!("nome");
        }
        if let Some(path) = item["caminho"].as_str() {
            let current = found.entry(path.to_owned()).or_insert_with(|| item.clone());
            if evidence_rank(&item) > evidence_rank(current) {
                *current = item;
            }
        }
    }
    if !available && !name_available {
        let mut response = empty_argus("failed", "nenhuma_rota_local_disponivel");
        response["cobertura"] = json!(coverage);
        return Ok(response);
    }
    let mut items = found.into_values().collect::<Vec<_>>();
    items.sort_by_cached_key(|item| {
        (
            std::cmp::Reverse(evidence_rank(item)),
            std::cmp::Reverse(name_score(item, consultas)),
            std::cmp::Reverse(text_score(item, consultas)),
        )
    });
    let total = items.len();
    if total > busca.limite {
        items.truncate(busca.limite);
        cuts.insert("limite_resultados".into());
    }
    let mut bytes = json!([coverage, cuts, attempted]).to_string().len() + 512;
    items.retain(|item| {
        bytes += item.to_string().len() + 1;
        bytes <= MAX_RESULTADO_BYTES
    });
    if bytes > MAX_RESULTADO_BYTES {
        cuts.insert("limite_bytes".into());
    }
    let partial = coverage.iter().any(|entry| entry["outcome"] != "completed");
    Ok(json!({
        "status": "ok", "motor": if name_available { "varredura_local+argus" } else { "varredura_local" },
        "resultados": items, "total": total, "parcial": partial, "cortes": cuts,
        "modo": if consultas.is_empty() { "conteudo" } else { "significado" },
        "pistas_tentadas": attempted, "cobertura": coverage,
    }))
}

fn evidence_rank(item: &Value) -> u8 {
    match item["evidencia"].as_str() {
        Some("trecho") => 3,
        Some("nome") => 2,
        Some("pistas_parciais") => 1,
        _ => 0,
    }
}

fn text_score(item: &Value, consultas: &[significado::Consulta]) -> usize {
    let Some(text) = item["trecho"].as_str() else {
        return 0;
    };
    let normalized = dobrar(text);
    consultas
        .iter()
        .map(|consulta| {
            significado::palavras(&consulta.termos)
                .map(dobrar)
                .filter(|word| word.chars().count() >= 4 && normalized.contains(word.as_str()))
                .count()
        })
        .max()
        .unwrap_or(0)
}

fn nome_dobrado(path: &str) -> String {
    Path::new(path)
        .file_stem()
        .and_then(|stem| stem.to_str())
        .map(dobrar)
        .unwrap_or_default()
}

/// Rejeita a sondagem se algum termo curto só casou pela tolerância do Argus.
/// Uma sondagem por duas palavras só vira evidência quando ambas são literais.
fn verificar_sondagem(nome: &str, consulta: &str) -> Option<bool> {
    let mut palavras = 0;
    let mut literais = 0;
    for termo in consulta.split_whitespace() {
        palavras += 1;
        if nome.contains(termo) {
            literais += 1;
        } else if termo.chars().count() < 6 {
            return None;
        }
    }
    Some(palavras >= 2 && palavras == literais)
}

fn name_score(item: &Value, consultas: &[significado::Consulta]) -> (bool, usize) {
    let title = item["caminho"]
        .as_str()
        .map(nome_dobrado)
        .unwrap_or_default();
    consultas
        .iter()
        .map(|consulta| {
            let words = significado::palavras(&consulta.termos)
                .map(dobrar)
                .collect::<HashSet<_>>();
            let matched = words
                .iter()
                .filter(|word| title.contains(word.as_str()))
                .count();
            (matched >= 2 && matched == words.len(), matched)
        })
        .max()
        .unwrap_or_default()
}

async fn confirm_content(
    hit: &mut Value,
    busca: &Busca,
    consultas: &[significado::Consulta],
    roots: &[Root],
    deadline: Instant,
) {
    let Some(path) = hit["caminho"].as_str().map(PathBuf::from) else {
        return;
    };
    let Some(root) = roots.iter().find(|root| !root.denies(&path)) else {
        return;
    };
    let Some(scope) = root.clone().into_scope() else {
        return;
    };
    let mut scoped = busca.clone();
    scoped.escopo = scope;
    let Some((mut item, metadata)) = scoped.item(&path, false) else {
        return;
    };
    let text = if texto_direto(&item) {
        ler_texto_direto(&item.caminho, &metadata).ok().flatten()
    } else if documentos::suporta(item.tipo) && item.tamanho <= documentos::MAX_ARQUIVO {
        documentos::extrair(&item.caminho, deadline).await
    } else {
        None
    };
    let Some(text) = text else { return };
    for consulta in consultas {
        if let Some(mut pistas) = scoped.pistas.clone() {
            pistas.assunto = Some(consulta.termos.clone());
            if pistas.aplicar(&mut item, &text, "varredura_local") {
                hit["trecho"] = json!(item.trecho);
                hit["evidencias"] = json!(item.evidencias);
            }
        } else {
            hit["trecho"] = json!(significado::Assunto::new(&consulta.termos).procurar(&text));
        }
        if hit["trecho"].is_string() {
            hit["evidencia"] = json!("trecho");
            hit["origem"] = json!("varredura_local");
            break;
        }
    }
}

/// Dá preferência a variantes curtas e espalha a busca por termos distintivos.
fn name_terms(consultas: &[significado::Consulta]) -> Vec<String> {
    let mut distinct = BTreeMap::<String, (usize, usize)>::new();
    let mut pairs = Vec::new();
    for consulta in consultas.iter().skip(1).chain(consultas.first()) {
        let parts = significado::palavras(&consulta.termos)
            .map(dobrar)
            .filter(|word| {
                word.chars().count() >= 3
                    && word.chars().any(char::is_alphabetic)
                    && !matches!(
                        word.as_str(),
                        "arquivo"
                            | "arquivos"
                            | "documento"
                            | "documentos"
                            | "planilha"
                            | "foto"
                            | "fotos"
                            | "imagem"
                            | "imagens"
                            | "image"
                            | "images"
                            | "sobre"
                            | "projeto"
                            | "que"
                            | "fala"
                            | "onde"
                            | "meu"
                            | "minha"
                    )
            })
            .collect::<Vec<_>>();
        if (2..=3).contains(&parts.len()) {
            let pair = parts[parts.len() - 2..].join(" ");
            if !pairs.contains(&pair) {
                pairs.push(pair);
            }
        }
        for word in &parts {
            let entry = distinct.entry(word.clone()).or_insert((0, parts.len()));
            entry.0 += 1;
            entry.1 = entry.1.min(parts.len());
        }
    }
    let mut words = distinct.into_iter().collect::<Vec<_>>();
    words.sort_by_cached_key(|(word, (count, width))| {
        (
            std::cmp::Reverse(*count),
            *width,
            std::cmp::Reverse(word.chars().count()),
        )
    });
    pairs.truncate(1);
    pairs.extend(
        words
            .into_iter()
            .take(3 - pairs.len())
            .map(|(word, _)| word),
    );
    pairs
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sondagens_por_assunto_rejeitam_as_iscas() {
        let mut pedido = Pedido {
            significado: Some("imagens foto imagem image images gato".into()),
            ..Default::default()
        };
        let consultas = significado::consultas(&mut pedido).unwrap();
        let pistas = name_terms(&consultas);
        assert_eq!(pistas, ["gato"]);

        for path in ["image-capa.png", "download.png", "pato.jpg"] {
            assert_eq!(verificar_sondagem(&nome_dobrado(path), &pistas[0]), None);
        }
        assert_eq!(
            verificar_sondagem(&nome_dobrado("Gáto.png"), &pistas[0]),
            Some(false)
        );
    }

    #[test]
    fn par_so_e_evidencia_quando_as_duas_palavras_estao_no_nome() {
        let nome = nome_dobrado("/Downloads/foto-viagem-Gramado-Canela.jpg");
        assert_eq!(verificar_sondagem(&nome, "gramado canela"), Some(true));
        assert_eq!(verificar_sondagem(&nome, "gramado panela"), Some(false));
        assert_eq!(verificar_sondagem(&nome, "gramado cama"), None);
        assert_eq!(verificar_sondagem(&nome, "gramado downloads"), Some(false));
    }
}
