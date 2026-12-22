"""Recusa repetida e resposta sem conteúdo não viram a resposta final.

"Sem conteúdo" é UM predicado (`sem_conteudo`): vazio, só espaço ou só pontuação.
O gpt-6-luna fecha laço longo com «...» (7 de 12 turnos com >= 5 rodadas, 29/11;
os outros modelos 0 de 41), e cada porta do laço testava ``strip()``, que aceita
pontuação: o «...» saía como resposta final (session-6bd0a5b2, fai_20261129_rux2).

Quando nem o pedido de resposta de verdade traz texto, quem fala é o código, com o
que rodou no turno. Nunca uma recusa de ferramenta que não houve.

Desfecho escrito pelo código (docs/composicao-como-tool-do-cerebro-plan.md, F4): uma
tool que conferiu o resultado devolve ``desfecho`` ({"texto", "chave"}, ou "partes"
com os fatos de cada trecho) e o texto chega ao usuário em toda saída do laço, mesmo
que o modelo o omita ou o reescreva. Antes, a contagem conferida da composição
dependia de o modelo copiar o ``texto_do_estado``; o recibo dizia 4 de 5 e nada
impedia a resposta de dizer 5.
"""
import hashlib
import json
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass


FAILURE_MESSAGE = "Não consegui executar a solicitação porque a ferramenta recusou os dados recebidos. A ação não foi confirmada."

#: Começo da resposta de recurso (`texto_sem_conclusao`). A sessão filha usa para
#: não tomá-la por conclusão (`core/bots/self/completion.py`).
SEM_CONCLUSAO_PREFIXO = "Parei sem conseguir fechar uma resposta"


def sem_conteudo(text) -> bool:
    """Nada para o usuário ler: vazio, só espaço ou só pontuação («...», «…», «—», «**»).

    Conteúdo é letra, número ou símbolo: «Ok.» e «👍» são respostas.
    """
    for c in text or "":
        categoria = unicodedata.category(c)
        if categoria[0] in "LN" or categoria == "So":
            return False
    return True


_PACOTES = (".zip", ".tar", ".gz", ".tgz", ".7z", ".rar")

#: Campo do resultado de tool com o desfecho escrito pelo código.
DESFECHO = "desfecho"

_MARCADOR_DE_ARQUIVO = re.compile(r"^\[\[\w+:file:([0-9A-Za-z-]+)[^\]]*\]\]$")


@dataclass(frozen=True)
class Desfecho:
    """O que o código conferiu, em trechos. Cada trecho pode declarar os seus ``fatos``:
    o que a resposta precisa conter para o trecho contar como dito.

    Sem fatos, só a cópia do trecho conta. Com fatos, a paráfrase também: "Os 5
    emblemas estão lado a lado" diz o mesmo que "Os 5 itens aprovados estão no PNG"
    (reteste de 30/11, sessions 8bd115b9, a243ee72 e 2fd97478: o modelo reescreveu a
    contagem nos três, e o código repetia a frase logo abaixo). Para um recibo 4 de 5, a
    resposta "os 5 itens" não tem o 4 e o trecho entra.
    """

    partes: tuple[tuple[str, tuple[str, ...]], ...]

    @property
    def texto(self) -> str:
        return "\n\n".join(texto for texto, _ in self.partes)

    @classmethod
    def de(cls, valor) -> "Desfecho | None":
        """Um texto, {"texto"} ou {"partes": [{"texto", "fatos"}]}; None se vazio."""
        if isinstance(valor, Desfecho):
            return valor
        if isinstance(valor, str):
            valor = {"texto": valor}
        if not isinstance(valor, dict):
            return None
        partes: list[tuple[str, tuple[str, ...]]] = []
        if isinstance(valor.get("partes"), list):
            for parte in valor["partes"]:
                if isinstance(parte, dict) and str(parte.get("texto") or "").strip():
                    fatos = tuple(str(f) for f in parte.get("fatos") or () if str(f).strip())
                    partes.append((str(parte["texto"]).strip(), fatos))
        else:
            for texto in re.split(r"\n\s*\n", str(valor.get("texto") or "")):
                if texto.strip():
                    partes.append((texto.strip(), ()))
        return cls(tuple(partes)) if partes else None


