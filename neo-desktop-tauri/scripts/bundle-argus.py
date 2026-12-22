"""Stage the published Argus release and its relocatable runtime for Tauri.

The Desktop never builds the Argus source tree. It uses the release that Argus
promoted to `latest` in its local channel (`tools/local_release.py` in Argus),
so work in progress there cannot reach a running Neo.
"""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile


PYTHON = "3.13.13"
# Argus Drive in the Desktop signs in with Google OAuth.
ARGUS_EXTRAS = ("google-oauth",)
SMOKE_MARKER = "neo-argus-smoke"
RG_VERSION = "15.2.0"
RG_ASSETS = {
    ("darwin", "arm64"): ("aarch64-apple-darwin.tar.gz", "3750b2e93f37e0c692657da574d7019a101c0084da05a790c83fd335bad973e4"),
    ("darwin", "x86_64"): ("x86_64-apple-darwin.tar.gz", "af7825fcc69a2afc7a7aea55fc9af90e26421d8f20fe59df32e233c0b8a231c1"),
    ("linux", "aarch64"): ("aarch64-unknown-linux-musl.tar.gz", "800b1e7206afe799dfb5a6901f23147cfaabe0e52210538100f61e86e1740915"),
    ("linux", "x86_64"): ("x86_64-unknown-linux-musl.tar.gz", "33e15bcf1624b25cdd2a55813a47a2f95dbe126268203e76aa6a585d1e7b149c"),
    ("win32", "aarch64"): ("aarch64-pc-windows-msvc.zip", "e4abca10c3a64ebea742667dd7009449d49403db5460dd6873e389fa2945360f"),
    ("win32", "x86_64"): ("x86_64-pc-windows-msvc.zip", "71b2fef860abe467217a538ff31de02f5258807c0129f771846f87bd029aafc5"),
}


def stage_ripgrep(destination: Path, suffix: str, expected_hash: str) -> None:
    filename = f"ripgrep-{RG_VERSION}-{suffix}"
    url = f"https://github.com/BurntSushi/ripgrep/releases/download/{RG_VERSION}/{filename}"
    local_archive = os.environ.get("NEO_ARGUS_RG_ARCHIVE")
    if local_archive:
        payload = Path(local_archive).read_bytes()
    else:
        with urlopen(url, timeout=45) as response:
            payload = response.read(16 * 1024 * 1024 + 1)
    if sha256(payload).hexdigest() != expected_hash:
        raise SystemExit(f"ripgrep checksum mismatch for {filename}")

    executable = destination / ("rg.exe" if filename.endswith(".zip") else "rg")
    licenses = destination / "licenses"
    licenses.mkdir()
    members = (executable.name, "LICENSE-MIT", "UNLICENSE", "COPYING")
    if filename.endswith(".zip"):
        with ZipFile(BytesIO(payload)) as archive:
            files = {name: archive.read(f"{filename.removesuffix('.zip')}/{name}") for name in members}
    else:
        with tarfile.open(fileobj=BytesIO(payload), mode="r:gz") as archive:
            files = {}
            for name in members:
                with archive.extractfile(f"{filename.removesuffix('.tar.gz')}/{name}") as file:
                    files[name] = file.read()
    executable.write_bytes(files.pop(executable.name))
    executable.chmod(0o755)
    for name, content in files.items():
        (licenses / f"ripgrep-{name}").write_bytes(content)


def releases_dir() -> Path:
    return Path(os.environ.get("ARGUS_RELEASES_DIR", Path.home() / ".argus" / "releases")).expanduser()


def select_release() -> tuple[Path, dict] | None:
    """The release promoted to latest, or the one named by NEO_ARGUS_RELEASE."""
    root = releases_dir()
    version = os.environ.get("NEO_ARGUS_RELEASE")
    if not version:
        try:
            version = json.loads((root / "latest.json").read_text())["version"]
        except (OSError, ValueError, KeyError):
            return None
    release = root / version
    try:
        manifest = json.loads((release / "manifest.json").read_text())
    except (OSError, ValueError):
        raise SystemExit(f"Argus release {version} not found in {root}")
    for name, expected in manifest["files"].items():
        path = release / name
        if not path.is_file() or sha256(path.read_bytes()).hexdigest() != expected:
            raise SystemExit(f"Argus release {version}: {name} does not match its manifest")
    missing = [extra for extra in ARGUS_EXTRAS if extra not in manifest["requirements"]]
    if missing:
        raise SystemExit(f"Argus release {version} has no requirements for {', '.join(missing)}")
    return release, manifest


