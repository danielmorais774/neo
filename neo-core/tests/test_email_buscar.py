"""email_buscar: procurar na caixa inteira, no servidor.

O ``email_inbox`` só vê a INBOX dos últimos 14 dias, 25 por vez; estes testes cobrem a
busca por remetente, assunto, palavra e período em qualquer data.
"""

from __future__ import annotations

import email as _email
from datetime import date, datetime, timezone
from email.message import EmailMessage
from types import SimpleNamespace
from typing import Any

import pytest

from core.authority import risk
from core.mailbox import client
from core.mailbox import tools as mtools
from core.mailbox.client import Busca, gmail_query, imap_criteria
from core.mailbox.context import com_contexto
from core.mailbox.tools import EMAIL_TOOL_NAMES, MailboxToolExecutor
from core.session.session_manager import PersistentSessionManager, _render_tool_trace_note
from modules.desktop.ai_service import _email_identity_text, _summarize_tool_call
from shared import ToolCall


# ── tradução da busca ───────────────────────────────────────────────────────
def test_gmail_query_junta_remetentes_em_ou_e_o_ate_inclui_o_dia():
    q = gmail_query(Busca(
        de=("loja.com.br", "banco.com.br"), assunto="pedido enviado", texto="nota",
        desde=date(2022, 1, 1), ate=date(2022, 6, 30),
    ))
    assert q == (
        "from:(loja.com.br OR banco.com.br) subject:(pedido enviado) nota "
        "after:2022/01/01 before:2022/07/01"
    )


def test_gmail_query_nome_com_espaco_vai_entre_aspas_e_consulta_livre_soma():
    q = gmail_query(Busca(de=("Antônio Souza",), consulta="has:attachment"))
    assert q == 'from:"Antônio Souza" has:attachment'


def test_imap_padrao_encadeia_or_e_usa_mes_em_ingles():
    crit = imap_criteria(Busca(
        de=("a.com", "b.com", "c.com"), texto="nota",
        desde=date(2023, 3, 5), ate=date(2023, 3, 31),
    ))
    assert crit == [
        'OR FROM "a.com" OR FROM "b.com" FROM "c.com"',
        'TEXT "nota"',
        'SINCE "05-Mar-2023"',
        'BEFORE "01-Apr-2023"',
    ]
    assert imap_criteria(Busca()) == ["ALL"]


def test_imap_padrao_recusa_acento_e_operador_do_gmail_com_o_motivo():
    with pytest.raises(client.MailboxError, match="sem acento"):
        imap_criteria(Busca(texto="Antônio"))
    with pytest.raises(client.MailboxError, match="só vale em caixa Gmail"):
        imap_criteria(Busca(consulta="from:banco.com.br"))


# ── peças do IMAP ───────────────────────────────────────────────────────────
def test_uid_set_comprime_faixas():
    assert client._uid_set([9, 1, 2, 3, 7, 10]) == "1:3,7,9:10"


def test_split_id():
    assert client.split_id("todos:4821") == ("todos", "4821")
    assert client.split_id(" 4821 ") == ("INBOX", "4821")


def test_pasta_todos_e_achada_pela_marca_nao_pelo_nome():
    conn = _Gmail({})
    assert client._all_mail_folder(conn) == "[Gmail]/Todos os e-mails"
    client._select(conn, "todos")
    assert conn.selected == '"[Gmail]/Todos os e-mails"'


def test_parse_fetch_acha_o_uid_que_vem_depois_do_corpo():
    data = [(b"1 (BODY[] {3}", b"abc"), b" UID 77)", (b"2 (UID 78 BODY[] {2}", b"de"), b")"]
    regs = client._parse_fetch(data)
    assert [client._meta_int(r["meta"], client._UID) for r in regs] == [77, 78]
    assert regs[0]["lits"] == [b"abc"]


def test_cabecalho_dobrado_vira_uma_linha():
    assert client._decode("Re: Seu pedido #12 foi enviado\r\n (loja online)") == (
        "Re: Seu pedido #12 foi enviado (loja online)"
    )


