//! JSON line driver for exercising the host without launching the daily Desktop.
#[cfg(unix)]
#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    use crew_host::Host;
    use serde_json::{json, Value};
    use std::io::{self, BufRead, Write};
    use std::path::PathBuf;

    let home = PathBuf::from(std::env::var_os("HOME").ok_or("HOME indisponível")?);
    let root = PathBuf::from(std::env::args_os().nth(1).ok_or("Diretório do host")?);
    let core_url = std::env::args().nth(2).unwrap_or_default();
    let host = Host::new(home, root)?;
    let (input, mut receive) = tokio::sync::mpsc::channel(1);
    std::thread::spawn(move || {
        for line in io::stdin().lock().lines().map_while(Result::ok) {
            if input.blocking_send(line).is_err() {
                break;
            }
        }
    });
    while let Some(line) = receive.recv().await {
        let command: Value = serde_json::from_str(&line)?;
        let action = command["action"].as_str().ok_or("Ação ausente")?;
        let response = match host.handle_control(action, command["args"].clone(), &core_url).await {
            Ok(result) => json!({"ok": true, "result": result}),
            Err(error) => json!({"ok": false, "error": error}),
        };
        println!("{response}");
        io::stdout().flush()?;
    }
    Ok(())
}

#[cfg(not(unix))]
fn main() {}