def smoke_search(python: Path, launcher: Path, rg: Path) -> str | None:
    """Search a temporary folder through the staged runtime. Returns the failure, if any."""
    with TemporaryDirectory(prefix="neo-argus-smoke-") as temporary:
        scratch = Path(temporary).resolve()
        folder = scratch / "root"
        folder.mkdir()
        (folder / "note.txt").write_text(f"line with {SMOKE_MARKER} inside\n")
        config = scratch / "argus.toml"
        config.write_text(
            f"config_version = 1\nripgrep = {json.dumps(str(rg))}\n\n"
            f"[[roots]]\nid = \"smoke\"\npath = {json.dumps(str(folder))}\ndeny = []\ndeny_names = []\n"
        )
        result = subprocess.run(
            [python, "-IBS", launcher, "--config", config, "search", "--source", "smoke", "--match", "text",
             "--limit", "5", "--format", "json", "--timeout-ms", "20000", "--", SMOKE_MARKER],
            cwd=launcher.parent, capture_output=True, text=True, timeout=60,
        )
    try:
        reply = json.loads(result.stdout)
    except ValueError:
        return f"exit {result.returncode}: {(result.stderr or result.stdout)[:400]}"
    if reply.get("status") != "completed" or not any(r.get("title") == "note.txt" for r in reply.get("results", ())):
        return f"the search did not find the marker: {result.stdout[:400]}"
    return None