# ── a busca inteira contra um Gmail falso ───────────────────────────────────
def _msg(n: int, when: datetime, corpo: str = "") -> bytes:
    m = EmailMessage()
    m["From"] = "Antônio Souza <vendas@loja.com.br>"
    m["To"] = "daniel@example.com"
    m["Subject"] = f"[Loja] Pedido #{n}: enviado"
    m["Date"] = when.strftime("%a, %d %b %Y %H:%M:%S +0000")
    m.set_content(corpo or f"Antônio confirmou o envio do pedido {n}.")
    return m.as_bytes()


def _expand(uidset: str) -> list[int]:
    out: list[int] = []
    for parte in uidset.split(","):
        a, _, b = parte.partition(":")
        out += list(range(int(a), int(b or a) + 1))
    return out


class _Gmail:
    """IMAP do Gmail falso: LIST com a pasta traduzida, X-GM-RAW e FETCH em lote."""

    capabilities = ("IMAP4REV1", "X-GM-EXT-1")

    def __init__(self, msgs: dict[int, tuple[datetime, bytes]]) -> None:
        self.msgs = msgs
        self.literal: bytes | None = None
        self.selected: str | None = None
        self.searches: list[tuple[tuple, bytes | None]] = []
        self.fetches: list[tuple[str, str]] = []

    def list(self):
        return "OK", [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\All \\HasNoChildren) "/" "[Gmail]/Todos os e-mails"',
        ]

    def select(self, name, readonly=True):
        self.selected = name
        return "OK", [str(len(self.msgs)).encode()]

    def uid(self, cmd, *args):
        if cmd == "SEARCH":
            self.searches.append((args, self.literal))
            self.literal = None
            return "OK", [" ".join(str(u) for u in sorted(self.msgs)).encode()]
        uidset, items = args
        self.fetches.append((uidset, items))
        data: list[Any] = []
        for i, u in enumerate(_expand(uidset), 1):
            if u not in self.msgs:
                continue
            when, raw = self.msgs[u]
            idate = when.strftime("%d-%b-%Y %H:%M:%S +0000")
            if items == "(INTERNALDATE)":
                data.append(f'{i} (UID {u} INTERNALDATE "{idate}")'.encode())
            elif "HEADER.FIELDS" in items:
                hdr = raw.split(b"\n\n", 1)[0] + b"\n\n"
                meta = (
                    f'{i} (UID {u} FLAGS (\\Seen) INTERNALDATE "{idate}" RFC822.SIZE {len(raw)} '
                    f"X-GM-MSGID {1000 + u} BODY[HEADER.FIELDS (FROM TO SUBJECT DATE)] {{{len(hdr)}}}"
                )
                data += [(meta.encode(), hdr), b")"]
            else:
                # UID depois do corpo, como o servidor pode mandar.
                data += [(f"{i} (BODY[] {{{len(raw)}}}".encode(), raw), f" UID {u})".encode()]
        return "OK", data

    def logout(self):
        return None


def _caixa(n: int = 5, *, grande: int | None = None) -> dict[int, tuple[datetime, bytes]]:
    msgs = {}
    for k in range(n):
        uid = 100 + k
        when = datetime(2022, 1 + k, 10, 15, 0, tzinfo=timezone.utc)
        msgs[uid] = (when, _msg(uid, when, "x" * 5000 if uid == grande else ""))
    return msgs


def _buscar(conn, **kw):
    base = dict(
        host="imap.gmail.com", port=993, address="conta7@example.com", password="p",
        busca=Busca(de=("loja.com.br",), texto="nota"), pagina=1, por_pagina=2,
        ordem="recentes", resumo_max=1000, previa_bytes_max=262144,
        previa_total_bytes=4_000_000, previa_chars=300,
    )
    base.update(kw)
    return client._search_sync(**base)


def test_busca_no_gmail_usa_x_gm_raw_na_pasta_todos(monkeypatch):
    conn = _Gmail(_caixa())
    monkeypatch.setattr(client, "_connect", lambda **_kw: conn)
    r = _buscar(conn)
    [(args, literal)] = conn.searches
    assert args == ("CHARSET", "UTF-8", "X-GM-RAW")
    assert literal == b"from:loja.com.br nota"
    assert r["pasta"] == "[Gmail]/Todos os e-mails" and r["gmail"] is True
    assert r["total"] == 5 and r["paginas"] == 3


