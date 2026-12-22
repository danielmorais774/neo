//! Verificação de filtros combinados no texto de um mesmo documento.

use super::*;

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct Valor {
    inteiro: i64,
    centavos: Option<u8>,
    negativo: bool,
}

impl Valor {
    pub(super) fn somente_local(&self) -> bool {
        self.centavos.is_none()
    }

    pub(super) fn ler(texto: &str) -> Option<Self> {
        let texto = texto.trim();
        let texto = texto.strip_prefix("R$").unwrap_or(texto).trim();
        let negativo = texto.starts_with(['-', '−']);
        let texto = texto
            .strip_prefix(['-', '−', '+'])
            .unwrap_or(texto)
            .trim_start();
        let texto = texto.strip_prefix("R$").unwrap_or(texto).trim_start();
        let (inteiro, decimal) = match texto.rfind(['.', ',']) {
            Some(i) if texto.len() - i == 3 => {
                let (esquerda, separador_e_centavos) = texto.split_at(i);
                let centavos = &separador_e_centavos[1..];
                if esquerda.contains(&separador_e_centavos[..1])
                    || !centavos.bytes().all(|c| c.is_ascii_digit())
                {
                    return None;
                }
                (esquerda, Some(centavos.parse::<u8>().ok()?))
            }
            _ => (texto, None),
        };
        let digitos = if inteiro.contains(['.', ',']) {
            let separador = if inteiro.contains('.') { '.' } else { ',' };
            let mut grupos = inteiro.split(separador);
            let primeiro = grupos.next()?;
            if primeiro.is_empty() || primeiro.len() > 3 {
                return None;
            }
            let mut digitos = primeiro.to_owned();
            for grupo in grupos {
                if grupo.len() != 3 {
                    return None;
                }
                digitos.push_str(grupo);
            }
            digitos
        } else {
            inteiro.to_owned()
        };
        if !digitos.bytes().all(|c| c.is_ascii_digit()) {
            return None;
        }
        let inteiro = digitos.parse::<i64>().ok()?;
        Some(Self {
            inteiro,
            centavos: decimal,
            negativo,
        })
    }

    pub(super) fn grafias(&self) -> Vec<String> {
        let Some(centavos) = self.centavos else {
            return Vec::new();
        };
        let digitos = self.inteiro.to_string();
        let agrupar = |separador| {
            let mut agrupado = String::new();
            for (i, c) in digitos.chars().enumerate() {
                if i > 0 && (digitos.len() - i) % 3 == 0 {
                    agrupado.push(separador);
                }
                agrupado.push(c);
            }
            agrupado
        };
        let sinal = if self.negativo { "-" } else { "" };
        let mut grafias = vec![
            format!("{sinal}{digitos},{centavos:02}"),
            format!("{sinal}{digitos}.{centavos:02}"),
        ];
        if digitos.len() > 3 {
            grafias.push(format!("{sinal}{},{centavos:02}", agrupar('.')));
            grafias.push(format!("{sinal}{}.{centavos:02}", agrupar(',')));
        }
        grafias
    }

    #[cfg(target_os = "macos")]
    pub(super) fn semente_argus(&self) -> String {
        // O último grupo de dígitos é comum às grafias com e sem milhares.
        // A confirmação usa o número inteiro e, quando informados, os centavos.
        let digitos = self.inteiro.to_string();
        digitos[digitos.len().saturating_sub(3)..].to_owned()
    }

    pub(super) fn retirar_da_consulta(&self, texto: &str) -> String {
        texto
            .split_whitespace()
            .filter(|palavra| {
                let termo = palavra
                    .trim_matches(|c: char| {
                        !c.is_alphanumeric() && !matches!(c, '.' | ',' | '-' | '−' | '+' | '$')
                    })
                    .trim_end_matches(['.', ',']);
                !termo.eq_ignore_ascii_case("R$")
                    && !Self::ler(termo).is_some_and(|outro| {
                        outro.inteiro == self.inteiro
                            && outro.negativo == self.negativo
                            && (outro.centavos.is_none()
                                || self.centavos.is_none()
                                || outro.centavos == self.centavos)
                    })
            })
            .collect::<Vec<_>>()
            .join(" ")
    }

