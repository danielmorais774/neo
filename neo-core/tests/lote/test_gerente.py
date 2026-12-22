"""O gerente garante um desfecho por item, com adaptador de mentira (docs/busca-por-item-plan.md §4.3)."""
import asyncio
from collections import Counter
from types import SimpleNamespace

import pytest

from core.lote.gerente import Achado, FonteFora, NaoAchou, Pausa, Transitorio, executar
from core.lote.livro import ENTREGUE, FALHOU, NAO_ENCONTRADO, Lote


def cfg(**kw):
    return SimpleNamespace(**{**dict(
        concorrencia=4, tentativa_s=0.3, tentativas_transitorias=1, espera_s=0.0, grupo=12,
        pausa_max_s=60, pausas_max=3), **kw})


class Falso:
    """``regras[(fonte, nome)]``: exceção, corrotina sem argumento ou chave do arquivo."""

    def __init__(self, fontes=("a",), regras=None, limites=None, preparo=None):
        self.fontes, self.regras, self.limites, self.preparo = fontes, regras or {}, limites or {}, preparo
        self.retomadas = []
        self.chamadas, self.grupos, self.agora, self.pico = Counter(), [], Counter(), Counter()

    def limite(self, fonte):
        return self.limites.get(fonte, 99)

    def retomar(self, fonte):
        self.retomadas.append(fonte)

    async def preparar(self, nomes):
        self.grupos.append(list(nomes))
        if self.preparo:
            raise self.preparo

    async def tentar(self, fonte, nome, usadas):
        self.chamadas[fonte, nome] += 1
        for alvo in (fonte, "geral"):
            self.agora[alvo] += 1
            self.pico[alvo] = max(self.pico[alvo], self.agora[alvo])
        try:
            await asyncio.sleep(0.01)
            regra = self.regras.get((fonte, nome), f"{fonte}:{nome}")
            if isinstance(regra, Exception):
                raise regra
            if callable(regra):
                regra = await regra()

            async def guardar():
                return {"file_id": f"id-{nome}", "name": nome}

            return Achado(regra, guardar)
        finally:
            for alvo in (fonte, "geral"):
                self.agora[alvo] -= 1


async def rodar(nomes, adaptador, *, prazo=5.0, ao_terminar=None, lote=None, **kw):
    lote = lote or Lote.de_nomes("imagem", nomes)
    vistos = []

    async def fim(item):
        vistos.append(item.nome)
        if ao_terminar:
            await ao_terminar(item)

    await executar(lote, adaptador, cfg(**kw), ao_terminar=fim, prazo_s=prazo)
    assert lote.terminado, [(i.nome, i.estado) for i in lote.itens]
    return lote, vistos


RACAS = [f"raça {n}" for n in range(15)]


@pytest.mark.asyncio
async def test_quinze_itens_em_paralelo_sem_passar_dos_limites():
    ad = Falso(fontes=("a", "b"), limites={"b": 1}, regras={("a", n): NaoAchou() for n in RACAS[:6]})
    lote, vistos = await rodar(RACAS, ad)
    assert all(i.estado == ENTREGUE for i in lote.itens) and sorted(vistos) == sorted(RACAS)
    assert 2 <= ad.pico["geral"] <= 4 and ad.pico["b"] == 1
    assert [i.nome for i in lote.itens] == RACAS  # a ordem é a da lista, não a da chegada


@pytest.mark.asyncio
async def test_um_item_ruim_nao_derruba_os_outros():
    async def trava():
        await asyncio.sleep(60)

    ad = Falso(regras={
        ("a", "quebra"): RuntimeError("defeito"), ("a", "trava"): trava,
        ("a", "cai"): Transitorio("source_unavailable"), ("a", "nada"): NaoAchou("sem_candidato"),
    })
    lote, _ = await rodar(["quebra", "trava", "cai", "nada", "bom"], ad, tentativa_s=0.05)
    estados = {i.nome: (i.estado, i.motivo) for i in lote.itens}
    assert estados == {
        "quebra": (FALHOU, "erro_interno"), "trava": (FALHOU, "tempo_esgotado"),
        "cai": (FALHOU, "source_unavailable"), "nada": (NAO_ENCONTRADO, "sem_candidato"), "bom": (ENTREGUE, ""),
    }
    assert ad.chamadas["a", "cai"] == 2 and ad.chamadas["a", "nada"] == 1  # só o que passa é repetido


@pytest.mark.asyncio
async def test_so_o_item_que_faltou_desce_a_escada_e_falha_nao_vira_ausencia():
    ad = Falso(fontes=("a", "b"), regras={
        ("a", "x"): NaoAchou(), ("a", "y"): Transitorio("queda"), ("b", "y"): NaoAchou("sem_candidato")})
    lote, _ = await rodar(["w", "x", "y"], ad)
    assert [i.estado for i in lote.itens] == [ENTREGUE, ENTREGUE, FALHOU]
    assert ad.chamadas["b", "w"] == 0 and lote.itens[1].tentativas[0]["fonte"] == "a"
    assert lote.itens[2].motivo == "queda"  # a fonte "a" não respondeu: não dá para dizer que não existe


