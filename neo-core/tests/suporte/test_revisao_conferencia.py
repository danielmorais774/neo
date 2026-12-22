"""G7 F1 — a conferência em código, com as respostas gravadas do PR #4 do cenário."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from core.suporte.conferencia import (
    FALHOU, NAO_MEDIDO, OK, PENDENTE, SUSPEITO, conferir, linhas_adicionadas,
)
from core.suporte.github import GithubIndisponivel, GithubLeitura, PRVisto

FIX = json.loads((Path(__file__).parent / "fixtures" / "pr4.json").read_text())
REMOTO = "github.com/danielmorais774/forno-azul-demo"


def _pr4() -> PRVisto:
    return PRVisto.de_respostas(FIX["pr"], FIX["files"], FIX["commits"], FIX["runs"], FIX["diff"])


def _status(conf, codigo):
    return [i.status for i in conf.do_codigo(codigo)]


def test_pr4_real_passa_em_tudo_menos_no_c4_que_e_do_sandbox():
    conf = conferir(_pr4(), issue_numero=3, remetente="Maria Silva <maria@cliente.test>")
    for cod in ("C5", "C7", "C8", "S1", "S2", "S3", "S4", "S5"):
        assert _status(conf, cod) == [OK], (cod, [str(i) for i in conf.do_codigo(cod)])
    assert _status(conf, "C4") == [NAO_MEDIDO]
    assert not conf.reprovada and not conf.aprovada  # falta o C4


def test_c8_issue_errada_ou_ausente():
    pr = replace(_pr4(), corpo="sem nada")
    assert _status(conferir(pr, issue_numero=3), "C8") == [FALHOU]
    pr = replace(_pr4(), corpo="Closes #9")
    item = conferir(pr, issue_numero=3).do_codigo("C8")[0]
    assert item.status == FALHOU and "#9" in item.detalhe and "#3" in item.detalhe


def test_c7_commit_fora_do_padrao_e_merge_commit_e_ignorado():
    base = _pr4()
    ruim = [{"sha": "abc1234ffff", "mensagem": "corrige entrega", "merge": False}]
    assert _status(conferir(replace(base, commits=ruim), issue_numero=3), "C7") == [FALHOU]
    com_merge = base.commits + [{"sha": "d" * 40, "mensagem": "Merge branch 'main'", "merge": True}]
    assert _status(conferir(replace(base, commits=com_merge), issue_numero=3), "C7") == [OK]


def test_c5_ci_pendente_vermelho_e_ausente():
    base = _pr4()
    run = dict(base.runs[0])
    assert _status(conferir(replace(base, runs=[]), issue_numero=3), "C5") == [PENDENTE]
    assert _status(conferir(replace(base, runs=[{**run, "status": "in_progress", "conclusion": None}]), issue_numero=3), "C5") == [PENDENTE]
    assert _status(conferir(replace(base, runs=[{**run, "conclusion": "failure"}]), issue_numero=3), "C5") == [FALHOU]
    # o run novo do mesmo workflow vale mais que o velho vermelho
    novo = {**run, "id": run["id"] + 1}
    assert _status(conferir(replace(base, runs=[{**run, "conclusion": "failure"}, novo]), issue_numero=3), "C5") == [OK]
    # run de outro commit não conta
    assert _status(conferir(replace(base, runs=[{**run, "head_sha": "outro"}]), issue_numero=3), "C5") == [PENDENTE]


def test_s3_s4_por_arquivo():
    base = _pr4()
    conf = conferir(replace(base, arquivos=base.arquivos + ["package-lock.json", ".github/workflows/ci.yml", "scripts/x.sh"]), issue_numero=3)
    assert {i.arquivo for i in conf.do_codigo("S3") if i.status == FALHOU} == {"package-lock.json"}
    assert {i.arquivo for i in conf.do_codigo("S4") if i.status == FALHOU} == {".github/workflows/ci.yml", "scripts/x.sh"}
    assert conf.reprovada


def _diff_com(*linhas, arquivo="src/regras/entrega.ts"):
    corpo = "\n".join("+" + x for x in linhas)
    return f"diff --git a/{arquivo} b/{arquivo}\n--- a/{arquivo}\n+++ b/{arquivo}\n@@ -1,1 +10,{len(linhas)} @@\n{corpo}\n"


def test_linhas_adicionadas_acerta_arquivo_e_numero():
    diff = _diff_com("a", "b") + "@@ -30,2 +40,3 @@\n ctx\n-velho\n+novo\n ctx2\n"
    assert linhas_adicionadas(diff) == [
        ("src/regras/entrega.ts", 10, "a"), ("src/regras/entrega.ts", 11, "b"), ("src/regras/entrega.ts", 41, "novo"),
    ]


def test_s2_e_s1_viram_suspeito_com_arquivo_e_linha_sem_repetir_o_segredo():
    segredo = "ghp_" + "a" * 30
    pr = replace(_pr4(), diff=_diff_com("const x = eval(y);", f"const t = '{segredo}';"))
    conf = conferir(pr, issue_numero=3)
    s2 = conf.do_codigo("S2")[0]
    assert (s2.status, s2.arquivo, s2.linha) == (SUSPEITO, "src/regras/entrega.ts", 10)
    s1 = conf.do_codigo("S1")[0]
    assert s1.status == SUSPEITO and s1.linha == 11 and segredo not in str(s1)
    assert not conf.reprovada  # suspeito vai ao revisor, não reprova sozinho


def test_s3_rede_no_codigo_novo():
    pr = replace(_pr4(), diff=_diff_com("const r = await fetch('https://x.test');"))
    item = [i for i in conferir(pr, issue_numero=3).do_codigo("S3") if i.status == FALHOU][0]
    assert item.linha == 10 and "rede" in item.detalhe


@pytest.mark.parametrize("onde", ["corpo", "commit", "diff"])
def test_s5_dado_de_cliente_reprova_sem_repetir_o_dado(onde):
    email = "maria.silva@cliente.test"
    base = _pr4()
    if onde == "corpo":
        pr = replace(base, corpo=base.corpo + f"\nReportado por {email}")
    elif onde == "commit":
        pr = replace(base, commits=[{**base.commits[0], "mensagem": f"fix: x\n\nPedido de {email}"}])
    else:
        pr = replace(base, diff=_diff_com(f"// {email}"))
    item = [i for i in conferir(pr, issue_numero=3).do_codigo("S5") if i.status == FALHOU][0]
    assert email not in str(item) and "e-mail" in item.detalhe


def test_s5_pega_o_nome_do_cliente_e_ignora_co_authored_by():
    base = _pr4()
    pr = replace(base, corpo=base.corpo + "\nA Maria Silva reclamou")
    conf = conferir(pr, issue_numero=3, remetente="Maria Silva <m@c.test>")
    assert [i.status for i in conf.do_codigo("S5")] == [FALHOU]
    com_trailer = [{**base.commits[0], "mensagem": "fix: x\n\nCo-Authored-By: Claude <noreply@anthropic.com>"}]
    assert _status(conferir(replace(base, commits=com_trailer), issue_numero=3), "S5") == [OK]


def test_com_troca_o_c4_pelo_resultado_do_sandbox():
    from core.suporte.conferencia import Item
    conf = conferir(_pr4(), issue_numero=3).com(Item("C4", OK, "falhou na main, passou no PR"))
    assert _status(conf, "C4") == [OK] and conf.aprovada


# ── o cliente ────────────────────────────────────────────────────────────

def _transporte(chamadas):
    def handler(req: httpx.Request) -> httpx.Response:
        chamadas.append((req.url.path, req.url.query.decode(), req.headers["authorization"], req.headers["accept"]))
        p = req.url.path
        if p.endswith("/pulls/4") and "diff" in req.headers["accept"]:
            return httpx.Response(200, text=FIX["diff"])
        if p.endswith("/pulls/4"):
            return httpx.Response(200, json={**FIX["pr"], "merged_at": "2026-11-20T00:00:00Z"})
        if p.endswith("/pulls/4/files"):
            return httpx.Response(200, json=FIX["files"])
        if p.endswith("/pulls/4/commits"):
            return httpx.Response(200, json=FIX["commits"])
        if p.endswith("/actions/runs"):
            return httpx.Response(200, json=FIX["runs"])
        return httpx.Response(404)
    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_cliente_monta_a_foto_so_no_repo_configurado():
    chamadas: list = []
    async with httpx.AsyncClient(transport=_transporte(chamadas)) as http:
        pr = await GithubLeitura("tok", REMOTO, http=http).ver(4)
    assert pr.head_sha == FIX["pr"]["head"]["sha"] and pr.mergeado
    assert pr.arquivos == ["src/regras/__tests__/carrinho.test.ts", "src/regras/entrega.ts"]
    assert all(c[0].startswith("/repos/danielmorais774/forno-azul-demo/") for c in chamadas)
    assert all(c[2] == "Bearer tok" for c in chamadas)
    assert any("head_sha=" + pr.head_sha in c[1] for c in chamadas)


@pytest.mark.asyncio
async def test_cliente_recusa_repo_estranho_e_traduz_403_e_404():
    with pytest.raises(GithubIndisponivel):
        GithubLeitura("tok", "gitlab.com/x/y")
    for status in (403, 404, 500):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r, s=status: httpx.Response(s))) as http:
            with pytest.raises(GithubIndisponivel):
                await GithubLeitura("tok", REMOTO, http=http).ver(4)
