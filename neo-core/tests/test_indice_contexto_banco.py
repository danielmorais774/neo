"""Índice de contexto contra um Postgres com pgvector (fai_20261205_sstb).

Roda só com `NEO_INDICE_TEST_DSN` (postgresql+asyncpg://…). Cada teste cria um schema
descartável, aplica as duas migrações do índice e apaga o schema no fim. Use um banco de
teste, nunca o de produção.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.memory import indice
from shared.ajustes import IndiceDeContexto

DSN = os.environ.get("NEO_INDICE_TEST_DSN", "")
pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(not DSN, reason="NEO_INDICE_TEST_DSN não definido"),
]
VERSOES = Path(__file__).resolve().parents[1] / "alembic" / "versions"
DIMS = 4


def _migracao(nome: str):
    spec = importlib.util.spec_from_file_location(nome, VERSOES / f"{nome}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


MIGRACOES = [
    _migracao("mi5e6f7a8b9c_memoria_indice"),
    _migracao("mj6f7a8b9c0d_memoria_indice_tentativas_e_gasto"),
    _migracao("mk7a8b9c0d1e_memoria_indice_gatilho_metadata"),
]


class Banco:
    def __init__(self, engine):
        self.engine = engine
        self.get_session = async_sessionmaker(engine, expire_on_commit=False)


def _rodar(conn, passo: str, migracoes) -> None:
    """Sobe na ordem da lista e desce na ordem inversa, como o alembic."""
    with Operations.context(MigrationContext.configure(conn)):
        for migracao in (migracoes if passo == "upgrade" else list(reversed(migracoes))):
            getattr(migracao, passo)()


@asynccontextmanager
async def _banco(migracoes=None):
    schema = "indice_teste_" + uuid4().hex[:12]
    admin = create_async_engine(DSN)
    async with admin.begin() as conn:
        await conn.execute(text(f"CREATE SCHEMA {schema}"))
    engine = create_async_engine(DSN, connect_args={"server_settings": {"search_path": f"{schema},public"}})
    try:
        async with engine.begin() as conn:
            # Tudo o que a migração cria precisa cair no schema descartável.
            assert await conn.scalar(text("SELECT current_schema()")) == schema
            await conn.execute(text(
                "CREATE TABLE conversation_session (id uuid PRIMARY KEY, user_id uuid, session_metadata jsonb, service text)"
            ))
            await conn.execute(text("""
                CREATE TABLE conversation_message (
                    id uuid PRIMARY KEY,
                    session_id uuid REFERENCES conversation_session ON DELETE CASCADE,
                    user_id uuid, content text, role text, tool_call_id text,
                    created_at timestamp, msg_metadata jsonb
                )
            """))
            await conn.execute(text("""
                CREATE TABLE stored_file (
                    id uuid PRIMARY KEY, user_id uuid, status text, name text,
                    sha256 text, expires_at timestamp, mime text DEFAULT 'application/octet-stream',
                    size_bytes bigint DEFAULT 0, session_id uuid, origin text,
                    retention text, created_at timestamp DEFAULT now(), meta_json jsonb,
                    last_accessed_at timestamp, access_count integer
                )
            """))
            await conn.execute(text("""
                CREATE TABLE agent_job (id uuid PRIMARY KEY, user_id uuid, session_id uuid, status text)
            """))
            await conn.run_sync(_rodar, "upgrade", MIGRACOES if migracoes is None else migracoes)
        yield Banco(engine)
    finally:
        await engine.dispose()
        async with admin.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        await admin.dispose()


class Provedor:
    """OpenRouter falsa: anota cada entrada cobrada; recusa VENENO; pode cair inteira."""

    def __init__(self):
        self.cobradas: list[str] = []
        self.chamadas = 0
        self.status_global: int | None = None
        self.depois_de: int = 0

    def __call__(self, request):
        self.chamadas += 1
        corpo = json.loads(request.content)
        if self.status_global and self.chamadas > self.depois_de:
            return httpx.Response(self.status_global, json={"error": {"code": self.status_global}})
        if any("VENENO" in entrada for entrada in corpo["input"]):
            return httpx.Response(400, json={"error": {"code": 400}})
        self.cobradas += corpo["input"]
        tokens = sum(len(e.encode()) // 4 + 1 for e in corpo["input"])
        return httpx.Response(200, json={
            "data": [
                {"index": i, "embedding": [b + 1.0 for b in hashlib.sha256(e.encode()).digest()[:DIMS]]}
                for i, e in enumerate(corpo["input"])
            ],
            "usage": {"total_tokens": tokens, "cost": tokens * 0.08 / 1_000_000},
        })


def _servico(banco, provedor, **kwargs):
    service = indice.IndiceDeContextoService(banco, "mock", "https://example.invalid/v1", **kwargs)
    service.client = httpx.AsyncClient(
        transport=httpx.MockTransport(provedor), base_url="https://example.invalid/v1/",
    )
    return service


def _config(**kwargs):
    base = {"dimensoes": DIMS, "user_min_chars": 1, "assistant_min_chars": 1, "modo": "sombra"}
    return IndiceDeContexto(**(base | kwargs))


async def _conta(banco) -> tuple:
    user, sessao = uuid4(), uuid4()
    async with banco.get_session() as s:
        await s.execute(text("INSERT INTO conversation_session (id, user_id) VALUES (:s, :u)"), {"s": sessao, "u": user})
        await s.commit()
    return user, sessao


async def _mensagem(banco, sessao, conteudo: str, data: datetime | None = None, *,
                    role="user", metadata=None):
    mid = uuid4()
    async with banco.get_session() as s:
        await s.execute(text("""
            INSERT INTO conversation_message (id, session_id, content, role, created_at, msg_metadata)
            VALUES (:id, :s, :c, :role, :d, CAST(:metadata AS jsonb))
        """), {
            "id": mid, "s": sessao, "c": conteudo, "d": data or datetime.now(),
            "role": role, "metadata": json.dumps(metadata) if metadata is not None else None,
        })
        await s.commit()
    return mid


async def _fila(banco, mid):
    async with banco.get_session() as s:
        return (await s.execute(text(
            "SELECT versao, tentativas, erro, proxima_em > now() AS esperando "
            "FROM memoria_indice_trabalho WHERE mensagem_id = :id"
        ), {"id": mid})).mappings().first()


async def _indexadas(banco) -> set:
    async with banco.get_session() as s:
        return set((await s.execute(text("SELECT DISTINCT mensagem_id FROM memoria_indice"))).scalars())


async def _marcar(banco, mid, patch: dict):
    async with banco.get_session() as s:
        await s.execute(text("""
            UPDATE conversation_message
            SET msg_metadata = COALESCE(msg_metadata, CAST('{}' AS jsonb)) || CAST(:patch AS jsonb)
            WHERE id = :id
        """), {"id": mid, "patch": json.dumps(patch)})
        await s.commit()


async def test_aviso_calado_depois_de_indexado_sai_pelo_gatilho_e_entrada_automatica_nem_entra():
    async with _banco() as banco:
        user, sessao = await _conta(banco)
        antiga = await _mensagem(banco, sessao, "aviso antigo da rotina", role="assistant")
        final = await _mensagem(banco, sessao, "resposta visível da rotina", role="assistant",
                                metadata={"source": "schedule"})
        await _mensagem(banco, sessao, "entrada automática da rotina", metadata={"source": "schedule"})

        provedor = Provedor()
        config = _config(contas=[user])
        async with _servico(banco, provedor) as service:
            assert await service.processar_lote(config) == (3, 2)
            assert await _indexadas(banco) == {antiga, final}
            # A agenda marca a resposta DEPOIS de gravada (scheduler/runners.py).
            await _marcar(banco, antiga, {"silenced": "aviso repetido"})
            assert await _indexadas(banco) == {final}
            assert (await _fila(banco, antiga))["versao"] is None
            assert await service.processar_lote(config) == (1, 0)
            achados = await service.buscar("rotina", user, config, limite=5)

        assert sorted(provedor.cobradas) == [
            "aviso antigo da rotina", "resposta visível da rotina", "rotina",
        ]
        assert await _indexadas(banco) == {final}
        assert (await _fila(banco, antiga))["versao"] is not None
        assert [r["mensagem_id"] for r in achados] == [final]


async def test_outra_chave_do_metadata_nao_reenfileira_nem_cobra_de_novo():
    async with _banco() as banco:
        user, sessao = await _conta(banco)
        mid = await _mensagem(banco, sessao, "fala que fica no índice")
        provedor = Provedor()
        config = _config(contas=[user])
        async with _servico(banco, provedor) as service:
            assert await service.processar_lote(config) == (1, 1)
            versao = (await _fila(banco, mid))["versao"]
            await _marcar(banco, mid, {"state_saved": True})
            assert (await _fila(banco, mid))["versao"] == versao
            assert await service.processar_lote(config) == (0, 0)
        assert provedor.cobradas == ["fala que fica no índice"]
        assert await _indexadas(banco) == {mid}


async def test_migracao_limpa_trechos_de_turnos_internos_ja_gravados():
    """Legado gravado antes da regra: a migração tira os trechos sem chamar o provedor de novo."""
    async with _banco(MIGRACOES[:2]) as banco:
        user, sessao = await _conta(banco)
        fala = await _mensagem(banco, sessao, "fala de verdade")
        resposta = await _mensagem(banco, sessao, "resultado da agenda", role="assistant",
                                   metadata={"source": "schedule"})
        entrada = await _mensagem(banco, sessao, "[Continuação automática] job terminou",
                                  metadata={"source": "schedule"})
        calada = await _mensagem(banco, sessao, "aviso calado", role="assistant",
                                 metadata={"silenced": "estado igual ao anterior"})
        async with banco.get_session() as s:
            for mid in (fala, resposta, entrada, calada):
                await s.execute(text("""
                    INSERT INTO memoria_indice
                        (mensagem_id, posicao, inicio, trecho, data, versao, modelo, dimensoes, vetor)
                    VALUES (:id, 0, 0, 'legado', now(), 'v', 'm', :d, CAST(:vetor AS vector))
                """), {"id": mid, "d": DIMS, "vetor": str([1.0] * DIMS)})
                await s.execute(text(
                    "UPDATE memoria_indice_trabalho SET versao = 'v' WHERE mensagem_id = :id"
                ), {"id": mid})
            await s.commit()

        async with banco.engine.begin() as conn:
            await conn.run_sync(_rodar, "upgrade", MIGRACOES[2:])

        assert await _indexadas(banco) == {fala, resposta}
        assert (await _fila(banco, entrada))["versao"] == "v"


async def test_so_as_contas_autorizadas_vao_ao_provedor_na_gravacao_no_historico_e_na_busca():
    async with _banco() as banco:
        a, sessao_a = await _conta(banco)
        b, sessao_b = await _conta(banco)
        async with banco.get_session() as s:
            await s.execute(text("ALTER TABLE conversation_message DISABLE TRIGGER memoria_indice_enfileirar"))
            await s.commit()
        antiga_a = await _mensagem(banco, sessao_a, "antiga da conta A sobre a bicicleta", datetime(2025, 1, 2))
        antiga_b = await _mensagem(banco, sessao_b, "antiga da conta B, nunca enviada", datetime(2025, 1, 2))
        async with banco.get_session() as s:
            await s.execute(text("ALTER TABLE conversation_message ENABLE TRIGGER memoria_indice_enfileirar"))
            await s.commit()
        nova_a = await _mensagem(banco, sessao_a, "nova da conta A sobre o mix de sábado")
        nova_b = await _mensagem(banco, sessao_b, "nova da conta B, também fora")

        provedor = Provedor()
        config = _config(contas=[a])
        async with _servico(banco, provedor) as service:
            assert await service.processar_lote(_config()) == (0, 0)  # sem contas: nada
            assert await service.processar_lote(config) == (1, 1)
            assert await service.processar_lote(config, historico=True) == (1, 1)
            assert await service.processar_lote(config, historico=True) == (0, 0)
            achados = await service.buscar("mix de sábado", a, config, limite=5)
            assert await service.buscar("qualquer coisa", b, config, limite=5) == []

        assert {r["mensagem_id"] for r in achados} == {nova_a, antiga_a}
        assert await _indexadas(banco) == {nova_a, antiga_a}
        assert not any("conta B" in e for e in provedor.cobradas)
        assert (await _fila(banco, nova_b))["versao"] is None
        assert await _fila(banco, antiga_b) is None  # o histórico de B nem entra na fila
        async with banco.get_session() as s:
            livro = (await s.execute(text("SELECT origem, chamadas, custo_usd FROM memoria_indice_gasto"))).all()
        # Gravação e busca, cada uma na sua conta (fai_20261207_v9x5).
        assert sorted((o, c) for o, c, _ in livro) == [("busca", 1), ("diario", 2)]
        assert all(custo > 0 for _, _, custo in livro)


async def test_recall_vetorial_cota_a_melhor_distancia_e_exclui_trechos_distantes():
    async with _banco() as banco:
        dono, sessao_a = await _conta(banco)
        sessao_b, sessao_c = uuid4(), uuid4()
        async with banco.get_session() as s:
            for sessao in (sessao_b, sessao_c):
                await s.execute(text("INSERT INTO conversation_session (id,user_id) VALUES (:s,:u)"),
                                {"s": sessao, "u": dono})
            await s.commit()
        config = _config(contas=[dono], recall_distancia_maxima=0.55)
        casos = [
            (sessao_a, datetime(2026, 11, 1), "o sedã azul", [1.0, 0.0, 0.0, 0.0]),
            (sessao_a, datetime(2026, 12, 4), "bicicleta azul", [0.8, 0.6, 0.0, 0.0]),
            (sessao_b, datetime(2026, 12, 5), "automóvel elétrico", [0.6, 0.8, 0.0, 0.0]),
            (sessao_c, datetime(2026, 12, 6), "resultado do futebol", [0.0, 1.0, 0.0, 0.0]),
        ]
        for sessao, data, trecho, vetor in casos:
            mid = await _mensagem(banco, sessao, trecho, data)
            async with banco.get_session() as s:
                await s.execute(text("""
                    INSERT INTO memoria_indice
                        (mensagem_id, posicao, inicio, trecho, data, versao, modelo, dimensoes, vetor)
                    VALUES (:id, 0, 0, :trecho, :data, :versao, :modelo, :dimensoes, CAST(:vetor AS vector))
                """), {
                    "id": mid, "trecho": trecho, "data": data, "versao": indice._versao(config),
                    "modelo": config.modelo, "dimensoes": DIMS, "vetor": str(vetor),
                })
                await s.commit()
        async with _servico(banco, Provedor()) as service:
            acertos = await service.buscar_vetor(
                "carro de passeio", [1.0, 0.0, 0.0, 0.0], dono, config,
                limite=4, limite_por_sessao=1,
            )
            seguinte = await service.buscar_vetor(
                "carro de passeio", [1.0, 0.0, 0.0, 0.0], dono, config,
                limite=4, limite_por_sessao=1, sessoes_ja_exibidas=(sessao_a,),
            )
        assert [r["trecho"] for r in acertos] == ["o sedã azul", "automóvel elétrico"]
        assert [r["trecho"] for r in seguinte] == ["automóvel elétrico"]


async def test_mensagem_recusada_espera_sem_segurar_nem_cobrar_de_novo_as_outras():
    async with _banco() as banco:
        a, sessao = await _conta(banco)
        m1 = await _mensagem(banco, sessao, "primeira, normal")
        m2 = await _mensagem(banco, sessao, "segunda, com VENENO")
        m3 = await _mensagem(banco, sessao, "terceira, normal")
        provedor = Provedor()
        config = _config(contas=[a], tentativas_max=3, espera_base_s=60, espera_max_s=600)
        async with _servico(banco, provedor) as service:
            assert await service.processar_lote(config) == (3, 2)
            # lote (recusado) + m1 + m2 (recusada) + sonda + m3
            assert provedor.chamadas == 5
            assert provedor.cobradas.count("primeira, normal") == 1
            assert provedor.cobradas.count("terceira, normal") == 1
            assert await _indexadas(banco) == {m1, m3}
            fila = await _fila(banco, m2)
            assert (fila["tentativas"], fila["erro"], fila["esperando"]) == (1, "OpenRouter HTTP 400", True)

            assert await service.processar_lote(config) == (0, 0)  # em espera: nenhuma chamada
            assert provedor.chamadas == 5

            for _ in range(2):  # vencida a espera, tenta de novo até o limite
                async with banco.get_session() as s:
                    await s.execute(text("UPDATE memoria_indice_trabalho SET proxima_em = now() - interval '1 second'"))
                    await s.commit()
                assert await service.processar_lote(config) == (1, 0)
            assert (await _fila(banco, m2))["tentativas"] == 3
            assert await service.pendencias(config) == {"recusadas": 1, "em_espera": 0, "prontas": 0}
            async with banco.get_session() as s:
                await s.execute(text("UPDATE memoria_indice_trabalho SET proxima_em = now() - interval '1 second'"))
                await s.commit()
            chamadas = provedor.chamadas
            assert await service.processar_lote(config) == (0, 0)  # recusada de vez
            assert provedor.chamadas == chamadas

            # Texto novo é outra chance: o gatilho zera as tentativas.
            async with banco.get_session() as s:
                await s.execute(text("UPDATE conversation_message SET content = 'segunda, corrigida' WHERE id = :id"), {"id": m2})
                await s.commit()
            assert (await _fila(banco, m2))["tentativas"] == 0
            assert await service.processar_lote(config) == (1, 1)
        assert await _indexadas(banco) == {m1, m2, m3}


async def test_falha_do_provedor_guarda_o_que_deu_certo_e_nao_culpa_mensagem():
    async with _banco() as banco:
        a, sessao = await _conta(banco)
        m1 = await _mensagem(banco, sessao, "uma")
        m2 = await _mensagem(banco, sessao, "duas")
        provedor = Provedor()
        provedor.status_global, provedor.depois_de = 429, 1
        config = _config(contas=[a], lote_trechos=1)
        async with _servico(banco, provedor) as service:
            with pytest.raises(indice.FalhaDoProvedor, match="429"):
                await service.processar_lote(config)
            assert await _indexadas(banco) == {m1}
            fila = await _fila(banco, m2)
            assert (fila["tentativas"], fila["erro"]) == (0, None)

            provedor.status_global = None
            assert await service.processar_lote(config) == (1, 1)
        assert provedor.cobradas == ["uma", "duas"]


async def test_provedor_que_recusa_ate_a_sonda_e_falha_global():
    async with _banco() as banco:
        a, sessao = await _conta(banco)
        m1 = await _mensagem(banco, sessao, "qualquer")
        provedor = Provedor()
        provedor.status_global = 400
        async with _servico(banco, provedor) as service:
            with pytest.raises(indice.FalhaDoProvedor, match="sonda"):
                await service.processar_lote(_config(contas=[a]))
        assert (await _fila(banco, m1))["tentativas"] == 0


async def test_teto_do_dia_vale_entre_processos_e_o_preenchimento_tem_o_seu():
    async with _banco() as banco:
        a, sessao = await _conta(banco)
        await _mensagem(banco, sessao, "texto")
        config = _config(contas=[a], teto_usd_dia=0.001)
        async with banco.get_session() as s:
            await s.execute(text(
                "INSERT INTO memoria_indice_gasto (dia, origem, custo_usd) VALUES (:dia, 'diario', 0.001)"
            ), {"dia": indice._hoje(config)})
            await s.commit()
        provedor = Provedor()
        async with _servico(banco, provedor) as service:
            with pytest.raises(indice.TetoDeCusto):
                await service.processar_lote(config)
        assert provedor.chamadas == 0
        async with _servico(banco, provedor, teto_execucao_usd=Decimal("0.01")) as service:
            assert await service.processar_lote(config) == (1, 1)
        async with banco.get_session() as s:
            origens = dict((await s.execute(text("SELECT origem, chamadas FROM memoria_indice_gasto"))).all())
        assert origens == {"diario": 0, "preenchimento": 1}


async def test_migracao_mantem_a_gravacao_antiga_e_volta_atras():
    async with _banco() as banco:
        a, sessao = await _conta(banco)
        mid = await _mensagem(banco, sessao, "texto")
        async with banco.engine.begin() as conn:
            # Como grava o código anterior (e o preenchimento agendado de 05/12): três colunas.
            await conn.execute(text("DELETE FROM memoria_indice_trabalho"))
            await conn.execute(text(
                "INSERT INTO memoria_indice_trabalho (mensagem_id, data, historico) VALUES (:id, now(), true)"
            ), {"id": mid})
            await conn.execute(text("UPDATE memoria_indice_trabalho SET versao = 'v' WHERE mensagem_id = :id"), {"id": mid})
            await conn.run_sync(_rodar, "downgrade", MIGRACOES[1:])
            colunas = set((await conn.execute(text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'memoria_indice_trabalho' AND table_schema = current_schema()"
            ))).scalars())
            assert colunas == {"mensagem_id", "data", "historico", "versao"}
            await conn.execute(text("UPDATE conversation_message SET content = 'outro' WHERE id = :id"), {"id": mid})
            await conn.run_sync(_rodar, "upgrade", MIGRACOES[1:])
        fila = await _fila(banco, mid)
        assert (fila["versao"], fila["tentativas"]) == (None, 0)


async def test_leituras_de_arquivo_e_conclusao_recuperadas_com_origem_e_revisao(monkeypatch):
    from core.memory import leituras_indice as fontes
    from core.memory.indice_prompt import buscar_para_prompt
    from shared.ajustes import Ajustes
    from shared.types import RotuloIndice

    migracao = _migracao("mm9b0c1d2e3f_memoria_indice_leituras")
    async with _banco([*MIGRACOES, migracao]) as banco:
        dono, sessao = await _conta(banco)
        outro_dono, outra_sessao = await _conta(banco)
        sessao_irrelevante = uuid4()
        arquivo, job = uuid4(), uuid4()
        config = _config(
            contas=[dono, outro_dono], modo="ligado", leituras=True, max_trechos=1,
            busca_sombra_dono=str(dono),
        )
        monkeypatch.setattr(fontes, "ajustes", lambda: Ajustes(indice=config))
        async with banco.get_session() as db:
            await db.execute(text("INSERT INTO stored_file VALUES (:id, :dono, 'available', 'foto.png', 'abc', NULL)"),
                             {"id": arquivo, "dono": dono})
            await db.execute(text("INSERT INTO agent_job VALUES (:id, :dono, :sessao, 'completed')"),
                             {"id": job, "dono": dono, "sessao": sessao})
            await db.execute(text("INSERT INTO conversation_session (id, user_id) VALUES (:id, :dono)"),
                             {"id": sessao_irrelevante, "dono": dono})
            await db.commit()

        foto = fontes.Leitura("file_olhar", "A etiqueta registra o código ZX-581.", arquivo_id=arquivo)
        cauda = fontes.Leitura("file_read", "Introdução. " * 100 + "Fim da leitura TEMPESTIVA.",
                               "3–56", arquivo_id=arquivo)
        v1 = fontes.Leitura("conclusao", "Resultado validado: 21 unidades.", job_id=job, data=datetime(2026, 12, 2))
        v2 = fontes.Leitura("conclusao", "Resultado validado: 43 unidades.", job_id=job, data=datetime(2026, 12, 3))
        await fontes.registrar(banco, outro_dono, outra_sessao, foto)
        await fontes.registrar(banco, dono, outra_sessao, foto)
        await fontes.registrar(banco, dono, sessao, foto, cauda, foto, v1, v2)
        await fontes.registrar(banco, dono, sessao, foto, v2)

        assert list(await fontes.resumos(banco, dono, sessao, [str(arquivo)])) == [str(arquivo)]
        assert not await fontes.resumos(banco, outro_dono, outra_sessao, [str(arquivo)])
        provedor = Provedor()
        async with _servico(banco, provedor) as service:
            assert (await service.processar_lote(config))[0] == 4
            assert await service.processar_lote(config) == (0, 0)
            args = dict(user_id=dono, sessao=sessao, config=config, limite=10, inicio=None, fim=None)

            foto_vetor = (await service.embeddings_de_busca([foto.conteudo], dono, config))[0]
            foto_hit = (await service.buscar_leituras(**args, vetor=foto_vetor))[0]
            assert foto_hit["arquivo_id"] == arquivo and foto_hit["origem"] == "file_olhar"
            assert (await service.buscar_leituras(**args, termos=("TEMPESTIVA",)))[0]["localizador"] == "3–56"
            assert not await service.buscar_leituras(**(args | {"sessao": sessao_irrelevante}), termos=("ZX-581",))
            assert not await service.buscar_leituras(
                **(args | {"user_id": outro_dono, "sessao": outra_sessao}), termos=("ZX-581",),
            )
            assert not await service.buscar_leituras(
                **(args | {"config": config.model_copy(update={"leituras": False})}), termos=("ZX-581",),
            )
            atual = await service.buscar_leituras(**args, termos=("Resultado",))
            antigo = await service.buscar_leituras(**(args | {"fim": datetime(2026, 12, 3)}), termos=("Resultado",))
            assert [(r["job_id"], r["trecho"]) for r in atual] == [(job, v2.conteudo)]
            assert [r["trecho"] for r in antigo] == [v1.conteudo]

            rotulo = RotuloIndice(nivel="N1", passado="atual", fontes=["arquivos"], termos_exatos=["ZX-581"])
            prompt = await buscar_para_prompt(
                service, original="Código da etiqueta ZX-581?", rotulo=rotulo, dono=dono,
                sessao=sessao, config=config, contar_tokens=lambda s: len(s.split()), consolidar_em_sombra=True,
            )
            assert foto.conteudo in prompt.texto and str(arquivo) in prompt.texto
            assert any(e.origem == "leituras" for e in prompt.evidencias)

            async with banco.get_session() as db:
                await db.execute(text("UPDATE stored_file SET status='deleted' WHERE id = :id"), {"id": arquivo})
                await db.commit()
                assert await db.scalar(text("SELECT count(*) FROM memoria_indice_leitura WHERE arquivo_id IS NOT NULL")) == 0
            assert await service.buscar_leituras(**args, termos=("ZX-581", "TEMPESTIVA")) == []
            assert await fontes.resumos(banco, dono, sessao, [str(arquivo)]) == {}

        async with banco.engine.begin() as conn:
            await conn.run_sync(_rodar, "downgrade", [migracao])
            assert await conn.scalar(text("SELECT to_regclass('memoria_indice_leitura')")) is None
            assert await conn.scalar(text("SELECT to_regclass('memoria_indice')")) is not None


async def test_arquivos_do_catalogo_novos_e_historicos_entram_na_busca_com_origem(monkeypatch, tmp_path):
    from core.files.store import FileStore
    from core.memory.indice_prompt import buscar_para_prompt
    from shared.types import RotuloIndice
    from tests.test_indice_extracao_arquivos import pdf_de_teste, xlsx_de_teste

    f9b = _migracao("mn0c1d2e3f4a_memoria_indice_arquivos")
    async with _banco() as banco:
        dono, sessao = await _conta(banco)
        outro, outra_sessao = await _conta(banco)
        conf = _config(contas=[dono, outro], arquivos=True, modo="ligado")
        historico = False
        monkeypatch.setattr(indice, "janela_preenchimento", lambda _: historico)
        store = FileStore(db=banco, root=str(tmp_path))
        antigo = await store.ingest_bytes(
            xlsx_de_teste(), name="inventario.xlsx", origin="job", user_id=dono, retention="perm",
        )
        async with banco.engine.begin() as conn:
            await conn.run_sync(_rodar, "upgrade", [f9b])

        pdf = await store.ingest_bytes(
            pdf_de_teste("Capa", "Inspecao da valvula BX-42"), name="anexo.pdf",
            origin="upload-desktop", user_id=dono, session_id=outra_sessao,
        )
        privado = await store.ingest_bytes(
            b"A credencial ficticia BX-42 aparece aqui.", name="segundo.txt",
            origin="email", user_id=outro, session_id=outra_sessao,
        )
        imagem = await store.ingest_bytes(
            b"sem OCR", name="foto.png", origin="whatsapp", user_id=dono,
        )
        await store.ingest_bytes(b"nao indexar BX-42", name="anonimo.txt", origin="url")
        await store.ingest_bytes(
            b"fora da lista BX-42", name="outra-conta.txt", origin="url", user_id=uuid4(),
        )

        provedor = Provedor()
        async with _servico(banco, provedor, caminho_blob=store.blob_path) as service:
            args = dict(user_id=dono, config=conf, limite=10, inicio=None, fim=None)
            assert await service.processar_arquivo(conf.model_copy(update={"arquivos": False})) == (0, 0)
            assert await service.processar_arquivo(conf) == (1, 2)
            assert await service.processar_arquivo(conf) == (1, 1)
            assert await service.processar_arquivo(conf) == (1, 0)
            assert await service.processar_arquivo(conf) == (0, 0)
            assert provedor.cobradas == ["Capa", "Inspecao da valvula BX-42", "A credencial ficticia BX-42 aparece aqui."]
            async with banco.get_session() as db:
                assert await db.scalar(text(
                    "SELECT erro FROM memoria_indice_arquivo WHERE arquivo_id = :id"
                ), {"id": imagem.id}) == "formato"

            achados = await service.buscar_arquivos(**args, termos=("BX-42",))
            assert [(r["arquivo_id"], r["localizador"]) for r in achados] == [(pdf.id, "página 2")]
            assert [r["arquivo_id"] for r in await service.buscar_arquivos(
                **(args | {"user_id": outro}), termos=("BX-42",),
            )] == [privado.id]
            assert not await service.buscar_arquivos(**(args | {"fim": datetime(2020, 1, 1)}), termos=("BX-42",))

            rotulo = RotuloIndice(nivel="N1", passado="outra", fontes=["arquivos"], termos_exatos=["BX-42"])
            rota = dict(
                original="Qual arquivo fala da válvula BX-42?", rotulo=rotulo, dono=dono,
                sessao=sessao, config=conf, contar_tokens=lambda s: len(s.split()),
                chat_vazio=True, consolidar_em_sombra=True,
            )
            prompt = await buscar_para_prompt(service, **rota)
            assert "anexo.pdf" in prompt.texto and "página 2" in prompt.texto
            assert "> Inspecao da valvula BX-42" in prompt.texto
            assert "segundo.txt" not in prompt.texto
            assert prompt.origens_de_fora_no_texto == ("conteudo_arquivo",)
            assert all(e.de_fora for e in prompt.evidencias if e.origem == "arquivos")
            assert prompt.diario["selecionados"][0]["arquivo"] == str(pdf.id)
            assert any(e.origem == "arquivos" and "página 2" in e.escopo for e in prompt.evidencias)
            provedor.status_global = 503
            degradado = await buscar_para_prompt(service, **rota)
            assert degradado.diario["status"] == "degradado" and "página 2" in degradado.texto
            provedor.status_global = None
            assert not (await buscar_para_prompt(
                service, **(rota | {"rotulo": rotulo.model_copy(update={"fontes": ("conversas",)})}),
            )).texto

            historico = True
            await service.processar_arquivo(conf)
            historico = False
            assert await service.processar_arquivo(conf) == (0, 0)
            historico = True
            assert await service.processar_arquivo(conf) == (1, 1)
            vetor, = await service.embeddings_de_busca(["Válvula BX-42 | inspeção | 3"], dono, conf)
            resposta = await service.buscar_arquivos(**args, vetor=vetor)
            assert resposta[0]["arquivo_id"] == antigo.id
            assert resposta[0]["localizador"] == "aba Revisões, linha 8"

            async with banco.get_session() as db:
                await db.execute(text(
                    "UPDATE stored_file SET expires_at = timestamp '2000-01-01' WHERE id = :id",
                ), {"id": pdf.id})
                await db.commit()
            assert {r["arquivo_id"] for r in await service.buscar_arquivos(**args, termos=("BX-42",))} == {antigo.id}
            await store.delete(antigo.id)
            async with banco.get_session() as db:
                assert await db.scalar(text(
                    "SELECT count(*) FROM memoria_indice_arquivo_trecho WHERE arquivo_id = :id",
                ), {"id": antigo.id}) == 0
                await db.execute(text("DELETE FROM stored_file WHERE id = :id"), {"id": pdf.id})
                await db.commit()
                assert await db.scalar(text(
                    "SELECT count(*) FROM memoria_indice_arquivo_trecho WHERE arquivo_id = :id",
                ), {"id": pdf.id}) == 0

        async with banco.engine.begin() as conn:
            await conn.run_sync(_rodar, "downgrade", [f9b])
            assert await conn.scalar(text("SELECT to_regclass('memoria_indice_arquivo')")) is None
            assert await conn.scalar(text("SELECT count(*) FROM stored_file")) > 0
            await conn.run_sync(_rodar, "upgrade", [f9b])


async def test_arquivo_revalidado_depois_dos_embeddings_e_falha_transitoria(monkeypatch, tmp_path):
    from core.files.store import FileStore

    f9b = _migracao("mn0c1d2e3f4a_memoria_indice_arquivos")
    monkeypatch.setattr(indice, "janela_preenchimento", lambda _: False)
    async with _banco([*MIGRACOES, f9b]) as banco:
        dono, _ = await _conta(banco)
        outro, _ = await _conta(banco)
        conf = _config(contas=[dono], arquivos=True)
        store = FileStore(db=banco, root=str(tmp_path))
        ficha = await store.ingest_bytes(b"OS-123", name="dados.txt", origin="url", user_id=dono)
        provedor = Provedor()
        async with _servico(banco, provedor, caminho_blob=store.blob_path) as service:
            provedor.status_global = 503
            with pytest.raises(indice.FalhaDoProvedor):
                await service.processar_arquivo(conf)
            async with banco.get_session() as db:
                # A falha não é do arquivo: a reserva é desfeita e ele volta sem espera.
                assert (await db.execute(text(
                    "SELECT estado, tentativas, versao, erro, proxima_em FROM memoria_indice_arquivo",
                ))).one() == ("pendente", 0, indice._versao_arquivo(conf), None, None)
            provedor.status_global = None
            embeddings = service.embeddings

            async def transferir(entradas, tipo, config, **kwargs):
                async with banco.get_session() as db:
                    await db.execute(text("UPDATE stored_file SET user_id = :dono WHERE id = :id"),
                                     {"dono": outro, "id": ficha.id})
                    await db.commit()
                return await embeddings(entradas, tipo, config, **kwargs)

            monkeypatch.setattr(service, "embeddings", transferir)
            assert await service.processar_arquivo(conf) == (0, 0)
            assert await service.processar_arquivo(conf) == (0, 0)
            async with banco.get_session() as db:
                assert (await db.execute(text(
                    "SELECT dono_id, estado FROM memoria_indice_arquivo",
                ))).one() == (outro, "pendente")
                assert await db.scalar(text("SELECT count(*) FROM memoria_indice_arquivo_trecho")) == 0


async def _arquivos(banco) -> dict:
    async with banco.get_session() as db:
        linhas = (await db.execute(text("""
            SELECT f.name, a.estado, a.erro, a.tentativas, a.proxima_em > now() AS esperando
            FROM memoria_indice_arquivo AS a JOIN stored_file AS f ON f.id = a.arquivo_id
        """))).all()
    return {nome: tuple(resto) for nome, *resto in linhas}


async def test_arquivo_que_quebra_trava_ou_derruba_a_extracao_nao_para_a_fila(monkeypatch, tmp_path):
    """fai_20261207_rier: exceção fora da lista do extrator subia sem marcar o arquivo, e a
    fila devolvia o mesmo arquivo primeiro para sempre. Travar ou derrubar o processo também."""
    from core.files.store import FileStore

    f9b = _migracao("mn0c1d2e3f4a_memoria_indice_arquivos")
    monkeypatch.setattr(indice, "janela_preenchimento", lambda _: False)
    extrair = indice._trechos_do_arquivo

    def extrator(caminho, arquivo, config):
        if arquivo["name"] == "quebra.txt":
            raise ZeroDivisionError("pypdf em PDF malformado")
        if arquivo["name"] == "trava.txt":
            time.sleep(0.3)
        return extrair(caminho, arquivo, config)

    monkeypatch.setattr(indice, "_trechos_do_arquivo", extrator)
    async with _banco([*MIGRACOES, f9b]) as banco:
        dono, _ = await _conta(banco)
        conf = _config(contas=[dono], arquivos=True, arquivo_extracao_prazo_s=0.05)
        store = FileStore(db=banco, root=str(tmp_path))
        for nome in ("quebra.txt", "trava.txt", "cai.txt", "boa.txt"):
            await store.ingest_bytes(f"conteudo de {nome}".encode(), name=nome, origin="url", user_id=dono)
        provedor = Provedor()
        async with _servico(banco, provedor, caminho_blob=store.blob_path) as service:
            assert await service.processar_arquivo(conf) == (1, 0)
            assert await service.processar_arquivo(conf) == (1, 0)

            # O processo cai no meio do arquivo: nem o fim nem a devolução da reserva acontecem.
            async def cair(arquivo, config):
                raise RuntimeError("processo morto")

            async def nada(*_):
                return None

            monkeypatch.setattr(service, "_indexar_arquivo", cair)
            monkeypatch.setattr(service, "_devolver_arquivo", nada)
            with pytest.raises(RuntimeError):
                await service.processar_arquivo(conf)
            monkeypatch.undo()
            monkeypatch.setattr(indice, "janela_preenchimento", lambda _: False)

            assert await service.processar_arquivo(conf) == (1, 1)
            assert await service.processar_arquivo(conf) == (0, 0)
        assert provedor.cobradas == ["conteudo de boa.txt"]
        assert await _arquivos(banco) == {
            "quebra.txt": ("ignorado", "extracao:ZeroDivisionError", 0, None),
            "trava.txt": ("ignorado", "extracao:prazo", 0, None),
            "cai.txt": ("pendente", "interrompido", 1, True),
            "boa.txt": ("concluido", None, 0, None),
        }


async def test_mudar_limite_ou_teto_nao_tira_arquivo_da_busca_e_so_reabre_os_de_fora(monkeypatch, tmp_path):
    """fai_20261207_fqkg: a versão do arquivo levava limites e o teto do índice. Mudar qualquer
    um tirava o acervo inteiro da busca e pagava tudo de novo."""
    from core.files.store import FileStore

    f9b = _migracao("mn0c1d2e3f4a_memoria_indice_arquivos")
    monkeypatch.setattr(indice, "janela_preenchimento", lambda _: False)
    async with _banco([*MIGRACOES, f9b]) as banco:
        dono, _ = await _conta(banco)
        conf = _config(contas=[dono], arquivos=True, arquivo_max_chars=100)
        store = FileStore(db=banco, root=str(tmp_path))
        dentro = await store.ingest_bytes(b"OS-123 dentro do limite", name="dentro.txt", origin="url", user_id=dono)
        grande = await store.ingest_bytes(("OS-123 " * 40).encode(), name="grande.txt", origin="url", user_id=dono)
        await store.ingest_bytes(b"sem OCR", name="foto.png", origin="url", user_id=dono)
        provedor = Provedor()
        async with _servico(banco, provedor, caminho_blob=store.blob_path) as service:
            while (await service.processar_arquivo(conf))[0]:
                pass
            assert provedor.cobradas == ["OS-123 dentro do limite"]
            assert (await _arquivos(banco))["grande.txt"][:2] == ("ignorado", "texto_extenso")

            async def achados(config):
                linhas = await service.buscar_arquivos(
                    dono, config, limite=5, inicio=None, fim=None, termos=("OS-123",),
                )
                return {linha["arquivo_id"] for linha in linhas}

            # Teto das conversas e receita só das mensagens: nada muda nos arquivos.
            outra = conf.model_copy(update={"teto_usd_dia": 1.0, "max_trechos": 3, "user_min_chars": 500})
            assert await achados(outra) == {dentro.id}
            assert await service.processar_arquivo(outra) == (0, 0)

            # Limite maior, mas o teto dos arquivos não cabe o grande: só ele volta, e fica de fora.
            apertado = conf.model_copy(update={"arquivo_max_chars": 1000, "arquivo_teto_usd_dia": 0.00001})
            assert await achados(apertado) == {dentro.id}
            assert await service.processar_arquivo(apertado) == (1, 0)
            assert await service.processar_arquivo(apertado) == (0, 0)
            assert (await _arquivos(banco))["grande.txt"][:2] == ("ignorado", "teto_por_arquivo")

            folgado = apertado.model_copy(update={"arquivo_teto_usd_dia": 1.0})
            assert await service.processar_arquivo(folgado) == (1, 1)
            assert await service.processar_arquivo(folgado) == (0, 0)
            assert await achados(folgado) == {dentro.id, grande.id}
        assert provedor.cobradas == ["OS-123 dentro do limite", ("OS-123 " * 40).strip()]
        assert (await _arquivos(banco))["foto.png"][:2] == ("ignorado", "formato")
        async with banco.get_session() as db:
            origens = set((await db.execute(text("SELECT origem FROM memoria_indice_gasto"))).scalars())
        assert origens == {"arquivos"}


async def test_previa_da_fatia_lida_diz_as_linhas_e_o_corte(monkeypatch):
    """fai_20261207_8c8c: a prévia no manifesto era só "file_id X: '…'", sem dizer que era a
    fatia das linhas 400–600 nem que o texto foi cortado. O modelo podia tomá-la pelo arquivo."""
    from core.memory import leituras_indice as fontes
    from shared.ajustes import Ajustes

    async with _banco([*MIGRACOES, _migracao("mm9b0c1d2e3f_memoria_indice_leituras")]) as banco:
        dono, sessao = await _conta(banco)
        config = _config(contas=[dono], modo="ligado", leituras=True, busca_sombra_dono=str(dono))
        monkeypatch.setattr(fontes, "ajustes", lambda: Ajustes(indice=config))
        fatia, achado = uuid4(), uuid4()
        async with banco.get_session() as db:
            for id_ in (fatia, achado):
                await db.execute(text("INSERT INTO stored_file VALUES (:id, :dono, 'available', 'dados.csv', 'def', NULL)"),
                                 {"id": id_, "dono": dono})
            await db.commit()
        await fontes.registrar(
            banco, dono, sessao,
            fontes.Leitura("file_read", "Introdução. " * 30, "400–600", arquivo_id=fatia),
            fontes.Leitura("deep_read", "página 3: multa de 2%", "achado:1", arquivo_id=achado),
        )
        resumos = await fontes.resumos(banco, dono, sessao, [str(fatia), str(achado)])

    linha = resumos[str(fatia)].linha("F")
    assert linha.startswith('- file_id F (file_read, só as linhas 400–600): "Introdução. Introdução.')
    assert linha.endswith('…"') and len(resumos[str(fatia)].trecho) == config.leitura_resumo_chars
    assert resumos[str(achado)].linha("A") == (
        '- file_id A (deep_read, um achado da leitura completa): "página 3: multa de 2%"'
    )