@pytest.mark.asyncio
async def test_fonte_com_cota_esgotada_sai_do_lote_inteiro():
    ad = Falso(fontes=("a", "b"), limites={"a": 1}, regras={("a", n): FonteFora("cota") for n in RACAS})
    lote, _ = await rodar(RACAS, ad)
    assert all(i.estado == ENTREGUE for i in lote.itens)
    assert sum(q for (fonte, _), q in ad.chamadas.items() if fonte == "a") == 1


@pytest.mark.asyncio
async def test_429_pausa_a_fonte_para_todos_e_retoma_com_a_mesma_prova():
    pedidos = iter([Pausa("rate_limited", 0.05)])

    async def uma_vez():
        for erro in pedidos:
            raise erro
        return f"foto {id(object())}{asyncio.get_running_loop().time()}"

    ad = Falso(fontes=("a", "b"), regras={("a", n): uma_vez for n in RACAS})
    lote, _ = await rodar(RACAS, ad)
    assert all(i.estado == ENTREGUE and i.tentativas[-1]["fonte"] == "a" for i in lote.itens)
    assert ad.retomadas and not any(fonte == "b" for fonte, _ in ad.chamadas)


@pytest.mark.asyncio
async def test_429_que_nao_passa_tira_a_fonte():
    ad = Falso(fontes=("a", "b"), regras={("a", n): Pausa("rate_limited", 0.01) for n in RACAS})
    lote, _ = await rodar(RACAS, ad, pausas_max=2)
    assert all(i.estado == ENTREGUE and i.tentativas[-1]["fonte"] == "b" for i in lote.itens)
    assert sum(q for (fonte, _), q in ad.chamadas.items() if fonte == "a") <= 3 * 4  # 3 levas de no máximo 4


@pytest.mark.asyncio
async def test_o_mesmo_arquivo_nao_serve_a_dois_itens():
    ad = Falso(regras={("a", "x"): "foto", ("a", "y"): "foto"})
    lote, _ = await rodar(["x", "y"], ad)
    assert sorted(i.estado for i in lote.itens) == sorted([ENTREGUE, NAO_ENCONTRADO])
    assert next(i for i in lote.itens if i.estado == NAO_ENCONTRADO).motivo == "arquivo_repetido"


@pytest.mark.asyncio
async def test_prazo_acaba_e_todo_item_tem_desfecho():
    async def lenta():
        await asyncio.sleep(60)

    ad = Falso(regras={("a", "lenta"): lenta})
    lote, vistos = await rodar(["boa", "lenta"], ad, prazo=0.1, tentativa_s=30)
    assert [(i.estado, i.motivo) for i in lote.itens] == [(ENTREGUE, ""), (FALHOU, "prazo")]
    assert sorted(vistos) == ["boa", "lenta"]


@pytest.mark.asyncio
async def test_preparo_em_grupos_e_preparo_que_falha_nao_para_o_lote():
    ad = Falso(preparo=RuntimeError("resolvedor fora"))
    lote, _ = await rodar(RACAS, ad, grupo=6)
    assert [len(g) for g in ad.grupos] == [6, 6, 3] and len(lote.com(ENTREGUE)) == 15


@pytest.mark.asyncio
async def test_grupo_que_levou_429_e_refeito_como_grupo():
    ad = Falso()
    original, vezes = ad.preparar, []

    async def preparar(nomes):
        await original(nomes)
        vezes.append(len(nomes))
        if len(vezes) == 1:
            raise Pausa("rate_limited", 0.01)

    ad.preparar = preparar
    lote, _ = await rodar(["x", "y"], ad)
    assert vezes == [2, 2] and len(lote.com(ENTREGUE)) == 2


@pytest.mark.asyncio
async def test_retomada_so_roda_o_que_faltava():
    lote = Lote.de_nomes("imagem", ["x", "y", "z"])
    lote.itens[0].estado, lote.itens[0].resultado = ENTREGUE, {"file_id": "1", "chave": "foto-x"}
    lote.itens[1].estado = NAO_ENCONTRADO
    ad = Falso(regras={("a", "z"): "foto-x"})  # o arquivo do item já entregue continua reservado
    lote, vistos = await rodar(None, ad, lote=Lote.de_json(lote.to_json()))
    assert vistos == ["z"] and set(ad.chamadas) == {("a", "z")}
    assert lote.itens[2].motivo == "arquivo_repetido"


@pytest.mark.asyncio
async def test_gravar_falha_e_o_item_continua_entregue():
    async def banco_fora(_):
        raise OSError("banco")

    lote, _ = await rodar(["x", "y"], Falso(), ao_terminar=banco_fora)
    assert len(lote.com(ENTREGUE)) == 2


@pytest.mark.asyncio
async def test_cancelar_nao_deixa_busca_sem_dono():
    solta = asyncio.Event()

    async def espera():
        try:
            await asyncio.sleep(60)
        finally:
            solta.set()

    lote = Lote.de_nomes("imagem", ["x"])

    async def nada(_):
        pass

    tarefa = asyncio.create_task(
        executar(lote, Falso(regras={("a", "x"): espera}), cfg(tentativa_s=30), ao_terminar=nada, prazo_s=30))
    await asyncio.sleep(0.05)
    tarefa.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarefa
    assert solta.is_set()


def test_nomes_repetidos_e_vazios_saem_da_lista():
    lote = Lote.de_nomes("imagem", ["Shih-tzu", "  shih tzu ", "", "Poodle", "—"])
    assert [i.nome for i in lote.itens] == ["Shih-tzu", "Poodle"]
