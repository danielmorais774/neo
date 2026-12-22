//! Endereços do neo-core. Ele atende em duas portas com protocolos diferentes:
//! HTTP/WebSocket (:8000) e gRPC (:50051, o chat).
//!
//! `NEO_CORE_HTTP_URL` e `NEO_CORE_GRPC_URL` definem cada uma. `NEO_CORE_URL` é a
//! variável antiga e vale para uma só: com `http(s)://` é a HTTP, sem esquema é a
//! gRPC. Antes ela valia para as duas e qualquer valor quebrava uma delas.

const HTTP_PADRAO: &str = "http://127.0.0.1:8000";
const GRPC_PADRAO: &str = "127.0.0.1:50051";
const HTTP_DEV: &str = "http://127.0.0.1:8001";
const GRPC_DEV: &str = "127.0.0.1:50052";

fn tem_esquema(valor: &str) -> bool {
    valor.starts_with("http://") || valor.starts_with("https://")
}

fn resolver_http(env: &dyn Fn(&str) -> Option<String>) -> String {
    env("NEO_CORE_HTTP_URL")
        .or_else(|| env("NEO_CORE_API_URL"))
        .or_else(|| env("NEO_CORE_URL").filter(|v| tem_esquema(v)))
        .unwrap_or_else(|| HTTP_PADRAO.to_string())
        .trim_end_matches('/')
        .to_string()
}

fn resolver_grpc(env: &dyn Fn(&str) -> Option<String>) -> Result<String, String> {
    if let Some(valor) =
        env("NEO_CORE_GRPC_URL").or_else(|| env("NEO_CORE_URL").filter(|v| !tem_esquema(v)))
    {
        return Ok(valor.trim_end_matches('/').to_string());
    }
    // Com o HTTP em outro core, o gRPC padrão mandaria o chat para o core errado
    // sem ninguém perceber.
    let http = resolver_http(env);
    if http != HTTP_PADRAO && http != "http://localhost:8000" {
        return Err(format!(
            "O app usa o neo-core em {http}, mas falta o endereço do chat. Defina NEO_CORE_GRPC_URL (ex.: {GRPC_PADRAO})."
        ));
    }
    Ok(GRPC_PADRAO.to_string())
}

fn do_ambiente(nome: &str) -> Option<String> {
    std::env::var(nome)
        .ok()
        .map(|v| v.trim().to_string())
        .filter(|v| !v.is_empty())
}

/// Base HTTP do neo-core, sem barra no fim (também serve aos WebSockets).
pub(crate) fn neo_core_http_url() -> String {
    if crate::profile::DEV {
        return HTTP_DEV.to_string();
    }
    resolver_http(&do_ambiente)
}

/// Endereço gRPC do neo-core, usado pelo chat.
pub(crate) fn neo_core_grpc_url() -> Result<String, String> {
    if crate::profile::DEV {
        return Ok(GRPC_DEV.to_string());
    }
    resolver_grpc(&do_ambiente)
}

/// Valida o perfil antes de iniciar uma conversa ou parear o aparelho.
pub(crate) async fn verify_environment() -> Result<(), String> {
    let client = reqwest::Client::new();
    let status = client
        .get(format!("{}/health", neo_core_http_url()))
        .timeout(std::time::Duration::from_secs(4))
        .send()
        .await
        .and_then(reqwest::Response::error_for_status)
        .map_err(|_| format!("O Core do {} está indisponível.", crate::profile::NAME))?
        .json::<serde_json::Value>()
        .await
        .map_err(|_| "O Core respondeu com um status inválido.".to_string())?;
    let environment = status
        .get("environment")
        .and_then(serde_json::Value::as_str);
    let expected = if crate::profile::DEV {
        "development"
    } else {
        "production"
    };
    if environment == Some(expected) || (environment.is_none() && !crate::profile::DEV) {
        return Ok(());
    }
    Err(format!(
        "O Core respondeu com o ambiente incorreto para {}.",
        crate::profile::NAME
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn resolver(vars: &[(&str, &str)]) -> (String, Result<String, String>) {
        let env = |nome: &str| {
            vars.iter()
                .find(|(n, _)| *n == nome)
                .map(|(_, v)| v.to_string())
        };
        (resolver_http(&env), resolver_grpc(&env))
    }

    #[test]
    fn sem_variaveis_usa_as_duas_portas_padrao() {
        let (http, grpc) = resolver(&[]);
        assert_eq!(http, HTTP_PADRAO);
        assert_eq!(grpc.unwrap(), GRPC_PADRAO);
    }

    #[test]
    fn variavel_antiga_com_http_nao_vai_para_o_chat() {
        let (http, grpc) = resolver(&[
            ("NEO_CORE_URL", "http://127.0.0.1:8000"),
            ("NEO_CORE_HTTP_URL", "http://127.0.0.1:8000"),
        ]);
        assert_eq!(http, HTTP_PADRAO);
        assert_eq!(grpc.unwrap(), GRPC_PADRAO);
    }

    #[test]
    fn variavel_antiga_sem_esquema_nao_vai_para_o_http() {
        let (http, grpc) = resolver(&[("NEO_CORE_URL", "10.0.0.5:50051")]);
        assert_eq!(http, HTTP_PADRAO);
        assert_eq!(grpc.unwrap(), "10.0.0.5:50051");
    }

    #[test]
    fn outro_core_sem_grpc_definido_e_erro() {
        let (_, grpc) = resolver(&[("NEO_CORE_HTTP_URL", "http://127.0.0.1:9000/")]);
        assert!(grpc.unwrap_err().contains("NEO_CORE_GRPC_URL"));
    }

    #[test]
    fn cada_variavel_propria_vence() {
        let (http, grpc) = resolver(&[
            ("NEO_CORE_URL", "http://127.0.0.1:8000"),
            ("NEO_CORE_HTTP_URL", "http://127.0.0.1:9000/"),
            ("NEO_CORE_GRPC_URL", "http://127.0.0.1:9051"),
        ]);
        assert_eq!(http, "http://127.0.0.1:9000");
        assert_eq!(grpc.unwrap(), "http://127.0.0.1:9051");
    }
}
