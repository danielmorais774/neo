"""Linha de base do terminal e da busca local (docs/terminal-e-busca-local-plan.md, F0).

Lê os diários do core (``/app/logs/session-*.md``) e imprime SÓ contagens: nada de
comando, caminho ou mensagem, porque o repo é público e os diários são pessoais.
Cada bloco é datado pela interação a que pertence (``**⏱ Request recebida:**``),
não pelo mtime do arquivo: uma conversa permanente atravessa meses. Diário antigo,
sem essa linha, usa o mtime do arquivo (a contagem aparece no topo).

Uso, sem copiar nada para a VPS::

    ssh contabo-neo 'docker exec -i neo-core python -' < neo-core/scripts/medir_terminal.py
    ssh contabo-neo 'docker exec -i -e MEDIR_DESDE=2026-12-08 neo-core python -' < neo-core/scripts/medir_terminal.py

``MEDIR_DESDE`` (AAAA-MM-DD) separa "depois" de "antes"; sem ele, os últimos
``MEDIR_DIAS`` dias (padrão 30). ``MEDIR_LOGS`` troca a pasta dos diários.
"""

from __future__ import annotations

import collections
import datetime as dt
import glob
import os
import re

LOGS = os.environ.get("MEDIR_LOGS", "/app/logs")
_desde = os.environ.get("MEDIR_DESDE")
if _desde:
    DESDE = dt.date.fromisoformat(_desde)
else:
    DESDE = dt.date.today() - dt.timedelta(days=int(os.environ.get("MEDIR_DIAS", "30")))

SHELL = {"raw_command", "run_command", "run_command (cérebro)", "execute_command"}
NOVAS = ("buscar_arquivos", "abrir_app")
#: Tipos que o roteiro de recuperação do shell gravava até a F1a (saiu em 07/12/2026).
TIPOS_DO_SHELL = {"unknown", "path_not_found", "permission_denied", "command_not_found",
                  "diagnostic_recovery", "gui_launched", "timeout", "network"}

RE_DATA = re.compile(r"\*\*⏱ Request recebida:\*\* `[^`]*`\s*\((\d{4}-\d{2}-\d{2})\)")
RE_CAMPO = r"- \*\*{}:\*\* (.*)"

BUSCA = {"find", "mdfind", "locate", "fd", "rg", "ag"}
LISTA = {"ls", "tree", "du", "stat", "file"}
LER = {"cat", "head", "tail", "less", "wc", "pdftotext", "mdls", "textutil", "strings", "jq", "sed", "awk"}
ESCRITA = {"cp", "mv", "mkdir", "rm", "touch", "ln", "zip", "tar", "ditto", "rsync"}
SCRIPT = {"python", "python3", "node", "bash", "sh", "zsh", "swift"}
DEV = {"git", "npm", "yarn", "pip", "pip3", "brew", "cargo", "docker", "make", "uv", "pnpm"}
SISTEMA = {"ps", "pgrep", "pkill", "kill", "lsof", "top", "df", "sw_vers", "system_profiler",
           "uname", "sysctl", "pmset", "networksetup", "ifconfig", "defaults", "date", "whoami", "vm_stat"}
REDE = {"curl", "wget", "yt-dlp", "ssh", "scp"}

RE_INSTALA = re.compile(r"\b(brew (install|upgrade|reinstall|tap)|pip3? install|python3? -m pip install"
                        r"|npm (i|install) -g|pipx install|cargo install|softwareupdate|mas install"
                        r"|installer -pkg)\b")
RE_SUDO = re.compile(r"(^|[;&|]\s*)sudo\s")


def campo(bloco: str, nome: str) -> str | None:
    m = re.search(RE_CAMPO.format(re.escape(nome)), bloco)
    return m.group(1).strip() if m else None


def sem_crase(s: str | None) -> str:
    s = (s or "").strip()
    if s.startswith("`"):
        s = s[1:]
        if s.endswith("`"):
            s = s[:-1]
    return s


def programas(cmd: str) -> list[str]:
    out = []
    for seg in re.split(r"\|\||&&|;|\||\n", cmd):
        palavras = seg.strip().split()
        while palavras and "=" in palavras[0] and not palavras[0].startswith("-"):
            palavras = palavras[1:]
        if palavras and palavras[0] == "cd":
            continue
        if palavras and palavras[0] == "sudo":
            palavras = palavras[1:]
        if palavras:
            out.append(os.path.basename(palavras[0].strip("\"'(")))
    return out


def categoria(cmd: str) -> str:
    ps = set(programas(cmd))
    if "osascript" in ps:
        return "applescript"
    if ps & {"open"} or "/Applications/" in cmd:
        return "abrir app/arquivo"
    if ps & BUSCA or ("grep" in ps and re.search(r"grep\s+(-\w*[rR]|--recursive)", cmd)):
        return "buscar"
    if ps and ps <= (LISTA | {"echo", "grep", "sort", "head", "tail", "wc", "printf"}):
        return "listar"
    if ps and ps <= (LISTA | LER | {"echo", "grep", "sort", "printf", "xargs", "basename", "dirname"}):
        return "ler"
    if ps & ESCRITA:
        return "mexer em arquivo"
    if ps & REDE:
        return "rede"
    if ps & SCRIPT:
        return "script"
    if ps & DEV:
        return "dev/pacote"
    if ps & SISTEMA:
        return "sistema"
    return "outro"


