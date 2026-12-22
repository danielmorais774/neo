"""Regressões do cd34a86c (KaBuM, job 193f37ff), por classe de defeito.

1. O validador exigia uma grafia que nenhuma ferramenta mostrava: o preço do
   Dale7 chegava colado por \\u200b no texto da evidência e espaçado na tela.
2. Nota com um campo recusado e outro aceito virava "Evidência recusada", e um
   campo esgotado barrava a nota inteira.
3. O freio de recusas derrubava um job com o contrato já cumprido.
4. Itens da lista nunca abertos (tinta, cabo, SSD SATA) inflavam as pendências
   e afogavam o livro no prompt.
5. A redação usava blocos de ação vazios e negava a confirmação dos conferidos.

Cada classe tem a cena real e pelo menos uma situação de outro site.
"""
import json
from types import SimpleNamespace as NS

import pytest

from core.entrega.adapter import DeliverySession
from core.entrega.evidencia import Reading, prove
from core.entrega.livro import Ledger
from core.entrega.redacao import check_draft, public_gaps, tokens
from core.entrega.termino import confirm_effect, gaps, outcome
from core.jobs.runner_browser_local import _frase_das_abas
from tests.browser_local.test_driver import _driver, _snapshot
from tests.test_delivery_pipeline import contract

DALE7 = "https://www.kabum.com.br/produto/533112/ssd-m-2-nvme-1tb-dale7-future"
# O "Texto para evidência" do passo 22, como o leitor entregou: o contador
# animado separa os dígitos E o rótulo só com ​.
DALE7_TEXT = ("Código 533112\n\nSSD M.2 Nvme 1TB Dale7 Future\n\nVendido e entregue por:CHIP BRASIL\n\n"
              "R$ ​1.118​,89​​à vista no PIX\n\n10x R$ 111,88 s/ juros")
IMG = "https://images.kabum.com.br/produtos/fotos/sync_mirakl/533112/SSD-M-2-Nvme-1TB-Dale7-Future_1714075387_gg.jpg"
NOME = {"valor": "SSD M.2 Nvme 1TB Dale7 Future", "trecho": "SSD M.2 Nvme 1TB Dale7 Future"}
PRECO = {"valor": "R$ 1.118,89", "rotulo": "à vista no PIX"}
CAMPOS = ["nome", "preco", "link", "imagem"]


def dale7_reading(step=22):
    return Reading(DALE7, DALE7_TEXT, step, linked=True, reading_id=f"r{step}",
                   images=({"url": IMG, "owner": DALE7, "label": "Imagem 1"},))


def dale7_snapshot():
    return {"url": DALE7, "evidence_links": True, "evidence_text": DALE7_TEXT,
            "evidence_images": [{"url": IMG, "owner": DALE7, "label": "Imagem 1"}]}


# --- 1. espaço não é prova -------------------------------------------------

@pytest.mark.parametrize("trecho", [
    "R$ 1 . 1 1 8 , 8 9 à vista no PIX",                      # NA TELA AGORA e extract
    "R$ 1.118,89 à vista no PIX",                             # como qualquer um escreve
    "R$ ​1.118​,89​​à vista no PIX",      # cópia do texto da evidência
    "1.118,89 à vista no PIX",                                # sem o símbolo da moeda
])
def test_preco_do_incidente_casa_em_qualquer_grafia_das_ferramentas(trecho):
    e = prove(dale7_reading(), DALE7, "preco", {**PRECO, "trecho": trecho})
    assert e.value == "R$ 1.118,89" and e.source == "pagina_do_item"


@pytest.mark.parametrize("text,raw,erro", [
    # Recortar 100 de 1.100 continua proibido.
    ("Alpha de R$ 1.200,00 por R$ 1.100,00 no PIX", {"valor": "R$ 100,00", "trecho": "100,00 no PIX"}, "recortado"),
    # Valor riscado marcado pelo leitor não vira preço vigente.
    ("Alpha ⟦anterior⟧R$ 1.299,00⟦/anterior⟧ R$ 1.118,89 no PIX", {"valor": "R$ 1.299,00", "trecho": "R$ 1.299,00"}, "riscado"),
    # Preço de outro link continua sendo de outro item.
    ("Alpha R$ 100,00 no PIX ⟦→/b⟧ Beta R$ 90,00 no PIX ⟦/→⟧", {"valor": "R$ 90,00", "trecho": "R$ 90,00 no PIX"}, "outro item"),
    # Trecho que não está na página diz isso, não "dentro de outro link".
    ("Alpha R$ 100,00 no PIX", {"valor": "R$ 100,00", "trecho": "R$ 100,00 no boleto"}, "ausente da leitura"),
    # "pix" dentro de "pixel" não é rótulo.
    ("Monitor pixel R$ 100,00", {"valor": "R$ 100,00", "trecho": "pixel R$ 100,00"}, "à vista exige"),
])
def test_guardas_de_preco_nao_afrouxaram(text, raw, erro):
    with pytest.raises(ValueError, match=erro):
        prove(Reading("https://store.test/a", text, 1, linked=True), "/a", "preco", raw)


