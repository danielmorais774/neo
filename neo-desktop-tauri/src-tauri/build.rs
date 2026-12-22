fn main() {
    println!("cargo:rerun-if-changed=argus-runtime");
    println!("cargo:rerun-if-changed=icons");
    // Before tauri_build copies the resources into target/<profile>.
    ensure_argus_runtime();
    tauri_build::build();

    build_macos_notch_host();
    build_macos_helper("NeoNotificationHost");
    build_macos_helper("NeoImageScan");

    let proto_path = std::env::var("NEO_PROTO_PATH")
        .unwrap_or_else(|_| "../../proto/neo_desktop.proto".to_string());

    tonic_build::configure()
        .build_server(true)
        .build_client(true)
        .compile_protos(&[&proto_path], &["../../proto"])
        .expect("Failed to compile proto");
}

/// Every build of the Desktop carries the Argus runtime, however it was started.
/// `tauri dev --config` can replace `beforeDevCommand`, and a Desktop without the
/// runtime answers every content search with `argus_indisponivel`. The script
/// returns at once when the staged runtime matches its stamp.
fn ensure_argus_runtime() {
    for path in [
        "../scripts/bundle-argus.py",
        "macos/ArgusPdfText.swift",
        "macos/ArgusPdfBatch.swift",
    ] {
        println!("cargo:rerun-if-changed={path}");
    }
    // A release promoted in the Argus channel is picked up by the next build.
    let releases = std::env::var("ARGUS_RELEASES_DIR")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|_| {
            std::path::PathBuf::from(std::env::var("HOME").unwrap_or_default())
                .join(".argus/releases")
        });
    println!("cargo:rerun-if-changed={}", releases.join("latest.json").display());
    for var in ["ARGUS_RELEASES_DIR", "NEO_ARGUS_RELEASE", "NEO_ARGUS_OPCIONAL"] {
        println!("cargo:rerun-if-env-changed={var}");
    }

    let manifest_dir =
        std::path::PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").unwrap_or_default());
    let mut command = std::process::Command::new("npm");
    command
        .args(["run", "--silent", "argus:bundle"])
        .current_dir(manifest_dir.join(".."));
    if let Ok(target) = std::env::var("TARGET") {
        command.env("TAURI_ENV_TARGET_TRIPLE", target);
    }
    let failure = match command.output() {
        Ok(output) if output.status.success() => {
            for line in String::from_utf8_lossy(&output.stdout).lines() {
                if let Some(aviso) = line.strip_prefix("AVISO: ") {
                    println!("cargo:warning=Argus: {aviso}");
                }
            }
            return;
        }
        Ok(output) => format!(
            "{}{}",
            String::from_utf8_lossy(&output.stdout),
            String::from_utf8_lossy(&output.stderr)
        ),
        Err(err) => format!("could not run `npm run argus:bundle`: {err}"),
    };
    let failure = failure.trim();
    if std::env::var("NEO_ARGUS_OPCIONAL").as_deref() == Ok("1") {
        for line in failure.lines() {
            println!("cargo:warning=Argus runtime missing (NEO_ARGUS_OPCIONAL=1): {line}");
        }
        return;
    }
    panic!(
        "The Neo Desktop needs the Argus runtime in src-tauri/argus-runtime.\n{failure}\n\
         Set NEO_ARGUS_OPCIONAL=1 to build without it (content search will be unavailable)."
    );
}

fn build_macos_helper(name: &str) {
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("macos") {
        return;
    }

    let manifest_dir =
        std::path::PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").unwrap_or_default());
    let profile = std::env::var("PROFILE").unwrap_or_else(|_| "debug".to_string());
    let source = manifest_dir.join("macos").join(format!("{name}.swift"));
    println!("cargo:rerun-if-changed={}", source.display());
    let output = manifest_dir
        .join("target")
        .join(&profile)
        .join(name);
    let clang_cache = manifest_dir.join("target").join("clang-module-cache");
    let _ = std::fs::create_dir_all(&clang_cache);

    if !source.exists() {
        println!(
            "cargo:warning={name}.swift not found at {}",
            source.display()
        );
        return;
    }

    let output_result = std::process::Command::new("xcrun")
        .arg("swiftc")
        .arg(&source)
        .arg("-O")
        .arg("-o")
        .arg(&output)
        .env("CLANG_MODULE_CACHE_PATH", &clang_cache)
        .output();

    match output_result {
        Ok(output_result) if output_result.status.success() => {
            println!(
                "cargo:warning=Built {name} at {}",
                output.display()
            );
        }
        Ok(output_result) => {
            let stderr = String::from_utf8_lossy(&output_result.stderr);
            println!("cargo:warning=Failed to build {name}: {}", stderr);
        }
        Err(err) => {
            println!(
                "cargo:warning=Unable to invoke swiftc for {name}: {}",
                err
            );
        }
    }
}

