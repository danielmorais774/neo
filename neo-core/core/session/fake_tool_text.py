"""Tool do caderno escrita como TEXTO (``[[wm_write]] … [[/wm_write]]``): sai do texto.

O defeito (sessão 260211a5, conversa da tarefa Portwatch, 25/11): o modelo não
chamou a tool ``wm_write``, escreveu um bloco que se parece com ela no fim da
resposta e disse que tinha anotado. Nada foi gravado, o bloco chegou ao Daniel e
ficou salvo na conversa. No turno seguinte, as respostas antigas com o bloco
viraram exemplo, e o modelo repetiu o formato em vez de chamar a tool.

O filtro nasceu no runner da agenda (``core.scheduler.memory.extract_state``,
D2) e só valia ali. Agora mora aqui e roda nos mesmos três lugares da nota
técnica (``core.session.tool_note``): na saída (``AIServiceResponse``), no banco
(``add_message``) e na leitura do histórico (que cura as mensagens já salvas).

Formas que saem, todas vistas em produção:

- o bloco inteiro: ``[[wm_write]]\\nnote: …\\ncontent: |\\n  …\\n[[/wm_write]]``;
- a forma de uma linha: ``[[wm_write note="…" text="…"]]``;
- o bloco aberto e nunca fechado (resposta cortada): do ``[[wm_write]]`` sozinho
  na linha até o fim, ou até um ``[[STATE]]`` que venha depois (o estado da
  agenda não pode ir junto);
- o bloco sem abertura, que o filtro antigo deixou nas mensagens salvas: o corpo
  (``note: …``) até o ``[[/wm_write]]`` solto;
- o fechamento solto.

Só ``wm_*``: são as tools que o modelo imitou. Apagar é sintoma, não correção
— a nota não é gravada. Por isso o log conta quantas saíram.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

#: O bloco inteiro, com os argumentos dentro. Sai junto o espaço em branco antes.
_BLOCK_RE = re.compile(
    r"[ \t]*\[\[\s*(wm_\w+)\b[^\]]*\]\].*?\[\[\s*/\s*\1\s*\]\]", re.IGNORECASE | re.DOTALL,
)
#: O bloco aberto e nunca fechado: do ``[[wm_x]]`` sozinho na linha até o ``[[STATE]]``
#: seguinte, ou até o fim.
_OPEN_RE = re.compile(
    r"(?m)^[ \t]*\[\[\s*wm_\w+\s*\]\][ \t]*\n(?s:.*?)(?=\[\[\s*STATE\s*\]\]|\Z)", re.IGNORECASE,
)
#: O bloco sem abertura: o corpo começa na linha ``note:`` e vai até o fechamento solto.
_HEADLESS_RE = re.compile(
    r"(?m)^[ \t]*note:[ \t]*\S[^\n]*\n(?s:.*?)\[\[\s*/\s*wm_\w+\s*\]\]", re.IGNORECASE,
)
#: A forma de uma linha (com ou sem argumentos) e o fechamento solto.
_TAG_RE = re.compile(r"\[\[\s*/?\s*wm_\w+\b[^\]]*\]\]", re.IGNORECASE | re.DOTALL)
#: Para não deixar buraco de linhas em branco onde o bloco estava.
_BLANK_RUN_RE = re.compile(r"\n{3,}")


def strip_fake_tool_text(text: str | None, *, keep_if_empty: bool = True) -> tuple[str | None, int]:
    """Tira de ``text`` as tools ``wm_*`` escritas como texto; devolve (texto, quantas saíram).

    Se o texto for SÓ a tool falsa, devolve o texto intacto: no chat, resposta
    vazia derruba o final do turno, e isso é pior que o vazamento (mesma regra
    da nota técnica). A agenda passa ``keep_if_empty=False``: lá o texto vazio
    tem tratamento próprio (``[[NO_CHANGE]]`` → "Sem mudanças.").
    """
    if not text or "wm_" not in text.lower():
        return text, 0
    out, n = _BLOCK_RE.subn("", text)
    out, k = _OPEN_RE.subn("", out)
    n += k
    out, k = _HEADLESS_RE.subn("", out)
    n += k
    out, k = _TAG_RE.subn("", out)
    n += k
    if not n:
        return text, 0
    out = _BLANK_RUN_RE.sub("\n\n", out).strip()
    if not out and keep_if_empty:
        logger.warning("[FAKE-TOOL] resposta é só a tool escrita como texto — mantida (%d chars)", len(text))
        return text, 0
    return out, n


def strip_fake_tool_text_logged(text: str | None, *, where: str) -> str | None:
    """``strip_fake_tool_text`` com aviso no log quando algo sai (para medir a taxa)."""
    out, n = strip_fake_tool_text(text)
    if n:
        logger.warning(
            "[FAKE-TOOL] %d tool(s) wm_* escrita(s) como texto apagada(s) (%s) — cortados %d chars",
            n, where, len(text or "") - len(out or ""),
        )
    return out
