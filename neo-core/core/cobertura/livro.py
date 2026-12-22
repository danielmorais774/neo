"""Livro do conjunto: os itens que o pedido cobre e o que aconteceu com cada um.

docs/cobertura-do-conjunto-plan.md §4.2. Função pura dos passos do pedido (Mac e
servidor), no formato do transcript da retomada (`_render_actuation_steps`). Não guarda
estado: os passos já descrevem o pedido inteiro, e a régua roda o mesmo código sobre os
diários antigos.

O que conta como leitura saiu dos turnos de 08/12 (F0): o cérebro listou a pasta em
todos e leu os arquivos por três caminhos, ``read_user_file``, ``request_user_file``
seguido de ``file_read`` e ``cat``. Em 4 de 5 leu 1 dos 2 arquivos e respondeu
(session-56c09623, 6f2b48d6, b399f18b, 8593b6c2).

"Lido" é o conteúdo que chegou inteiro ao prompt que escreve a resposta, pelas regras de
`core.cobertura.janela`, não o comando que rodou.
"""

from __future__ import annotations

import json
import posixpath
import re
import shlex
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from core.cobertura.janela import Orcamento, do_servidor, janela, reservar

#: Rótulos em que a trava age (o adaptador de busca é a F3).
ROTULOS_DA_TRAVA = frozenset({"pasta", "anexos"})

LISTADO = "listado"
LIDO = "lido"
LIDO_EM_PARTE = "lido_em_parte"
FALHOU = "falhou"
NAO_COUBE = "nao_coube"
COPIA = "copia"

#: Ordem de "melhor leitura": várias leituras do mesmo item, vale a melhor.
_PESO = {LISTADO: 0, FALHOU: 1, COPIA: 2, LIDO_EM_PARTE: 3, LIDO: 4}
#: Estados que a trava ainda pode resolver pedindo a leitura.
PENDENTES = frozenset({LISTADO, LIDO_EM_PARTE, COPIA})

#: Motivos de ``nao_coube``.
ORCAMENTO = "orcamento"
PROMPT = "prompt"
SEM_AVANCO = "sem_avanco"
RODADAS = "rodadas"


@dataclass
class Item:
    chave: str
    nome: str
    caminho: str = ""
    estado: str = LISTADO
    motivo: str = ""
    #: Índice (em ``passos``) da leitura que vale para o item.
    leitura: int | None = None
    #: A leitura escolhida trouxe o arquivo inteiro (antes da janela).
    inteira: bool = False


@dataclass
class Livro:
    rotulo: str
    alvo: str = ""
    filtro: tuple[str, ...] = ()
    #: Uma listagem completa do alvo rodou (pasta) ou os anexos são conhecidos.
    listado: bool = False
    #: A listagem veio cortada: o total é desconhecido.
    parcial: bool = False
    #: A listagem do alvo falhou (motivo).
    falha_da_listagem: str = ""
    itens: dict[str, Item] = field(default_factory=dict)
    #: Reserva da janela da retomada: índice do passo → caracteres (`janela.reservar`).
    manter: dict[int, int] = field(default_factory=dict)

    def pendentes(self) -> list[Item]:
        return [i for i in self.itens.values() if i.estado in PENDENTES]

    def lidos(self) -> list[Item]:
        return [i for i in self.itens.values() if i.estado == LIDO]

    def resolvidos(self) -> int:
        return sum(1 for i in self.itens.values() if i.estado in (LIDO, FALHOU))

    def marca(self) -> tuple[bool, int]:
        """O que conta como avanço entre duas reaberturas: listar, ou resolver um item."""
        return (self.listado, self.resolvidos())

    def completo(self) -> bool:
        return (
            self.listado and not self.parcial
            and all(i.estado == LIDO for i in self.itens.values())
        )

    def resumo(self) -> str:
        """Para o diário: uma linha por item."""
        cab = (
            f"rótulo `{self.rotulo}` · alvo `{self.alvo or '?'}` · filtro {list(self.filtro) or 'nenhum'} · "
            f"listado={self.listado} · parcial={self.parcial} · {len(self.lidos())} de {len(self.itens)} lidos"
        )
        if self.falha_da_listagem:
            cab += f" · listagem falhou: {self.falha_da_listagem[:120]}"
        linhas = [cab]
        for item in self.itens.values():
            motivo = f" ({item.motivo})" if item.motivo else ""
            passo = f" · passo {item.leitura + 1}" if item.leitura is not None else ""
            linhas.append(f"- {item.nome}: {item.estado}{motivo}{passo}")
        return "\n".join(linhas)


