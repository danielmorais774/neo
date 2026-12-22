"""Escolher, em código, qual gravação baixar quando o Neo precisa de um ÁUDIO.

Nasceu do E2E 57c8cd12 (01/12): "quero o hino nacional da Espanha em MP3" fez 4
buscas que só traziam página de player, caiu no YouTube (que barra o sandbox) e
parou numa pergunta "qual destes?". No meio de uma tarefa, um MP3 é insumo: travar
por ele é travar a tarefa inteira. Aqui não há degrau "perguntar": a nota decide.

A nota: termos da consulta no título/autor/álbum (a melhor entre a consulta e as
alternativas), a fonte (acervo com licença primeiro) e a popularidade dentro da
mesma fonte. Derivado (remix, cover, karaokê, slowed…) que o pedido não pede e
duração fora da faixa não concorrem. Os números vivem em ``[audio]`` no neo.toml.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from core.video.escolha import duracao_legivel, fichas

#: Palavras do pedido que não estão no título de gravação nenhuma.
_META = frozenset(
    """o a os as de do da dos das e um uma que com para pra no na em me quero manda
    baixa baixar baixe mp3 ogg wav flac m4a audio audios arquivo som musica download
    descarga descargar gratis free oficial versao formato""".split()
)

FONTES_LEGIVEIS = {
    "commons": "Wikimedia Commons",
    "archive": "Internet Archive",
    "soundcloud": "SoundCloud",
}


@dataclass
class Candidato:
    fonte: str
    titulo: str
    autor: str = ""
    album: str = ""
    pagina: str = ""
    #: Arquivo direto (Commons, Archive). SoundCloud baixa pela ``pagina`` com yt-dlp.
    arquivo: str = ""
    duracao_s: float | None = None
    popularidade: int | None = None
    licenca: str = ""

    @classmethod
    def de_dict(cls, d: dict[str, Any]) -> "Candidato | None":
        fonte = str(d.get("fonte") or "").strip()
        titulo = str(d.get("titulo") or "").strip()
        if fonte not in FONTES_LEGIVEIS or not titulo:
            return None
        if not (d.get("arquivo") or d.get("pagina")):
            return None
        return cls(
            fonte=fonte,
            titulo=titulo,
            autor=str(d.get("autor") or "").strip()[:200],
            album=str(d.get("album") or "").strip()[:200],
            pagina=str(d.get("pagina") or "").strip(),
            arquivo=str(d.get("arquivo") or "").strip(),
            duracao_s=_segundos(d.get("duracao_s")),
            popularidade=_inteiro(d.get("popularidade")),
            licenca=str(d.get("licenca") or "").strip()[:120],
        )

    def chave(self) -> str:
        return self.arquivo or self.pagina

    def resumo(self) -> str:
        partes = [self.titulo]
        if self.autor:
            partes.append(self.autor)
        if self.duracao_s:
            partes.append(duracao_legivel(self.duracao_s))
        partes.append(FONTES_LEGIVEIS[self.fonte])
        return " · ".join(partes)


@dataclass
class Pontuado:
    candidato: Candidato
    nota: float
    cobertura: float
    elegivel: bool
    motivos: list[str] = field(default_factory=list)


def termos(consulta: str) -> list[str]:
    todas = fichas(consulta)
    uteis = [t for t in todas if t not in _META]
    return uteis or todas


def cobertura(consulta: str, c: Candidato) -> float:
    """Fração dos termos da consulta no título, autor ou álbum (4+ letras valem dentro de palavra)."""
    alvo = fichas(f"{c.titulo} {c.autor} {c.album}")
    if not alvo:
        return 0.0
    junto = " ".join(alvo)
    ts = termos(consulta)
    if not ts:
        return 0.0
    achados = sum(1 for t in ts if t in alvo or (len(t) >= 4 and t in junto))
    return achados / len(ts)


_SEM_PESO = frozenset("de do da dos das del la el los las le les the of by a o e y and et feat ft".split())


def fidelidade(consultas: list[str], titulo: str, descritores: frozenset[str]) -> float:
    """Fração das palavras do título que são a obra pedida (ou descritor de gravação).

    Mede crédito de outro artista no título ("Tapones De Punta - Himno Nacional
    Argentino" = 0,6), que a cobertura não vê: ela olha o pedido no título, não o
    que sobra dele. Número e palavra de uma letra não contam.
    """
    palavras = [t for t in fichas(titulo) if t not in _SEM_PESO and not t.isdigit() and len(t) > 1]
    if not palavras:
        return 1.0
    pedido = {t for q in consultas for t in fichas(q)}
    def da_obra(t: str) -> bool:
        return t in pedido or t in descritores or any(
            len(x) >= 4 and (x in t or t in x) for x in pedido
        )
    return sum(1 for t in palavras if da_obra(t)) / len(palavras)


def historica(consultas: list[str], titulo: str, ano_limite: int) -> bool:
    """Título com ano antes de ``ano_limite`` e pedido sem ano: gravação histórica."""
    anos = [int(a) for a in re.findall(r"(?<!\d)(1[89]\d\d)(?!\d)", titulo)]
    pede_ano = any(re.search(r"(?<!\d)1[89]\d\d(?!\d)", q) for q in consultas)
    return bool(anos) and min(anos) < ano_limite and not pede_ano


def _penalidades(c: Candidato, consultas: list[str], lista: list[str]) -> list[str]:
    texto = " " + " ".join(fichas(f"{c.titulo} {c.album}")) + " "
    pedido = " " + " ".join(fichas(" ".join(consultas))) + " "
    achadas = []
    for termo in lista:
        t = " ".join(fichas(termo))
        if t and f" {t} " in texto and f" {t} " not in pedido:
            achadas.append(termo)
    return achadas


def pontuar(consultas: list[str], candidatos: list[Candidato], aj: Any) -> list[Pontuado]:
    """Todos os candidatos com nota, elegíveis primeiro, nota maior primeiro."""
    consultas = [q for q in consultas if q.strip()]
    maior_pop: dict[str, int] = {}
    com_pop: dict[str, int] = {}
    for c in candidatos:
        if c.popularidade:
            maior_pop[c.fonte] = max(maior_pop.get(c.fonte, 0), c.popularidade)
            com_pop[c.fonte] = com_pop.get(c.fonte, 0) + 1
    pesos_fonte = dict(aj.peso_fonte)
    descritores = frozenset(" ".join(fichas(d)) for d in aj.descritores)
    vistos: set[str] = set()
    saida: list[Pontuado] = []
    for c in candidatos:
        if c.chave() in vistos:
            continue
        vistos.add(c.chave())
        cob = max((cobertura(q, c) for q in consultas), default=0.0)
        motivos: list[str] = []
        if cob < aj.cobertura_min:
            motivos.append(f"título cobre {cob:.0%} do pedido")
        pen = _penalidades(c, consultas, list(aj.penalidades))
        if pen:
            motivos.append("derivado: " + ", ".join(pen))
        if c.duracao_s is not None and not (aj.duracao_min_s <= c.duracao_s <= aj.duracao_max_s):
            motivos.append(f"duração {duracao_legivel(c.duracao_s)} fora da faixa")
        # Sem dado, ou um item só na fonte (comparado consigo mesmo daria nota
        # cheia): neutro.
        pop = 0.5
        if c.popularidade is not None and maior_pop.get(c.fonte) and com_pop.get(c.fonte, 0) >= 2:
            pop = math.log1p(c.popularidade) / math.log1p(maior_pop[c.fonte])
        nota = (
            aj.peso_cobertura * cob
            + pesos_fonte.get(c.fonte, 0.0)
            + aj.peso_popularidade * pop
            + aj.peso_fidelidade * fidelidade(consultas, c.titulo, descritores)
            - (aj.peso_historica if historica(consultas, c.titulo, aj.ano_historico) else 0.0)
        )
        saida.append(Pontuado(c, round(nota, 4), cob, not motivos, motivos))
    saida.sort(key=lambda p: (not p.elegivel, -p.nota))
    return saida


def nome_de_arquivo(titulo: str, formato: str) -> str:
    base = "-".join(fichas(titulo))[:60].strip("-") or "audio"
    return f"{base}.{formato}"


def _segundos(valor: Any) -> float | None:
    """``184.45``, ``"184.45"`` ou ``"3:04"`` → segundos."""
    if valor in (None, ""):
        return None
    if isinstance(valor, (int, float)):
        return float(valor) if valor > 0 else None
    texto = str(valor).strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", texto):
        return float(texto) or None
    if re.fullmatch(r"\d+(?::\d{1,2}){1,2}", texto):
        total = 0
        for parte in texto.split(":"):
            total = total * 60 + int(parte)
        return float(total) or None
    return None


def _inteiro(valor: Any) -> int | None:
    try:
        return int(valor) if valor not in (None, "") else None
    except (TypeError, ValueError):
        return None