def test_outra_loja_nome_colado_por_spans_casa_com_o_nome_escrito():
    # Mesma classe, outro campo: nome montado de spans sem espaço entre eles.
    r = Reading("https://loja.test/p/9", "Fone JBL Tune​520BT Preto\nR$ 199,90 no Pix", 1, linked=True)
    assert prove(r, "/p/9", "nome", {"valor": "Fone JBL Tune 520BT Preto", "trecho": "Fone JBL Tune 520BT Preto"})
    r2 = Reading("https://loja.test/p/9", "Fone JBL Tune520BT Preto", 1, linked=True)
    assert prove(r2, "/p/9", "nome", {"valor": "Fone JBL Tune 520BT Preto", "trecho": "Fone JBL Tune 520BT Preto"})


def test_confirmacao_de_acao_tambem_nao_depende_de_espaco():
    effect = confirm_effect(before="Enviar pedido", after="Pedido​recebido com sucesso", excerpt="Pedido recebido com sucesso",
                            clicked=True, operation_id="op-1", fields=["Nome: Teste"])
    assert effect["confirmed"]
    # O texto que já estava antes continua não sendo confirmação nova.
    again = confirm_effect(before="Pedido recebido com sucesso", after="Pedido  recebido com sucesso",
                           excerpt="Pedido recebido com sucesso", clicked=True, operation_id="op-1", fields=["x"])
    assert not again["confirmed"]


# --- 2. nota parcial -------------------------------------------------------

def _sessao_dale7():
    d = DeliverySession(contract(tipo="coleta", quantidade=1, campos=CAMPOS).model_dump())
    d.read(dale7_snapshot(), tab="D", step=19)
    # Passo 19 do incidente: preço aceito na página do item.
    assert not d.observe({"chave": DALE7, "campos": {"nome": NOME, "preco": {**PRECO, "trecho": "R$ 1.118,89 à vista no PIX"}}}, tab="D")
    return d


def test_campo_novo_entra_mesmo_com_campo_esgotado_na_mesma_nota():
    d = _sessao_dale7()
    ruim = {**PRECO, "trecho": "R$ 9.999,99 à vista no PIX"}
    so_preco = {"chave": DALE7, "campos": {"preco": ruim}}
    assert d.observe(so_preco, tab="D") and d.observe(so_preco, tab="D")
    # Só o campo esgotado, nada novo: continua barrado.
    with pytest.raises(ValueError, match="EVIDENCE_EXHAUSTED"):
        d.observe(so_preco, tab="D")
    # A imagem nova vem junto: a nota passa, a imagem entra, o preço provado fica.
    nota = {"chave": DALE7, "campos": {"nome": NOME, "preco": ruim, "imagem": {"valor": IMG}}}
    errors = d.observe(nota, tab="D")
    assert errors and d.last_progress
    recibo = d.receipt(nota, errors, tab="D")
    assert recibo.startswith("Registrado: imagem.")
    assert "mantido: preco" in recibo and "Este item está completo" in recibo and "Contrato cumprido" in recibo
    result = d.finish("done")
    assert result["outcome"] == "complete"
    assert result["items"][0]["fields"]["preco"]["value"] == "R$ 1.118,89"
    # Reenviar a mesma nota, agora sem nada novo, volta a ser recusa.
    with pytest.raises(ValueError, match="EVIDENCE_EXHAUSTED"):
        d.observe(nota, tab="D")


def test_recusa_sem_nada_novo_continua_comecando_por_evidencia_recusada():
    d = _sessao_dale7()
    nota = {"chave": DALE7, "campos": {"preco": {**PRECO, "trecho": "R$ 9.999,99 à vista no PIX"}}}
    errors = d.observe(nota, tab="D")
    assert errors and not d.last_progress
    recibo = d.receipt(nota, errors, tab="D")
    assert recibo.startswith("Evidência recusada:") and "mantido: preco" in recibo


# --- 3. freio de recusas com o contrato cumprido ----------------------------

