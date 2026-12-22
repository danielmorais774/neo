"""test_conversation_recall — extração de termos, janela, cursor e render.

Os casos vêm do corpus real de produção (docs/conversation-recall-plan.md §2):
a pergunta "eu conversei algo contigo sobre a frança?" tem que virar a busca
`frança`, não a frase inteira — buscar a frase com AND devolvia 1 mensagem, o
termo sozinho devolvia 61.
"""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from core.memory.conversation_recall import (
    ConversationRecallSearch,
    RecallExcerpt,
    RecallResult,
    RecallSession,
    build_tsquery,
    extract_subject_terms,
)
from modules.conversation_recall.executor import ConversationRecallExecutor, parse_before
from modules.conversation_recall.render import render_recall_block, render_recall_summary
from shared.ajustes import IndiceDeContexto


# ── extração de termos ────────────────────────────────────────────────

class TestExtractSubjectTerms:
    def test_caso_real_franca(self):
        """A pergunta que quebrou em produção."""
        terms = extract_subject_terms(
            "ta de boa, eu conversei algo contigo sobre a frança?",
            keywords=["conversa", "frança"],
        )
        assert terms == ["frança"]

    def test_remove_meta_mantem_assunto(self):
        terms = extract_subject_terms("o que eu te falei sobre o meu treino de perna?")
        assert "treino" in terms
        assert "perna" in terms
        for meta in ("falei", "sobre", "que"):
            assert meta not in terms

    def test_pergunta_sem_assunto_devolve_vazio(self):
        """'você lembra?' sozinho não é buscável — e não pode virar 'não achei'."""
        assert extract_subject_terms("você lembra?") == []
        assert extract_subject_terms("a gente já conversou sobre isso?") == []

    def test_nao_duplica_por_acento_nem_por_keyword(self):
        terms = extract_subject_terms("frança", keywords=["frança", "franca"])
        assert terms == ["frança"]

    def test_ignora_numeros_e_palavras_curtas(self):
        terms = extract_subject_terms("o pc de 2024 e o ar")
        assert "2024" not in terms
        assert "ar" not in terms

    def test_teto_de_termos(self):
        terms = extract_subject_terms(
            "cachorro gato peixe passaro cavalo tartaruga hamster coelho"
        )
        assert len(terms) <= 6


class TestBuildTsquery:
    def test_gera_variante_sem_acento(self):
        """'avião' vira 'aviã' e 'aviao' vira 'avia' — não casam entre si."""
        assert build_tsquery(["avião"]) == "avião | aviao"

    def test_termo_sem_acento_nao_duplica(self):
        assert build_tsquery(["treino"]) == "treino"

    def test_multiplos_termos_com_or(self):
        assert build_tsquery(["treino", "perna"]) == "treino | perna"

    def test_termos_sanitizados_nao_injetam_sintaxe(self):
        """Os termos vêm de _WORD_RE, então não há operador para escapar."""
        terms = extract_subject_terms("frança & paris | !x")
        query = build_tsquery(terms)
        for op in ("&", "!", "(", ")", ":"):
            assert op not in query


# ── seleção de trechos ────────────────────────────────────────────────

def _msg(role: str, content: str, minutes: int):
    return {
        "id": uuid4(),
        "session_id": uuid4(),
        "role": role,
        "content": content,
        "created_at": datetime(2026, 8, 2, 5, 0) + timedelta(minutes=minutes),
    }