def test_pagina_recentes_e_antigas_com_id_todos_ano_e_link(monkeypatch):
    conn = _Gmail(_caixa())
    monkeypatch.setattr(client, "_connect", lambda **_kw: conn)
    r = _buscar(conn)
    assert [m["id"] for m in r["mensagens"]] == ["todos:104", "todos:103"]
    m = r["mensagens"][0]
    assert m["quando"].endswith("/2022 12:00")  # data com ano, no fuso do usuário
    assert m["assunto"] == "[Loja] Pedido #104: enviado"
    assert m["de"].startswith("Antônio Souza")
    assert "envio do pedido 104" in m["previa"]
    assert m["link"] == "https://mail.google.com/mail/?authuser=daniel%40gmail.com#all/450"  # 1104 em hex
    antigas = _buscar(conn, ordem="antigas", pagina=3)
    assert [m["id"] for m in antigas["mensagens"]] == ["todos:104"]
    assert [m["id"] for m in _buscar(conn, ordem="antigas")["mensagens"]] == ["todos:100", "todos:101"]


def test_periodo_e_contagem_por_mes(monkeypatch):
    conn = _Gmail(_caixa())
    monkeypatch.setattr(client, "_connect", lambda **_kw: conn)
    r = _buscar(conn)
    assert r["periodo"] == {"primeira": "10/01/2022", "ultima": "10/05/2022"}
    assert r["por_mes"] == {"2022-01": 1, "2022-02": 1, "2022-03": 1, "2022-04": 1, "2022-05": 1}


def test_acima_do_teto_do_resumo_so_as_pontas_sao_datadas(monkeypatch):
    conn = _Gmail(_caixa())
    monkeypatch.setattr(client, "_connect", lambda **_kw: conn)
    r = _buscar(conn, resumo_max=3)
    assert r["periodo"] == {"primeira": "10/01/2022", "ultima": "10/05/2022"}
    assert "por_mes" not in r and "por_ano" not in r
    assert ("100,104", "(INTERNALDATE)") in conn.fetches


def test_mensagem_grande_sai_sem_previa_e_o_corpo_dela_nao_e_baixado(monkeypatch):
    conn = _Gmail(_caixa(grande=104))
    monkeypatch.setattr(client, "_connect", lambda **_kw: conn)
    r = _buscar(conn, previa_bytes_max=2000)
    grande, pequena = r["mensagens"]
    assert grande["previa"] == "" and "abra com email_message" in grande["sem_previa"]
    assert pequena["previa"]
    corpos = [uidset for uidset, items in conn.fetches if items == "(UID BODY.PEEK[])"]
    assert corpos == ["103"]


def test_pagina_que_nao_existe_volta_vazia_sem_baixar_nada(monkeypatch):
    conn = _Gmail(_caixa())
    monkeypatch.setattr(client, "_connect", lambda **_kw: conn)
    r = _buscar(conn, pagina=9)
    assert r["mensagens"] == [] and r["total"] == 5 and conn.fetches == []


class _GmailConsultas(_Gmail):
    def __init__(self, msgs, respostas):
        super().__init__(msgs)
        self.respostas = respostas

    def uid(self, cmd, *args):
        if cmd != "SEARCH":
            return super().uid(cmd, *args)
        self.searches.append((args, self.literal))
        resposta = self.respostas[self.literal.decode()]
        self.literal = None
        if resposta is None:
            return "NO", [b"indisponivel"]
        return "OK", [" ".join(map(str, resposta)).encode()]


