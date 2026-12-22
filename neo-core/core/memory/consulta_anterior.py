"""Referências a consultas feitas na sessão, verificadas no histórico persistido."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text

from core.authority.turn import canonical_url
from core.channels import CHANNEL_SERVICE
from core.email_watch.reference import list_or_thread, same_email_series, sender_address
from core.memory.recall_triggers import normalize_for_match
from shared.ajustes import IndiceDeContexto


_OUTRAS_CONVERSAS = re.compile(r"\b(outras? conversas?|arquivo de conversas)\b")
_AVISOS = re.compile(r"\b(vigia|avisou|notific\w+)\b")
_CONJUNTA = re.compile(r"\b(olhamos|vimos|checamos|conferimos|consultamos|verificamos|"
                       r"(?:a gente|nos) (?:olhou|viu|checou|conferiu|consultou|verificou))\b")
_ANTES = re.compile(r"\b(antes|anterior|penultim\w+|precedente)\b")
_ATUALIZAR = re.compile(r"\b(?:olha|ve|veja|confere|verifica|consulta|checa|busca|procura)\b"
                        r"[^.!?]*\b(?:de novo|novamente|outra vez)\b|"
                        r"\b(?:tem|teve|saiu|ha|alguma|algum) (?:mais |alguma |algum |a )?(?:novidades?|atualizacao|versao nova)\b")
_CONTESTAR = re.compile(r"^(?:(?:mas|e|voce|vc)\s+)*(?:(?:tem|tens) certeza|certeza mesmo|confirma(?: isso)?)[?!. ]*$")
_AUTO = frozenset({"agent_job", "agent_job_ao_vivo", "schedule", "bot_step"})
FONTES_ATUAIS = frozenset({"email_message", "email_buscar", "email_inbox", "web_fetch", "web_search", "web_pesquisa",
                          "web_extract", "browser_local_task", "browser_server_task"})
_FONTES = FONTES_ATUAIS | {"file_read", "buscar_arquivos"}
_PAGINA_WEB = re.compile(r'<web_content url="(https?://[^"\s]+)">')
_URL_DO_ACERTO = re.compile(r'''["']url["']:\s*["'](https?://[^"'\s]+)["']''')
_URL_CITADA = re.compile(r'''https?://[^\s<>"'\[\])]+''')
VERSION = re.compile(r"(?<![\w.])v?\d+(?:\.\d+)+(?:[-+][a-z0-9]+(?:[.+-][a-z0-9]+)*)?(?!\w|\.\d)", re.I)
_TERMOS_DE_VERSAO = frozenset({"github", "release", "releases", "versao", "version", "update", "latest", "tag",
                              "released", "nova", "novo", "publicada", "publicado", "notificacao", "atualizacao",
                              "novidade", "novidades", "ultima", "ultimo", "anterior", "pergunta", "consulta",
                              "olha", "confere", "novamente", "de", "do", "da", "to", "for", "in", "the"})
_PALAVRAS_DA_PERGUNTA_DE_VERSAO = frozenset({
    "a", "o", "e", "foi", "era", "qual", "que", "ultima", "ultimo", "anterior", "antes", "penultima", "penultimo",
    "versao", "release", "tag", "de", "da", "do", "no", "na", "chat", "conversa", "juntos", "mesmo",
})


def modo_consulta(pedido: str) -> str | None:
    normalized = normalize_for_match(pedido)
    if _OUTRAS_CONVERSAS.search(normalized):
        return "arquivo"
    if _CONTESTAR.fullmatch(normalized):
        return "contestar"
    if _CONJUNTA.search(normalized) and re.search(r"[?]|\b(qual|quais|quando|que|ultima|ultimo)\b", normalized):
        return "anterior" if _ANTES.search(normalized) else "ultima"
    if _AVISOS.search(normalized) and (
        _ANTES.search(normalized) or re.search(r"\b(qual|quais|quando|historico)\b", normalized)
    ):
        return "arquivo"
    if _ATUALIZAR.search(normalized):
        return "atualizar"
    return None


@dataclass(frozen=True)
class Fala:
    id: UUID
    role: str
    content: str
    created_at: datetime
    metadata: dict[str, Any]

    @property
    def leituras(self) -> list[dict[str, Any]]:
        if self.metadata.get("consulta_anterior"):
            return []
        return [step for step in self.metadata.get("tool_trace") or ()
                if isinstance(step, dict) and step.get("ok") and step.get("tool") in _FONTES]


@dataclass
class ConsultaAnterior:
    modo: str
    pergunta: str
    sessao: UUID
    limite: datetime
    referencia: UUID | None = None
    ancora: Fala | None = None
    trecho: str = ""
    email: dict[str, Any] | None = None
    contestado: str = ""
    acompanhamento: str = ""
    resumo_acompanhamento: str = ""
    aviso_da_versao_contestada: str = ""
    avisos: list[UUID] = field(default_factory=list)
    alternativas: tuple[str, ...] = ()
    pergunta_id: UUID | None = None
    tipo_pergunta: str | None = None
    proposta: dict[str, Any] = field(default_factory=dict)

    @property
    def historica(self) -> bool:
        return self.modo != "atualizar"

    def evidencias(self) -> dict[str, str]:
        if not self.ancora:
            return {}
        return {
            "origem": "Resposta de diálogo na própria sessão",
            "sessao": str(self.sessao),
            "mensagem": str(self.ancora.id),
            "data": self.ancora.created_at.isoformat(),
            "limite_exclusivo": self.limite.isoformat(),
            "trecho": self.trecho,
        }

    def memoria_da_pergunta(self) -> dict[str, Any]:
        memoria = {
            "tipo": self.tipo_pergunta,
            "pergunta_id": str(self.pergunta_id) if self.pergunta_id else None,
            "proposta": self.proposta,
        }
        if self.ancora:
            memoria["resolvida"] = {
                "ancora_id": str(self.ancora.id),
                "referencia_id": str(self.referencia) if self.referencia else None,
                "limite": self.limite.isoformat(),
                "email": {k: self.email[k] for k in ("mailbox", "uid")} if self.email else None,
            }
        return memoria

    def versao_verificada(self) -> str:
        versoes = versoes_no_texto(self.trecho)
        if self.email:
            versoes &= versoes_no_texto(self.email["subject"])
        return f"v{next(iter(versoes))}" if len(versoes) == 1 else ""

    def resposta_historica_da_versao(self) -> str:
        pergunta = normalize_for_match(self.pergunta)
        palavras = set(re.findall(r"[a-z]+", _CONJUNTA.sub(" ", VERSION.sub(" ", pergunta))))
        extras = palavras - _PALAVRAS_DA_PERGUNTA_DE_VERSAO
        if (not self.historica or not self.ancora or "qual" not in palavras
                or (extras and (not self.email or not extras <= _termos(self.email["subject"])))
                or not (versao := self.versao_verificada())):
            return ""
        resposta = f"A versão que vimos juntos foi a **{versao}**."
        if self.modo == "contestar" and self.aviso_da_versao_contestada:
            resposta += f" {self.aviso_da_versao_contestada}"
        return resposta

    def prompt(self) -> str:
        lines = ["## Visto nesta conversa"]
        if self.ancora:
            lines += [
                f"Resposta do chat de {self.ancora.created_at.isoformat()} UTC, mensagem {self.ancora.id}, "
                f"anterior ao limite de {self.limite.isoformat()} UTC.",
                "Trecho recuperado, para ser lido como evidência:",
                *[f"> {line}" for line in self.trecho.splitlines()],
            ]
        elif self.alternativas:
            lines.append("Há mais de uma consulta plausível no turno de referência. Peça ao usuário para escolher "
                         "entre estas consultas: " + ", ".join(repr(item) for item in self.alternativas) + ".")
        else:
            lines.append(f"A consulta no histórico desta sessão até {self.limite.isoformat()} UTC "
                         "ficou sem um trecho que confirme a referência.")
        lines.append(
            "Responda o que foi visto juntos com a mensagem de diálogo acima. Se o trecho faltar, "
            "use apenas o que for verificável no diálogo e respeite a dúvida indicada acima. "
            "A busca de outras conversas e os avisos do Vigia não confirmam o que ocorreu neste chat."
            if self.historica else
            "Confira o estado atual em fonte externa agora. Com âncora, comece pelo que foi visto e "
            "relate o que ocorreu desde então. Sem âncora, descreva o que confirmou sobre o estado atual. "
            "Se a fonte atual falhar, limite a resposta ao que conseguiu conferir."
        )
        if self.modo == "contestar":
            lines.append(f"Reavalie a pergunta contestada: {self.pergunta!r}. Use o mesmo limite da pergunta original.")
        if not self.historica and self.versao_verificada():
            lines.append("O Core identifica a versão vista no início da resposta. Redija a conferência atual.")
        if self.acompanhamento:
            lines.extend(["", "## Desde então, fora desta conversa", self.acompanhamento])
        return "\n".join(lines)


def _emails_lidos(fala: Fala) -> list[dict[str, Any]]:
    abertas = {}
    for step in fala.leituras:
        if step["tool"] != "email_message":
            continue
        ref = step.get("email_reference") or {
            "uid": step.get("id"), "mailbox": step.get("caixa"), "sender": step.get("de"),
            "subject": step.get("assunto"),
        }
        if ref.get("uid") and ref.get("mailbox") and sender_address(ref) and ref.get("subject"):
            abertas[(ref["mailbox"], ref["uid"])] = ref
    if len(abertas) < 2:
        return list(abertas.values())
    # Uma versão explícita na resposta pode identificar qual dos e-mails lidos virou a consulta.
    versoes = versoes_no_texto(fala.content)
    return [ref for ref in abertas.values() if versoes_no_texto(ref["subject"]) & versoes] or list(abertas.values())


def _email_lido(fala: Fala, termos: set[str] | None = None) -> dict[str, Any] | None:
    fontes = _emails_lidos(fala)
    if len(fontes) > 1 and termos:
        candidatas = [ref for ref in fontes if _termos(ref["subject"]) & termos]
        if len(candidatas) == 1:
            return candidatas[0]
    return fontes[0] if len(fontes) == 1 else None


def _paginas_da_consulta(fala: Fala) -> set[str]:
    abertas = {
        canonical_url(pagina[1])
        for passo in fala.leituras
        if passo["tool"] in {"web_fetch", "web_extract"}
        and (pagina := _PAGINA_WEB.search(str(passo.get("summary") or "")))
    }
    # Uma fonte citada e devolvida pela busca também identifica o assunto da
    # consulta. Isso não transforma o recorte da busca em conteúdo da página.
    citadas = {canonical_url(url) for url in _URL_CITADA.findall(fala.content)}
    acertos = {
        canonical_url(url)
        for passo in fala.leituras
        if passo["tool"] in {"web_search", "web_pesquisa"}
        for url in _URL_DO_ACERTO.findall(str(passo.get("summary") or ""))
    }
    return abertas | (citadas & acertos)


def versoes_no_texto(value: str) -> set[str]:
    return {v.casefold().removeprefix("v") for v in VERSION.findall(value)}


def _termos(value: str) -> set[str]:
    sem_versoes = VERSION.sub(" ", normalize_for_match(value))
    return set(re.findall(r"[a-z][a-z0-9_-]+", sem_versoes)) - _TERMOS_DE_VERSAO


def _mesma_consulta(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if sender_address(a) != sender_address(b):
        return False
    if list_or_thread(a)[0] and list_or_thread(b)[0]:
        return same_email_series(a, b)
    # As consultas antigas registravam o assunto. O assunto pode ligar dois turnos
    # do chat, mas os avisos são filtrados pelos cabeçalhos independentemente.
    termos_a, termos_b = _termos(a["subject"]), _termos(b["subject"])
    return same_email_series(a, b) or bool(termos_a and termos_a == termos_b)


def _fala_do_dialogo(falas: list[Fala], id_: Any, antes: datetime) -> Fala | None:
    return next((fala for fala in falas if str(fala.id) == id_ and fala.role == "assistant"
                 and fala.created_at < antes and not fala.metadata.get("consulta_anterior")), None)


def _proposta_validada(falas: list[Fala], proposta: dict[str, Any], campo: str, antes: datetime) -> tuple[Fala, str] | None:
    trecho = proposta.get(f"{campo}_trecho")
    if not isinstance(trecho, str) or (len(trecho.split()) < 2 and not VERSION.fullmatch(trecho.strip())):
        return None
    fala = _fala_do_dialogo(falas, proposta.get(f"{campo}_id"), antes)
    return (fala, trecho) if fala and trecho in fala.content else None


def _fala_e_trecho(fala: Fala, email: dict[str, Any] | None, teto: int) -> str:
    # O histórico curto pode ter cortado justamente a versão. O trecho sai do registro original.
    versoes = VERSION.findall(email["subject"]) if email else []
    pos = next((i for v in versoes if (i := fala.content.casefold().find(v.casefold())) >= 0), 0)
    if pos <= teto // 2:
        return fala.content[:teto].strip()
    inicio = max(fala.content.rfind("\n", 0, pos) + 1, pos - teto // 2)
    return fala.content[inicio:inicio + teto].strip()


async def _dialogo(db: Any, dono: UUID, sessao: UUID, turno: UUID, limite: int) -> tuple[datetime, list[Fala]] | None:
    async with db.get_session() as conn:
        rows = (await conn.execute(text("""
            WITH atual AS (
                SELECT cm.id, cm.created_at, cs.service
                FROM conversation_message cm JOIN conversation_session cs ON cs.id = cm.session_id
                WHERE cm.id = :turno AND cm.session_id = :sessao AND cs.user_id = :dono
                  AND COALESCE(cm.user_id, cs.user_id) = :dono AND cm.role = 'user'
                  AND (cs.session_metadata->>'deleted_at') IS NULL
            )
            SELECT atual.created_at AS corte, atual.service, m.id, m.role, m.content, m.created_at, m.msg_metadata
            FROM atual
            LEFT JOIN LATERAL (
                SELECT cm.id, cm.role, cm.content, cm.created_at, cm.msg_metadata
                FROM conversation_message cm
                WHERE cm.session_id = :sessao AND COALESCE(cm.user_id, :dono) = :dono
                  AND cm.created_at < atual.created_at AND cm.role IN ('user', 'assistant')
                  AND cm.tool_name IS NULL AND cm.tool_call_id IS NULL
                ORDER BY cm.created_at DESC, cm.id DESC LIMIT :limite
            ) m ON TRUE
            ORDER BY m.created_at DESC, m.id DESC
        """), {"turno": turno, "sessao": sessao, "dono": dono, "limite": limite})).mappings().all()
    if not rows:
        return None
    falas = []
    em_dialogo = False
    for row in reversed(rows):
        metadata = row["msg_metadata"] or {}
        if row["id"] is None:
            continue
        if row["role"] == "user":
            em_dialogo = metadata.get("source") not in _AUTO
        if not em_dialogo or metadata.get("source") in _AUTO:
            continue
        if row["role"] == "assistant" and row["service"] == CHANNEL_SERVICE and not metadata.get("tool_trace"):
            continue
        falas.append(Fala(row["id"], row["role"], row["content"], row["created_at"], metadata))
    return rows[0]["corte"], falas[::-1]


async def resolver_consulta(
    db: Any, dono: UUID, sessao: UUID, turno: UUID, pedido: str, cfg: IndiceDeContexto,
    *, proposta: dict[str, Any] | None = None, keywords: list[str] | None = None,
) -> ConsultaAnterior | None:
    proposta = proposta or {}
    modo = modo_consulta(pedido) or proposta.get("modo")
    if modo not in ("anterior", "ultima", "atualizar", "contestar"):
        return None
    consultado = await _dialogo(db, dono, sessao, turno, cfg.recall_consulta_mensagens)
    if consultado is None:
        return None
    corte, falas = consultado
    pergunta = pedido
    tipo = modo
    contestado = ""
    pergunta_id = turno
    resolvida = {}

    if modo == "contestar":
        anterior = next((f for f in falas if f.role == "user"), None)
        if anterior is None:
            return None
        resposta = next((f for f in falas if f.role == "assistant" and f.created_at > anterior.created_at), None)
        memoria = (resposta.metadata.get("consulta_anterior") or {}) if resposta else {}
        retomada = next((f for f in falas if str(f.id) == memoria.get("pergunta_id")
                         and f.role == "user" and f.created_at <= anterior.created_at), None)
        if retomada:
            anterior = retomada
            resolvida = memoria.get("resolvida") or {}
        tipo = modo_consulta(anterior.content) or memoria.get("tipo")
        if tipo not in ("anterior", "ultima"):
            return None
        pergunta, corte = anterior.content, anterior.created_at
        pergunta_id = anterior.id
        contestado = resposta.content if resposta else ""
        proposta = memoria.get("proposta") or {}

    confirmada = _proposta_validada(falas, proposta, "referencia", corte)
    indicada = _proposta_validada(falas, proposta, "ancora", corte)
    termos = _termos(" ".join(keywords or ())) | _termos(str(proposta.get("assunto") or ""))
    consultas = [(f, _email_lido(f, termos)) for f in falas if f.role == "assistant" and f.created_at < corte and f.leituras]
    consultas_do_assunto = [(f, ref) for f, ref in consultas if termos & _termos(ref["subject"] if ref else f.content)]
    referencia = None
    email_referencia = None
    if tipo == "anterior":
        referencia = _fala_do_dialogo(falas, resolvida.get("referencia_id"), corte)
        if referencia is None and confirmada:
            referencia, _ = confirmada
        if referencia is None and (consultas_do_assunto or consultas):
            referencia, _ = (consultas_do_assunto or consultas)[0]
        if referencia:
            email_referencia = _email_lido(referencia, termos)
            # O turno inteiro da conferência fica fora do recorte anterior.
            limite_turno = next((f.created_at for f in falas if f.role == "user"
                                 and f.created_at < referencia.created_at), referencia.created_at)
            corte = min(corte, limite_turno)
        else:
            indicada = None

    resultado = ConsultaAnterior(modo, pergunta, sessao, corte, referencia=referencia.id if referencia else None,
                                  contestado=contestado, pergunta_id=pergunta_id, tipo_pergunta=tipo, proposta=proposta)
    if resolvida.get("limite") == corte.isoformat():
        ancora_retomada = _fala_do_dialogo(falas, resolvida.get("ancora_id"), corte)
        if ancora_retomada:
            ref = resolvida.get("email")
            resultado.ancora = ancora_retomada
            if ref:
                resultado.email = next((email for email in _emails_lidos(ancora_retomada)
                                        if (email["mailbox"], email["uid"]) == (ref.get("mailbox"), ref.get("uid"))), None)
            resultado.trecho = (indicada[1] if indicada and indicada[0].id == ancora_retomada.id
                                else _fala_e_trecho(ancora_retomada, resultado.email, cfg.recall_consulta_trecho_chars))
            return resultado
    if indicada and indicada[0].created_at < corte:
        resultado.ancora, resultado.trecho = indicada
        resultado.email = _email_lido(resultado.ancora, _termos(resultado.trecho) | termos)
        return resultado

    candidatas = [(f, ref) for f, ref in consultas if f.created_at < corte]
    if referencia and not email_referencia and len(fontes := _emails_lidos(referencia)) > 1:
        resultado.alternativas = tuple(dict.fromkeys(ref["subject"] for ref in fontes))
        if len(resultado.alternativas) > 1:
            return resultado
    if email_referencia:
        candidatas = [(f, ref) for f, ref in candidatas if ref and _mesma_consulta(email_referencia, ref)]
    elif referencia and (paginas := _paginas_da_consulta(referencia)):
        por_pagina = [(f, ref) for f, ref in candidatas if paginas & _paginas_da_consulta(f)]
        candidatas = por_pagina or [(f, ref) for f, ref in candidatas if (f, ref) in consultas_do_assunto]
    elif (referencia is not None or proposta.get("assunto")) and termos:
        candidatas = [(f, ref) for f, ref in candidatas if (f, ref) in consultas_do_assunto]
    elif referencia is not None:
        # Sem um tópico verificável, não use a consulta de outro assunto.
        candidatas = []

    if tipo in ("ultima", "atualizar") and consultas_do_assunto:
        candidatas = consultas_do_assunto
    elif tipo == "atualizar" and (proposta.get("assunto") or termos & _termos(pedido)):
        candidatas = []

    if tipo == "atualizar" and not proposta and not re.search(
        r"\b(novidades?|atualizacao|versao nova)\b", normalize_for_match(pedido),
    ):
        # Um pedido elíptico também pode voltar ao arquivo local ou ao recall aberto no turno anterior.
        ultima_resposta = next((f for f in falas if f.role == "assistant"), None)
        if ultima_resposta:
            tools = {passo.get("tool") for passo in ultima_resposta.metadata.get("tool_trace") or ()
                     if isinstance(passo, dict) and passo.get("ok")}
            if tools & {"file_read", "buscar_arquivos"} or ("conversation_recall" in tools and not tools & FONTES_ATUAIS):
                return None
        candidatas = [(f, ref) for f, ref in candidatas if any(s["tool"] in FONTES_ATUAIS for s in f.leituras)]

    if candidatas:
        resultado.ancora, resultado.email = candidatas[0]
        resultado.trecho = _fala_e_trecho(resultado.ancora, resultado.email, cfg.recall_consulta_trecho_chars)
    return resultado