    fn trecho(&self, texto: &str) -> Option<String> {
        texto.lines().find_map(|linha| {
            let mut tokens = linha
                .split(|c: char| !c.is_alphanumeric() && !matches!(c, '.' | ',' | '-' | '−' | '+'));
            let encontrado = tokens.find_map(|token| {
                let token = token.trim_end_matches(['.', ',']);
                let outro = Self::ler(token)?;
                (outro.centavos.is_some()
                    && outro.negativo == self.negativo
                    && outro.inteiro == self.inteiro
                    && self.centavos.map_or(true, |c| outro.centavos == Some(c)))
                .then_some(token)
            })?;
            // O token é uma fatia da linha. Ancorar na ocorrência validada,
            // pois os mesmos dígitos podem aparecer antes dentro de um ID.
            let posicao = encontrado.as_ptr().addr() - linha.as_ptr().addr();
            Some(trecho_na_posicao(linha, linha[..posicao].chars().count()))
        })
    }
}

#[derive(Clone, Default)]
pub(super) struct Pistas {
    pub(super) conteudo: Option<String>,
    pub(super) valor: Option<Valor>,
    pub(super) assunto: Option<String>,
}

#[derive(Serialize, Clone)]
pub(super) struct Evidencia {
    pub(super) pista: String,
    pub(super) trecho: String,
}

impl Pistas {
    pub(super) fn aplicar(&self, item: &mut Item, texto: &str, origem: &'static str) -> bool {
        let mut evidencias = Vec::new();
        if let Some(valor) = &self.valor {
            let Some(trecho) = valor.trecho(texto) else {
                return false;
            };
            evidencias.push(Evidencia {
                pista: "valor".into(),
                trecho,
            });
        }
        if let Some(literal) = &self.conteudo {
            let normalizado = dobrar(literal);
            let localizar = |linha: &str| {
                dobrar(linha)
                    .contains(&normalizado)
                    .then(|| trecho(linha, literal))
            };
            let encontrado = texto.lines().find_map(localizar).or_else(|| {
                texto
                    .lines()
                    .zip(texto.lines().skip(1))
                    .find_map(|(a, b)| localizar(&format!("{} {}", a.trim_end(), b.trim_start())))
            });
            let Some(trecho) = encontrado else {
                return false;
            };
            evidencias.push(Evidencia {
                pista: literal.clone(),
                trecho,
            });
        }
        if let Some(assunto) = &self.assunto {
            let nome = item
                .caminho
                .file_stem()
                .and_then(|n| n.to_str())
                .unwrap_or("");
            let mut vistos = HashSet::new();
            for pista in significado::palavras(assunto) {
                let normalizada = dobrar(pista);
                if !vistos.insert(normalizada.clone()) {
                    continue;
                }
                let termos = [normalizada.as_str()];
                let no_texto = texto
                    .lines()
                    .find(|l| significado::ancora_no_texto(&termos, l));
                let Some(linha) = no_texto
                    .or_else(|| significado::ancora_no_texto(&termos, nome).then_some(nome))
                else {
                    return false;
                };
                evidencias.push(Evidencia {
                    pista: pista.to_owned(),
                    trecho: trecho(
                        linha,
                        if dobrar(linha).contains(&normalizada) {
                            pista
                        } else {
                            significado::base_sigla_fiscal(&normalizada).unwrap_or(pista)
                        },
                    ),
                });
            }
        }
        item.trecho = evidencias.first().map(|ev| ev.trecho.clone());
        item.origem = item.trecho.as_ref().map(|_| origem);
        item.evidencias = evidencias;
        item.trecho.is_some()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn valor_confere_centavos_e_limites_do_numero() {
        let inteiro = Valor::ler("2537").unwrap();
        assert!(inteiro.trecho("R$ 2.537,42").is_some());
        assert!(inteiro.trecho("ID 90253700 ou 2537").is_none());
        assert!(inteiro.trecho("R$ 12.537,42").is_none());
        assert!(inteiro.trecho("R$ -2.537,42").is_none());
        let exato = Valor::ler("R$ 2.537,42").unwrap();
        assert!(exato.trecho("2537,42").is_some());
        assert!(exato.trecho("2,537.42").is_some());
        assert!(exato.trecho("2.537,65").is_none());
        assert!(exato.trecho("2.537,420").is_none());
        assert!(Valor::ler("2.53,42").is_none());
        assert!(Valor::ler("2,537,42").is_none());
        assert!(Valor::ler("--2537,42").is_none());
        let linha = format!("ID 142537,42 {} Total 2537,42", "x".repeat(250));
        assert!(inteiro.trecho(&linha).unwrap().contains("Total 2537,42"));
        assert_eq!(
            inteiro.retirar_da_consulta("Empresa 2024 (R$ 2.537,42)"),
            "Empresa 2024"
        );
    }
}