@pytest.mark.asyncio
async def test_busca_da_fatura_reusa_caixa_expande_remetente_e_funde_resultados(monkeypatch):
    data = date(2022, 5, 10)
    janela = "after:2022/05/10 before:2022/05/11"
    msgs = _caixa()
    when = msgs[104][0]
    msgs[104] = when, _msg(104, when, "Introdução " * 50 + "Sua fatura vence amanhã.")
    msgs[103] = when, _msg(103, when)
    conexao = _GmailConsultas(msgs, {
        f'from:"banco xy" subject:(fatura) {janela}': [],
        f"from:xy subject:(fatura) {janela}": [104],
        f'from:"banco xy" subject:(demonstrativo) {janela}': [],
        f"subject:(fatura) xy {janela}": [104, 103],
    })
    caixas_usadas = []

    def conectar(**args):
        caixas_usadas.append(args["address"])
        return conexao

    monkeypatch.setattr(client, "_connect", conectar)
    anterior = _summarize_tool_call("email_inbox", {}, SimpleNamespace(error=None, result={
        "ok": True, "credencial": "pessoal", "caixa": "conta10@example.com", "count": 1,
    }))
    historico = PersistentSessionManager._render_history(None, [
        {"role": "assistant", "content": "Resumo da caixa consultada.",
         "extra_metadata": {"tool_trace": [anterior]}},
    ])
    assert "conta10@example.com" in historico[0]["tool_note"]
    executor = com_contexto(MailboxToolExecutor(_Cofre("pessoal", "neo")), historico, "Chegou a fatura?")
    resultado = await executor.execute_tool_call(ToolCall(id="1", name="email_buscar", arguments={
        "de": "banco xy", "assunto": "fatura", "variantes": ["demonstrativo"],
        "desde": str(data), "ate": str(data),
    }))

    r = resultado.result
    assert r["ok"] and r["origem_caixa"] == "turno_anterior"
    assert caixas_usadas == ["conta10@example.com"]
    assert len(conexao.searches) == 4
    assert r["total_original"] == 0 and r["total"] == 2 and r["ordem"] == "relevancia"
    primeira, segunda = r["mensagens"]
    assert primeira["id"] == "todos:104" and primeira["correspondencias"] == ["remetente", "mencao"]
    assert primeira["previa"].startswith("…") and "fatura vence amanhã" in primeira["previa"]
    assert segunda["id"] == "todos:103" and segunda["correspondencias"] == ["mencao"]


def test_falha_de_variante_nao_parece_busca_completa_sem_resultado(monkeypatch):
    conexao = _GmailConsultas({}, {
        'from:"banco xy" after:2022/05/10 (xy OR fatura)': [],
        'from:xy after:2022/05/10 (xy OR fatura)': None,
    })
    monkeypatch.setattr(client, "_connect", lambda **_kw: conexao)
    r = _buscar(conexao, busca=Busca(de=("banco xy",), consulta="xy OR fatura", desde=date(2022, 5, 10)))
    assert r["total"] == 0 and r["parcial"] and "erro" in r["consultas"][1]


def test_orcamento_de_tempo_poupa_as_variantes_e_conserva_o_resultado_original(monkeypatch):
    conexao = _GmailConsultas(_caixa(), {'from:"banco xy" subject:(fatura)': [104]})
    monkeypatch.setattr(client, "_connect", lambda **_kw: conexao)
    r = _buscar(conexao, busca=Busca(de=("banco xy",), assunto="fatura"), expansao_tempo_s=0)
    assert r["parcial"] and r["total_original"] == r["total"] == 1
    assert len(conexao.searches) == 1 and r["mensagens"][0]["id"] == "todos:104"


def test_modo_exato_mantem_nome_nas_reformulacoes(monkeypatch):
    prefixo = 'from:"banco xy"'
    conexao = _GmailConsultas(_caixa(), {
        f"{prefixo} subject:(fatura)": [100],
        f"{prefixo} subject:(demonstrativo)": [104],
    })
    monkeypatch.setattr(client, "_connect", lambda **_kw: conexao)
    busca = Busca(de=("banco xy",), assunto="fatura", variantes=("demonstrativo",), expandir=False)
    r = _buscar(conexao, busca=busca, ordem="relevancia")
    assert [m["id"] for m in r["mensagens"]] == ["todos:100", "todos:104"]
    r = _buscar(conexao, busca=busca, ordem="recentes", pagina=2, por_pagina=1)
    assert [m["id"] for m in r["mensagens"]] == ["todos:100"]