@pytest.mark.asyncio
async def test_freio_de_recusas_com_contrato_cumprido_termina_como_done():
    nota = {"action": "note", "args": {"texto": "Dale7", "item": {"chave": DALE7, "campos": {
        "nome": NOME, "preco": {**PRECO, "trecho": "R$ 1 . 1 1 8 , 8 9 à vista no PIX"}, "imagem": {"valor": IMG}}}}}
    lixo = {"action": "voar", "args": {}}
    d = _driver([nota, lixo, lixo, lixo, lixo], snapshot=_snapshot(**dale7_snapshot(), title="Dale7"),
                delivery_contract=contract(tipo="coleta", quantidade=1, campos=CAMPOS).model_dump())
    result = await d.run("confira o SSD Dale7")
    assert result.status == "completed"
    assert result.delivery_result["outcome"] == "complete"
    assert any(s.action == "done" and "contrato já estava cumprido" in (s.detail or "") for s in result.steps)


@pytest.mark.asyncio
async def test_freio_de_recusas_sem_contrato_cumprido_continua_falhando():
    lixo = {"action": "voar", "args": {}}
    d = _driver([lixo] * 4, snapshot=_snapshot(**dale7_snapshot(), title="Dale7"),
                delivery_contract=contract(tipo="coleta", quantidade=1, campos=CAMPOS).model_dump())
    result = await d.run("confira o SSD Dale7")
    assert result.status == "failed"


@pytest.mark.parametrize("termination,esperado", [
    ("failed", "complete"), ("round_limit", "complete"), ("action_limit", "complete"),
    ("error", "complete"), ("timeout", "complete"),
    # Parada por decisão de alguém continua rebaixando.
    ("stopped", "partial"), ("give_up", "partial"), ("cancelled", "partial"),
])
def test_desfecho_vem_do_livro_quando_o_laco_para_sozinho(termination, esperado):
    b = Ledger(contract(tipo="coleta", quantidade=1, campos=CAMPOS))
    assert not b.observe(dale7_reading(), {"chave": DALE7, "campos": {
        "nome": NOME, "preco": {**PRECO, "trecho": "R$ 1.118,89 à vista no PIX"}, "imagem": {"valor": IMG}}})
    assert outcome(b, termination=termination)[0] == esperado


# --- 4. ruído da lista -----------------------------------------------------

LISTA = "https://www.loja.test/busca/ssd?sort=price"
RUIDO = [("/produto/101/cartucho-de-tinta-preto", "Cartucho de Tinta Preto", "12,07"),
         ("/produto/102/cabo-usb-mini", "Cabo USB Mini 1,8m", "12,90"),
         ("/produto/103/ssd-sata-1tb", "SSD SATA 1TB 2.5", "399,90"),
         ("/produto/104/case-para-ssd-m2", "Case para SSD M.2 NVMe", "45,00"),
         ("/produto/105/pelicula-celular", "Película de Celular", "19,90")]
REAL = ("/produto/200/ssd-nvme-1tb-alpha", "SSD NVMe 1TB Alpha", "499,90")
CORTE = ("/produto/300/ssd-nvme-1tb-beta", "SSD NVMe 1TB Beta", "699,90")


def _lista_ordenada():
    links = sorted(RUIDO + [REAL, CORTE], key=lambda x: float(x[2].replace(".", "").replace(",", ".")))
    return " ".join(f"⟦→{k}⟧ {t} R$ {v} no PIX ⟦/→⟧" for k, t, v in links)


def _livro_com_ruido():
    d = DeliverySession(contract(quantidade=1, restricoes=["SSD NVMe"], campos=["nome", "preco", "link"]).model_dump())
    d.ledger.order_min = 5
    d.read({"url": LISTA, "evidence_links": True, "evidence_text": _lista_ordenada(), "scroll": {"y": 0}}, tab="A", step=1)
    url = "https://www.loja.test" + REAL[0]
    d.read({"url": url, "evidence_links": True, "evidence_text": f"{REAL[1]}\nR$ {REAL[2]} no PIX"}, tab="B", step=2)
    assert not d.observe({"chave": url, "campos": {"nome": {"valor": REAL[1], "trecho": REAL[1]},
                                                   "preco": {"valor": "R$ " + REAL[2], "rotulo": "no PIX", "trecho": f"R$ {REAL[2]} no PIX"}}}, tab="B")
    return d