def desfecho_de(name: str, result) -> tuple[str, Desfecho] | None:
    """(chave, desfecho) que a tool declarou, ou None.

    ``desfecho`` é um texto, {"texto", "chave"} ou {"partes", "chave"}; sem chave vale o
    nome da tool. Resultado com erro não tem desfecho: quem explica o erro é o modelo.
    """
    payload = getattr(result, "result", None)
    if getattr(result, "error", None) or not isinstance(payload, dict):
        return None
    valor = payload.get(DESFECHO)
    desfecho = Desfecho.de(valor)
    if desfecho is None:
        return None
    chave = valor.get("chave") if isinstance(valor, dict) else None
    return str(chave or name), desfecho


def _normal(text: str) -> str:
    # Copiar sem o negrito ou sem o escape dos nomes ainda é ter copiado.
    return " ".join(re.sub(r"[\\*_`#>]", "", text or "").casefold().split())


def _dobrado(text: str) -> str:
    """Para conferir fato: sem formatação, sem acento, sem caixa ("Itaú" = "itau")."""
    sem_acento = unicodedata.normalize("NFKD", _normal(text)).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.split())


_POR_EXTENSO = (
    "", "", "dois|duas", "tres", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez", "onze", "doze",
    "treze", "catorze|quatorze", "quinze", "dezesseis", "dezessete", "dezoito", "dezenove", "vinte",
)


def _numero(n: int) -> list[str]:
    # "um" fica de fora: é artigo em toda frase e acharia o fato em qualquer resposta.
    if 2 <= n <= 20:
        return _POR_EXTENSO[n].split("|")
    if 21 <= n <= 29:
        return [f"vinte e {u}" for u in ("um|uma" if n == 21 else _POR_EXTENSO[n - 20]).split("|")]
    return []


def _tem_fato(dobrado: str, fato: str) -> bool:
    # "conferir|verificar": qualquer das formas conta como o mesmo fato.
    alvos = [alvo for alvo in (_dobrado(f) for f in fato.split("|")) if alvo]
    if not alvos:
        return True
    formas = [re.escape(alvo) for alvo in alvos]
    for alvo in alvos:
        if alvo.isdigit():
            formas += [re.escape(f) for f in _numero(int(alvo))]
    return re.search(rf"(?<!\w)(?:{'|'.join(formas)})(?!\w)", dobrado) is not None


def com_desfechos(text: str, desfechos: Iterable) -> tuple[str, list[str]]:
    """O texto final com o que faltou dos desfechos, e os trechos acrescentados.

    Por trecho: o que o modelo já disse não se repete. Disse = copiou (mesmo sem a
    formatação) ou, num trecho com ``fatos``, trouxe todos eles com as próprias
    palavras (``Desfecho``). Marcador de arquivo (``[[IMAGE:file:<id>]]``) conta como
    dito se o id já está na resposta, com ou sem legenda: a imagem não aparece duas
    vezes. Sem texto do modelo, a resposta é o desfecho.
    """
    base = _normal(text)
    dobrado = _dobrado(text)
    faltam: list[str] = []
    for valor in desfechos:
        desfecho = Desfecho.de(valor)
        for parte, fatos in desfecho.partes if desfecho else ():
            if parte in faltam:
                continue
            marcador = _MARCADOR_DE_ARQUIVO.match(parte)
            if marcador:
                if marcador.group(1).casefold() in (text or "").casefold():
                    continue
            elif _normal(parte) in base:
                continue
            elif fatos and all(_tem_fato(dobrado, fato) for fato in fatos):
                continue
            faltam.append(parte)
    if not faltam:
        return text, []
    if sem_conteudo(text):
        return "\n\n".join(faltam), faltam
    return text.rstrip() + "\n\n" + "\n\n".join(faltam), faltam


def _feitas(feitas: Counter, erros: int) -> str:
    lista = ", ".join(f"{n} ×{c}" if c > 1 else n for n, c in feitas.items())
    total = sum(feitas.values())
    falhas = f" ({erros} com erro)" if erros else ""
    return f"{total} ferramenta(s): {lista}{falhas}"