def test_email_message_abre_o_id_todos_na_pasta_todos(monkeypatch):
    conn = _Gmail(_caixa())
    monkeypatch.setattr(client, "_connect", lambda **_kw: conn)

    def _uid(cmd, *args):  # o FETCH do email_message pede só BODY.PEEK[]
        return "OK", [(b"1 (UID 102 BODY[] {1}", conn.msgs[102][1]), b")"]

    conn.uid = _uid
    got = client._message_sync(
        host="h", port=993, address="conta11@example.com", password="p", uid="102", folder="todos"
    )
    assert conn.selected == '"[Gmail]/Todos os e-mails"'
    assert got["assunto"] == "[Loja] Pedido #102: enviado"


# ── a tool ──────────────────────────────────────────────────────────────────
def _info(label, fields, description=None):
    return SimpleNamespace(id=label, label=label, kind="email", fields=fields, description=description)


class _Cofre:
    def __init__(self, *labels):
        self.boxes = [
            _info(lb, {"address": f"{lb}@gmail.com", "imap_host": "imap.gmail.com"}) for lb in labels
        ]

    async def list_by_kind(self, kind):
        return list(self.boxes)

    async def resolve(self, label):
        for b in self.boxes:
            if b.label == label:
                return b, "senha-de-app"
        return None

    async def touch(self, _id):
        return None


def test_email_buscar_esta_no_catalogo_e_na_tabela_de_risco():
    assert "email_buscar" in EMAIL_TOOL_NAMES
    assert risk.classes_of("email_buscar") == risk.classes_of("email_inbox")


@pytest.mark.asyncio
async def test_tool_monta_a_busca_e_aplica_os_tetos(monkeypatch):
    pedido: dict[str, Any] = {}

    async def _fake(**kw):
        pedido.update(kw)
        return {"pasta": "[Gmail]/All Mail", "gmail": True, "consulta": "q", "total": 120,
                "pagina": kw["pagina"], "paginas": 3, "ordem": kw["ordem"], "mensagens": []}

    monkeypatch.setattr(mtools, "search_mailbox", _fake)
    res = await MailboxToolExecutor(_Cofre("pessoal", "neo")).execute_tool_call(ToolCall(
        id="1", name="email_buscar",
        arguments={"de": "from:loja.com.br OR banco.com.br", "desde": "2022", "ate": "2022-02",
                   "ordem": "antigas", "limit": 500, "pagina": 2, "credential": "pessoal"},
    ))
    assert res.result["ok"] is True, res.result
    b = pedido["busca"]
    assert b.de == ("loja.com.br", "banco.com.br")
    assert b.desde == date(2022, 1, 1) and b.ate == date(2022, 2, 28)
    assert pedido["ordem"] == "antigas" and pedido["pagina"] == 2
    assert pedido["por_pagina"] == 50  # o teto do neo.toml, não os 500 pedidos
    assert pedido["password"] == "senha-de-app" and pedido["address"] == "conta10@example.com"
    assert "pagina=3" in res.result["note"]


@pytest.mark.asyncio
async def test_tool_recusa_data_invalida_e_periodo_invertido():
    ex = MailboxToolExecutor(_Cofre("neo"))
    r1 = await ex.execute_tool_call(ToolCall(id="1", name="email_buscar", arguments={"desde": "mês passado"}))
    assert r1.result["ok"] is False and "AAAA-MM-DD" in r1.result["error"]
    r2 = await ex.execute_tool_call(
        ToolCall(id="2", name="email_buscar", arguments={"desde": "2023", "ate": "2022"})
    )
    assert r2.result["ok"] is False and "depois de" in r2.result["error"]


def test_datas_relativas_usam_o_dia_local_e_o_limite_do_mes():
    hoje = date(2026, 12, 4)
    assert mtools._data("hoje", campo="desde", hoje=hoje) == hoje
    assert mtools._data("ontem", campo="ate", hoje=hoje, fim=True) == date(2026, 12, 3)
    assert mtools._data("9999-12", campo="ate", hoje=hoje, fim=True) == date.max