fn build_macos_notch_host() {
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("macos") {
        return;
    }

    let manifest_dir =
        std::path::PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").unwrap_or_default());
    let profile = std::env::var("PROFILE").unwrap_or_else(|_| "debug".to_string());
    let source = manifest_dir.join("macos").join("NeoNotchHost.swift");
    let info_plist = manifest_dir.join("macos").join("NeoNotchHost-Info.plist");
    println!("cargo:rerun-if-changed={}", source.display());
    println!("cargo:rerun-if-changed={}", info_plist.display());
    let output = manifest_dir
        .join("target")
        .join(&profile)
        .join("NeoNotchHost");
    let clang_cache = manifest_dir.join("target").join("clang-module-cache");
    let _ = std::fs::create_dir_all(&clang_cache);

    if !source.exists() {
        println!(
            "cargo:warning=NeoNotchHost.swift not found at {}",
            source.display()
        );
        return;
    }

    let mut command = std::process::Command::new("xcrun");
    command
        .arg("swiftc")
        .arg(&source)
        .arg("-O")
        .arg("-o")
        .arg(&output);

    // Embed Info.plist into the binary's __TEXT,__info_plist section so TCC can
    // read NSMicrophoneUsageDescription — required for native mic capture (Live
    // Mode) to work from this standalone (unbundled) helper, even when the main
    // app window is minimized.
    if info_plist.exists() {
        command
            .arg("-Xlinker")
            .arg("-sectcreate")
            .arg("-Xlinker")
            .arg("__TEXT")
            .arg("-Xlinker")
            .arg("__info_plist")
            .arg("-Xlinker")
            .arg(&info_plist);
    }

    let output_result = command.env("CLANG_MODULE_CACHE_PATH", &clang_cache).output();

    match output_result {
        Ok(output_result) if output_result.status.success() => {
            println!(
                "cargo:warning=Built native notch host at {}",
                output.display()
            );
            // Re-sign with a STABLE identity so macOS TCC remembers the microphone
            // grant across dev rebuilds. `swiftc` leaves the binary ad-hoc/linker
            // -signed, whose identity is the cdhash -> changes on every recompile,
            // so the Live Mode mic permission never sticks. See codesign_notch_host.
            codesign_notch_host(&output);
        }
        Ok(output_result) => {
            let stderr = String::from_utf8_lossy(&output_result.stderr);
            println!("cargo:warning=Failed to build native notch host: {}", stderr);
        }
        Err(err) => {
            println!(
                "cargo:warning=Unable to invoke swiftc for native notch host: {}",
                err
            );
        }
    }
}

/// Signs `NeoNotchHost` with a persistent code-signing identity so the TCC
/// microphone grant survives dev rebuilds (identity = cert + CFBundleIdentifier,
/// which is stable, instead of the recompile-varying cdhash of an ad-hoc build).
///
/// Identity resolution (a dedicated self-signed dev cert — NEVER the Apple
/// Development / company identity):
///   1. `NEO_NOTCH_SIGN_IDENTITY` env var (SHA-1 hash or exact cert name), if set.
///   2. A self-signed identity named "Neo Notch Dev" in the login keychain
///      (created once via scripts/setup-notch-signing.sh).
///   3. None found -> leave the ad-hoc signature untouched (old behavior).
fn codesign_notch_host(binary: &std::path::Path) {
    let identity = match resolve_signing_identity() {
        Some(id) => id,
        None => {
            println!(
                "cargo:warning=No 'Neo Notch Dev' signing identity found; NeoNotchHost stays \
                 ad-hoc signed and the mic permission will NOT persist across rebuilds. Run \
                 scripts/setup-notch-signing.sh once (or set NEO_NOTCH_SIGN_IDENTITY)."
            );
            return;
        }
    };

    // No `--options runtime`: hardened runtime would require an audio-input
    // entitlement. For a dev helper the embedded NSMicrophoneUsageDescription is
    // enough, and the Designated Requirement is still anchored to cert+identifier.
    let result = std::process::Command::new("codesign")
        .arg("--force")
        .arg("--sign")
        .arg(&identity)
        .arg("--identifier")
        .arg("com.neo.desktop.notchhost")
        .arg("--timestamp=none")
        .arg(binary)
        .output();

    match result {
        Ok(out) if out.status.success() => {
            println!(
                "cargo:warning=Signed NeoNotchHost with '{}' (mic permission will persist)",
                identity
            );
        }
        Ok(out) => {
            let stderr = String::from_utf8_lossy(&out.stderr);
            println!("cargo:warning=codesign of NeoNotchHost failed: {}", stderr);
        }
        Err(err) => {
            println!("cargo:warning=Unable to invoke codesign for NeoNotchHost: {}", err);
        }
    }
}

fn resolve_signing_identity() -> Option<String> {
    if let Ok(id) = std::env::var("NEO_NOTCH_SIGN_IDENTITY") {
        let id = id.trim().to_string();
        if !id.is_empty() {
            return Some(id);
        }
    }

    // Only ever match the dedicated self-signed dev cert. We deliberately do NOT
    // fall back to an "Apple Development" identity — that belongs to the user's
    // employer and must not be used to sign this project's artifacts.
    //
    // NOTE: no `-v` here. Our self-signed cert is untrusted (CSSMERR_TP_NOT_TRUSTED),
    // so `-v` (valid-only) would hide it — but codesign can still sign with it and
    // TCC still honors its Designated Requirement (trust is irrelevant to both).
    let out = std::process::Command::new("security")
        .args(["find-identity", "-p", "codesigning"])
        .output()
        .ok()?;
    let listing = String::from_utf8_lossy(&out.stdout);
    for line in listing.lines() {
        if line.contains("Neo Notch Dev") {
            // Line format: `  1) <40-hex-sha1> "Neo Notch Dev"`
            if let Some(hash) = line.split_whitespace().nth(1) {
                if hash.len() == 40 && hash.chars().all(|c| c.is_ascii_hexdigit()) {
                    return Some(hash.to_string());
                }
            }
        }
    }
    None
}