@dataclass(frozen=True)
class Contexto:
    """O que o livro precisa saber além dos passos."""

    home: str = ""
    #: Pastas conhecidas do Mac pelo nome: downloads, desktop, documents.
    pastas: Mapping[str, str] = field(default_factory=dict)
    #: Anexos desta mensagem: file_id → nome.
    anexos: Mapping[str, str] = field(default_factory=dict)
    prompt_chars: int = 60000
    servidor_maximo: int = 8
    servidor_chars: int = 4000


# ── O pedido: pasta e filtro ────────────────────────────────────────────────

def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", (texto or "").lower()).encode("ascii", "ignore").decode()


#: Caminho escrito no pedido: entre aspas, ou começando com ~ ou /.
_RE_CAMINHO_ENTRE_ASPAS = re.compile(r"""["'`]([~/][^"'`\n]+)["'`]""")
_RE_CAMINHO_SOLTO = re.compile(r"""(?<![\w.])([~/][^\s"'`,;!?()]*)""")
#: Extensões que dizem que o caminho é de um arquivo, não de uma pasta.
_EXT_DE_ARQUIVO = re.compile(r"\.[A-Za-z0-9]{1,5}$")
_RE_EXTENSAO = re.compile(r"(?:^|[\s(,])\*?\.([a-z0-9]{1,5})\b")

_PALAVRAS_DO_FILTRO: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (re.compile(r"\bpdfs?\b"), (".pdf",)),
    (re.compile(r"\bplanilhas?\b"), (".xlsx", ".xls", ".csv", ".ods", ".numbers")),
    (re.compile(r"\bcsvs?\b"), (".csv",)),
    (re.compile(r"\b(?:fotos?|imagens?|prints?|capturas? de tela)\b"),
     (".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif")),
    (re.compile(r"\b(?:docx?|documentos? do word|arquivos? do word)\b"), (".doc", ".docx")),
    (re.compile(r"\b(?:arquivos? de texto|textos)\b"), (".txt", ".md", ".rtf")),
    (re.compile(r"\bmarkdowns?\b"), (".md",)),
    (re.compile(r"\bjsons?\b"), (".json",)),
    (re.compile(r"\bvideos?\b"), (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")),
    (re.compile(r"\baudios?\b"), (".mp3", ".m4a", ".wav", ".ogg", ".opus", ".flac", ".aac")),
)

_PASTAS_PELO_NOME: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bdownloads?\b"), "downloads"),
    (re.compile(r"\b(?:area de trabalho|desktop)\b"), "desktop"),
    (re.compile(r"\b(?:pasta (?:de |dos? )?documentos|meus documentos|em documentos|documents)\b"), "documents"),
)


def expandir(caminho: str, home: str, cwd: str = "") -> str:
    """Caminho absoluto e normalizado (``~`` e relativo ao ``cwd``); "" se não der."""
    caminho = (caminho or "").strip()
    if not caminho:
        return ""
    if caminho == "~" or caminho.startswith("~/"):
        if not home:
            return ""
        caminho = home.rstrip("/") + caminho[1:]
    elif not caminho.startswith("/"):
        if not cwd:
            return ""
        caminho = posixpath.join(cwd, caminho)
    return posixpath.normpath(caminho)


def _chave(caminho: str) -> str:
    # O disco do Mac não diferencia caixa por padrão.
    return caminho.casefold()


def pasta_do_pedido(pedido: str, ctx: Contexto) -> str:
    """A pasta que o pedido cita, expandida; "" se ele não cita uma."""
    texto = pedido or ""
    candidatos = [m.group(1) for m in _RE_CAMINHO_ENTRE_ASPAS.finditer(texto)]
    candidatos += [m.group(1) for m in _RE_CAMINHO_SOLTO.finditer(texto)]
    for bruto in candidatos:
        bruto = bruto.rstrip(".:")
        if len(bruto) < 2 or bruto.startswith("//") or _EXT_DE_ARQUIVO.search(bruto.rstrip("/")):
            continue
        caminho = expandir(bruto, ctx.home)
        if caminho and caminho != "/":
            return caminho
    sem_acento = _sem_acento(texto)
    for padrao, nome in _PASTAS_PELO_NOME:
        if padrao.search(sem_acento) and ctx.pastas.get(nome):
            return posixpath.normpath(str(ctx.pastas[nome]))
    return ""


def filtro_do_pedido(pedido: str) -> tuple[str, ...]:
    """Extensões que o pedido pede (".txt", "PDFs", "planilhas"); () = todos os arquivos."""
    texto = _sem_acento(pedido or "")
    # Tira os caminhos, para o ".txt" de um nome de arquivo citado não virar filtro.
    texto = _RE_CAMINHO_SOLTO.sub(" ", texto)
    extensoes: list[str] = [f".{m.group(1)}" for m in _RE_EXTENSAO.finditer(texto)]
    for padrao, exts in _PALAVRAS_DO_FILTRO:
        if padrao.search(texto):
            extensoes.extend(exts)
    return tuple(dict.fromkeys(extensoes))