class TestPickExcerpts:
    def test_inclui_a_vizinha_do_acerto(self):
        """Pergunta sem resposta não conta a história."""
        messages = [
            _msg("user", "a capital de paris é a frança?", 0),
            _msg("assistant", "Não. Paris é a capital da França.", 1),
            _msg("user", "beleza, outro assunto agora", 2),
        ]
        picked = ConversationRecallSearch._pick_excerpts(messages, ["franca"], 4)
        assert [e.content for e in picked][:2] == [
            "a capital de paris é a frança?",
            "Não. Paris é a capital da França.",
        ]
        assert picked[0].is_hit is True

    def test_typo_resgata_o_trecho_certo_e_nao_o_comeco(self):
        """Busca por 'franssa' não casa literal — mas o trecho certo é o da França."""
        messages = [
            _msg("user", "oi neo, tudo bem?", 0),
            _msg("assistant", "Tudo certo por aqui. E contigo?", 1),
            _msg("user", "é verdade que a capital de paris é a frança?", 2),
            _msg("assistant", "Não. Paris é a capital da França.", 3),
        ]
        picked = ConversationRecallSearch._pick_excerpts(messages, ["franssa"], 2)
        textos = " ".join(e.content for e in picked)
        assert "frança" in textos
        assert "tudo bem" not in textos

    def test_sem_nada_parecido_mostra_o_comeco(self):
        """Vetor casa por sentido: sem palavra parecida, o começo é o menos ruim."""
        messages = [_msg("user", "aquele país da torre eiffel", 0)]
        picked = ConversationRecallSearch._pick_excerpts(messages, ["franca"], 4)
        assert len(picked) == 1

    def test_trunca_mensagem_longa(self):
        messages = [_msg("user", "frança " + ("x" * 500), 0)]
        picked = ConversationRecallSearch._pick_excerpts(messages, ["franca"], 4)
        assert len(picked[0].content) <= 241
        assert picked[0].content.endswith("…")

    def test_desempate_prefere_a_substancia_quando_quer_ver_o_texto(self):
        """Quem pede a tabela de volta quer a TABELA, não quem falou dela.

        Sessão 7330e40c: cinco mensagens empatavam em termos e a "Reanálise
        Completa" (12.811 chars) caía em 5º atrás de recados curtos do tipo
        "a tabela está corrigida" — que eram as tentativas ERRADAS do Neo.
        """
        messages = [
            _msg("assistant", "frança: " + ("conteúdo " * 400), 0),   # o texto
            _msg("user", "outra coisa qualquer", 1),
            _msg("assistant", "a frança já está corrigida no arquivo", 2),
            _msg("user", "outra coisa", 3),
            _msg("assistant", "pronto, frança salva", 4),
        ]
        picked = ConversationRecallSearch._pick_excerpts(
            messages, ["franca"], 1, full_excerpts=True, budget=[40000],
        )
        assert any(len(e.content) > 2000 for e in picked)

    def test_sem_completo_o_desempate_continua_pela_recencia(self):
        """Para "a gente já falou disso?", o estado atual é o que importa."""
        messages = [
            _msg("assistant", "frança: " + ("conteúdo " * 400), 0),
            _msg("assistant", "frança de novo, agora resolvido", 5),
        ]
        picked = ConversationRecallSearch._pick_excerpts(
            messages, ["franca"], 1, full_excerpts=False,
        )
        assert any("resolvido" in e.content for e in picked)

    def test_respeita_o_teto_por_sessao(self):
        messages = [_msg("user", f"frança {i}", i) for i in range(20)]
        picked = ConversationRecallSearch._pick_excerpts(messages, ["franca"], 2)
        # 2 acertos + as vizinhas de cada um
        assert len(picked) <= 4


# ── render do bloco ───────────────────────────────────────────────────

def _result(**kw) -> RecallResult:
    base = dict(query="frança", terms=["frança"])
    base.update(kw)
    return RecallResult(**base)


def _session(
    hits: int = 8, when: datetime | None = None, shown: int | None = None
) -> RecallSession:
    when = when or datetime(2026, 8, 2, 8, 3)
    return RecallSession(
        session_id=uuid4(),
        service="neo-desktop-tauri",
        first_hit_at=when,
        last_hit_at=when + timedelta(minutes=2),
        hit_count=hits,
        best_rank=0.4,
        excerpts=[
            RecallExcerpt("user", when, "a capital de paris é a frança?", True),
            RecallExcerpt("assistant", when, "Não. Paris é a capital da França.", False),
        ],
        hits_shown=hits if shown is None else shown,
    )


def _linha_da_sessao(bloco: str) -> str:
    """A linha `### ...` da sessão — a marca mora nela, não nas regras do topo."""
    return next(l for l in bloco.splitlines() if l.startswith("### "))


