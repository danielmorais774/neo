//! Liga o host Rust da Oficina ao canal autenticado do Desktop.
use serde_json::Value;
use tokio::sync::OnceCell;

#[cfg(unix)]
static HOST: OnceCell<crew_host::Host> = OnceCell::const_new();

#[cfg(unix)]
pub async fn host() -> Result<&'static crew_host::Host, String> {
    HOST.get_or_try_init(|| async {
        let home = dirs::home_dir().ok_or("Pasta do usuário não encontrada")?;
        let root = home.join("Neo/crew/oficina-host");
        if !root.exists() {
            std::fs::create_dir_all(home.join("Neo/crew"))
                .map_err(|_| "Não foi possível preparar a pasta da Oficina")?;
            use std::os::unix::fs::DirBuilderExt;
            let result = std::fs::DirBuilder::new().mode(0o700).create(&root);
            if let Err(error) = result {
                if error.kind() != std::io::ErrorKind::AlreadyExists {
                    return Err("Não foi possível preparar a pasta da Oficina".into());
                }
            }
        }
        crew_host::Host::new(home, root)
    })
    .await
}

pub async fn execute(action: &str, args: Value, core_url: &str) -> Result<Value, String> {
    #[cfg(unix)]
    return host().await?.handle_control(action, args, core_url).await;
    #[cfg(not(unix))]
    {
        let _ = (action, args, core_url);
        Err("A execução da Oficina nesta fase requer macOS".into())
    }
}