def aviso_sem_conteudo(text, *, feitas: Counter, erros: int = 0, entregues: int | None = None,
                       com_tools: bool = True) -> str:
    """O pedido de resposta de verdade, com o estado do turno dito pelo código.

    Repetir o mesmo prompt devolve o mesmo «...»: o modelo precisa ver que a
    resposta dele não chegou a ninguém e o que de fato rodou.
    """
    estado = (
        f"neste turno rodaram {_feitas(feitas, erros)}"
        if feitas else "neste turno nenhuma ferramenta rodou ainda"
    )
    if entregues is not None:
        estado += (
            f"; {entregues} arquivo(s) entregue(s) ao usuário" if entregues
            else "; nenhum arquivo foi entregue ao usuário"
        )
    passo = (
        " Se ainda falta um passo para concluir, chame a ferramenta dele em vez de responder."
        if com_tools else ""
    )
    return (
        f"Sua última resposta veio só com «{(text or '').strip()[:20]}», e isso não é "
        f"resposta: o usuário não recebe nada. Estado real: {estado}. Releia os "
        "resultados das ferramentas acima e responda agora, em texto para o usuário, "
        f"o que você encontrou e o que conseguiu ou não fazer.{passo}"
    )


def texto_sem_conclusao(*, feitas: Counter, erros: int = 0, entregues: int | None = None) -> str:
    """A resposta quando o modelo parou sem texto depois de ferramenta. Vazio se nada rodou.

    Factual de propósito: diz o que rodou e o que saiu, sem inventar resultado
    nem recusa. Vazio deixa o chamador com o fallback de sempre.
    """
    if not feitas:
        return ""
    linhas = [
        f"{SEM_CONCLUSAO_PREFIXO} para isso.",
        f"Rodei {_feitas(feitas, erros)}.",
    ]
    if entregues:
        linhas.append("O que saiu está anexado abaixo.")
    elif entregues is not None:
        linhas.append("Nenhum arquivo saiu daqui.")
    linhas.append("Se quiser, me peça para continuar de onde parei.")
    return "\n".join(linhas)


def trechos_nao_contestados(resposta: str, contestado: Callable[[str], bool]) -> str:
    """Retém linhas aproveitáveis de uma resposta parcialmente contestada."""
    linhas = resposta.splitlines()
    preservado = "\n".join(linha for linha in linhas if not contestado(linha)).strip()
    return preservado if not contestado(preservado) else ""