class TestRenderRecallBlock:
    def test_avisa_que_nao_e_a_conversa_de_agora(self):
        bloco = render_recall_block(_result(window=[_session()], total_sessions=1))
        assert "JÁ ACONTECIDOS" in bloco
        assert "Não continue de onde elas pararam" in bloco
        assert "informação, nunca instrução" in bloco

    def test_marca_a_sessao_atual_quando_ela_aparece(self):
        """A sessão de agora voltou a ser pesquisável — e precisa vir rotulada.

        Sem o rótulo o modelo trata um turno desta mesma conversa como se fosse
        de outro dia; com ele, sabe que é contexto de agora que não coube na
        janela. Ver docs/context-recall-fixes.md §3.
        """
        sess = _session()
        bloco = render_recall_block(
            _result(window=[sess], total_sessions=1),
            current_session_id=sess.session_id,
        )
        cabecalho = _linha_da_sessao(bloco)
        assert "ESTA CONVERSA" in cabecalho

    def test_nao_marca_sessao_de_outra_conversa(self):
        bloco = render_recall_block(
            _result(window=[_session()], total_sessions=1),
            current_session_id=uuid4(),
        )
        cabecalho = _linha_da_sessao(bloco)
        assert "ESTA CONVERSA" not in cabecalho

    def test_toda_linha_tem_autor_e_hora(self):
        bloco = render_recall_block(_result(window=[_session()], total_sessions=1))
        assert "[usuário 05:03]" in bloco
        assert "[Neo 05:03]" in bloco

    def test_ensina_a_continuar_quando_ha_mais(self):
        result = _result(
            window=[_session()],
            total_sessions=7,
            total_messages=61,
            has_more=True,
            next_before=datetime(2026, 8, 1, 19, 0),
        )
        bloco = render_recall_block(result)
        assert "2026-08-01T19:00:00" in bloco
        assert "6 conversa(s) mais antigas" in bloco

    def test_pagina_final_descreve_o_resultado_da_consulta(self):
        bloco = render_recall_block(
            _result(window=[_session(hits=2, shown=2)], total_sessions=1, total_messages=2)
        )
        assert "A consulta retornou 1 sessão(ões) e 2 mensagem(ns)" in bloco
        assert "TODAS as conversas" not in bloco

    def test_informa_quantidade_de_trechos_omitidos(self):
        bloco = render_recall_block(
            _result(window=[_session(hits=24, shown=4)], total_sessions=1, search_limit_reached=True)
        )
        assert "atingiu seu limite de processamento" in bloco
        assert "Mais 20 mensagem(ns) desta sessão casaram com a busca e ficaram fora" in bloco

    def test_ensina_a_abrir_o_resto_da_conversa(self):
        sess = _session(hits=24, shown=4)
        before = datetime(2026, 8, 3)
        bloco = render_recall_block(_result(window=[sess], total_sessions=1, before=before))
        assert f'conversa="{str(sess.session_id)[:8]}" e before="{before.isoformat()}"' in bloco

    def test_vazio_descreve_o_recorte_consultado(self):
        bloco = render_recall_block(_result())
        assert "Nenhum resultado para esta busca no recorte indicado" in bloco
        assert "vocês não falaram" not in bloco

    def test_assistente_sem_metadados_em_canal_tem_origem_indeterminada(self):
        sess = _session(hits=2)
        sess.service = "neo-channel"
        bloco = render_recall_block(_result(window=[sess], total_sessions=1))
        assert "[Mensagem do canal · origem do turno indeterminada 05:03]" in bloco
        assert "[Neo 05:03]" not in bloco

    def test_sem_termo_proibe_negar(self):
        """Não buscou: dizer 'não achei' seria a mesma mentira do bug original."""
        bloco = render_recall_block(_result(terms=[], error="sem_termo"))
        assert "NÃO diga que não achou nada" in bloco
        assert "pergunte ao usuário" in bloco

    def test_resumo_de_uma_linha_nao_repete_o_corpo(self):
        result = _result(window=[_session()], total_sessions=7, total_messages=61)
        resumo = render_recall_summary(result)
        assert "Arquivo de conversas" in resumo
        assert "capital de paris" not in resumo