@pytest.mark.asyncio
async def test_troca_explicita_de_caixa_e_variantes_invalidas(monkeypatch):
    consultas = []

    async def buscar(**kw):
        consultas.append(kw["address"])
        return {"total": 0}

    monkeypatch.setattr(mtools, "search_mailbox", buscar)
    executor = MailboxToolExecutor(_Cofre("pessoal", "outra"))
    historico = [{"role": "assistant", "email_credencial": "pessoal"}]
    ex = com_contexto(executor, historico, "Chegou a fatura?")
    assert com_contexto(executor, historico, "Chegou um código de login?") is executor
    r = await ex.execute_tool_call(ToolCall(name="email_buscar", arguments={"credential": "outra"}))
    assert r.result["ok"] and consultas == ["conta12@example.com"]
    r = await ex.execute_tool_call(ToolCall(name="email_buscar", arguments={"variantes": ["from:loja.com.br"]}))
    assert not r.result["ok"] and "operadores" in r.result["error"] and len(consultas) == 1


@pytest.mark.asyncio
async def test_sem_credential_e_a_caixa_do_neo(monkeypatch):
    monkeypatch.setattr(mtools, "_caixa_do_neo", lambda: "neo")
    vistos: dict[str, Any] = {}

    async def _fake_list_inbox(**kw):
        vistos.update(kw)
        return []

    monkeypatch.setattr(mtools, "list_inbox", _fake_list_inbox)
    res = await MailboxToolExecutor(_Cofre("pessoal", "neo")).execute_tool_call(
        ToolCall(id="1", name="email_inbox", arguments={"minutes": 525600})
    )
    assert res.result["ok"] is True and res.result["caixa"] == "conta1@example.com"
    # Pediu 1 ano: a janela é cortada em 14 dias, mas agora o corte é DITO.
    assert vistos["minutes"] == 60 * 24 * 14
    assert "email_buscar" in res.result["aviso"]


@pytest.mark.asyncio
async def test_email_send_pelo_modelo_so_sai_da_caixa_do_neo(monkeypatch):
    monkeypatch.setattr(mtools, "_caixa_do_neo", lambda: "neo")

    async def _nao_pode_enviar(**_kw):
        raise AssertionError("não era para conectar no SMTP")

    monkeypatch.setattr(mtools, "send_message", _nao_pode_enviar)
    res = await MailboxToolExecutor(_Cofre("pessoal", "neo")).execute_tool_call(ToolCall(
        id="1", name="email_send",
        arguments={"para": "x@example.com", "assunto": "a", "corpo": "b", "credential": "pessoal"},
    ))
    assert res.result["ok"] is False and "só envia da caixa do Neo" in res.result["error"]


# ── o que o turno seguinte e o prompt enxergam ──────────────────────────────
def test_resumo_da_busca_guarda_ids_e_o_tamanho_da_busca():
    tr = SimpleNamespace(success=True, error=None, result={
        "ok": True, "credencial": "pessoal", "consulta": "from:loja.com.br", "total": 508,
        "pagina": 1, "paginas": 26, "periodo": {"primeira": "03/01/2022", "ultima": "30/06/2022"},
        "mensagens": [{"id": "todos:53005", "de": "Antônio", "assunto": "Pedido #572", "quando": "30/06/2022 17:00"}],
    })
    entry = _summarize_tool_call("email_buscar", {}, tr)
    assert entry["total"] == 508 and entry["mensagens"][0]["id"] == "todos:53005"
    nota = _render_tool_trace_note({"tool_trace": [entry]})
    assert "508 achado(s)" in nota and "todos:53005" in nota and "[pessoal]" in nota


def test_bloco_seu_email_separa_a_caixa_do_neo_das_outras():
    caixas = [
        _info("pessoal-daniel", {"address": "conta7@example.com"}, "email pessoal do daniel"),
        _info("neo", {"address": "conta1@example.com"}, "do neo"),
    ]
    txt = _email_identity_text(caixas, caixa_do_neo="neo", envia=True)
    seu, outras = txt.split("Outras caixas no cofre")
    assert "conta1@example.com" in seu and "conta7@example.com" not in seu
    assert "conta7@example.com" in outras and "email_buscar" in txt
    # Sem a configuração, a regra de antes: todas são "seu email".
    antigo = _email_identity_text(caixas, caixa_do_neo="", envia=False)
    assert "Outras caixas" not in antigo and "conta7@example.com" in antigo
    assert "email_send" not in antigo