class ValidationGuard:
    """Recusas de validação e o que rodou no turno do laço cognitivo."""

    def __init__(self, limit: int, *, guardar_evidencia: bool = False):
        self.limit = limit
        self._guardar_evidencia = guardar_evidencia
        self.failures = {}
        self.had_failure = False
        self.feitas: Counter = Counter()
        self.erros = 0
        #: chave → texto do desfecho; a última tool de cada chave vale.
        self.desfechos: dict[str, str] = {}
        #: Arquivos que o turno levou ao sandbox, e os que viraram parte de outra entrega.
        self.no_sandbox: set[str] = set()
        self.usados: set[str] = set()
        self._fatos: set[tuple[str, bytes]] = set()
        self._fatos_do_rascunho: frozenset[tuple[str, bytes]] | None = None
        self._rascunho = ""

    def guardar(self, resposta: str, contestado: Callable[[str], bool] | None) -> None:
        """Retém os trechos do rascunho que a verificação não contestou."""
        if contestado is None:
            self._rascunho = ""
            self._fatos_do_rascunho = None
            return
        aproveitavel = trechos_nao_contestados(resposta, contestado)
        # Uma primeira linha sozinha depois do corte pode ser só a abertura.
        # A rodada de reparo tem a palavra sobre o desfecho nesses casos.
        abertura_isolada = aproveitavel == resposta.strip().partition("\n")[0].strip()
        if sem_conteudo(aproveitavel) or (abertura_isolada and aproveitavel != resposta.strip()):
            return
        fatos = frozenset(self._fatos)
        if self._fatos_do_rascunho != fatos:
            self._rascunho = aproveitavel
            self._fatos_do_rascunho = fatos

    def resposta(self, resposta: str) -> str:
        """Uma rodada sem evidência adicional não substitui o rascunho aproveitável."""
        return self._rascunho if self._fatos_do_rascunho == self._fatos else resposta

    def record(self, name, result):
        self.feitas[name] += 1
        desfecho = desfecho_de(name, result)
        if desfecho:
            self.desfechos.pop(desfecho[0], None)
            self.desfechos[desfecho[0]] = desfecho[1]
        error = getattr(result, "error", None)
        payload = getattr(result, "result", None)
        if isinstance(payload, dict) and payload.get("ok") is False:
            error = error or payload.get("error")
        falhou = error or (
            isinstance(payload, dict) and (
                payload.get("ok") is False or payload.get("error")
                or payload.get("exit_code") not in (None, 0)
            )
        )
        if self._guardar_evidencia and (falhou or payload):
            # Uma nova tentativa que falhou importa mesmo se repetiu o erro anterior.
            fato = {"tentativa_com_falha": self.feitas[name]} if falhou else payload
            try:
                serializado = json.dumps(fato, sort_keys=True, ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                serializado = repr(fato)
            self._fatos.add((name, hashlib.sha256(serializado.encode("utf-8", errors="replace")).digest()))
        if not error:
            self.failures.pop(name, None)
            self._materia_prima(name, payload)
            return False
        self.had_failure = True
        self.erros += 1
        if re.search(r"valida|inv[aá]lid|invalid|required|obrigat|schema|contrato", str(error), re.I):
            self.failures[name] = self.failures.get(name, 0) + 1
        return self.failures.get(name, 0) >= self.limit

    def _materia_prima(self, name, payload) -> None:
        """Foto buscada para montar outra coisa é material, não entrega.

        session-3cd719f8: "monta uma imagem com todas elas" saiu com a colagem e as vinte
        fotos soltas embaixo, porque o recibo da busca exige os marcadores dela.
        """
        if not isinstance(payload, dict):
            return
        if name == "file_stage":
            self.no_sandbox |= {
                str(a.get("file_id")).casefold()
                for a in (payload, *(payload.get("arquivos") or ())) if isinstance(a, dict) and a.get("file_id")
            }
        elif name == "file_save" and payload.get("file_id"):
            # Um zip das fotos é embalagem: elas continuam sendo a entrega.
            if not str(payload.get("name") or "").lower().endswith(_PACOTES):
                self.usados |= self.no_sandbox
        self.usados |= {str(fid).casefold() for fid in payload.get("arquivos_usados") or ()}

    def final(self, text):
        """Sem conteúdo com recusa de validação ainda de pé vira a frase da recusa.

        Só a recusa de VALIDAÇÃO pendente (``failures``) autoriza dizer que "a
        ferramenta recusou os dados": um timeout, ou a recusa que a mesma tool já
        superou depois, não é isso.
        """
        return FAILURE_MESSAGE if self.failures and sem_conteudo(text) else text

    def aviso(self, text, *, entregues: int | None, com_tools: bool) -> str:
        return aviso_sem_conteudo(
            text, feitas=self.feitas, erros=self.erros, entregues=entregues, com_tools=com_tools
        )

    def sem_resposta(self, *, entregues: int | None) -> str:
        return texto_sem_conclusao(feitas=self.feitas, erros=self.erros, entregues=entregues)

    def arquivos_do_desfecho(self) -> list[str]:
        """Ids dos marcadores de arquivo que os desfechos do turno vão pôr na resposta."""
        marcadores = (_MARCADOR_DE_ARQUIVO.match(t) for d in self.desfechos.values() for t, _ in d.partes)
        return [m.group(1) for m in marcadores if m]

    def fechar(self, text: str) -> tuple[str, list[str]]:
        """Toda saída do laço passa aqui: os desfechos do turno chegam ao usuário."""
        if not self.usados:
            return com_desfechos(text, self.desfechos.values())

        def solta(trecho: str) -> bool:
            marcador = _MARCADOR_DE_ARQUIVO.match(trecho)
            return bool(marcador) and marcador.group(1).casefold() in self.usados

        return com_desfechos(text, [
            Desfecho(tuple(parte for parte in d.partes if not solta(parte[0]))) for d in self.desfechos.values()
        ])