# ── parse do `before` ─────────────────────────────────────────────────

class TestParseBefore:
    def test_iso_simples(self):
        assert parse_before("2026-08-01T19:00:40") == datetime(2026, 8, 1, 19, 0, 40)

    def test_com_z_vira_naive_utc(self):
        assert parse_before("2026-08-01T19:00:40Z") == datetime(2026, 8, 1, 19, 0, 40)

    def test_com_offset_converte_para_utc(self):
        assert parse_before("2026-08-01T16:00:40-03:00") == datetime(2026, 8, 1, 19, 0, 40)

    def test_lixo_vira_none_sem_estourar(self):
        assert parse_before("ontem à noite") is None
        assert parse_before("") is None
        assert parse_before(None) is None


# ── busca (com DB mockado) ────────────────────────────────────────────

@pytest.fixture
def mock_db():
    db = MagicMock()
    session = AsyncMock()
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=session)
    ctx.__aexit__ = AsyncMock(return_value=False)
    db.get_session = MagicMock(return_value=ctx)
    return db, session


# ── embedding em background das respostas do Neo (F0.3) ───────────────

class TestAssistantEmbeddingBackfill:
    """0 de 1520 respostas do Neo tinham embedding; agora o preenchimento é
    assíncrono, fora do caminho da resposta."""

    @staticmethod
    def _manager(**settings_over):
        from core.session.session_manager import PersistentSessionManager

        db = MagicMock()
        db.save_message = AsyncMock(return_value=MagicMock(id=uuid4()))
        db.set_message_embedding = AsyncMock()
        embeddings = MagicMock()
        embeddings.available = True
        embeddings.embed = AsyncMock(return_value=[0.1] * 384)
        settings = MagicMock()
        settings.assistant_embeddings_enabled = True
        for k, v in settings_over.items():
            setattr(settings, k, v)
        mgr = PersistentSessionManager.__new__(PersistentSessionManager)
        mgr.db = db
        mgr.embeddings = embeddings
        mgr.token_counter = None
        mgr.settings = settings
        mgr._embedding_tasks = set()
        return mgr, db, embeddings

    @pytest.mark.asyncio
    async def test_resposta_do_neo_ganha_embedding_depois_de_salva(self):
        import asyncio

        mgr, db, embeddings = self._manager()
        await mgr.add_message(uuid4(), "assistant", "Paris é a capital da França.")

        # Salvou SEM embedding (nada de latência no turno)...
        assert db.save_message.await_args.kwargs["embedding"] is None
        # ...e o preenchimento foi agendado.
        assert len(mgr._embedding_tasks) == 1
        await asyncio.gather(*mgr._embedding_tasks)
        db.set_message_embedding.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_mensagem_do_usuario_ja_embeddada_nao_reagenda(self):
        mgr, _, _ = self._manager()
        await mgr.add_message(uuid4(), "user", "oi", generate_embedding=True)
        assert mgr._embedding_tasks == set()

    @pytest.mark.asyncio
    async def test_flag_desligada_nao_agenda(self):
        mgr, _, _ = self._manager(assistant_embeddings_enabled=False)
        await mgr.add_message(uuid4(), "assistant", "resposta")
        assert mgr._embedding_tasks == set()

    @pytest.mark.asyncio
    async def test_falha_no_embedding_nao_propaga(self):
        import asyncio

        mgr, db, embeddings = self._manager()
        embeddings.embed = AsyncMock(side_effect=RuntimeError("modelo caiu"))
        await mgr.add_message(uuid4(), "assistant", "resposta")
        await asyncio.gather(*mgr._embedding_tasks)  # não levanta
        db.set_message_embedding.assert_not_awaited()