def main() -> None:
    tauri_dir = Path(__file__).resolve().parents[1] / "src-tauri"
    target_dir = tauri_dir / "argus-runtime"
    os_name = sys.platform
    machine = platform.machine().lower()
    arch = "x86_64" if machine == "amd64" else "aarch64" if machine == "arm64" and os_name != "darwin" else machine
    target_triple = os.environ.get("TAURI_ENV_TARGET_TRIPLE")
    native_arch = "aarch64" if arch == "arm64" else arch
    native_os = {"darwin": "darwin", "linux": "linux", "win32": "windows"}.get(os_name)
    if target_triple and (not target_triple.startswith(f"{native_arch}-") or native_os not in target_triple.split("-")):
        raise SystemExit(f"Build the Neo Argus runtime on a native {target_triple} builder")
    if (os_name, arch) not in RG_ASSETS:
        raise SystemExit(f"No pinned Neo Argus runtime for {os_name}/{arch}")

    pdf_sources = {
        "argus-pdf-text": tauri_dir / "macos" / "ArgusPdfText.swift",
        "argus-pdf-batch": tauri_dir / "macos" / "ArgusPdfBatch.swift",
    }
    marker = target_dir / "bundle-version"
    executable = "python/python.exe" if os_name == "win32" else f"python/bin/python{PYTHON.rsplit('.', 1)[0]}"
    staged = all((target_dir / name).is_file() for name in ("argus.py", "rg.exe" if os_name == "win32" else "rg", executable))
    current = marker.read_text().split(" ", 1)[0] if staged and marker.exists() else None

    try:
        selected = select_release()
    except SystemExit as error:
        if not current:
            raise
        print(f"AVISO: {error}; o Desktop segue com o Argus {current} já montado.")
        return
    if selected is None:
        if current:
            print(f"AVISO: nenhum release do Argus em {releases_dir()}; o Desktop segue com o Argus {current} já montado.")
            return
        raise SystemExit(
            f"No Argus release in {releases_dir()}. In the Argus repository, commit and run:\n"
            "  uv run --no-project --python 3.13.13 python tools/local_release.py publish"
        )
    release, manifest = selected
    wheel = release / manifest["wheel"]
    requirements = [release / manifest["requirements"][extra] for extra in ARGUS_EXTRAS]
    recipe = Path(__file__).read_bytes() + b"".join(path.read_bytes() for path in requirements)
    if os_name == "darwin":
        recipe += b"".join(source.read_bytes() for source in pdf_sources.values())
    stamp = (f"{manifest['version']} {manifest['files'][wheel.name]} {PYTHON} {RG_VERSION} "
             f"{os_name} {arch} {sha256(recipe).hexdigest()}\n")
    if staged and marker.exists() and marker.read_text() == stamp:
        return

    uv = shutil.which("uv")
    if not uv:
        raise SystemExit("uv is required on the Neo Desktop build machine")
    uv_version = subprocess.check_output([uv, "--version"], text=True).split()[1]
    if uv_version != "0.11.16":
        raise SystemExit(f"Neo Argus requires build-time uv 0.11.16 (found {uv_version})")
    subprocess.run([uv, "python", "install", "--no-bin", "--no-registry", PYTHON], check=True)
    python = Path(subprocess.check_output([uv, "python", "find", "--managed-python", PYTHON], text=True).strip()).resolve()
    python_root = python.parent if os_name == "win32" else python.parent.parent

    with TemporaryDirectory(prefix=".argus-stage-", dir=tauri_dir) as temporary:
        stage = Path(temporary)
        try:
            stage_ripgrep(stage, *RG_ASSETS[(os_name, arch)])
            bundled = stage / "python"
            shutil.copytree(python_root, bundled, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "include", "pkgconfig", "EXTERNALLY-MANAGED"))
            bundled_python = bundled / python.relative_to(python_root)
            subprocess.run([
                uv, "pip", "install", "--target", stage / "packages", "--python", bundled_python,
                "--require-hashes", "--only-binary", ":all:", *(arg for path in requirements for arg in ("-r", path)),
            ], check=True)
            with ZipFile(wheel) as archive:
                # The checked wheel contains an isolated DOCX worker which Argus runs
                # as a Python script, so its files must be present on disk.
                archive.extractall(stage / "packages")
            if os_name == "darwin":
                target = f"{arch}-apple-macosx11.0"
                for name, source in pdf_sources.items():
                    subprocess.run(["xcrun", "swiftc", "-O", "-target", target, source, "-o", stage / name], check=True)
            launcher = stage / "argus.py"
            launcher.write_text(
                "from pathlib import Path\nimport sys\n"
                "sys.path.insert(0, str(Path(__file__).with_name('packages')))\n"
                "from argus.interfaces.cli import main\nraise SystemExit(main())\n",
                encoding="ascii",
            )
            subprocess.run([bundled_python, "-IBS", launcher, "search", "--help"], check=True, stdout=subprocess.DEVNULL)
            subprocess.run([bundled_python, "-IBS", launcher, "open", "--help"], check=True, stdout=subprocess.DEVNULL)
            rg = stage / ("rg.exe" if os_name == "win32" else "rg")
            subprocess.run([rg, "--version"], check=True, stdout=subprocess.DEVNULL)
            if failure := smoke_search(bundled_python, launcher, rg):
                raise SystemExit(f"the smoke search failed: {failure}")
        except (subprocess.SubprocessError, OSError, BadZipFile, SystemExit) as error:
            if not current:
                raise SystemExit(f"Argus {manifest['version']} could not be staged: {error}")
            # A release that cannot be staged or cannot search must not replace one that can.
            print(f"AVISO: o Argus {manifest['version']} não passou na montagem ({error}); "
                  f"o Desktop segue com o Argus {current}.")
            return
        # Leave the tracked ignore file in place. The installer gets the staged
        # resources, while the private Argus candidate stays out of the Neo tree in Git.
        marker.unlink(missing_ok=True)
        for path in target_dir.iterdir():
            if path.name != ".gitignore":
                shutil.rmtree(path) if path.is_dir() else path.unlink()
        for path in stage.iterdir():
            path.rename(target_dir / path.name)
        marker.write_text(stamp)
    print(f"Staged Argus {manifest['version']} ({manifest['commit'][:12]}) for {os_name}/{arch}")


if __name__ == "__main__":
    main()
