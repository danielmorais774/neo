"""Caixa de email do Neo — IMAP para ler, SMTP para enviar.

Nasceu de um pedido concreto: "cadastrar um email para o neo-core usar sempre
que precisar de um email — o email pessoal dele". Sem LER a caixa, isso funciona
pela metade: o Neo digita o endereço num cadastro e trava no código de
confirmação. Com esta camada ele busca o código sozinho e termina a tarefa.

**Envio (2026-08-26).** Antes só havia leitura, e o comentário aqui dizia que
enviar era "decisão de produto, não efeito colateral de uma tool de leitura".
A decisão foi tomada: o Neo envia — mas o escopo continua estreito de propósito.
Existe ler e enviar; **não existe apagar, mover nem responder-em-thread**, que
são as operações que estragam a caixa de forma difícil de desfazer. O envio é
sempre em nome do PRÓPRIO Neo (o ``From`` é o endereço da credencial), nunca em
nome do usuário, e fica atrás da flag ``NEO_EMAIL_SEND_ENABLED``.

``imaplib``/``smtplib`` são da stdlib e são BLOQUEANTES: toda chamada roda em
``asyncio.to_thread`` para não travar o loop do neo-core (é o mesmo processo que
atende o chat). O ``BODY.PEEK`` é de propósito — ler não marca a mensagem como
lida.
"""

from __future__ import annotations

import asyncio
import email
import imaplib
import logging
import math
import mimetypes
import re
import smtplib
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote as _url_quote
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr, parsedate_to_datetime
from typing import Any

from core.email_watch.reference import sender_address, subject_key
from core.mailbox.retrieval import Busca, plano, termos_do_topico, trecho

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_S = 20
MAX_FETCH = 25
SNIPPET_CHARS = 400
MAX_BODY_CHARS = 4000
#: Quantos anexos a listagem de UMA mensagem mostra (nome, tipo, tamanho).
MAX_ATTACHMENTS_LISTED = 20
MAX_RECIPIENTS = 5
MAX_SUBJECT_CHARS = 200
MAX_SEND_CHARS = 20000
_HTML_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t\r\f\v]+")
# Validação folgada de propósito: o objetivo é barrar "manda pro fulano" virando
# destinatário, não reimplementar a RFC 5322 (que aceita coisas que nenhum
# servidor real entrega).
_ADDR = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[A-Za-z]{2,}$")


class MailboxError(Exception):
    """Falha de caixa (login, host, TLS) com mensagem já pronta para o humano."""


@dataclass
class MailSummary:
    uid: str
    subject: str
    sender: str
    date: str
    snippet: str
    unread: bool
    #: Nomes dos anexos. Sem isto um email que é SÓ uma foto chegava com prévia
    #: vazia e nada mais — e o Neo concluiu que "o anexo não veio" (19b47475).
    attachments: tuple[str, ...] = ()
    #: Por que o e-mail é de envio AUTOMÁTICO ou em massa (``envio_automatico``);
    #: vazio = escrito por uma pessoa, até onde os cabeçalhos dizem.
    automatic: str = ""
    reference_headers: dict[str, str] | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.uid,
            "de": self.sender,
            "assunto": self.subject,
            "quando": self.date,
            "previa": self.snippet,
            "nao_lida": self.unread,
        }
        if self.attachments:
            out["anexos"] = list(self.attachments)
        if self.automatic:
            out["automatico"] = self.automatic
        if self.reference_headers:
            out["reference_headers"] = self.reference_headers
        return out


#: Valores de ``Precedence`` de lista, massa ou resposta automática.
_PRECEDENCIA_AUTOMATICA = frozenset({"bulk", "list", "junk", "auto_reply"})
#: A parte local de um remetente que não recebe resposta (``nao-responda@``, ``x-noreply@``).
_REMETENTE_SEM_RESPOSTA = re.compile(
    r"(^|[._+-])(no[._-]?reply|do[._-]?not[._-]?reply|nao[._-]?responda|mailer[._-]?daemon|postmaster|bounces?)($|[._+-])",
    re.I,
)


def envio_automatico(msg: Any) -> str:
    """Por que ``msg`` é de envio automático ou em massa, ou ``""`` se nada indica isso.

    Só pelos CABEÇALHOS (o envelope), nunca pelo conteúdo: ``Auto-Submitted`` diferente
    de ``no`` (RFC 3834), ``Precedence`` de lista/massa, ``List-Id``/``List-Unsubscribe``
    (lista e newsletter, RFC 2369/2919), ``Return-Path`` nulo (aviso de entrega) e
    remetente que não recebe resposta (``noreply``, ``mailer-daemon``). Um e-mail que
    uma pessoa escreveu não leva nenhum deles.
    """
    auto = str(msg.get("Auto-Submitted") or "").strip().lower()
    if auto and auto.split(";")[0].strip() != "no":
        return f"Auto-Submitted: {auto[:40]}"
    precedencia = str(msg.get("Precedence") or "").strip().lower()
    if precedencia in _PRECEDENCIA_AUTOMATICA:
        return f"Precedence: {precedencia}"
    if msg.get("List-Id") is not None or msg.get("List-Unsubscribe") is not None:
        return "lista ou newsletter (List-Id/List-Unsubscribe)"
    retorno = msg.get("Return-Path")
    if retorno is not None and str(retorno).strip() in ("<>", ""):
        return "remetente nulo (Return-Path vazio)"
    endereco = parseaddr(_decode(msg.get("From")))[1]
    local = endereco.split("@", 1)[0]
    if local and _REMETENTE_SEM_RESPOSTA.search(local):
        return f"remetente que não recebe resposta ({endereco[:80]})"
    return ""


def _decode(raw: Any) -> str:
    """Header MIME (``=?utf-8?B?…?=``) → texto legível. Nunca levanta."""
    if not raw:
        return ""
    try:
        texto = str(make_header(decode_header(str(raw))))
    except Exception:  # noqa: BLE001
        texto = str(raw)
    # Cabeçalho longo vem DOBRADO ("…seu pedido\r\n (loja)…"): uma linha só.
    return re.sub(r"\s*\r?\n\s*", " ", texto).strip()


_REFERENCE_HEADERS = ("List-Id", "Message-ID", "In-Reply-To", "References", "Thread-Index")


def _reference_headers(msg: email.message.Message) -> dict[str, str]:
    return {name.lower(): value for name in _REFERENCE_HEADERS if (value := _decode(msg.get(name)))}


