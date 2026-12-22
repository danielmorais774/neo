"""Progresso da tarefa, montado pelo CÓDIGO com o que a página e o navegador confirmam.

**Por que não é o modelo que anota.** O caderno (`driver.notes`) é escrito pelo
modelo, e progresso escrito pelo modelo falhou dos dois jeitos nos 20 diários da
VPS (medido em 2026-11-08):

- o job f43e2f02 respondeu as 36 perguntas do 12axes (41 cliques confirmados
  "→ SELECIONADO") e não anotou NADA — o caderno chegou vazio;
- o job 50227807, sem lugar para o progresso, escreveu-o dentro das notas, 23
  vezes ("P1..P29 já anotadas. P30: …").

As duas coisas de que o progresso precisa já chegam prontas, sem modelo no meio:
o CONTADOR da página ("Questão 7 de 10", "Pergunta 14 de 36 39% concluído" —
presente nos 13 questionários medidos) diz em qual item a tarefa está e quantos
são; e o device lê o controle DEPOIS do clique ("→ SELECIONADO"), que diz qual
alternativa ficou marcada.

**Marcada não é respondida.** No sistema a marcação só vale depois de
"Responder" (que salva e já pula para a questão seguinte). Respondida é:

- um clique de confirmação depois de marcar (`_CONFIRMA`);
- a página trocar de item logo depois da marcação (o 12axes avança sozinho);
- para quem só confere ou extrai, a alternativa JÁ marcada com o botão de
  confirmação desabilitado — é como o sistema mostra uma resposta salva (antes de
  marcar, o "Responder" também vem desabilitado, mas aí não há marcada);
- a alternativa que a página JÁ mostrava marcada, quando o placar da própria
  página, no mesmo snapshot do contador, diz que a série está completa
  ("Avaliação 100% concluída"). No job ad9db2e9 (sessão e89667bb, 03/12) as 10
  já estavam salvas, o "Responder" seguia habilitado com a marcada, e o livro
  entregou "a página confirma 0 de 10" com a página dizendo 100%.

**Sem contador na página** (decisão do Daniel, 2026-11-08: a opção "c"), o
total vem do PEDIDO ("são 10 questões") e o código conta as marcações que o
navegador confirmou: "3 de 10 marcadas". Não diz o número de cada questão, mas a
contagem é real. Sem contador e sem total no pedido, não há bloco: número
inventado é pior do que nenhum.

O cuidado da contagem é não contar duas vezes a mesma questão. Duas marcações
seguidas na mesma página, sem envio nem troca de página entre elas, podem ser a
mesma questão remarcada ou duas questões de um formulário de página única. O
snapshot seguinte decide pelo próprio rádio: marcar B desmarca A quando os dois
são do mesmo grupo; se A continua marcada, são questões diferentes.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

#: O contador do SITE. Só os substantivos medidos nos diários: "Questão N de N
#: Responder Finalizar", "Pergunta N de N N% concluído" e "Identificando
#: seu arquétipo N de N" (12axes). "Passo N de M" fica de fora de propósito: é
#: como o próprio driver escreve o orçamento dele, e é como cadastro e checkout
#: numeram etapas que não são perguntas.
_CONTADOR = re.compile(
    r"\b(quest[aã]o|pergunta|question|exerc[ií]cio|arqu[eé]tipo)\s+(\d{1,3})\s*(?:de|of|/)\s*(\d{1,3})\b",
    re.IGNORECASE,
)

#: Botão que ENVIA a resposta marcada. "Finalizar" fica de fora: encerra a prova
#: inteira, e não é um envio de UMA resposta.
_CONFIRMA = re.compile(
    r"^\s*(responder|confirmar|enviar resposta|salvar resposta|pr[oó]xim[ao]|avan[cç]ar|"
    r"continuar|next|submit|check)\b",
    re.IGNORECASE,
)

#: O placar AGREGADO que a própria página escreve: "Avaliação 100% concluída.
#: Clique em finalizar" e "40% concluído do formulário", "N% concluído"
#: (12axes), "N% respondido" (cartão do agendamento). Só vale no snapshot que tem
#: o contador, e com UM valor só: dois percentuais na mesma tela são outra coisa.
_CONCLUSAO_DA_PAGINA = re.compile(
    r"\b(\d{1,3})\s?%\s*(?:conclu[ií]d[oa]|complet[oa]|respondid[oa]|completed?|done|answered)\b",
    re.IGNORECASE,
)

#: O trecho da página que vai para a entrega como prova.
_TRECHO_MAX = 120

#: O total que o PEDIDO declara, para a página que não numera as questões.
#: Medido nas tarefas dos 20 diários: "quiz de 36 perguntas", "atividade de 10
#: questões", "Short 36 questions" — e o Daniel escreve sem acento ("sao 10
#: questoes"). "alternativas" fica de fora: "5 alternativas" não é o tamanho da prova.
_TOTAL_DO_PEDIDO = re.compile(
    r"\b(\d{1,3})\s+(?:quest(?:õ|o)es|perguntas|questions|exerc[ií]cios)\b", re.IGNORECASE
)

#: Mais controles marcados do que isto numa tela não é a resposta de UMA questão:
#: é uma página de preferências.
_MARCADAS_MAX = 6

#: Rótulo de alternativa no caderno. O corpo da nota é barato, mas a linha tem de
#: caber numa leitura de olho.
_ROTULO_MAX = 300

#: Número no começo de uma nota de questão: "Q3 —", "Questão 3", "Pergunta 14",
#: "P1:". "PRODUTO 4" não casa (depois do "p" tem de vir o número).
_NUMERO_DA_NOTA = re.compile(
    r"^\s*(?:\*\*)?\s*(?:q|quest[aã]o|pergunta|p)\s*\.?\s*(\d{1,3})\b", re.IGNORECASE
)


def numero_da_nota(nota: str) -> int | None:
    """O número da questão no começo da nota, se houver."""
    m = _NUMERO_DA_NOTA.match(nota or "")
    return int(m.group(1)) if m else None


def total_do_pedido(*textos: str) -> int | None:
    """O primeiro "N questões" do pedido — o do Daniel antes do que o cérebro escreveu."""
    for texto in textos:
        m = _TOTAL_DO_PEDIDO.search(texto or "")
        if m and int(m.group(1)) > 0:
            return int(m.group(1))
    return None


def _chave(serie: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", serie).encode("ascii", "ignore").decode()
    return sem_acento.casefold()


def _textos(snapshot: dict) -> list[str]:
    """O texto da PÁGINA, na ordem em que a tela mostra: nunca o prompt do agente."""
    main = snapshot.get("main")
    return [
        str(snapshot.get("tela") or ""),
        str(main.get("text") or "") if isinstance(main, dict) else "",
        str(snapshot.get("resto") or ""),
        str(snapshot.get("text") or ""),
    ]


def ler_contador(snapshot: dict) -> tuple[str, str, int, int] | None:
    """``(chave da série, nome como a página escreve, número, total)`` ou ``None``.

    A primeira série achada, na ordem tela → principal → resto → corpo. Uma série
    com DOIS números diferentes na mesma página não conta: é uma lista, não o
    contador de onde a tarefa está.
    """
    valores: dict[str, set[tuple[int, int]]] = {}
    nomes: dict[str, str] = {}
    for texto in _textos(snapshot):
        for m in _CONTADOR.finditer(texto):
            numero, total = int(m.group(2)), int(m.group(3))
            if not 1 <= numero <= total:
                continue
            chave = _chave(m.group(1))
            nomes.setdefault(chave, m.group(1).capitalize())
            valores.setdefault(chave, set()).add((numero, total))
    for chave, achados in valores.items():
        if len(achados) == 1:
            numero, total = next(iter(achados))
            return chave, nomes[chave], numero, total
    return None


def ler_conclusao(snapshot: dict) -> tuple[int, str] | None:
    """``(percentual, linha da página)`` do placar agregado, ou ``None``.

    Dois percentuais diferentes na mesma tela não dizem qual é o da série.
    """
    achados: dict[int, str] = {}
    for texto in _textos(snapshot):
        for linha in texto.splitlines():
            for m in _CONCLUSAO_DA_PAGINA.finditer(linha):
                pct = int(m.group(1))
                if 0 <= pct <= 100:
                    achados.setdefault(pct, " ".join(linha.split())[:_TRECHO_MAX])
    if len(achados) != 1:
        return None
    return next(iter(achados.items()))


def _limpo(rotulo: str) -> str:
    texto = " ".join(str(rotulo or "").split())
    return texto if len(texto) <= _ROTULO_MAX else texto[:_ROTULO_MAX].rstrip() + "…"


def _mesmo_rotulo(a: str, b: str) -> bool:
    """O device e o snapshot escrevem o mesmo controle com pequenas diferenças."""
    a, b = _chave(a)[:40], _chave(b)[:40]
    n = min(len(a), len(b))
    return n > 0 and a[:n] == b[:n]


def _marcadas(snapshot: dict) -> list[str]:
    """O que a página mostra marcado agora (rádio/caixa), sem repetir.

    O sistema manda cada alternativa duas vezes — o `<label>` com o texto e o rádio
    sem texto — e as duas vêm `[marcado]`; a sem texto não diz nada.
    """
    vistos: list[str] = []
    for item in snapshot.get("elements") or []:
        if item.get("checked") is not True or item.get("chrome"):
            continue
        texto = _limpo(item.get("text") or "")
        if texto and not any(_mesmo_rotulo(texto, v) for v in vistos):
            vistos.append(texto)
    return vistos if len(vistos) <= _MARCADAS_MAX else []


def _painel_aberto(snapshot: dict) -> bool:
    """Há menu/diálogo aberto na página (os elementos dele vêm com `menu`)."""
    return any(item.get("menu") for item in snapshot.get("elements") or [])


def _confirmacao_desabilitada(snapshot: dict) -> bool:
    return any(
        item.get("disabled") and _CONFIRMA.search(str(item.get("text") or ""))
        for item in snapshot.get("elements") or []
    )


def _faixas(numeros: list[int]) -> str:
    """[1, 2, 3, 5, 7, 8] → "1–3, 5, 7–8"."""
    partes: list[str] = []
    ordenados = sorted(set(numeros))
    i = 0
    while i < len(ordenados):
        j = i
        while j + 1 < len(ordenados) and ordenados[j + 1] == ordenados[j] + 1:
            j += 1
        partes.append(str(ordenados[i]) if i == j else f"{ordenados[i]}–{ordenados[j]}")
        i = j + 1
    return ", ".join(partes)


@dataclass
class ItemDoProgresso:
    numero: int
    #: O rótulo do que ficou marcado, como o navegador o devolveu.
    marcada: str = ""
    #: ``marquei`` (clique confirmado), ``já estava`` (a página já mostrava) ou
    #: ``na página`` (a página mostra outra coisa que não a que eu marquei).
    como: str = ""
    respondida: bool = False


@dataclass
class Marcacao:
    """Uma questão SEM número: só o que o navegador confirmou ter marcado."""

    rotulo: str
    #: O `ref` e a página do controle marcado: é por eles que o snapshot seguinte
    #: vê se a marcação continua de pé.
    ref: int | None
    url: str
    respondida: bool = False
    #: Veio logo depois de outra, sem envio nem troca de página entre as duas:
    #: pode ser a mesma questão remarcada. O snapshot seguinte decide.
    talvez_remarcacao: bool = False


@dataclass
class Serie:
    nome: str
    total: int
    itens: dict[int, ItemDoProgresso] = field(default_factory=dict)
    #: A linha do placar agregado da página quando ela diz que a série está
    #: completa (100%), do snapshot mais recente da série. Vazia se não diz.
    completa_pela_pagina: str = ""
    #: O último percentual que a página mostrou para a série, se mostrou.
    pct_pagina: int | None = None

    def respondidas(self) -> list[int]:
        return [n for n, i in self.itens.items() if i.respondida]

    def contadas(self) -> int:
        """Respondidas para o placar: as que têm ✓ e, com a página dizendo 100%,
        as que a tarefa não viu (a página responde por elas)."""
        return len(self.respondidas()) + (len(self.nao_vistas()) if self.completa_pela_pagina else 0)

    def pendentes_encontradas(self) -> list[int]:
        """Sem ✓ e já marcadas quando a tarefa chegou, sem a tarefa mexer: não
        há prova de que estão salvas, e também não há de que faltam."""
        return [n for n, i in self.itens.items()
                if i.marcada and not i.respondida and i.como == "já estava"]

    def so_marcadas(self) -> list[int]:
        return [n for n, i in self.itens.items() if i.marcada and not i.respondida]

    def abertas(self) -> list[int]:
        return [n for n, i in self.itens.items() if not i.marcada]

    def nao_vistas(self) -> list[int]:
        """Números do contador por onde a tarefa não passou. NÃO é "sem resposta":
        o job 90b58ca3 começou na pergunta 16 porque outro job já tinha
        respondido as 15 primeiras, e esta tarefa nunca as viu."""
        return [n for n in range(1, self.total + 1) if n not in self.itens]


class Progresso:
    """Uma tabela por série do site ("Questão", "Pergunta", "Arquétipo")."""

    def __init__(self) -> None:
        self.series: dict[str, Serie] = {}
        #: Onde a página está agora: ``(chave da série, número)``.
        self.atual: tuple[str, int] | None = None
        #: A última ação foi a marcação DESTE item: se a página trocar de item no
        #: próximo snapshot, foi a marcação que a fez avançar (resposta aceita).
        self._marcou_agora: tuple[str, int] | None = None
        #: Para a página SEM contador: o total que o pedido declara e as
        #: marcações confirmadas, em ordem.
        self.total_pedido: int | None = None
        self.marcacoes: list[Marcacao] = []
        #: Desde a última marcação houve envio ou troca de página: a próxima
        #: marcação é de outra questão.
        self._fronteira = True
        self._marcou_agora_sem_numero = False
        #: O botão de envio foi clicado com este item marcado. Quem dá o ✓ é o
        #: snapshot SEGUINTE, não o rótulo do botão. No job 542b36dc o
        #: "Próxima questão" deu ✓ à Q2, e a página respondeu com «Confirme sua
        #: resposta: você alterou a questão 2 e não clicou em responder».
        self._enviou_agora: tuple[str, int] | None = None
        self._enviou_sem_numero = False
        #: A tarefa marcou outra alternativa numa questão numerada (clicar na que
        #: a página já mostrava não conta).
        self._marcou_numerada = False
        #: O placar agregado da página na hora do envio, para ver se ele subiu.
        self._pct_antes_do_envio: int | None = None

    def __bool__(self) -> bool:
        return bool(self.series) or self._sem_contador()

    def placar(self) -> tuple[int, int] | None:
        """``(respondidas, total)`` pelo contador da página, somando as séries.

        Desde o E4 (docs/browser-envio-por-item-e-recusas-plan.md) o ✓ só sai com
        prova da página: o contador avançou ou o botão de envio ficou
        desabilitado. Por isso o placar serve de prova do efeito. Sem contador,
        devolve None: a contagem pelo pedido (`_sem_contador`) é estimativa.
        """
        series = [s for s in self.series.values() if s.total]
        if not series:
            return None
        return sum(s.contadas() for s in series), sum(s.total for s in series)

    def placar_detalhado(self) -> dict | None:
        """O placar com o que a tarefa NÃO viu separado do que viu sem ✓.

        "Não vista" não é "sem resposta". No job b6e4f89b as 10 já estavam
        salvas e a tarefa só abriu a 1, a 2 e a 10. O "3 de 10" saiu como "as
        que estão sem ✓ não tiveram o envio confirmado", mas 3–9 só não tinham
        sido abertas.
        """
        placar = self.placar()
        if placar is None:
            return None
        series = [s for s in self.series.values() if s.total]
        # Com a página dizendo 100%, a não vista não é dúvida: a página responde
        # por ela, e mandar a tarefa abrir uma a uma só gasta passo.
        nao_vistas = sorted(n for s in series if not s.completa_pela_pagina for n in s.nao_vistas())
        pendentes = sorted(n for s in series for n, i in s.itens.items() if not i.respondida)
        encontradas = sorted(n for s in series for n in s.pendentes_encontradas())
        # O que ESTA tarefa fez, contado no livro: a conclusão da entrega diz
        # quantas enviou sem depender do modelo (o `done` do job c8826fea disse
        # "as 4 pendentes" com 7 enviadas).
        enviadas = sorted(n for s in series for n, i in s.itens.items()
                          if i.respondida and i.como == "marquei")
        ja_estavam = sorted(n for s in series for n, i in s.itens.items() if i.como == "já estava")
        return {
            "respondidas": placar[0],
            "total": placar[1],
            "vistas": sum(len(s.itens) for s in series),
            "nao_vistas": nao_vistas,
            "nao_vistas_faixas": _faixas(nao_vistas),
            "pendentes": pendentes,
            "pendentes_faixas": _faixas(pendentes),
            # Pendentes que a tarefa ENCONTROU marcadas e não tocou: "não
            # provada" não é "não respondida" (job ad9db2e9).
            "pendentes_encontradas": encontradas,
            "pendentes_encontradas_faixas": _faixas(encontradas),
            "pendentes_minhas_faixas": _faixas([n for n in pendentes if n not in encontradas]),
            "pagina": self.conclusao_da_pagina(),
            "nada_marcado_nesta_tarefa": self.nada_marcado_nesta_tarefa(),
            "enviadas_nesta_tarefa": enviadas,
            "enviadas_nesta_tarefa_faixas": _faixas(enviadas),
            "ja_estavam": ja_estavam,
            "ja_estavam_faixas": _faixas(ja_estavam),
        }

    def conclusao_da_pagina(self) -> str:
        """A linha da página que diz "100%" — só se TODA série com total a diz."""
        series = [s for s in self.series.values() if s.total]
        if not series or not all(s.completa_pela_pagina for s in series):
            return ""
        return " · ".join(dict.fromkeys(s.completa_pela_pagina for s in series))

    def nada_marcado_nesta_tarefa(self) -> bool:
        """A tarefa não marcou nada numa questão numerada: só encontrou."""
        return bool(self.series) and not self._marcou_numerada

    def marca_de_producao(self) -> tuple[int, int, int, int]:
        """O que o progresso já provou, para o freio de improdutividade.

        Sobe quando uma questão ganha ✓ (ou a página diz que a série fechou),
        quando a tarefa encontra uma questão que JÁ ESTAVA marcada (descoberta,
        com teto no total da série), quando um envio de marcação é confirmado,
        ou quando uma questão NOVA é marcada. Ver uma questão nova sem resposta
        NÃO sobe: folhear perguntas é o giro que o freio existe para pegar
        (`test_clique_que_nao_marca_nada_segue_a_regua_de_antes`). No job
        fbfcbb26 o freio só contava nota nova e matou um questionário que
        salvava uma questão a cada 2 ou 3 passos.
        """
        return (
            sum(s.contadas() for s in self.series.values()),
            sum(1 for s in self.series.values() for i in s.itens.values() if i.como == "já estava"),
            sum(1 for m in self.marcacoes if m.respondida),
            len(self.marcacoes),
        )

    def _sem_contador(self) -> bool:
        """Contagem pelo pedido: só sem contador nenhum no job e com total declarado."""
        return not self.series and bool(self.total_pedido) and bool(self.marcacoes)

    def _item(self, onde: tuple[str, int] | None) -> ItemDoProgresso | None:
        if onde is None or onde[0] not in self.series:
            return None
        return self.series[onde[0]].itens.setdefault(onde[1], ItemDoProgresso(onde[1]))

    # ── o que acontece ──────────────────────────────────────────────────

    def ver(self, snapshot: dict) -> None:
        """Cada snapshot: em que item a página está e o que ela já mostra marcado."""
        contador = ler_contador(snapshot)
        agora = (contador[0], contador[2]) if contador else None
        conclusao = ler_conclusao(snapshot) if contador else None
        # Painel aberto logo depois do envio = a página SEGUROU a resposta
        # (confirmação, guarda de saída, erro). Não há ✓ sem a página aceitar.
        segurou = _painel_aberto(snapshot)
        if self._enviou_agora is not None:
            item = self._item(self._enviou_agora)
            # O placar da página SUBIU logo depois do envio: ela contou a
            # resposta. Vale na última questão, em que nada avança e o botão
            # pode seguir habilitado.
            subiu = (conclusao is not None and agora is not None and agora[0] == self._enviou_agora[0]
                     and self._pct_antes_do_envio is not None and conclusao[0] > self._pct_antes_do_envio)
            if (item is not None and item.marcada and not segurou
                    and (agora != self._enviou_agora or _confirmacao_desabilitada(snapshot) or subiu)):
                item.respondida = True
            self._enviou_agora = None
            self._pct_antes_do_envio = None
        if self._enviou_sem_numero:
            self._enviou_sem_numero = False
            if not segurou and self.marcacoes:
                self.marcacoes[-1].respondida = True
                self._fronteira = True
                self._marcou_agora_sem_numero = False
        if segurou:
            # O avanço por marcação também não vale com a página segurando.
            self._marcou_agora = None
        if self._marcou_agora is not None and agora != self._marcou_agora:
            item = self._item(self._marcou_agora)
            if item is not None and item.marcada:
                item.respondida = True
            self._marcou_agora = None
        # Sem contador (tela de resultado, outra página), nada do que for marcado
        # aqui é de uma questão numerada.
        self.atual = agora
        if contador is None:
            if self.marcacoes and not self.series:
                self._ver_sem_numero(snapshot)
            return
        chave, nome, numero, total = contador
        serie = self.series.setdefault(chave, Serie(nome=nome, total=total))
        # O total pode mudar no meio: o 12axes passou de "arquétipo 6 de 6" para
        # "7 de 7" quando a resposta abriu uma pergunta a mais.
        serie.total = total
        item = serie.itens.setdefault(numero, ItemDoProgresso(numero))
        serie.pct_pagina = conclusao[0] if conclusao else None
        serie.completa_pela_pagina = conclusao[1] if conclusao and conclusao[0] == 100 else ""
        marcadas = _marcadas(snapshot)
        if marcadas:
            self._ver_marcadas(item, marcadas, snapshot, segurou)
        if serie.completa_pela_pagina and not segurou:
            # A página diz que a série está completa: o que ela mostrava marcado
            # (e esta tarefa não trocou) está salvo. A marcação NOSSA sem envio
            # não entra: o 100% é da resposta antiga, não da nova.
            for pendente in serie.itens.values():
                if pendente.marcada and not pendente.respondida and pendente.como != "marquei":
                    pendente.respondida = True

    def _ver_marcadas(self, item: ItemDoProgresso, marcadas: list[str], snapshot: dict,
                      segurou: bool) -> None:
        rotulo = "; ".join(marcadas)
        if not item.marcada:
            item.marcada, item.como = rotulo, "já estava"
        elif not _mesmo_rotulo(item.marcada, rotulo):
            # A página é a verdade: o que está marcado agora não é o que eu
            # marquei (ou o que ela mostrava antes).
            item.marcada, item.como, item.respondida = rotulo, "na página", False
        if _confirmacao_desabilitada(snapshot) and not segurou:
            # Marcada E botão de envio desabilitado: a resposta está salva (antes
            # de marcar ele também vem desabilitado, mas aí não há marcada; logo
            # depois de marcar, sem enviar, ele vem habilitado).
            item.respondida = True

    def _ver_sem_numero(self, snapshot: dict) -> None:
        """Página sem contador: a última marcação ainda vale, e a página mudou?"""
        elementos = {i.get("ref"): i for i in snapshot.get("elements") or []}

        def no_lugar(m: Marcacao) -> dict | None:
            """O controle da marcação, se ele ainda está na página com o mesmo rótulo."""
            el = elementos.get(m.ref)
            if el is None or not _mesmo_rotulo(str(el.get("text") or ""), m.rotulo):
                return None
            return el

        ultima = self.marcacoes[-1]
        if ultima.talvez_remarcacao and len(self.marcacoes) > 1:
            ultima.talvez_remarcacao = False
            anterior = no_lugar(self.marcacoes[-2])
            if anterior is not None and anterior.get("checked") is False:
                # Marcar esta DESMARCOU a anterior: mesmo grupo de rádio, a
                # mesma questão com outra resposta. Fica uma só.
                del self.marcacoes[-2]
        if self._fronteira:
            return
        url = str(snapshot.get("url") or "")
        el = no_lugar(ultima)
        trocou = (
            bool(url and ultima.url and url != ultima.url)
            or (ultima.ref is not None and el is None)
            # O controle continua lá, desmarcado, sem ninguém ter clicado nele:
            # a página foi para a questão seguinte, com as mesmas alternativas.
            or (el is not None and el.get("checked") is False)
        )
        if trocou:
            self._fronteira = True
            if self._marcou_agora_sem_numero:
                ultima.respondida = True
            self._marcou_agora_sem_numero = False

    def _marcou_sem_numero(self, rotulo: str, ref: int | None, url: str) -> None:
        if self.series or not self.total_pedido:
            return
        if self.marcacoes and not self._fronteira:
            ultima = self.marcacoes[-1]
            if ref is not None and ref == ultima.ref:
                # O mesmo controle de novo: nada muda (nem desfaz um envio).
                self._marcou_agora_sem_numero = True
                return
            nova = Marcacao(rotulo=rotulo, ref=ref, url=url, talvez_remarcacao=True)
        else:
            nova = Marcacao(rotulo=rotulo, ref=ref, url=url)
        self.marcacoes.append(nova)
        self._fronteira = False
        self._marcou_agora_sem_numero = True

    def marcou(self, rotulo: str, *, ref: int | None = None, url: str = "") -> None:
        """O device confirmou o controle MARCADO depois do clique."""
        item = self._item(self.atual)
        if item is None:
            if self.atual is None:
                self._marcou_sem_numero(_limpo(rotulo), ref, url)
            return
        rotulo = _limpo(rotulo)
        # Clicar de novo na MESMA alternativa não desfaz o envio: no job
        # 9c9b5bae o modelo voltou à Q1 (achando que era a Q9) e clicou na
        # alternativa que já estava salva. Trocar de alternativa desfaz, até a
        # nova confirmação.
        mesma = bool(item.marcada) and _mesmo_rotulo(item.marcada, rotulo)
        if not (item.respondida and mesma):
            item.respondida = False
        # Clicar na alternativa que a página já mostrava não muda a resposta:
        # continua sendo a que a página trazia (e o 100% dela continua valendo).
        if not (mesma and item.como in ("já estava", "na página")):
            item.como = "marquei"
            self._marcou_numerada = True
        item.marcada = rotulo
        self._marcou_agora = self.atual

    def clicou(self, rotulo: str) -> None:
        """Clique que não marcou nada: se for o botão de envio, a marcada foi ENVIADA.

        Enviada não é aceita. O ✓ sai no próximo `ver`, quando a página prova:
        o contador avançou ou o botão de envio ficou desabilitado com a marcada.
        """
        envio = bool(_CONFIRMA.search(str(rotulo or "")))
        item = self._item(self.atual)
        if item is not None and item.marcada and envio:
            self._enviou_agora = self.atual
            self._pct_antes_do_envio = self.series[self.atual[0]].pct_pagina
        self._marcou_agora = None
        if self.atual is None and self.marcacoes and not self._fronteira and envio:
            self._enviou_sem_numero = True
        self._marcou_agora_sem_numero = False

    # ── como aparece ────────────────────────────────────────────────────

    def rotulo_atual(self) -> str:
        """"Questão 7" — para prender a uma questão o que a visão leu nela."""
        if self.atual is None or self.atual[0] not in self.series:
            return ""
        return f"{self.series[self.atual[0]].nome} {self.atual[1]}"

    def _placar_sem_numero(self) -> str:
        enviadas = sum(1 for m in self.marcacoes if m.respondida)
        return (
            f"{len(self.marcacoes)} de {self.total_pedido} questões marcadas "
            f"({enviadas} com envio confirmado)"
        )

    def resumo(self) -> str:
        """Uma linha: "Questão 7 de 10 · 6 respondidas, 1 só marcada"."""
        if self._sem_contador():
            return self._placar_sem_numero()
        partes: list[str] = []
        for chave, serie in self.series.items():
            onde = (
                f"{serie.nome} {self.atual[1]} de {serie.total}"
                if self.atual and self.atual[0] == chave
                else f"{serie.nome}: {serie.total} no total"
            )
            conta = f"{len(serie.respondidas())} respondida(s)"
            marcadas = len(serie.so_marcadas())
            if marcadas:
                conta += f", {marcadas} só marcada(s)"
            partes.append(f"{onde} · {conta}")
        return " | ".join(partes)

    def linhas(self, *, ao_vivo: bool = False) -> list[str]:
        """O bloco do caderno: o placar por série e uma linha por questão vista."""
        if self._sem_contador():
            saida = [
                f"Progresso — {self._placar_sem_numero()}. A página não numera as "
                "questões: o total é o do pedido, a contagem é do que o navegador "
                "confirmou marcado."
            ]
            for n, m in enumerate(self.marcacoes, 1):
                estado = "✓ respondida" if m.respondida else "◐ marcada, envio não confirmado"
                saida.append(f"- {n}ª marcação {estado} — marquei «{m.rotulo}»")
            return saida
        saida: list[str] = []
        for chave, serie in self.series.items():
            cabeca = f"Progresso — {serie.nome}: {serie.contadas()} de {serie.total} respondidas"
            marcadas = serie.so_marcadas()
            if marcadas:
                cabeca += f", {len(marcadas)} marcada(s) sem envio confirmado"
            if ao_vivo and self.atual and self.atual[0] == chave:
                cabeca += f" · agora na {serie.nome} {self.atual[1]}"
            saida.append(cabeca)
            for numero in sorted(serie.itens):
                item = serie.itens[numero]
                saida.append(f"- {serie.nome} {numero} {self._estado(item)}")
            faltam = serie.nao_vistas()
            if faltam and serie.completa_pela_pagina:
                saida.append(f"- Não vistas nesta tarefa: {_faixas(faltam)} — contam como respondidas "
                             f"porque a página mostra «{serie.completa_pela_pagina}»")
            elif faltam:
                saida.append(f"- Não vistas nesta tarefa: {_faixas(faltam)}")
            if serie.completa_pela_pagina and not faltam:
                saida.append(f"- A página mostra «{serie.completa_pela_pagina}»")
        return saida

    @staticmethod
    def _estado(item: ItemDoProgresso) -> str:
        if not item.marcada:
            return "○ aberta, nada marcado"
        como = {
            "marquei": "marquei",
            "já estava": "já estava marcada",
            "na página": "a página mostra marcada",
        }.get(item.como, item.como)
        if item.respondida:
            return f"✓ respondida — {como} «{item.marcada}»"
        # "Envio não confirmado", e não "não enviada": no job 50227807 a última
        # escolha fez a página carregar o resultado e a tarefa acabou antes de
        # ela trocar — pode ter ido, só não há prova.
        return f"◐ marcada, envio não confirmado — {como} «{item.marcada}»"

    def para_o_prompt(self) -> str:
        """O placar compacto para o agente: números, não a lista inteira."""
        if self._sem_contador():
            return (
                "SEU PROGRESSO (registrado por mim, com o que o navegador confirmou — NÃO "
                "anote isto no caderno): a página não numera as questões; o pedido fala em "
                f"{self.total_pedido}, e até agora {self._placar_sem_numero()}."
            )
        if not self.series:
            return ""
        partes: list[str] = []
        for chave, serie in self.series.items():
            linha = f"{serie.nome} — {serie.total} no total."
            if serie.respondidas():
                linha += f" Respondidas: {_faixas(serie.respondidas())}."
            encontradas = serie.pendentes_encontradas()
            minhas = [n for n in serie.so_marcadas() if n not in encontradas]
            if minhas:
                linha += f" Marcadas, envio não confirmado: {_faixas(minhas)}."
            if encontradas:
                # Não é "falta enviar": a resposta já estava lá quando a tarefa
                # chegou (job eb2843da: sem esta separação, o modelo foi e
                # voltou entre a Q1 e a Q2 sem saber se mexia).
                linha += (f" Já estavam marcadas quando você chegou: {_faixas(encontradas)} "
                          "(não reenvie nem troque, a não ser que o pedido mande).")
            if serie.abertas():
                linha += f" Abertas sem nada marcado: {_faixas(serie.abertas())}."
            if serie.nao_vistas() and serie.completa_pela_pagina:
                linha += (f" Não vistas nesta tarefa: {_faixas(serie.nao_vistas())}, mas a página "
                          "diz que a série está completa.")
            elif serie.nao_vistas():
                linha += f" Ainda não vistas nesta tarefa: {_faixas(serie.nao_vistas())}."
            if serie.completa_pela_pagina:
                linha += f" A página mostra «{serie.completa_pela_pagina}»."
            elif serie.pct_pagina is not None:
                linha += (f" A página mostra {serie.pct_pagina}% concluído "
                          f"(cerca de {round(serie.pct_pagina * serie.total / 100)} de {serie.total} salvas).")
            if self.atual and self.atual[0] == chave:
                item = serie.itens.get(self.atual[1])
                linha += f" Você está na {serie.nome} {self.atual[1]}"
                linha += f", com «{item.marcada[:120]}» marcada." if item and item.marcada else "."
            partes.append(linha)
        return (
            "SEU PROGRESSO (registrado por mim, com o contador da página e o que o "
            "navegador confirmou — NÃO anote isto no caderno):\n" + "\n".join(partes)
        )


def ordenar_por_numero(notas: list[str]) -> list[str]:
    """As notas na ordem das questões, quando o caderno é de questões numeradas.

    A ordem do caderno é a da COLETA, e a coleta começa onde a aba estava: no job
    f7794968 a página abriu na Questão 3 e o arquivo saiu Q3, Q1, Q2, Q4… Nota sem
    número acompanha a numerada que veio antes dela (a leitura do gráfico da Q7
    fica junto da Q7). Com menos de 3 numeradas, a ordem fica como está.
    """
    numeradas = sum(1 for n in notas if numero_da_nota(n) is not None)
    if numeradas < 3:
        return list(notas)
    chaves: list[tuple[int, int]] = []
    atual = -1
    for i, nota in enumerate(notas):
        numero = numero_da_nota(nota)
        if numero is not None:
            atual = numero
        chaves.append((atual, i))
    return [nota for _, nota in sorted(zip(chaves, notas), key=lambda par: par[0])]