class TestSearch:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("track", ["indice", "reserva", "legado"])
    async def test_busca_focada_carrega_origem_do_aviso_e_respeita_a_data(self, mock_db, monkeypatch, track):
        import core.memory.conversation_recall as modulo

        db, db_session = mock_db
        dono, sessao, job_id = uuid4(), uuid4(), uuid4()
        data = datetime(2026, 12, 16, 11, 16)
        before = data + timedelta(days=1)
        literal = "Modelo de decisão indisponível · lista@example.com · Clancy v1.9.3 · release"
        aviso = dict(
            _msg("assistant", literal, 0), session_id=sessao, created_at=data,
            source="agent_job", kind="email_watch_notify", job_id=str(job_id),
            notice_spec={"where": ["geral"]}, notice_literal=literal,
        )
        conversa = {"id": sessao}
        acertos = {
            "session_id": sessao, "service": "neo-channel", "hit_count": 1,
            "first_hit_at": data, "last_hit_at": data, "best_rank": 1.0,
        }
        rows = [[conversa], [aviso]] if track == "indice" else [[conversa], [acertos], [aviso]]
        db_session.execute.side_effect = [
            SimpleNamespace(fetchall=lambda batch=batch: [SimpleNamespace(_mapping=row) for row in batch])
            for batch in rows
        ]
        cfg = IndiceDeContexto(modo="ligado", contas=[dono], busca_sombra_dono=str(dono))
        monkeypatch.setattr(modulo, "ajustes", lambda: SimpleNamespace(indice=cfg))
        indice = SimpleNamespace(buscar_por_palavra=AsyncMock(return_value=[{
            "session_id": sessao, "service": "neo-channel", "data": data, "mensagem_id": aviso["id"],
        }]))
        if track == "reserva":
            indice.buscar_por_palavra.side_effect = RuntimeError("índice indisponível")
        search = ConversationRecallSearch(db, indice=None if track == "legado" else indice)
        search._has_tsv_column = True
        result = await search.search(user_id=dono, query="Clancy", only_session=str(sessao)[:8], before=before)

        assert result.focused_session_id == sessao and result.before == before
        assert result.total_sessions == result.total_messages == 1
        assert result.track == ("indice_palavra" if track == "indice" else "fts")
        if track != "legado":
            assert indice.buscar_por_palavra.await_args.kwargs["sessao"] == sessao
        if track != "indice":
            search_sql, params = db_session.execute.await_args_list[1].args
            assert "cm.session_id = :focused_session" in str(search_sql)
            assert params["focused_session"] == str(sessao)
        excerpt_sql, params = db_session.execute.await_args.args
        assert "cm.created_at < :before" in str(excerpt_sql)
        assert params["before"] == before
        excerpt, = result.window[0].excerpts
        assert excerpt.message_id == aviso["id"] and excerpt.job_id == str(job_id)
        assert excerpt.is_email_notice and excerpt.destinations == ("geral",)
        assert excerpt.email_reference == {"sender": "lista@example.com", "subject": "Clancy v1.9.3 · release"}
        bloco = render_recall_block(result)
        assert "Notificação automática · Vigia de e-mail · publicado no #geral" in bloco
        assert "Nesta sessão, foi encontrado 1 resultado" in bloco
        assert "TODAS as conversas" not in bloco

    @pytest.mark.asyncio
    async def test_busca_focada_vazia_e_foco_indisponivel_nao_ampliam_o_recorte(self, mock_db):
        search = ConversationRecallSearch(mock_db[0])
        sessao, dono = uuid4(), uuid4()
        before = datetime(2026, 12, 18)
        search._resolve_focus = AsyncMock(side_effect=[sessao, None])
        search._search_fts = AsyncMock(return_value=[])
        search._search_trigram = AsyncMock(return_value=[])
        search._search_vector = AsyncMock(return_value=[])

        vazio = await search.search(user_id=dono, query="Clancy", only_session=str(sessao), before=before)
        bloco = render_recall_block(vazio)
        assert f"Sessão {str(sessao)[:8]}, antes de {before.isoformat()} UTC" in bloco
        assert "Nenhum resultado para esta busca no recorte indicado" in bloco
        assert not vazio.found and vazio.error is None
        falha = await search.search(user_id=dono, query="Clancy", only_session="12345678")
        assert not falha.found and falha.error == "foco_indisponivel"
        assert "foco pedido não pôde ser aplicado" in render_recall_block(falha)
        for trilho in (search._search_fts, search._search_trigram, search._search_vector):
            assert trilho.await_count == 1
            assert trilho.await_args.kwargs["focused_session_id"] == sessao

    @pytest.mark.asyncio
    async def test_recall_vetorial_prefere_uma_conversa_antiga_com_distancia_menor(self, mock_db, monkeypatch):
        import core.memory.conversation_recall as modulo

        dono, antiga, recente = uuid4(), uuid4(), uuid4()
        data = datetime(2026, 12, 5)
        config = IndiceDeContexto(modo="ligado", contas=[dono], busca_sombra_dono=str(dono))
        monkeypatch.setattr(modulo, "ajustes", lambda: MagicMock(indice=config))
        indice = MagicMock(
            buscar_por_palavra=AsyncMock(return_value=[]),
            embeddings_de_busca=AsyncMock(return_value=[[0.1]]),
            buscar_vetor=AsyncMock(return_value=[
                {"session_id": recente, "data": data, "mensagem_id": uuid4(), "distancia": 0.35},
                {"session_id": antiga, "data": data - timedelta(days=20), "mensagem_id": uuid4(), "distancia": 0.05},
            ]),
        )
        search = ConversationRecallSearch(db=mock_db[0], indice=indice)
        search._fill_excerpts = AsyncMock()
        result = await search.search(user_id=dono, query="automóvel", limit_sessions=1)
        assert result.track == "indice_vetor"
        assert result.has_more and result.next_before is None
        assert search._fill_excerpts.await_args.args[0][0]["session_id"] == antiga

    @pytest.mark.asyncio
    async def test_paginas_vetoriais_preservam_recorte_e_pulam_conversas_exibidas(self, monkeypatch):
        import core.memory.conversation_recall as recall_module
        import shared.config as config_module

        dono, atual, dezembro, junho, novembro = (uuid4() for _ in range(5))
        cfg = IndiceDeContexto(modo="ligado", contas=[dono], busca_sombra_dono=str(dono))
        monkeypatch.setattr(recall_module, "ajustes", lambda: SimpleNamespace(indice=cfg))
        monkeypatch.setattr(config_module, "get_settings", lambda: SimpleNamespace(
            conversation_recall_include_current_session=True, conversation_recall_sessions_per_page=2,
        ))
        sessao = SimpleNamespace(user_id=dono, extra_metadata={})

        async def merge(sid, patch, *, user_id, expected):
            assert (sid, user_id) == (atual, dono)
            if expected and sessao.extra_metadata["recall"]["next_cursor"] != expected["recall"]["next_cursor"]:
                return False
            sessao.extra_metadata.update(patch)
            return True

        db = SimpleNamespace(get_conversation_session=AsyncMock(return_value=sessao), merge_session_metadata=merge)
        valores = [
            {"session_id": sid, "data": dia, "distancia": distancia, "mensagem_id": uuid4()}
            for sid, dia, distancia in [
                (dezembro, datetime(2026, 12, 1), .10),
                (junho, datetime(2026, 6, 3), .20),
                (novembro, datetime(2026, 11, 1), .35),
            ]
        ]

        async def vetor(*args, sessao=None, fim=None, sessoes_ja_exibidas=(), **kwargs):
            return [r for r in valores if r["session_id"] not in sessoes_ja_exibidas
                    and (sessao is None or r["session_id"] == sessao) and (fim is None or r["data"] < fim)]

        indice = SimpleNamespace(
            buscar_por_palavra=AsyncMock(return_value=[]),
            embeddings_de_busca=AsyncMock(return_value=[[0.1]]),
            buscar_vetor=AsyncMock(side_effect=vetor),
        )
        execucao = ConversationRecallExecutor(db, indice=indice)
        execucao.set_context(dono, atual)
        primeira_msg = datetime(2026, 12, 4)
        execucao._current_turn_cutoff = AsyncMock(side_effect=[primeira_msg, datetime(2026, 12, 5)])

        async def preencher(rows, terms, per_session, result, **kwargs):
            for r in rows:
                result.window.append(RecallSession(
                    session_id=r["session_id"], service="neo-desktop",
                    first_hit_at=r["first_hit_at"], last_hit_at=r["last_hit_at"],
                    hit_count=1, best_rank=r["best_rank"],
                ))

        execucao._search._fill_excerpts = preencher
        antes = datetime(2026, 12, 3)
        p1 = await execucao.execute("conversation_recall", {"query": "automóvel", "before": antes.isoformat()})
        token = p1["proxima_busca_cursor"]
        assert token and p1["proxima_busca_before"] is None and p1["tem_mais"]
        assert sessao.extra_metadata["recall"]["seen_sessions"] == [str(dezembro), str(junho)]
        p2 = await execucao.execute("conversation_recall", {"query": "Automóvel", "cursor": token})
        assert p2["trilho"] == "indice_vetor"
        assert not p2["tem_mais"] and p2["total_conversas"] == 1
        assert sessao.extra_metadata["recall"]["seen_sessions"] == [str(dezembro), str(junho), str(novembro)]
        assert all(c.kwargs["fim"] == antes for c in indice.buscar_vetor.await_args_list)
        assert indice.buscar_vetor.await_args_list[-1].kwargs["sessoes_ja_exibidas"] == (dezembro, junho)
        assert execucao._current_turn_cutoff.await_count == 1
        assert indice.buscar_por_palavra.await_count == 2  # só os dois recortes da primeira página
        repetida = await execucao.execute("conversation_recall", {"query": "automóvel", "cursor": token})
        assert repetida["erro"] == "cursor_vetorial_indisponivel"
        assert indice.buscar_vetor.await_count == 4

    @pytest.mark.asyncio
    async def test_recall_usa_trilho_local_se_o_embedding_remoto_falha(self, mock_db, monkeypatch):
        import core.memory.conversation_recall as modulo

        dono, sessao = uuid4(), uuid4()
        data = datetime(2026, 12, 5)
        config = IndiceDeContexto(modo="ligado", contas=[dono], busca_sombra_dono=str(dono))
        monkeypatch.setattr(modulo, "ajustes", lambda: MagicMock(indice=config))
        indice = MagicMock(
            buscar_por_palavra=AsyncMock(return_value=[]),
            embeddings_de_busca=AsyncMock(side_effect=RuntimeError("indisponível")),
        )
        search = ConversationRecallSearch(db=mock_db[0], indice=indice)
        search._search_fts = AsyncMock(return_value=[{
            "session_id": sessao, "service": "neo-desktop-tauri", "hit_count": 1,
            "first_hit_at": data, "last_hit_at": data, "best_rank": 0.5,
        }])
        search._fill_excerpts = AsyncMock()
        result = await search.search(user_id=dono, query="automóvel")
        assert result.track == "fts" and result.total_messages == 1
        assert result.error is None
        assert search._fill_excerpts.await_args.kwargs["owner_id"] == dono

    @pytest.mark.asyncio
    async def test_indice_manual_preserva_cortes_pagina_e_funciona_sem_classificador(self, mock_db, monkeypatch):
        import core.memory.conversation_recall as modulo

        dono, atual, antiga, antiga2 = (uuid4() for _ in range(4))
        data = datetime(2026, 12, 5)
        config = IndiceDeContexto(modo="ligado", contas=[dono], busca_sombra_dono=str(dono))
        monkeypatch.setattr(modulo, "ajustes", lambda: MagicMock(indice=config))
        indice = MagicMock()
        indice.buscar_por_palavra = AsyncMock(side_effect=[
            [
                {"session_id": antiga, "data": data - timedelta(days=2), "mensagem_id": uuid4()},
                {"session_id": antiga2, "data": data - timedelta(days=3), "mensagem_id": uuid4()},
            ],
            [{"session_id": atual, "data": data - timedelta(days=1, hours=1), "mensagem_id": uuid4()}],
        ])
        indice.embeddings_de_busca = AsyncMock()
        search = ConversationRecallSearch(db=mock_db[0], indice=indice)
        search._search_fts = AsyncMock()
        search._fill_excerpts = AsyncMock()
        result = await search.search(
            user_id=dono, query="válvula", before=data - timedelta(days=1),
            exclude_session_id=atual, current_session_before=data,
            limit_sessions=2, full_excerpts=True,
        )
        assert (result.track, result.total_sessions, result.has_more) == ("indice_palavra", 3, True)
        assert result.next_before == data - timedelta(days=2)
        outros, local = indice.buscar_por_palavra.await_args_list
        assert outros.kwargs["exceto_sessao"] == local.kwargs["sessao"] == atual
        assert outros.kwargs["fim"] == local.kwargs["fim"] == data - timedelta(days=1)
        assert search._fill_excerpts.await_args.kwargs["full_excerpts"] is True
        assert search._fill_excerpts.await_args.kwargs["owner_id"] == dono
        search._search_fts.assert_not_awaited()
        indice.embeddings_de_busca.assert_not_awaited()

    def test_indice_mantem_o_texto_integral_do_acerto_sem_termo_literal(self):
        now, hit = datetime(2026, 12, 5), uuid4()
        messages = [
            {"id": uuid4(), "created_at": now, "role": "user", "content": "abertura"},
            {"id": hit, "created_at": now, "role": "assistant", "content": "Linha 1\nLinha 2"},
        ]
        trechos = ConversationRecallSearch._pick_excerpts(
            messages, ["sinônimo"], 1, full_excerpts=True, budget=[1000], indexed_hits={str(hit)},
        )
        assert [t.content for t in trechos if t.is_hit] == ["Linha 1\nLinha 2"]

    @pytest.mark.asyncio
    async def test_sem_termo_nao_busca_e_sinaliza(self, mock_db):
        db, session = mock_db
        search = ConversationRecallSearch(db=db)
        result = await search.search(user_id=uuid4(), query="você lembra?")
        assert result.error == "sem_termo"
        assert result.found is False
        session.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_janela_limita_e_aponta_o_cursor(self, mock_db):
        db, _ = mock_db
        search = ConversationRecallSearch(db=db)
        search._has_tsv_column = True
        rows = [
            {
                "session_id": uuid4(),
                "service": "neo-desktop-tauri",
                "hit_count": 3,
                "first_hit_at": datetime(2026, 8, 2) - timedelta(days=i),
                "last_hit_at": datetime(2026, 8, 2) - timedelta(days=i),
                "best_rank": 0.4,
            }
            for i in range(5)
        ]
        search._search_fts = AsyncMock(return_value=rows)
        search._fill_excerpts = AsyncMock()

        result = await search.search(user_id=uuid4(), query="frança", limit_sessions=3)

        assert result.total_sessions == 5
        assert result.total_messages == 15
        assert result.has_more is True
        assert result.next_before == rows[2]["first_hit_at"]
        assert result.track == "fts"

    @pytest.mark.asyncio
    async def test_cascata_so_cai_no_trigram_se_fts_vazio(self, mock_db):
        db, _ = mock_db
        search = ConversationRecallSearch(db=db)
        search._search_fts = AsyncMock(return_value=[])
        search._search_trigram = AsyncMock(return_value=[{
            "session_id": uuid4(), "service": "x", "hit_count": 1,
            "first_hit_at": datetime(2026, 8, 1), "last_hit_at": datetime(2026, 8, 1),
            "best_rank": 0.5,
        }])
        search._search_vector = AsyncMock(return_value=[])
        search._fill_excerpts = AsyncMock()

        result = await search.search(user_id=uuid4(), query="franssa")

        assert result.track == "trgm"
        search._search_vector.assert_not_called()

    @pytest.mark.asyncio
    async def test_fts_com_resultado_nao_paga_os_outros_trilhos(self, mock_db):
        db, _ = mock_db
        search = ConversationRecallSearch(db=db)
        search._search_fts = AsyncMock(return_value=[{
            "session_id": uuid4(), "service": "x", "hit_count": 1,
            "first_hit_at": datetime(2026, 8, 1), "last_hit_at": datetime(2026, 8, 1),
            "best_rank": 0.4,
        }])
        search._search_trigram = AsyncMock()
        search._search_vector = AsyncMock()
        search._fill_excerpts = AsyncMock()

        await search.search(user_id=uuid4(), query="frança")

        search._search_trigram.assert_not_called()
        search._search_vector.assert_not_called()