def _body_text(msg: email.message.Message) -> str:
    """Texto da mensagem: prefere text/plain; cai para o HTML sem tags.

    Anexo é ignorado de propósito — o que interessa aqui é o texto (código de
    confirmação, link); um PDF em base64 no meio da resposta só queimaria contexto.
    """
    plains: list[str] = []
    htmls: list[str] = []
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.get_content_maintype() == "multipart":
            continue
        if (part.get("Content-Disposition") or "").lower().startswith("attachment"):
            continue
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        try:
            payload = part.get_payload(decode=True) or b""
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            continue
        (plains if ctype == "text/plain" else htmls).append(text)

    text = "\n".join(plains) or _HTML_TAG.sub(" ", "\n".join(htmls))
    text = _WS.sub(" ", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip()).strip()


def _attachment_parts(msg: email.message.Message) -> list[email.message.Message]:
    """As partes que são ARQUIVO (anexo ou imagem colada no corpo), em ordem.

    O critério não é só ``Content-Disposition: attachment``: o Gmail manda a foto
    arrastada para o corpo como ``inline`` dentro de um ``multipart/related``, às
    vezes sem disposição nenhuma, só com ``Content-ID``. O que separa arquivo de
    corpo é: tem nome, OU é ``attachment``, OU não é texto. Um ``text/plain``
    sem nome é o corpo da mensagem (é o que ``_body_text`` lê) e fica de fora.
    """
    parts: list[email.message.Message] = []
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        # O email encaminhado (message/rfc822) é desdobrado pelo walk; o
        # contêiner em si não é arquivo.
        if ctype == "message/rfc822":
            continue
        disposition = (part.get_content_disposition() or "").lower()
        has_name = bool(part.get_filename())
        if part.get_content_maintype() == "text" and not has_name and disposition != "attachment":
            continue
        parts.append(part)
    return parts


def _attachment_name(part: email.message.Message, index: int) -> str:
    """Nome legível do anexo; sem nome, um nome pelo tipo (``anexo-2.jpg``)."""
    name = _decode(part.get_filename())
    if name:
        # Nome vem de fora: só o último componente, nunca um caminho.
        return name.replace("\\", "/").rsplit("/", 1)[-1].strip() or f"anexo-{index}"
    ext = mimetypes.guess_extension(part.get_content_type()) or ""
    if ext == ".jpe":
        ext = ".jpg"
    return f"anexo-{index}{ext}"


def _attachments_summary(msg: email.message.Message) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, part in enumerate(_attachment_parts(msg)[:MAX_ATTACHMENTS_LISTED], start=1):
        try:
            size = len(part.get_payload(decode=True) or b"")
        except Exception:  # noqa: BLE001
            size = None
        out.append({
            "indice": i,
            "nome": _attachment_name(part, i),
            "tipo": part.get_content_type(),
            "tamanho_bytes": size,
        })
    return out


def _to_local(when: datetime) -> datetime:
    """A hora no fuso do Neo (o do usuário); sem ele, UTC."""
    try:
        from core.scheduler.timing import DEFAULT_TZ, get_tz

        return when.astimezone(get_tz(DEFAULT_TZ))
    except Exception:  # noqa: BLE001 — formatar hora nunca derruba a leitura
        return when.astimezone(timezone.utc)


def _local_time(when: datetime, fmt: str = "%d/%m %H:%M") -> str:
    """``dd/mm HH:MM`` no fuso do Neo (o do usuário), não no do container.

    O container roda em UTC: o email que o Daniel mandou às 23:23 de 14/11
    aparecia como "15/11 02:23" (19b47475). O fuso padrão é o da agenda, e o
    import é tardio porque `core.scheduler` puxa o pacote inteiro. A busca
    passa ``fmt`` com o ano: lá a mensagem pode ser de 2021.
    """
    return _to_local(when).strftime(fmt)