def _casa_filtro(nome: str, filtro: tuple[str, ...]) -> bool:
    if not nome or nome.startswith("."):
        return False
    if not filtro:
        return True
    return nome.casefold().endswith(tuple(f.casefold() for f in filtro))


# ── Os passos: comandos de shell ────────────────────────────────────────────

_SEPARADORES = frozenset(";|&\n")
_VERBOS_DE_LEITURA = frozenset({"cat", "bat", "less", "more", "nl", "tac"})
_VERBOS_EM_PARTE = frozenset({"head", "tail", "sed", "grep", "egrep", "rg", "awk", "cut"})
#: O primeiro argumento destes é o padrão ou o script, não um arquivo.
_VERBOS_COM_PADRAO = frozenset({"sed", "grep", "egrep", "rg", "awk"})
_RE_LS_LONGO = re.compile(r"^[-dlcbps][rwxsStT-]{9}[@+.]?\s")
_RE_FILE_ID = re.compile(r"file_id=([0-9A-Za-z-]{8,})")
_RE_NO_SANDBOX = re.compile(r"no sandbox em (\S+)")


def _segmentos(comando: str) -> list[tuple[list[str], str]]:
    """(tokens, separador que vem depois) de cada segmento; [] se o shlex não lê."""
    lexer = shlex.shlex(comando or "", posix=True, punctuation_chars=";|&<>\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        crus = list(lexer)
    except ValueError:
        return []
    segmentos: list[tuple[list[str], str]] = [([], "")]
    pular = False
    for tok in crus:
        if pular:
            pular = False
            continue
        if tok and set(tok) <= _SEPARADORES:
            segmentos[-1] = (segmentos[-1][0], tok)
            segmentos.append(([], ""))
        elif tok and set(tok) <= set("<>&"):
            pular = True  # o alvo do redirecionamento não é lido
            if segmentos[-1][0] and segmentos[-1][0][-1].isdigit():
                segmentos[-1][0].pop()
        elif tok:
            segmentos[-1][0].append(tok)
    return [(toks, sep) for toks, sep in segmentos if toks]


def _verbo(tokens: list[str]) -> str:
    for tok in tokens:
        if "=" in tok and not tok.startswith("-") and tok.split("=", 1)[0].isidentifier():
            continue  # VAR=valor antes do comando
        if tok in ("sudo", "command", "builtin", "env", "nohup", "time", "do", "then", "else", "elif", "{", "!"):
            continue  # prefixos e palavras de laço/condição: `do cat "$f"` é um `cat`
        return posixpath.basename(tok)
    return ""


def _argumentos(tokens: list[str], verbo: str) -> list[str]:
    """Os argumentos não-opção depois do verbo."""
    depois = tokens[tokens.index(next(t for t in tokens if posixpath.basename(t) == verbo)) + 1:]
    args: list[str] = []
    fim_das_opcoes = False
    for tok in depois:
        if not fim_das_opcoes and tok == "--":
            fim_das_opcoes = True
            continue
        if not fim_das_opcoes and tok.startswith("-") and tok != "-":
            continue
        args.append(tok)
    return args


@dataclass
class _Comando:
    cwd: str
    segmentos: list[tuple[str, list[str], list[str], str]]  # (verbo, tokens, args, separador)


def _ler_comando(comando: str, home: str, cwd_padrao: str = "") -> _Comando:
    cwd = cwd_padrao
    lidos: list[tuple[str, list[str], list[str], str]] = []
    #: `for f in ~/x/*.txt; do cat "$f"; done`: o `$f` do corpo vale pelos valores do laço.
    variaveis: dict[str, list[str]] = {}
    for tokens, sep in _segmentos(comando):
        if len(tokens) >= 3 and tokens[0] == "for" and tokens[2] == "in" and tokens[1].isidentifier():
            variaveis[tokens[1]] = tokens[3:]
            continue
        verbo = _verbo(tokens)
        if not verbo:
            continue
        args = _argumentos(tokens, verbo)
        if variaveis:
            args = [v for a in args for v in variaveis.get(_nome_da_variavel(a), [a])]
        if verbo == "cd":
            destino = expandir(args[0], home, cwd) if args else home
            cwd = destino or cwd
            continue
        lidos.append((verbo, tokens, args, sep))
    return _Comando(cwd, lidos)


def _nome_da_variavel(token: str) -> str:
    """``$f`` ou ``${f}`` → ``f``; outra coisa → ""."""
    if token.startswith("${") and token.endswith("}"):
        return token[2:-1]
    return token[1:] if token.startswith("$") and token[1:].isidentifier() else ""


#: Opções do `xargs` que levam valor (`-I {}`, `-n 1`).
_XARGS_COM_VALOR = frozenset({"-I", "-i", "-n", "-P", "-L", "-d", "-E", "-s", "-a"})


def _leitor_do_script(script: str) -> tuple[str, bool]:
    """O verbo que lê ``{}`` num `sh -c '…'`, e se a leitura é parcial."""
    for tokens, sep in _segmentos(script):
        verbo = _verbo(tokens)
        if verbo in _VERBOS_DE_LEITURA | _VERBOS_EM_PARTE and "{}" in tokens:
            return verbo, sep == "|" or verbo in _VERBOS_EM_PARTE
    return "", False


def _leitor_do_comando(tokens: list[str]) -> tuple[str, bool]:
    """O verbo que lê cada arquivo (``cat``, ``head``…) no início de ``tokens``."""
    if not tokens:
        return "", False
    verbo = posixpath.basename(tokens[0])
    if verbo in ("sh", "bash", "zsh") and "-c" in tokens[:-1]:
        return _leitor_do_script(tokens[tokens.index("-c") + 1])
    if verbo in _VERBOS_DE_LEITURA | _VERBOS_EM_PARTE:
        return verbo, verbo in _VERBOS_EM_PARTE
    return "", False


def _leitor_do_find(tokens: list[str], pipe: list[tuple[str, list[str], list[str], str]]) -> tuple[str, bool]:
    """``find … -exec cat {} \\;`` ou ``find … | xargs cat``: o verbo que lê cada arquivo achado.

    A saída desses comandos é o CONTEÚDO dos arquivos, não a lista deles."""
    for marca in ("-exec", "-execdir"):
        if marca in tokens:
            return _leitor_do_comando(tokens[tokens.index(marca) + 1:])
    for posicao, (verbo, toks, _args, _sep) in enumerate(pipe):
        if verbo != "xargs":
            continue
        resto = toks[toks.index(next(t for t in toks if posixpath.basename(t) == "xargs")) + 1:]
        i = 0
        while i < len(resto) and resto[i].startswith("-"):
            i += 2 if resto[i] in _XARGS_COM_VALOR else 1
        leitor, em_parte = _leitor_do_comando(resto[i:])
        if leitor:
            return leitor, em_parte or posicao + 1 < len(pipe)
    return "", False


def _glob_do_find(tokens: list[str]) -> str:
    """``find X -iname '*.txt'`` → ``X/*.txt`` (sem ``-name``, ``X/*``)."""
    depois = tokens[tokens.index(next(t for t in tokens if posixpath.basename(t) == "find")) + 1:]
    raizes = []
    for tok in depois:
        if tok.startswith(("-", "(", "!")):
            break
        raizes.append(tok)
    padrao = "*"
    for marca in ("-name", "-iname"):
        if marca in depois[:-1]:
            padrao = depois[depois.index(marca) + 1]
    return posixpath.join(raizes[0] if raizes else ".", padrao)


def _tem_glob(texto: str) -> bool:
    return any(c in texto for c in "*?[")


# ── Construção ──────────────────────────────────────────────────────────────

@dataclass
class _Leitura:
    passo: int
    estado: str          # LIDO | LIDO_EM_PARTE | FALHOU | COPIA
    motivo: str = ""
    saida: str = ""      # a saída que o prompt mostra (multi-arquivo: a do comando)
    varios: bool = False  # a saída é de vários arquivos juntos


def _saida(passo: Mapping[str, Any]) -> str:
    return str(passo.get("output") or "")


def _ok(passo: Mapping[str, Any]) -> bool:
    return passo.get("ok", True) is not False


def _tool(passo: Mapping[str, Any]) -> str:
    nome = str(passo.get("tool") or "").strip()
    return nome or str(passo.get("command") or "").split(" ", 1)[0]


def _args(passo: Mapping[str, Any]) -> dict[str, Any]:
    argumentos = passo.get("argumentos")
    if isinstance(argumentos, dict):
        return argumentos
    bruto = str(passo.get("command") or "")
    _, _, resto = bruto.partition(" ")
    try:
        lido = json.loads(resto) if resto.strip().startswith("{") else None
    except ValueError:
        lido = None
    return lido if isinstance(lido, dict) else {}


def _ids_do_passo(passo: Mapping[str, Any]) -> list[str]:
    args = _args(passo)
    ids: list[str] = []
    for chave in ("file_id", "file_ids", "arquivos", "ids"):
        valor = args.get(chave)
        if isinstance(valor, str):
            ids.append(valor)
        elif isinstance(valor, list):
            ids.extend(str(v) for v in valor if isinstance(v, (str, int)))
    ids.extend(str(i) for i in passo.get("imagens_lidas") or ())
    return list(dict.fromkeys(i.strip() for i in ids if str(i).strip()))


def _leitura_do_file_read(passo: Mapping[str, Any]) -> tuple[bool, str]:
    """(inteira, nome) de um ``file_read`` do servidor."""
    leitura = passo.get("leitura")
    if isinstance(leitura, dict):
        return bool(leitura.get("completa")), str(leitura.get("nome") or "")
    saida = _saida(passo)
    nome = re.search(r"'name': '([^']*)'", saida)
    cortada = (
        "'has_more': True" in saida or "'truncated_by_cap': True" in saida
        or bool(re.search(r"'start_line': (?!1\b)\d+", saida))
    )
    return not cortada, nome.group(1) if nome else ""


class _Montador:
    def __init__(self, rotulo: str, pedido: str, passos: list[Mapping[str, Any]], ctx: Contexto):
        self.livro = Livro(rotulo)
        self.passos = passos
        self.ctx = ctx
        self.leituras: dict[str, list[_Leitura]] = {}
        #: file_id que um request_user_file deste pedido trouxe → chave do item.
        self.puxados: dict[str, str] = {}
        #: caminho no sandbox de um arquivo puxado → chave do item.
        self.no_sandbox: dict[str, str] = {}
        self.pedido = pedido

    # Itens ------------------------------------------------------------------

    def _item_da_pasta(self, caminho: str) -> Item | None:
        livro = self.livro
        if not caminho or not livro.alvo:
            return None
        if _chave(posixpath.dirname(caminho)) != _chave(livro.alvo):
            return None
        nome = posixpath.basename(caminho)
        if not _casa_filtro(nome, livro.filtro):
            return None
        chave = _chave(caminho)
        if chave not in livro.itens:
            livro.itens[chave] = Item(chave, nome, caminho)
        return livro.itens[chave]

    def _ler(self, chave: str, leitura: _Leitura) -> None:
        self.leituras.setdefault(chave, []).append(leitura)

    # Pasta ------------------------------------------------------------------

    def pasta(self) -> None:
        livro = self.livro
        livro.alvo = pasta_do_pedido(self.pedido, self.ctx)
        livro.filtro = filtro_do_pedido(self.pedido)
        if not livro.alvo:
            livro.alvo = self._pasta_da_primeira_listagem()
        for indice, passo in enumerate(self.passos):
            if do_servidor(passo):
                self._passo_do_servidor(indice, passo)
                continue
            tool = _tool(passo)
            if tool == "buscar_arquivos":
                self._buscar_arquivos(passo)
            elif tool == "read_user_file":
                self._read_user_file(indice, passo)
            elif tool == "request_user_file" or passo.get("caminho_puxado") is not None:
                self._request_user_file(passo)
            else:
                self._shell(indice, passo)

    def _pasta_da_primeira_listagem(self) -> str:
        for passo in self.passos:
            if do_servidor(passo):
                continue
            if _tool(passo) == "buscar_arquivos":
                pasta = expandir(str(_args(passo).get("pasta") or ""), self.ctx.home)
                if pasta:
                    return pasta
                continue
            comando = _ler_comando(str(passo.get("command") or ""), self.ctx.home)
            for verbo, _tokens, args, _sep in comando.segmentos:
                if verbo in ("ls", "find"):
                    alvos = [a for a in args if not a.startswith(("(", "!"))] if verbo == "ls" else args[:1]
                    alvo = alvos[0] if alvos else "."
                    if _tem_glob(alvo):
                        alvo = posixpath.dirname(alvo) or "."
                    pasta = expandir(alvo, self.ctx.home, comando.cwd)
                    if pasta:
                        return pasta
        return ""

    def _buscar_arquivos(self, passo: Mapping[str, Any]) -> None:
        if not _ok(passo):
            return
        try:
            dados = json.loads(_saida(passo))
        except ValueError:
            return
        if not isinstance(dados, dict) or dados.get("status") not in (None, "ok"):
            return
        args = _args(passo)
        filtrada = any(str(args.get(k) or "").strip() for k in ("nome", "conteudo", "significado")) or (
            dados.get("modo") == "significado"
        )
        pasta_da_busca = expandir(str(args.get("pasta") or ""), self.ctx.home)
        do_alvo = not pasta_da_busca or _chave(pasta_da_busca) == _chave(self.livro.alvo)
        for resultado in dados.get("resultados") or ():
            if isinstance(resultado, dict) and isinstance(resultado.get("caminho"), str):
                self._item_da_pasta(posixpath.normpath(resultado["caminho"]))
        if not filtrada and do_alvo and (pasta_da_busca or dados.get("resultados")):
            self.livro.listado = True
            self.livro.parcial = bool(dados.get("parcial") or dados.get("cortes"))

    def _read_user_file(self, indice: int, passo: Mapping[str, Any]) -> None:
        caminho = expandir(str(passo.get("path") or ""), self.ctx.home)
        item = self._item_da_pasta(caminho) if caminho else None
        if item is None:
            return
        saida = _saida(passo)
        if passo.get("kind") == "file_read":
            em_parte = "CONTINUA: leia o resto com offset=" in saida
            self._ler(item.chave, _Leitura(indice, LIDO_EM_PARTE if em_parte else LIDO, saida=saida))
        else:
            motivo = (passo.get("error") or saida.split("\n", 1)[0] or "erro desconhecido")
            self._ler(item.chave, _Leitura(indice, FALHOU, motivo=str(motivo)[:200]))

    def _request_user_file(self, passo: Mapping[str, Any]) -> None:
        caminho = expandir(str(passo.get("caminho_puxado") or ""), self.ctx.home)
        if not caminho:
            caminho = expandir(str(passo.get("command") or "").partition(" ")[2], self.ctx.home)
        item = self._item_da_pasta(caminho)
        if item is None:
            return
        saida = _saida(passo)
        if not _ok(passo):
            self._ler(item.chave, _Leitura(-1, FALHOU, motivo=str(passo.get("error") or "falhou")[:200]))
            return
        if m := _RE_FILE_ID.search(saida):
            self.puxados[m.group(1)] = item.chave
        if m := _RE_NO_SANDBOX.search(saida):
            self.no_sandbox[m.group(1).rstrip(".;")] = item.chave

    def _shell(self, indice: int, passo: Mapping[str, Any]) -> None:
        comando = _ler_comando(str(passo.get("command") or ""), self.ctx.home)
        saida = _saida(passo)
        segs = comando.segmentos
        # Cabeças de pipeline: o que vem depois de um `|` transforma a saída da cabeça.
        cabecas = [pos for pos in range(len(segs)) if pos == 0 or segs[pos - 1][3] != "|"]
        produzem = sum(1 for pos in cabecas if segs[pos][0] not in ("mkdir", "touch", "echo", "printf", "true"))
        for pos in cabecas:
            verbo, tokens, args, sep = segs[pos]
            fim = next((p for p in range(pos, len(segs)) if segs[p][3] != "|"), len(segs) - 1)
            no_pipe = [v for v, *_ in segs[pos + 1:fim + 1]]
            leitor_do_find = _leitor_do_find(tokens, segs[pos + 1:fim + 1]) if verbo == "find" else ("", False)
            if leitor_do_find[0]:
                leitor, em_parte = leitor_do_find
                self._ler_glob(indice, passo, _glob_do_find(tokens), comando.cwd,
                               LIDO if leitor in _VERBOS_DE_LEITURA and not em_parte else LIDO_EM_PARTE)
            elif verbo in ("ls", "find"):
                cortada = any(v in ("head", "tail") for v in no_pipe)
                self._listagem(verbo, tokens, args, comando.cwd, passo, cortada, misturada=produzem > 1)
            elif verbo in _VERBOS_DE_LEITURA | _VERBOS_EM_PARTE:
                cortada_no_pipe = bool(no_pipe)
                arquivos = args[1:] if verbo in _VERBOS_COM_PADRAO else args
                if verbo == "sed" and "-i" in tokens:
                    continue
                caminhos = [expandir(a, self.ctx.home, comando.cwd) for a in arquivos if not _tem_glob(a)]
                itens = [i for i in (self._item_da_pasta(c) for c in caminhos) if i is not None]
                # Glob num cat (`cat ~/x/*.txt`): vale para os itens já listados que casam.
                for arg in arquivos:
                    if _tem_glob(arg):
                        itens += self._itens_do_glob(arg, comando.cwd)
                itens = list({i.chave: i for i in itens}.values())
                if not itens:
                    continue
                if not _ok(passo):
                    erro = str(passo.get("error") or "")
                    for item in itens:
                        if item.nome.casefold() in erro.casefold():
                            motivo = next(
                                (linha.strip() for linha in erro.splitlines() if item.nome.casefold() in linha.casefold()),
                                erro,
                            )
                            self._ler(item.chave, _Leitura(indice, FALHOU, motivo=motivo[:200]))
                    continue
                if not saida.strip():
                    continue
                estado = LIDO if verbo in _VERBOS_DE_LEITURA and not cortada_no_pipe else LIDO_EM_PARTE
                for item in itens:
                    self._ler(item.chave, _Leitura(indice, estado, saida=saida, varios=len(itens) > 1))

    def _itens_do_glob(self, glob: str, cwd: str) -> list[Item]:
        """Os itens já listados que casam com ``glob``, se ele é da pasta do pedido."""
        base = expandir(posixpath.dirname(glob) or ".", self.ctx.home, cwd)
        if not base or _chave(base) != _chave(self.livro.alvo):
            return []
        padrao = re.compile(
            "^" + re.escape(posixpath.basename(glob)).replace(r"\*", ".*").replace(r"\?", ".") + "$", re.I,
        )
        return [i for i in self.livro.itens.values() if padrao.match(i.nome)]

    def _ler_glob(self, indice: int, passo: Mapping[str, Any], glob: str, cwd: str, estado: str) -> None:
        """Um comando que leu cada arquivo de ``glob`` (`find -exec cat`, `xargs cat`)."""
        itens = self._itens_do_glob(glob, cwd)
        if not itens or not _ok(passo) or not _saida(passo).strip():
            return
        for item in itens:
            self._ler(item.chave, _Leitura(indice, estado, saida=_saida(passo), varios=len(itens) > 1))

    def _listagem(
        self, verbo: str, tokens: list[str], args: list[str], cwd: str,
        passo: Mapping[str, Any], cortada: bool, *, misturada: bool = False,
    ) -> None:
        """Itens de um `ls`/`find`. ``misturada``: a saída do comando tem outras coisas
        (`ls X; cat a`), e só linha com cara de arquivo do filtro vira item."""
        livro = self.livro
        if verbo == "find":
            raizes = []
            for a in args:
                if a.startswith(("-", "(", "!")) or a in ("(", ")", "!"):
                    break
                raizes.append(a)
            if "-type" in tokens and tokens[tokens.index("-type") + 1:tokens.index("-type") + 2] == ["d"]:
                return
            alvos = [expandir(r, self.ctx.home, cwd) for r in (raizes or ["."])]
        else:
            alvos = [expandir(a, self.ctx.home, cwd) for a in (args or ["."])]
        globs = [a for a in alvos if _tem_glob(a)]
        diretos = [a for a in alvos if a and not _tem_glob(a)]
        cobre_o_alvo = any(_chave(a) == _chave(livro.alvo) for a in diretos) or any(
            _chave(posixpath.dirname(g)) == _chave(livro.alvo) for g in globs
        )
        if not _ok(passo):
            if cobre_o_alvo:
                livro.falha_da_listagem = str(passo.get("error") or "falhou")[:200]
            return
        # Nome solto na saída é relativo à pasta listada: a do alvo direto, ou a do glob
        # (`cd X && ls -1 *.txt` imprime "a.txt", não "X/a.txt"; E2E 52832497).
        pastas_dos_globs = {posixpath.dirname(g) for g in globs}
        if len(diretos) == 1 and not globs:
            atual = diretos[0]
        elif not diretos and len(pastas_dos_globs) == 1:
            atual = next(iter(pastas_dos_globs))
        else:
            atual = ""
        for linha in _saida(passo).splitlines():
            linha = linha.rstrip()
            if not linha.strip() or linha.startswith("total "):
                continue
            if verbo == "ls" and linha.endswith(":") and not _RE_LS_LONGO.match(linha):
                atual = expandir(linha[:-1], self.ctx.home, cwd)
                continue
            if _RE_LS_LONGO.match(linha):
                if linha.startswith("d"):
                    continue
                partes = linha.split(None, 8)
                if len(partes) < 9:
                    continue
                linha = partes[8].split(" -> ", 1)[0]
            nome = linha.strip()
            if nome.endswith("/"):
                continue  # `ls -p`/`-F`: pasta
            nome = nome.rstrip("*@=|")
            if misturada:
                base = posixpath.basename(nome)
                if not _EXT_DE_ARQUIVO.search(base) or ": " in nome or len(nome) > 255:
                    continue
            if verbo == "find" or "/" in nome:
                caminho = expandir(nome, self.ctx.home, cwd)
            else:
                caminho = posixpath.join(atual, nome) if atual else ""
            if caminho:
                self._item_da_pasta(posixpath.normpath(caminho))
        if cobre_o_alvo:
            livro.listado = True
            livro.parcial = livro.parcial or cortada

    def _passo_do_servidor(self, indice: int, passo: Mapping[str, Any]) -> None:
        tool = _tool(passo)
        if tool == "neo_bash":
            comando = str(_args(passo).get("command") or _args(passo).get("cmd") or "")
            for caminho, chave in self.no_sandbox.items():
                if caminho and caminho in comando and _ok(passo):
                    self._ler(chave, _Leitura(indice, LIDO, saida=_saida(passo)))
            return
        if tool not in ("file_read", "deep_read", "file_olhar"):
            return
        for file_id in _ids_do_passo(passo):
            chave = self._chave_do_arquivo(file_id)
            if chave is None:
                if tool == "file_read" and self.livro.rotulo == "pasta" and _ok(passo):
                    self._copia(indice, passo)
                continue
            if not _ok(passo):
                self._ler(chave, _Leitura(indice, FALHOU, motivo=str(passo.get("error") or "falhou")[:200]))
            elif tool == "file_read":
                inteira, _nome = _leitura_do_file_read(passo)
                self._ler(chave, _Leitura(indice, LIDO if inteira else LIDO_EM_PARTE, saida=_saida(passo)))
            else:
                self._ler(chave, _Leitura(indice, LIDO, saida=_saida(passo)))

    def _chave_do_arquivo(self, file_id: str) -> str | None:
        if self.livro.rotulo == "anexos":
            return file_id if file_id in self.livro.itens else None
        return self.puxados.get(file_id)

    def _copia(self, indice: int, passo: Mapping[str, Any]) -> None:
        """``file_read`` de um arquivo do catálogo que não veio do Mac neste pedido (D2)."""
        _inteira, nome = _leitura_do_file_read(passo)
        if not nome:
            return
        for item in self.livro.itens.values():
            if item.nome.casefold() == nome.casefold():
                self._ler(item.chave, _Leitura(indice, COPIA, motivo="cópia do catálogo", saida=_saida(passo)))

    # Anexos -----------------------------------------------------------------

    def anexos(self) -> None:
        livro = self.livro
        for file_id, nome in self.ctx.anexos.items():
            livro.itens[file_id] = Item(file_id, str(nome or file_id), file_id)
        livro.listado = bool(livro.itens)
        for indice, passo in enumerate(self.passos):
            if do_servidor(passo):
                self._passo_do_servidor(indice, passo)

    # Fechamento -------------------------------------------------------------

    def fechar(self, atuais_desde: int | None) -> Livro:
        livro = self.livro
        anteriores = self.passos if atuais_desde is None else self.passos[:atuais_desde]
        escolhidas: dict[str, _Leitura] = {}
        for chave, leituras in self.leituras.items():
            # A melhor leitura; empate, a mais recente.
            melhor = max(leituras, key=lambda l: (_PESO[l.estado], l.passo))
            escolhidas[chave] = melhor
        reservaveis = [
            l.passo for l in escolhidas.values()
            if 0 <= l.passo < len(anteriores) and l.estado in (LIDO, LIDO_EM_PARTE, COPIA)
        ]
        livro.manter = reservar(list(anteriores), reservaveis, self.ctx.prompt_chars)
        orcamentos = janela(
            list(anteriores), manter=livro.manter,
            servidor_maximo=self.ctx.servidor_maximo, servidor_chars=self.ctx.servidor_chars,
        )
        for chave, leitura in escolhidas.items():
            item = livro.itens.get(chave)
            if item is None:
                continue
            item.leitura = leitura.passo if leitura.passo >= 0 else None
            item.inteira = leitura.estado == LIDO
            item.estado, item.motivo = leitura.estado, leitura.motivo
            if leitura.estado == FALHOU or leitura.passo < 0 or leitura.passo >= len(anteriores):
                continue  # falha, ou leitura desta passada: está nas mensagens, inteira
            orcamento: Orcamento | None = orcamentos.get(leitura.passo)
            if orcamento is None:
                item.estado, item.motivo = NAO_COUBE, PROMPT
            elif not orcamento.cabe(leitura.saida) and leitura.estado == LIDO:
                item.estado, item.motivo = LIDO_EM_PARTE, "saída cortada na retomada"
        return livro


def montar(
    rotulo: str | None,
    pedido: str,
    passos: list[Mapping[str, Any]] | None,
    ctx: Contexto | None = None,
    *,
    atuais_desde: int | None = None,
) -> Livro | None:
    """O livro do conjunto do pedido, ou None se o rótulo não tem adaptador.

    ``passos``: todos os passos do pedido, na ordem (Mac e servidor). ``atuais_desde``:
    índice a partir do qual os passos são desta passada do laço, cuja saída está nas
    mensagens; os anteriores chegam ao prompt pela janela da retomada. None = todos
    vieram pela retomada (o render, a saída por orçamento).
    """
    if rotulo not in ROTULOS_DA_TRAVA:
        return None
    montador = _Montador(rotulo, pedido or "", list(passos or ()), ctx or Contexto())
    if rotulo == "pasta":
        montador.pasta()
    else:
        montador.anexos()
    return montador.fechar(atuais_desde)