def test_candidatos_da_lista_nunca_abertos_viram_uma_linha_com_chave_curta():
    d = _livro_com_ruido()
    pending = gaps(d.ledger)
    agrupada = [p for p in pending if "sem página aberta nem descarte" in p]
    assert len(agrupada) == 1 and agrupada[0].startswith("5 candidato(s)")
    assert "/produto/101 (Cartucho de Tinta Preto)" in agrupada[0]
    assert not any(p.startswith("conferir ") for p in pending)
    texto = public_gaps(d.finish("done"))
    assert "A lista tinha 5 itens mais baratos que o último colocado que não abri nem descartei" in texto
    assert "nome, preço, endereço" not in texto


def test_descarte_em_lote_pela_chave_curta_fecha_o_contrato():
    d = _livro_com_ruido()
    msg = d.discard({"chaves": ["/".join(k.split("/")[:3]) for k, _, _ in RUIDO],
                     "motivo": "fora_do_criterio:SSD NVMe"}, tab="A")
    assert msg.startswith("Descartei 5 candidato(s)") and "Contrato cumprido" in msg
    result = d.finish("done")
    assert result["outcome"] == "complete" and result["coverage"]["catalog"]
    assert all(c["discard_evidence"]["excerpt"] for c in result["candidates"] if c["discarded"])


def test_descarte_em_lote_nao_aceita_motivo_fora_do_contrato_nem_link_de_outra_leitura():
    d = _livro_com_ruido()
    with pytest.raises(ValueError, match="nenhum descarte"):
        d.discard({"chaves": ["/produto/101"], "motivo": "fora_do_criterio:barato demais"}, tab="A")
    msg = d.discard({"chaves": ["/produto/101", "/produto/999"], "motivo": "fora_do_criterio:SSD NVMe"}, tab="A")
    assert "Descartei 1" in msg and "/produto/999" in msg


def test_livro_no_prompt_poe_o_que_decide_antes_da_lista_longa():
    d = DeliverySession(contract(quantidade=1, restricoes=["SSD NVMe"], campos=["nome", "preco", "link"]).model_dump())
    links = " ".join(f"⟦→/produto/{i}/item-{i}⟧ Acessório {i} R$ {10 + i},00 no PIX ⟦/→⟧" for i in range(120))
    d.read({"url": LISTA, "evidence_links": True, "evidence_text": links}, tab="A", step=1)
    state = d.state_text()
    corpo = state.split("\n", 1)[1]
    assert corpo.index('"ready"') < corpo.index('"pending"') < corpo.index('"lista_sem_pagina"')
    assert '"chave": "/produto/0"' in state  # chave curta, com o título ao lado
    assert len(state) <= d.config.material_max_chars + 200


# --- 5. redação ------------------------------------------------------------

def _resultado_completo_ranqueado():
    d = _livro_com_ruido()
    return d.finish("done")


def test_blocos_de_acao_nao_existem_fora_de_acao():
    result = _resultado_completo_ranqueado()
    assert "confirmacao" not in tokens(result) and "campos" not in tokens(result)
    issues = check_draft("Não houve confirmação de {{confirmacao}} nem de {{campos}}. {{lacunas}}", result)
    assert "referência desconhecida: confirmacao" in issues and "referência desconhecida: campos" in issues


def test_frase_que_nega_confirmacao_nao_usa_a_contagem_dos_conferidos():
    result = _resultado_completo_ranqueado()
    assert result["outcome"] == "partial" and len(result["items"]) == 1
    issues = check_draft("A entrega ficou parcial: os {{quantidade_pedida}} produtos não puderam ser confirmados. {{lacunas}}", result)
    assert "frase nega a confirmação com a contagem dos itens conferidos; use quantidade_faltante" in issues
    issues = check_draft("A entrega ficou parcial: {{quantidade_faltante}} item não foi confirmado. {{lacunas}}", result)
    assert "frase nega a confirmação de itens, mas nenhum item pedido ficou faltando" in issues
    assert not [i for i in check_draft("A entrega ficou parcial: a lista tem itens que não abri. {{lacunas}}", result)
                if "nega" in i]


def test_frase_das_abas_conta_as_abas_das_provas_do_livro():
    outcome_ = NS(abas=[{"rotulo": "A", "origem": "inicial"}, {"rotulo": "B", "origem": "agente"},
                        {"rotulo": "C", "origem": "agente"}, {"rotulo": "D", "origem": "agente"}],
                  notes=["Kingston [aba A]", "WD [aba B]"],
                  delivery_result={"items": [{"fields": {"preco": {"tab": t}}} for t in "BCD"], "candidates": []})
    assert "Abri e li 3 página(s) em abas separadas (B, C, D)" in _frase_das_abas(outcome_)