def _connect(*, host: str, port: int, address: str, password: str) -> imaplib.IMAP4_SSL:
    try:
        conn = imaplib.IMAP4_SSL(host, port, timeout=CONNECT_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001
        raise MailboxError(f"não consegui falar com {host}:{port} — {exc}") from exc
    try:
        conn.login(address, password)
    except imaplib.IMAP4.error as exc:
        # O erro cru do Gmail ("Invalid credentials (Failure)") não diz a causa
        # real, que quase sempre é senha normal no lugar da senha de app.
        raise MailboxError(
            f"login recusado para {address}. Se for Gmail, o segredo tem que ser uma "
            "SENHA DE APP (Conta Google → Segurança → Senhas de app), não a senha "
            f"da conta, e o IMAP precisa estar habilitado. Detalhe: {exc}"
        ) from exc
    return conn


# ----------------------------------------------------------------------
# Pastas: a INBOX e a "todos os e-mails"
# ----------------------------------------------------------------------

#: Prefixo do id que veio da pasta "todos os e-mails" (o ``\All`` do Gmail): o UID
#: de lá não é o da INBOX. Id sem prefixo é da INBOX, como sempre foi.
PASTA_TODOS = "todos"


def split_id(raw: Any) -> tuple[str, str]:
    """``"todos:4821"`` → ``("todos", "4821")``; ``"4821"`` → ``("INBOX", "4821")``."""
    s = str(raw or "").strip()
    pasta, sep, uid = s.partition(":")
    if sep and pasta.strip().lower() == PASTA_TODOS:
        return PASTA_TODOS, uid.strip()
    return "INBOX", s


def _quote_mailbox(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


#: ``(\All \HasNoChildren) "/" "[Gmail]/All Mail"`` → o nome, com ou sem aspas.
_LIST_LINE = re.compile(rb'^\(([^)]*)\)\s+(?:"(?:[^"\\]|\\.)*"|NIL)\s+(.+)$')


def _all_mail_folder(conn: Any) -> str | None:
    """O nome da pasta marcada ``\\All`` (RFC 6154), ou ``None`` se não há.

    No Gmail é "[Gmail]/All Mail" ou o nome traduzido ("[Gmail]/Todos os e-mails"):
    por isso a busca pela MARCA, nunca pelo nome. É a pasta onde está tudo, menos
    lixeira e spam; a INBOX não tem o que foi arquivado.
    """
    try:
        typ, data = conn.list()
    except Exception:  # noqa: BLE001 — servidor sem LIST: fica a INBOX
        return None
    if typ != "OK":
        return None
    for raw in data or []:
        if not isinstance(raw, (bytes, bytearray)):
            continue
        m = _LIST_LINE.match(bytes(raw).strip())
        if not m or b"\\all" not in [f.lower() for f in m.group(1).split()]:
            continue
        name = m.group(2).strip()
        if name.startswith(b'"') and name.endswith(b'"'):
            name = name[1:-1].replace(b'\\"', b'"').replace(b"\\\\", b"\\")
        # O nome vem em UTF-7 modificado, que é ASCII: vai de volta como veio.
        return name.decode("ascii", errors="replace")
    return None


def _select(conn: Any, pasta: str, *, all_mail: str | None = None) -> str:
    """Abre a pasta só para leitura e devolve o nome real dela."""
    if pasta == PASTA_TODOS:
        nome = all_mail or _all_mail_folder(conn)
        if not nome:
            raise MailboxError(
                "esta caixa não tem a pasta 'todos os e-mails': o id 'todos:…' só vale na "
                "caixa onde a busca rodou (passe o mesmo 'credential' da busca)."
            )
        alvo = _quote_mailbox(nome)
    else:
        nome = alvo = pasta
    typ, _ = conn.select(alvo, readonly=True)
    if typ != "OK":
        raise MailboxError(f"não consegui abrir a pasta '{nome}'.")
    return nome


def _is_gmail(conn: Any, host: str) -> bool:
    """Gmail (ou Workspace): fala ``X-GM-EXT-1`` e aceita a busca do próprio Gmail."""
    caps = getattr(conn, "capabilities", None) or ()
    if any(cap.upper() in ("X-GM-EXT-1", b"X-GM-EXT-1") for cap in caps):
        return True
    host = host.strip().lower()
    return host in {"gmail.com", "googlemail.com"} or host.endswith((".gmail.com", ".googlemail.com"))


# ----------------------------------------------------------------------
# Busca na caixa inteira (email_buscar)
# ----------------------------------------------------------------------

_MESES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
#: Operadores da caixa de busca do Gmail. Numa caixa que não é Gmail, uma
#: ``consulta`` com eles não tem tradução honesta: melhor recusar com o motivo.
_GMAIL_OPERADOR = re.compile(
    r"\b(from|to|cc|bcc|subject|label|has|is|in|after|before|older_than|newer_than|"
    r"filename|category|larger|smaller|list|deliveredto)\s*:",
    re.IGNORECASE,
)


def _gmail_termo(valor: str) -> str:
    valor = valor.strip().replace('"', "")
    return f'"{valor}"' if re.search(r"\s", valor) else valor


def _gmail_grupo(valor: str) -> str:
    return f"({valor})" if re.search(r"\bOR\b|[{}]", valor) else valor


def gmail_query(b: Busca) -> str:
    """A busca no formato da caixa de busca do Gmail (``X-GM-RAW``)."""
    partes: list[str] = []
    if b.de:
        termos = [_gmail_termo(d) for d in b.de if d.strip()]
        if termos:
            partes.append(
                "from:" + (termos[0] if len(termos) == 1 else "(" + " OR ".join(termos) + ")")
            )
    if b.assunto.strip():
        partes.append("subject:(" + re.sub(r"[()]", " ", b.assunto).strip() + ")")
    if b.texto.strip():
        partes.append(_gmail_grupo(b.texto.strip()))
    if b.desde:
        partes.append(f"after:{b.desde:%Y/%m/%d}")
    if b.ate and b.ate < date.max:
        # O before: do Gmail é exclusivo; o `ate` daqui inclui o dia.
        partes.append(f"before:{(b.ate + timedelta(days=1)):%Y/%m/%d}")
    if b.consulta.strip():
        partes.append(_gmail_grupo(b.consulta.strip()))
    return " ".join(partes)


def _imap_date(d: date) -> str:
    # Mês em inglês sempre: o `%b` do strftime segue o locale do processo.
    return f"{d.day:02d}-{_MESES[d.month - 1]}-{d.year}"


def _imap_quote(valor: str) -> str:
    valor = valor.strip()
    if any(ord(c) < 32 or ord(c) == 127 for c in valor):
        raise MailboxError("o filtro de busca contém um caractere de controle.")
    try:
        valor.encode("ascii")
    except UnicodeEncodeError:
        raise MailboxError(
            f"'{valor}' tem acento ou caractere especial, e esta caixa (não é Gmail) só "
            "busca texto sem acento: tente a palavra sem acento."
        ) from None
    return '"' + valor.replace("\\", "\\\\").replace('"', '\\"') + '"'


def imap_criteria(b: Busca) -> list[str]:
    """A mesma busca no IMAP padrão (caixa que não é Gmail)."""
    if b.consulta.strip() and _GMAIL_OPERADOR.search(b.consulta):
        raise MailboxError(
            "a 'consulta' no formato do Gmail (from:, subject:, after:…) só vale em caixa "
            "Gmail. Nesta, use os campos de, assunto, texto, desde e ate."
        )
    crit: list[str] = []
    remetentes = [f"FROM {_imap_quote(d)}" for d in b.de if d.strip()]
    if remetentes:
        expr = remetentes[-1]
        for r in reversed(remetentes[:-1]):
            expr = f"OR {r} {expr}"
        crit.append(expr)
    if b.assunto.strip():
        crit.append(f"SUBJECT {_imap_quote(b.assunto)}")
    for livre in (b.texto, b.consulta):
        if livre.strip():
            crit.append(f"TEXT {_imap_quote(livre)}")
    if b.desde:
        crit.append(f'SINCE "{_imap_date(b.desde)}"')
    if b.ate and b.ate < date.max:
        crit.append(f'BEFORE "{_imap_date(b.ate + timedelta(days=1))}"')
    return crit or ["ALL"]


def _uid_set(uids: list[int]) -> str:
    """``[1, 2, 3, 7, 9, 10]`` → ``"1:3,7,9:10"`` (o comando fica curto)."""
    out: list[str] = []
    ordenados = sorted(set(uids))
    i = 0
    while i < len(ordenados):
        j = i
        while j + 1 < len(ordenados) and ordenados[j + 1] == ordenados[j] + 1:
            j += 1
        out.append(str(ordenados[i]) if i == j else f"{ordenados[i]}:{ordenados[j]}")
        i = j + 1
    return ",".join(out)


def _parse_fetch(data: Any) -> list[dict[str, Any]]:
    """Resposta de um FETCH de várias mensagens → ``[{meta, lits}]``, uma por mensagem.

    O imaplib entrega uma lista misturando tuplas ``(cabeçalho, literal)`` e bytes
    soltos. O que vem depois de um literal (``b' UID 123)'``) é continuação da
    mesma mensagem: o servidor escolhe a ordem dos itens, então o UID pode vir
    antes ou depois do corpo.
    """
    registros: list[dict[str, Any]] = []
    atual: dict[str, Any] | None = None
    for el in data or []:
        if isinstance(el, tuple) and el:
            meta, lit = bytes(el[0] or b""), el[1] if len(el) > 1 else None
        elif isinstance(el, (bytes, bytearray)):
            meta, lit = bytes(el), None
        else:
            continue
        if re.match(rb"^\d+ \(", meta):
            atual = {"meta": meta, "lits": []}
            registros.append(atual)
        elif atual is None:
            continue
        else:
            atual["meta"] += b" " + meta
        if lit is not None:
            atual["lits"].append(bytes(lit))
    return registros


_UID = re.compile(rb"\bUID (\d+)")
_SIZE = re.compile(rb"\bRFC822\.SIZE (\d+)")
_GMID = re.compile(rb"\bX-GM-MSGID (\d+)")
_FLAGS = re.compile(rb"\bFLAGS \(([^)]*)\)")
_IDATE = re.compile(
    rb'INTERNALDATE "\s?(\d{1,2})-([A-Za-z]{3})-(\d{4}) (\d{2}):(\d{2}):(\d{2}) ([+-])(\d{2})(\d{2})"'
)


def _meta_int(meta: bytes, pattern: re.Pattern[bytes]) -> int | None:
    m = pattern.search(meta)
    return int(m.group(1)) if m else None


def _internaldate(meta: bytes) -> datetime | None:
    """A data em que o SERVIDOR recebeu a mensagem — a que o Gmail mostra."""
    m = _IDATE.search(meta)
    if not m:
        return None
    try:
        mes = _MESES.index(m.group(2).decode().title()) + 1
        sinal = 1 if m.group(7) == b"+" else -1
        fuso = timezone(sinal * timedelta(hours=int(m.group(8)), minutes=int(m.group(9))))
        return datetime(
            int(m.group(3)), mes, int(m.group(1)),
            int(m.group(4)), int(m.group(5)), int(m.group(6)), tzinfo=fuso,
        )
    except (ValueError, IndexError):
        return None


def _datas(conn: Any, uids: list[int]) -> list[datetime]:
    """As datas de chegada de ``uids``, em blocos de 1000 (comando curto)."""
    out: list[datetime] = []
    for i in range(0, len(uids), 1000):
        bloco = uids[i : i + 1000]
        typ, data = conn.uid("FETCH", _uid_set(bloco), "(INTERNALDATE)")
        if typ != "OK":
            continue
        for reg in _parse_fetch(data):
            quando = _internaldate(reg["meta"])
            if quando is not None:
                out.append(quando)
    return out


def _resumo(conn: Any, uids: list[int], resumo_max: int) -> dict[str, Any]:
    """Período (primeira e última) e contagem por mês, ou por ano se o período passa de 3 anos.

    Para provar "trabalhei lá de tal a tal mês", o período e a distribuição dizem
    mais que qualquer página. Acima de ``resumo_max`` achados só as pontas são
    datadas (UID cresce com a chegada, então as pontas são a primeira e a última).
    """
    if not uids:
        return {}
    completo = len(uids) <= resumo_max
    datas = sorted(_datas(conn, uids if completo else [uids[0], uids[-1]]))
    if not datas:
        return {}
    fmt = "%d/%m/%Y"
    out: dict[str, Any] = {
        "periodo": {"primeira": _local_time(datas[0], fmt), "ultima": _local_time(datas[-1], fmt)}
    }
    if completo:
        a, b = _to_local(datas[0]), _to_local(datas[-1])
        meses = (b.year - a.year) * 12 + (b.month - a.month)
        chave, campo = ("%Y-%m", "por_mes") if meses < 36 else ("%Y", "por_ano")
        contagem = Counter(_to_local(d).strftime(chave) for d in datas)
        out[campo] = dict(sorted(contagem.items()))
    return out


_CABECALHOS = "BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE)]"


def _fetch_lista(
    conn: Any, pagina: list[int], *, gmail: bool, address: str, pasta: str,
    previa_bytes_max: int, previa_total_bytes: int, previa_chars: int,
    termos: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """Uma página da busca em DUAS idas ao servidor: cabeçalhos e, das pequenas, o corpo.

    O ``email_inbox`` busca uma mensagem inteira por vez; numa página de 50 com um
    anexo grande no meio, isso estourava o prazo da tool. Aqui os cabeçalhos vêm
    num FETCH só, e o corpo (para a prévia) só das mensagens pequenas, até um teto
    somado.
    """
    if not pagina:
        return []
    itens = f"(UID FLAGS INTERNALDATE RFC822.SIZE{' X-GM-MSGID' if gmail else ''} {_CABECALHOS})"
    typ, data = conn.uid("FETCH", _uid_set(pagina), itens)
    if typ != "OK":
        raise MailboxError(f"o servidor recusou a leitura dos cabeçalhos: {typ}")

    por_uid: dict[int, dict[str, Any]] = {}
    for reg in _parse_fetch(data):
        uid = _meta_int(reg["meta"], _UID)
        if uid is None:
            continue
        hdr = email.message_from_bytes(reg["lits"][0] if reg["lits"] else b"")
        quando = _internaldate(reg["meta"])
        if quando is None:
            try:
                quando = parsedate_to_datetime(hdr.get("Date"))
                if quando.tzinfo is None:
                    quando = quando.replace(tzinfo=timezone.utc)
            except Exception:  # noqa: BLE001
                quando = None
        flags = _FLAGS.search(reg["meta"])
        por_uid[uid] = {
            "de": _decode(hdr.get("From")),
            "para": _decode(hdr.get("To"))[:200],
            "assunto": _decode(hdr.get("Subject")) or "(sem assunto)",
            "quando": _local_time(quando, "%d/%m/%Y %H:%M") if quando else "",
            "nao_lida": not (flags and b"\\Seen" in flags.group(1)),
            "_size": _meta_int(reg["meta"], _SIZE),
            "_gmid": _meta_int(reg["meta"], _GMID),
        }

    pedir: list[int] = []
    saldo = previa_total_bytes
    if previa_chars > 0:
        for uid in pagina:
            item = por_uid.get(uid)
            tam = item.get("_size") if item else None
            if tam is None or tam > previa_bytes_max or tam > saldo:
                continue
            saldo -= tam
            pedir.append(uid)
    if pedir:
        typ, data = conn.uid("FETCH", _uid_set(pedir), "(UID BODY.PEEK[])")
        if typ == "OK":
            for reg in _parse_fetch(data):
                uid = _meta_int(reg["meta"], _UID)
                if uid not in por_uid or not reg["lits"]:
                    continue
                msg = email.message_from_bytes(reg["lits"][0])
                por_uid[uid]["previa"] = trecho(_body_text(msg), previa_chars, termos)
                anexos = [a["nome"] for a in _attachments_summary(msg)]
                if anexos:
                    por_uid[uid]["anexos"] = anexos

    out: list[dict[str, Any]] = []
    for uid in pagina:
        item = por_uid.get(uid)
        if item is None:
            continue
        tam, gmid = item.pop("_size"), item.pop("_gmid")
        d: dict[str, Any] = {"id": f"{PASTA_TODOS}:{uid}" if pasta == PASTA_TODOS else str(uid)}
        d.update(item)
        if "previa" not in d:
            d["previa"] = ""
            if previa_chars > 0 and tam:
                d["sem_previa"] = f"mensagem de {tam // 1024} KB: abra com email_message"
        if gmail and gmid:
            d["link"] = f"https://mail.google.com/mail/?authuser={_url_quote(address)}#all/{gmid:x}"
        out.append(d)
    return out


def _search_uids(conn: Any, consulta: str, criterios: list[str], *, gmail: bool) -> set[int]:
    if gmail and consulta:
        conn.literal = consulta.encode("utf-8")
        typ, data = conn.uid("SEARCH", "CHARSET", "UTF-8", "X-GM-RAW")
    else:
        typ, data = conn.uid("SEARCH", None, *criterios)
    if typ != "OK":
        raise MailboxError(f"a busca foi recusada pelo servidor: {typ} {data!r}"[:300])
    uids: set[int] = set()
    for bloco in data or ():
        if bloco:
            uids.update(int(uid) for uid in bloco.split() if uid.isdigit())
    return uids


def _search_sync(
    *, host: str, port: int, address: str, password: str, busca: Busca,
    pagina: int, por_pagina: int, ordem: str, resumo_max: int,
    previa_bytes_max: int, previa_total_bytes: int, previa_chars: int, consultas_max: int = 5,
    expansao_tempo_s: float = 25,
) -> dict[str, Any]:
    conn = _connect(host=host, port=port, address=address, password=password)
    try:
        gmail = _is_gmail(conn, host)
        all_mail = _all_mail_folder(conn)
        pasta = PASTA_TODOS if all_mail else "INBOX"
        nome = _select(conn, pasta, all_mail=all_mail)
        consultas = plano(busca, consultas_max)
        evidencias: dict[int, list[str]] = {}
        executadas: set[str] = set()
        diagnostico: list[dict[str, Any]] = []
        interrompida = False
        prazo_expansao = time.monotonic() + expansao_tempo_s
        for origem, ramo in consultas:
            registro: dict[str, Any] = {"origem": origem}
            if diagnostico and time.monotonic() >= prazo_expansao:
                registro["erro"] = "tempo de expansão esgotado antes desta consulta."
                diagnostico.append(registro)
                break
            try:
                criterios = ["ALL"] if gmail else imap_criteria(ramo)
                consulta = gmail_query(ramo) if gmail else " ".join(criterios)
                if consulta in executadas:
                    continue
                registro["consulta"] = consulta
                executadas.add(consulta)
                achados = _search_uids(conn, consulta, criterios, gmail=gmail)
                registro["total"] = len(achados)
                for uid in achados:
                    evidencias.setdefault(uid, []).append(origem)
            except (MailboxError, imaplib.IMAP4.error, OSError) as exc:
                registro["erro"] = str(exc)[:300]
                if isinstance(exc, (imaplib.IMAP4.abort, OSError)):
                    interrompida = True
                    diagnostico.append(registro)
                    break
            diagnostico.append(registro)

        if not any("total" in item for item in diagnostico):
            raise MailboxError(diagnostico[0]["erro"])
        uids = sorted(evidencias)
        original = diagnostico[0]

        total = len(uids)
        paginas = max(1, math.ceil(total / por_pagina))
        if not ordem:
            ordem = "relevancia" if len(diagnostico) > 1 else "recentes"
        out: dict[str, Any] = {
            "pasta": nome, "gmail": gmail, "consulta": original.get("consulta", ""), "total": total,
            "pagina": pagina, "paginas": paginas, "ordem": ordem, "mensagens": [],
        }
        if len(diagnostico) > 1:
            out.update(consultas=diagnostico, total_original=original.get("total"),
                       parcial=any("erro" in item for item in diagnostico))
        if interrompida or not total or pagina > paginas:
            return out
        if ordem == "relevancia":
            em_ordem = sorted(uids, key=lambda uid: (
                "original" in evidencias[uid],
                any(origem != "mencao" for origem in evidencias[uid]),
                len(evidencias[uid]), uid,
            ), reverse=True)
        else:
            em_ordem = uids if ordem == "antigas" else uids[::-1]
        fatia = em_ordem[(pagina - 1) * por_pagina : pagina * por_pagina]
        out.update(_resumo(conn, uids, resumo_max))
        out["mensagens"] = _fetch_lista(
            conn, fatia, gmail=gmail, address=address, pasta=pasta,
            previa_bytes_max=previa_bytes_max, previa_total_bytes=previa_total_bytes,
            previa_chars=previa_chars, termos=termos_do_topico(busca),
        )
        if len(diagnostico) > 1:
            for mensagem in out["mensagens"]:
                uid = int(mensagem["id"].rsplit(":", 1)[-1])
                mensagem["correspondencias"] = list(dict.fromkeys(evidencias[uid]))
        return out
    finally:
        _logout(conn)


async def search_mailbox(
    *, host: str, port: int, address: str, password: str, busca: Busca,
    pagina: int = 1, por_pagina: int = 20, ordem: str = "", resumo_max: int = 20000,
    previa_bytes_max: int = 262144, previa_total_bytes: int = 4_000_000, previa_chars: int = 300,
    consultas_max: int = 5, expansao_tempo_s: float = 25,
) -> dict[str, Any]:
    """Procura na caixa inteira (Gmail: todas as pastas menos lixeira e spam), sem marcar nada."""
    return await asyncio.to_thread(
        _search_sync, host=host, port=port, address=address, password=password, busca=busca,
        pagina=pagina, por_pagina=por_pagina, ordem=ordem, resumo_max=resumo_max,
        previa_bytes_max=previa_bytes_max, previa_total_bytes=previa_total_bytes,
        previa_chars=previa_chars, consultas_max=consultas_max, expansao_tempo_s=expansao_tempo_s,
    )


def _search_recent(conn: imaplib.IMAP4_SSL, since: datetime, unread_only: bool) -> list[bytes]:
    """UIDs das mensagens a partir de ``since``.

    O SEARCH do IMAP tem granularidade de DIA (``SINCE 25-Aug-2026``), então o
    corte fino por minutos é feito depois, no header Date de cada mensagem.

    **O dia pedido ao servidor é um ANTES do de ``since``.** O ``SINCE`` compara
    com a data que o SERVIDOR dá à mensagem, no fuso DELE, e ``since`` está em UTC.
    Sessão 19b47475 (14/11, 23:24 BRT = 02:24 UTC de 15/11): a busca de 30 min
    virou ``SINCE 15-Nov`` e o Gmail, que datou a mensagem das 23:23 em 14/11,
    devolveu zero — duas vezes, com o email lá. As janelas de 24 h e 7 dias
    acharam a mesma mensagem. Toda noite, da meia-noite UTC (21h em Brasília) até
    a virada do dia no fuso do servidor, uma janela curta ficava cega. Um dia a
    mais custa no máximo ``MAX_FETCH`` mensagens a mais lidas, e o corte pelo
    header descarta todas.
    """
    dia = since - timedelta(days=1)
    criteria = [f'SINCE "{dia.strftime("%d-%b-%Y")}"']
    if unread_only:
        criteria.append("UNSEEN")
    typ, data = conn.uid("SEARCH", None, *criteria)  # type: ignore[arg-type]
    if typ != "OK":
        raise MailboxError(f"busca IMAP falhou: {typ}")
    return (data[0] or b"").split()


def _fetch_summaries(
    conn: imaplib.IMAP4_SSL, uids: list[bytes], *, since: datetime | None, limit: int | None,
    watch: bool = False,
) -> list[MailSummary]:
    out: list[MailSummary] = []
    for uid in reversed(uids if watch else uids[-MAX_FETCH:]):  # mais novas primeiro
        if limit is not None and len(out) >= limit:
            break
        fields = "(FLAGS INTERNALDATE BODY.PEEK[])" if watch else "(FLAGS BODY.PEEK[])"
        typ, data = conn.uid("FETCH", uid, fields)
        if watch and typ != "OK":
            raise MailboxError(f"leitura IMAP falhou: {typ}")
        if typ != "OK" or not data or not isinstance(data[0], tuple):
            continue
        metadata = data[0][0] or b""
        flags_blob = metadata.decode("utf-8", errors="replace")
        msg = email.message_from_bytes(data[0][1])
        when = _internaldate(metadata) if watch else None
        if when is None:
            try:
                when = parsedate_to_datetime(msg.get("Date"))
            except Exception:  # noqa: BLE001 — data ausente ou inválida
                pass
        if when is not None:
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            if since is not None and when < since:
                continue
        body = _body_text(msg)
        out.append(
            MailSummary(
                uid=uid.decode(),
                subject=_decode(msg.get("Subject")) or "(sem assunto)",
                sender=_decode(msg.get("From")),
                date=_local_time(when) if when else "",
                snippet=body[:MAX_BODY_CHARS if watch else SNIPPET_CHARS],
                unread="\\Seen" not in flags_blob,
                attachments=tuple(a["nome"] for a in _attachments_summary(msg)),
                automatic=envio_automatico(msg),
                reference_headers=(_reference_headers(msg) or None) if watch else None,
            )
        )
    return out


def _logout(conn: imaplib.IMAP4_SSL) -> None:
    try:
        conn.logout()
    except Exception:  # noqa: BLE001
        pass


def _inbox_sync(
    *, host: str, port: int, address: str, password: str,
    minutes: int, limit: int, unread_only: bool, folder: str,
) -> list[dict[str, Any]]:
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    conn = _connect(host=host, port=port, address=address, password=password)
    try:
        _select(conn, folder)
        uids = _search_recent(conn, since, unread_only)
        return [m.to_dict() for m in _fetch_summaries(conn, uids, since=since, limit=limit)]
    finally:
        _logout(conn)


def _watch_inbox_sync(
    *, host: str, port: int, address: str, password: str,
    minutes: int | None, limit: int | None, unread_only: bool,
    known_epoch: str | None, known_uids: frozenset[str],
    baseline: bool = False,
) -> tuple[str, list[dict[str, Any]]]:
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes) if minutes is not None else None
    conn = _connect(host=host, port=port, address=address, password=password)
    try:
        _select(conn, "INBOX")
        epoch = _uidvalidity(conn)
        if since is None:
            typ, data = conn.uid("SEARCH", None, "UNSEEN" if unread_only else "ALL")
            if typ != "OK":
                raise MailboxError(f"busca IMAP falhou: {typ}")
            uids = (data[0] or b"").split()
        else:
            uids = _search_recent(conn, since, unread_only)
        if epoch == known_epoch:
            uids = [uid for uid in uids if uid.decode() not in known_uids]
        if since is not None:
            uids = _watch_window(conn, uids, since)
            if baseline or epoch != known_epoch:
                return epoch, [{"id": uid.decode()} for uid in reversed(uids)]
            if limit is not None:
                uids = uids[:limit]
        summaries = _fetch_summaries(conn, uids, since=since, limit=limit, watch=True)
        return epoch, [message.to_dict() for message in summaries]
    finally:
        _logout(conn)


def _uidvalidity(conn: imaplib.IMAP4_SSL) -> str:
    _, values = conn.response("UIDVALIDITY")
    epoch = (values[0] or b"").decode() if values else ""
    if not epoch.isdecimal() or int(epoch) <= 0:
        raise MailboxError("a INBOX não informou UIDVALIDITY.")
    return epoch


def _watch_window(conn: imaplib.IMAP4_SSL, uids: list[bytes], since: datetime) -> list[bytes]:
    """Descarta pelo horário de chegada antes de baixar qualquer corpo."""
    recent = set()
    for offset in range(0, len(uids), 1000):
        page = [int(uid) for uid in uids[offset:offset + 1000]]
        typ, data = conn.uid("FETCH", _uid_set(page), "(UID INTERNALDATE)")
        if typ != "OK":
            raise MailboxError(f"leitura da janela IMAP falhou: {typ}")
        for item in _parse_fetch(data):
            meta = item["meta"]
            when = _internaldate(meta)
            uid = _meta_int(meta, _UID)
            if uid is not None and (when is None or when >= since):
                recent.add(str(uid).encode())
    return [uid for uid in uids if uid in recent]


def _message_sync(
    *, host: str, port: int, address: str, password: str, uid: str, folder: str,
    expected_epoch: str | None = None,
) -> dict[str, Any] | None:
    conn = _connect(host=host, port=port, address=address, password=password)
    try:
        _select(conn, folder)
        if expected_epoch is not None and _uidvalidity(conn) != expected_epoch:
            raise MailboxError("a identidade da INBOX mudou desde que o e-mail foi visto.")
        typ, data = conn.uid("FETCH", uid.encode(), "(BODY.PEEK[])")
        if typ != "OK" or not data or not isinstance(data[0], tuple):
            return None
        msg = email.message_from_bytes(data[0][1])
        body = _body_text(msg)
        return {
            "id": uid,
            "de": _decode(msg.get("From")),
            "para": _decode(msg.get("To")),
            "assunto": _decode(msg.get("Subject")) or "(sem assunto)",
            "quando": _decode(msg.get("Date")),
            "texto": body[:MAX_BODY_CHARS],
            "truncado": len(body) > MAX_BODY_CHARS,
            "anexos": _attachments_summary(msg),
            "reference_headers": _reference_headers(msg),
        }
    finally:
        _logout(conn)


def _fetch_reference_headers(conn: Any, uids: str) -> list[dict[str, Any]]:
    fields = " ".join(("FROM", "SUBJECT", *_REFERENCE_HEADERS))
    typ, data = conn.uid("FETCH", uids, f"(INTERNALDATE BODY.PEEK[HEADER.FIELDS ({fields})])")
    if typ != "OK":
        raise MailboxError("o servidor recusou a leitura dos cabeçalhos de consulta")
    refs = []
    for row in data or ():
        if isinstance(row, tuple):
            msg = email.message_from_bytes(row[1])
            received_at = _internaldate(row[0])
            refs.append({"sender": _decode(msg.get("From")), "subject": _decode(msg.get("Subject")),
                         "headers": _reference_headers(msg), "received_at": (
                             received_at.astimezone(timezone.utc).replace(tzinfo=None) if received_at else None
                         )})
    return refs


def _recover_reference_headers(
    *, host: str, port: int, address: str, password: str,
    anchor: dict[str, Any], anchor_at: datetime, subjects: set[str], since: datetime, limit: int,
) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    sender = sender_address(anchor)
    if not sender or not sender.isascii():
        return anchor, {}
    conn = _connect(host=host, port=port, address=address, password=password)
    try:
        if not anchor.get("headers"):
            folder, uid = split_id(anchor.get("uid"))
            if uid.isascii() and uid.isdecimal():
                _select(conn, folder)
                refs = _fetch_reference_headers(conn, uid)
                if len(refs) == 1:
                    ref = refs[0]
                    if (ref["received_at"] and ref["received_at"] <= anchor_at
                            and sender_address(ref) == sender and subject_key(ref) == subject_key(anchor)):
                        anchor = {**anchor, "headers": ref["headers"]}
        if not subjects or not anchor.get("headers"):
            return anchor, {}

        # O aviso veio da INBOX. Quando o servidor anuncia \\All, inclui o e-mail já arquivado.
        all_mail = _all_mail_folder(conn)
        _select(conn, PASTA_TODOS if all_mail else "INBOX", all_mail=all_mail)
        day = (since - timedelta(days=1)).strftime("%d-%b-%Y")
        uids = _search_uids(conn, "", ["SINCE", _quote_mailbox(day), "FROM", _quote_mailbox(sender)], gmail=False)
        if not uids or len(uids) > limit:
            return anchor, {}
        refs = _fetch_reference_headers(conn, ",".join(str(uid) for uid in sorted(uids)))
        matched: dict[str, list[dict[str, Any]]] = {}
        for ref in refs:
            key = subject_key(ref)
            if key in subjects and ref["received_at"] and sender_address(ref) == sender:
                matched.setdefault(key, []).append(ref)
        return anchor, matched
    finally:
        _logout(conn)


async def recover_reference_headers(**kwargs: Any) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    return await asyncio.to_thread(_recover_reference_headers, **kwargs)


def _attachment_sync(
    *, host: str, port: int, address: str, password: str, uid: str, index: int, folder: str,
    expected_epoch: str | None = None,
) -> dict[str, Any] | None:
    """O anexo ``index`` (1 = primeiro, a mesma ordem de ``anexos``) em bytes.

    ``None`` quando a mensagem não existe; ``{"anexos": [...]}`` sem ``dados``
    quando o índice não casa — quem chama mostra os que existem.
    """
    conn = _connect(host=host, port=port, address=address, password=password)
    try:
        _select(conn, folder)
        if expected_epoch is not None and _uidvalidity(conn) != expected_epoch:
            raise MailboxError("a identidade da INBOX mudou desde que o e-mail foi visto.")
        typ, data = conn.uid("FETCH", uid.encode(), "(BODY.PEEK[])")
        if typ != "OK" or not data or not isinstance(data[0], tuple):
            return None
        msg = email.message_from_bytes(data[0][1])
        parts = _attachment_parts(msg)
        base = {
            "de": _decode(msg.get("From")),
            "assunto": _decode(msg.get("Subject")) or "(sem assunto)",
            "anexos": _attachments_summary(msg),
        }
        if not 1 <= index <= len(parts):
            return base
        part = parts[index - 1]
        return {
            **base,
            "nome": _attachment_name(part, index),
            "tipo": part.get_content_type(),
            "dados": part.get_payload(decode=True) or b"",
        }
    finally:
        _logout(conn)


async def list_inbox(
    *, host: str, port: int, address: str, password: str,
    minutes: int = 60, limit: int = 10, unread_only: bool = False, folder: str = "INBOX",
) -> list[dict[str, Any]]:
    """Mensagens recentes (mais novas primeiro), sem marcar nada como lido."""
    return await asyncio.to_thread(
        _inbox_sync, host=host, port=port, address=address, password=password,
        minutes=minutes, limit=limit, unread_only=unread_only, folder=folder,
    )


async def list_watch_inbox(
    *, host: str, port: int, address: str, password: str,
    minutes: int | None = None, limit: int | None = None, unread_only: bool = False,
    known_epoch: str | None = None, known_uids: frozenset[str] = frozenset(),
    baseline: bool = False,
) -> tuple[str, list[dict[str, Any]]]:
    """INBOX somente leitura com UIDVALIDITY e sem o teto interativo de 25 e-mails."""
    return await asyncio.to_thread(
        _watch_inbox_sync, host=host, port=port, address=address, password=password,
        minutes=minutes, limit=limit, unread_only=unread_only,
        known_epoch=known_epoch, known_uids=known_uids,
        baseline=baseline,
    )


async def get_message(
    *, host: str, port: int, address: str, password: str, uid: str, folder: str = "INBOX",
    expected_epoch: str | None = None,
) -> dict[str, Any] | None:
    """Uma mensagem inteira (texto + lista de anexos), pelo id de :func:`list_inbox`."""
    return await asyncio.to_thread(
        _message_sync, host=host, port=port, address=address,
        password=password, uid=uid, folder=folder, expected_epoch=expected_epoch,
    )


async def get_attachment(
    *, host: str, port: int, address: str, password: str, uid: str, index: int,
    folder: str = "INBOX", expected_epoch: str | None = None,
) -> dict[str, Any] | None:
    """Os bytes de UM anexo — ver :func:`_attachment_sync`."""
    return await asyncio.to_thread(
        _attachment_sync, host=host, port=port, address=address,
        password=password, uid=uid, index=index, folder=folder, expected_epoch=expected_epoch,
    )


# ----------------------------------------------------------------------
# Envio (SMTP)
# ----------------------------------------------------------------------


def smtp_from_imap(imap_host: str) -> str:
    """Deriva o servidor SMTP do IMAP quando ninguém cadastrou o SMTP.

    Praticamente todo provedor usa o mesmo domínio trocando o prefixo
    (``imap.gmail.com`` → ``smtp.gmail.com``). Derivar evita obrigar o usuário a
    reabrir o cofre e preencher um campo que ele já preencheu de outro jeito —
    e o campo ``smtp_host`` continua existindo para quem foge do padrão.
    """
    host = (imap_host or "").strip().lower()
    if host.startswith("imap."):
        return "smtp." + host[len("imap.") :]
    if host.startswith("mail."):
        return host
    return f"smtp.{host}" if host and not host.startswith("smtp.") else host


def normalize_recipients(raw: Any) -> list[str]:
    """Aceita string ("a@x, b@y") ou lista e devolve endereços validados.

    Levanta ``MailboxError`` com o endereço problemático em vez de silenciosamente
    descartar: um destinatário perdido no meio de uma lista é o tipo de falha que
    ninguém percebe até o email não chegar.
    """
    if isinstance(raw, str):
        partes = [p for p in re.split(r"[,;]", raw)]
    elif isinstance(raw, (list, tuple)):
        partes = [str(p) for p in raw]
    else:
        partes = []
    out: list[str] = []
    for parte in partes:
        addr = parte.strip().strip("<>").strip()
        if not addr:
            continue
        if not _ADDR.match(addr):
            raise MailboxError(f"destinatário inválido: {addr!r}")
        if addr not in out:
            out.append(addr)
    if not out:
        raise MailboxError("faltou o destinatário ('para').")
    if len(out) > MAX_RECIPIENTS:
        raise MailboxError(
            f"máximo de {MAX_RECIPIENTS} destinatários por envio (vieram {len(out)})."
        )
    return out


def _smtp_connect(*, host: str, port: int, address: str, password: str) -> smtplib.SMTP:
    """Conecta e autentica. 465 = SSL direto; qualquer outra porta = STARTTLS.

    Sem TLS não há envio: a senha de app iria em claro pela rede.
    """
    try:
        if port == 465:
            conn: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=CONNECT_TIMEOUT_S)
        else:
            conn = smtplib.SMTP(host, port, timeout=CONNECT_TIMEOUT_S)
            conn.ehlo()
            conn.starttls()
            conn.ehlo()
    except Exception as exc:  # noqa: BLE001
        raise MailboxError(f"não consegui falar com {host}:{port} — {exc}") from exc
    try:
        conn.login(address, password)
    except smtplib.SMTPAuthenticationError as exc:
        try:
            conn.quit()
        except Exception:  # noqa: BLE001
            pass
        # Mesma armadilha do IMAP: senha da conta no lugar da senha de app.
        raise MailboxError(
            f"login SMTP recusado para {address}. Se for Gmail, o segredo tem que ser "
            "uma SENHA DE APP (Conta Google → Segurança → Senhas de app), não a senha "
            f"da conta. Detalhe: {exc}"
        ) from exc
    return conn


def _send_sync(
    *, host: str, port: int, address: str, password: str,
    to: list[str], subject: str, body: str, display_name: str | None,
) -> dict[str, Any]:
    msg = EmailMessage()
    msg["From"] = formataddr((display_name or "Neo", address))
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    msg.set_content(body)

    conn = _smtp_connect(host=host, port=port, address=address, password=password)
    try:
        recusados = conn.send_message(msg)
    except smtplib.SMTPException as exc:
        raise MailboxError(f"o servidor recusou o envio: {exc}") from exc
    finally:
        try:
            conn.quit()
        except Exception:  # noqa: BLE001
            pass

    entregues = [a for a in to if a not in (recusados or {})]
    # Log de auditoria: envio é a única operação DE SAÍDA do Neo. Assunto e
    # destinatário no log, corpo nunca.
    logger.info(
        "[email] enviado de=%s para=%s assunto=%r recusados=%s",
        address, ",".join(entregues), subject[:80], sorted(recusados or {}),
    )
    return {
        "enviado": bool(entregues),
        "para": entregues,
        "recusados": sorted(recusados or {}),
        "assunto": subject,
        "message_id": msg["Message-ID"],
    }


async def send_message(
    *, host: str, port: int, address: str, password: str,
    to: list[str], subject: str, body: str, display_name: str | None = None,
) -> dict[str, Any]:
    """Envia um email de texto simples EM NOME DO NEO (``From`` = ``address``)."""
    return await asyncio.to_thread(
        _send_sync, host=host, port=port, address=address, password=password,
        to=to, subject=subject, body=body, display_name=display_name,
    )