def tipo_erro(e: str) -> str:
    l = e.lower()
    if "não autorizou" in l or "nao autorizou" in l:
        return "usuário recusou"
    if "aprovação registrada" in l or "exige aprovação" in l:
        return "vetado pelo cliente"
    if "no such file" in l:
        return "caminho não existe"
    if "command not found" in l or "code 127" in l or "código 127" in l:
        return "programa não existe"
    if "operation not permitted" in l:
        return "operation not permitted"
    if "permission denied" in l or "permissão negada" in l:
        return "permission denied"
    if "syntax error" in l:
        return "erro de sintaxe"
    if "timeout" in l or "timed out" in l:
        return "timeout"
    if "[exit " in l:
        return "saída não zero"
    return "outro"


def main() -> None:
    c: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    arquivos = sorted(glob.glob(os.path.join(LOGS, "session-*.md")))
    datas: list[dt.date] = []
    for f in arquivos:
        try:
            txt = open(f, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        # Diário antigo não tem a data por interação: vale a do arquivo até aparecer uma.
        data: dt.date | None = dt.date.fromtimestamp(os.path.getmtime(f))
        sem_data = True
        pend: str | None = None
        for bloco in re.split(r"\n(?=#{2,4} )", txt):
            m = RE_DATA.search(bloco)
            if m:
                data = dt.date.fromisoformat(m.group(1))
                datas.append(data)
                sem_data = False
            j = "depois" if data >= DESDE else "antes"
            cab = bloco.split("\n", 1)[0]
            if cab.startswith("### Tool Request"):
                t = sem_crase(campo(bloco, "Tool"))
                cmd = sem_crase(campo(bloco, "Comando"))
                if t in SHELL and cmd:
                    pend = cmd
                    cat = categoria(cmd)
                    c["comandos por origem"][(j, t)] += 1
                    c["comandos por categoria"][(j, cat)] += 1
                    if re.search(r"2>(/dev/null|&1)", cmd):
                        c["com 2>/dev/null ou 2>&1"][(j, cat)] += 1
                    if RE_INSTALA.search(cmd):
                        c["instalar / sudo"][(j, "instalar")] += 1
                    if RE_SUDO.search(cmd):
                        c["instalar / sudo"][(j, "sudo")] += 1
                elif t in NOVAS:
                    c["ferramentas novas (pedidos)"][(j, t)] += 1
            elif cab.startswith("### Tool Result"):
                t = sem_crase(campo(bloco, "Tool"))
                if t in SHELL or t.startswith("run_command"):
                    st = (campo(bloco, "Status") or "?").split()[0]
                    c["resultados de comando"][(j, st)] += 1
                    if st.lower().startswith("falha"):
                        e = re.search(r"- \*\*Erro:\*\* (.*?)(\n- \*\*|\n###|\Z)", bloco, re.S)
                        c["tipo de erro"][(j, tipo_erro(e.group(1) if e else ""))] += 1
                        if pend:
                            c["falhas por categoria"][(j, categoria(pend))] += 1
                    pend = None
                elif t in NOVAS:
                    st = (campo(bloco, "Status") or "?").split()[0]
                    c["ferramentas novas (resultados)"][(j, t, st)] += 1
            elif cab.startswith("### Recovery"):
                tipo = sem_crase(campo(bloco, "Tipo de erro"))
                # O WhatsApp também grava `### Recovery`, com tipos próprios (MissionNotFound…).
                secao = "roteiro de recuperação do shell" if tipo in TIPOS_DO_SHELL else "recuperação de outro módulo"
                c[secao][(j, tipo, sem_crase(campo(bloco, "Ação decidida")))] += 1
            elif cab.startswith("### Escalando ao cérebro"):
                c["escalada ao cérebro"][(j, "escalou")] += 1
            elif cab.startswith("### Retomada cognitiva (shell do cérebro)"):
                c["escalada ao cérebro"][(j, "retomada do shell do cérebro")] += 1
            elif cab.startswith("### Cognitive Tool"):
                m = re.search(r"→ `(" + "|".join(NOVAS) + r")`", bloco[:400])
                if m:
                    c["ferramentas novas (cérebro)"][(j, m.group(1))] += 1
        if sem_data:
            c["diários sem data por interação (vale a do arquivo)"][("todos", "diários")] += 1

    print(f"diários: {len(arquivos)} | interações datadas: {len(datas)}"
          + (f" de {min(datas)} a {max(datas)}" if datas else "")
          + f" | 'depois' = desde {DESDE}")
    for secao in ("diários sem data por interação (vale a do arquivo)", "comandos por origem", "resultados de comando", "tipo de erro", "comandos por categoria",
                  "falhas por categoria", "com 2>/dev/null ou 2>&1", "roteiro de recuperação do shell",
                  "recuperação de outro módulo",
                  "escalada ao cérebro", "instalar / sudo", "ferramentas novas (pedidos)",
                  "ferramentas novas (resultados)", "ferramentas novas (cérebro)"):
        cont = c.get(secao)
        print(f"\n== {secao}")
        if not cont:
            print("  (nada)")
            continue
        for k, v in sorted(cont.items(), key=lambda kv: (kv[0][0] != "depois", -kv[1], str(kv[0]))):
            print(f"  {v:5d}  {' | '.join(str(x) for x in k)}")


if __name__ == "__main__":
    main()
