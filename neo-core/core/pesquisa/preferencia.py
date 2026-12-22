"""Que fonte o pedido prefere: "oficiais", "acadêmicas" ou qualquer uma.

docs/pesquisa-web-implementacao-plan.md, F4 (E2E 438ff5dd, fai_20261201_va28).
"Quero as fontes oficiais" ia só para quem REDIGE o relatório; quem busca não
sabia, e as 14 fontes da comparação Kafka × RabbitMQ foram blogs e LinkedIn.
Aqui a exigência vira regra de código, conferível no diário:

- **oficiais**: o site do próprio assunto: o RÓTULO PRINCIPAL do host (o mais
  específico, pulando ``www``/``docs``/``developer``…) igual a um nome do tema
  (``kafka.apache.org`` → "kafka"; ``rabbitmq.com`` → "rabbitmq"), o repositório
  ``org/nome`` no GitHub/GitLab, ou um domínio de governo (.gov, .gov.br, …);
- **academicas**: tier 1 do ``source_tiers`` (periódicos, repositórios, .edu).
- **referencia** (interno: quando o pedido não exige nada, decisão do Daniel em
  01/12): o site do próprio assunto OU fonte de referência (tier 1 e 2:
  universidade, governo, periódico, enciclopédia, imprensa de referência). Sem
  isto, com a cota do Google CSE esgotada, a busca entregava brainly, prezi e
  sites de vestibular (régua da F5).

E, para toda pesquisa, se o resultado é SOBRE O TEMA (``sobre_o_tema``): ele cita
um nome forte do assunto no título, no trecho ou no endereço.

Rótulo principal, e não "qualquer rótulo": com "apache" no tema, ``httpd.apache.org``
(o servidor web) virava "oficial" de uma pesquisa sobre Kafka. E uma página de
trabalho de aluno em ``.ufrj.br`` (tier 1) virava "oficial" de software (smoke
fb40a145): acadêmico não é oficial. O nome também precisa ser IGUAL ao rótulo
inteiro: ``kafka-python.readthedocs.io`` não é do Kafka, e o repositório
``fulano/mensageria-com-rabbitmq-e-kafka`` também não.

Puro (só stdlib e ``source_tiers``), para ser testado sozinho.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlparse

from core.pesquisa.source_tiers import TIER_ACADEMIC, TIER_REFERENCE, tier_for

FONTES = ("qualquer", "oficiais", "academicas")

#: Palavras do tema que não são nome de nada (e casariam com rótulos genéricos).
_GENERICAS = frozenset("""
    entre sobre como quando qual quais onde porque para pela pelo pelos pelas com sem mais menos
    cada vale pena muito pouco isso esse essa este esta aqui hoje agora todo toda todos todas
    comparacao comparar compare comparativo diferenca diferencas versus contra
    resumo explicacao explica explicar historia analise visao geral introducao guia tutorial
    arquitetura modelo modelos mensagem mensagens retencao ordenacao escalabilidade roteamento
    entrega casos caso recomendados recomendado criterios ressalvas vantagem vantagens desvantagens
    documentacao oficial oficiais fonte fontes site sites pagina paginas artigo artigos estudo estudos
    noticia noticias dados sistema sistemas plataforma ferramenta ferramentas projeto projetos uso usos
    with from what when which where best guide official documentation docs blog news compare comparison
    vs www com org net gov edu io dev app pt en br
""".split())

#: Hosts de código onde o "site oficial" é o caminho ``org/repo``.
_FORJAS = ("github.com", "gitlab.com", "codeberg.org", "bitbucket.org")

#: Subdomínios que não dizem de quem é o site (pulados ao achar o rótulo principal).
_SUBDOMINIOS_GENERICOS = frozenset(
    "www docs doc documentation developer developers dev learn api apis help support "
    "wiki blog en pt br community download downloads".split()
)

#: Governo e organismos públicos: fonte primária de lei, norma e dado oficial.
_GOVERNO = (
    ".gov", ".gov.br", ".mil", ".int", ".jus.br", ".leg.br", ".mp.br", ".gov.uk", ".gouv.fr",
    "europa.eu", "un.org", "who.int", "oecd.org", "worldbank.org", "imf.org",
)

#: Segmento de caminho que é só a VERSÃO da mesma página (/41/, /4.3/, /next/).
_SEGMENTO_DE_VERSAO = re.compile(r"^(v?\d+(\.\d+)*|next|current|latest|stable|main|master|trunk)$")

#: Segmento de caminho que é só o IDIOMA da mesma página (/pt-br/, /es/, /it-it/).
#: Lista fechada: "go" e "js" também têm duas letras e são assunto, não idioma.
_IDIOMAS = frozenset(
    "en pt es it fr de ja ko zh ru nl pl tr sv da fi no nb cs hu ro uk el he ar hi id th vi ms".split()
)
_SEGMENTO_DE_IDIOMA = re.compile(r"^([a-z]{2})(?:[-_]([a-z]{2,4}))?$")


def _e_idioma(segmento: str) -> bool:
    m = _SEGMENTO_DE_IDIOMA.match(segmento)
    return bool(m) and m.group(1) in _IDIOMAS

#: Termos técnicos em português → como a documentação (em inglês) os escreve.
#: A busca `site:postgresql.org <frase inteira em português>` trouxe CVE, ftp e
#: e-mails de 2005 (E2E 8df0a18b); `site:postgresql.org PostgreSQL replication`
#: trouxe a documentação de replicação.
_GLOSSARIO = {
    "replicacao": "replication", "replica": "replica", "replicas": "replicas",
    "escalabilidade": "scalability", "escalar": "scaling", "escalonamento": "scaling",
    "desempenho": "performance", "seguranca": "security", "arquitetura": "architecture",
    "transacao": "transactions", "transacoes": "transactions", "transacional": "transactions",
    "indice": "indexes", "indices": "indexes", "indexacao": "indexing",
    "consulta": "queries", "consultas": "queries", "armazenamento": "storage",
    "particionamento": "partitioning", "particao": "partitions", "particoes": "partitions",
    "extensao": "extensions", "extensoes": "extensions", "extensibilidade": "extensions",
    "consistencia": "consistency", "disponibilidade": "availability", "licenca": "license",
    "licenciamento": "licensing", "preco": "pricing", "precos": "pricing", "custo": "cost", "custos": "cost",
    "recursos": "features", "funcionalidades": "features", "concorrencia": "concurrency",
    "bloqueio": "locking", "bloqueios": "locking", "isolamento": "isolation", "durabilidade": "durability",
    "confiabilidade": "reliability", "latencia": "latency", "vazao": "throughput", "retencao": "retention",
    "ordenacao": "ordering", "roteamento": "routing", "entrega": "delivery", "mensagens": "messages",
    "fila": "queues", "filas": "queues", "topico": "topics", "topicos": "topics",
    "consumidor": "consumers", "consumidores": "consumers", "produtor": "producers", "produtores": "producers",
    "sincronizacao": "sync", "migracao": "migration", "instalacao": "installation",
    "configuracao": "configuration", "monitoramento": "monitoring", "autenticacao": "authentication",
    "criptografia": "encryption", "restauracao": "restore", "lancamento": "release", "versoes": "versions",
    "nuvem": "cloud", "vetorial": "vector", "vetores": "vector", "espacial": "spatial",
    "geoespacial": "geospatial", "agregacao": "aggregation", "agregacoes": "aggregation",
    "esquema": "schema", "documentos": "documents", "grafos": "graph", "memoria": "memory",
    "fragmentacao": "sharding", "gatilhos": "triggers", "procedimentos": "procedures",
    "funcoes": "functions", "visoes": "views", "tipos": "types",
    "streaming": "streaming", "eventos": "events", "limites": "limits", "limitacoes": "limitations",
}
#: Sinais de que a subconsulta está em português (aí só passam o glossário e os
#: termos técnicos; em inglês, passam as palavras de conteúdo).
_PALAVRAS_PT = frozenset("de do da dos das para com em e os as que entre ou no na nos nas um uma ao".split())
_PARADAS_EN = frozenset(
    "the a an of to in on for and or vs versus with from what when which how is are be by its it "
    "between over under best use using".split()
)


def _ascii(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()


def normalizar_fontes(valor: object) -> str:
    v = _ascii(str(valor or "")).strip()
    v = {"oficial": "oficiais", "academica": "academicas", "cientificas": "academicas"}.get(v, v)
    return v if v in FONTES else "qualquer"


def nomes_do_tema(tema: str) -> tuple[str, ...]:
    """Os nomes próprios candidatos do tema: palavras de 3+ letras fora da lista genérica.

    "Comparação entre Apache Kafka e RabbitMQ: arquitetura…" → ("apache", "kafka", "rabbitmq").
    Três letras entram (AWS, Git) só quando vêm em maiúsculas no tema.
    """
    nomes: list[str] = []
    proprios: list[str] = []
    for bruto in re.findall(r"[\w.+#-]+", tema or ""):
        for parte in re.split(r"[.\-]", bruto):
            p = _ascii(parte)
            p = re.sub(r"[^a-z0-9+#]", "", p)
            if not p or p in _GENERICAS or p in _PEDIDO or p.isdigit():
                continue
            if len(p) < 3 or (len(p) == 3 and not parte.isupper()):
                continue
            if p not in nomes:
                nomes.append(p)
            if parte[:1].isupper() and p not in proprios:
                proprios.append(p)
    # Com nome próprio no tema, só eles: a lista de palavras genéricas não acaba
    # ("arquiteturais", "padroes", "eles" no E2E d678d01f gastavam a descoberta).
    return tuple(proprios or nomes)


def _rotulos(url: str) -> tuple[str, list[str]]:
    p = urlparse(url if "://" in url else f"https://{url}")
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host, [r for r in host.split(".") if r]


def rotulo_principal(url: str) -> str:
    """O rótulo do host que diz DE QUEM é o site: ``kafka.apache.org`` → "kafka",
    ``docs.aws.amazon.com`` → "aws", ``www.rabbitmq.com`` → "rabbitmq"."""
    host, rotulos = _rotulos(url)
    sem_sufixo = rotulos[:-1]
    if len(rotulos) >= 3 and rotulos[-2] in ("com", "org", "net", "gov", "edu", "co", "ac"):
        sem_sufixo = rotulos[:-2]  # exemplo.com.br, exemplo.co.uk
    for r in sem_sufixo:
        if r not in _SUBDOMINIOS_GENERICOS:
            return r
    return sem_sufixo[-1] if sem_sufixo else host


def e_governo(url: str) -> bool:
    host, _ = _rotulos(url)
    return any(host == s.lstrip(".") or host.endswith(s if s.startswith(".") else "." + s) for s in _GOVERNO)


def e_oficial(url: str, nomes: tuple[str, ...] | list[str], hosts_oficiais: tuple[str, ...] | list[str] = ()) -> bool:
    """Site do próprio assunto, repositório oficial ou governo.

    Governo só vale quando nenhum projeto do tema tem site próprio descoberto
    (``hosts_oficiais`` vazio): numa comparação de bancos de dados, caixa.gov.br
    virava "oficial" (E2E 9e247272). Num tema de lei ou de dado público, o
    governo É a fonte oficial.
    """
    host, _ = _rotulos(url)
    if any(host == h or host.endswith("." + h) for h in hosts_oficiais):
        return True
    if e_governo(url):
        return not hosts_oficiais
    nomes_set = {n.lower() for n in nomes}
    if not nomes_set:
        return False
    if host in _FORJAS:
        partes = [s.lower() for s in urlparse(url).path.split("/") if s][:2]
        return any(s in nomes_set for s in partes)
    return rotulo_principal(url) in nomes_set


def chave_de_pagina(url: str) -> str:
    """Host + caminho sem os segmentos de versão e de idioma:
    ``kafka.apache.org/41/configuration/x`` e ``/43/configuration/x`` são a mesma
    página (a busca `site:` trouxe as duas), e ``mongodb.com/pt-br/x`` e ``/es/x``
    também (E2E 9e247272)."""
    p = urlparse(url if "://" in url else f"https://{url}")
    host, _ = _rotulos(url)
    partes = [s for s in p.path.lower().split("/")
              if s and not _SEGMENTO_DE_VERSAO.match(s) and not _e_idioma(s)]
    return host + "/" + "/".join(partes).removesuffix(".html")


def host_do_nome(url: str, nome: str) -> str:
    """O domínio do projeto a partir do rótulo do nome: ``docs.couchbase.com`` →
    ``couchbase.com`` (o `site:` cobre docs. e www.); ``kafka.apache.org`` fica
    inteiro (``apache.org`` é a fundação toda)."""
    host, rotulos = _rotulos(url)
    if nome in rotulos:
        return ".".join(rotulos[rotulos.index(nome):])
    return host


def palavras_chave(consulta: str, nomes: tuple[str, ...] | list[str] = (), maximo: int = 3) -> list[str]:
    """Termos curtos para buscar DENTRO da documentação (em inglês).

    Em português: só o que o glossário traduz e os termos técnicos (siglas, nomes
    com maiúscula no meio, números: JSON, InnoDB, KRaft, 4.2). Em inglês: as
    palavras de conteúdo. Os nomes do tema ficam de fora (o `site:` já é deles).
    """
    brutos = re.findall(r"[\w.+#-]+", consulta or "")
    em_pt = any(_ascii(b) in _PALAVRAS_PT for b in brutos) or bool(re.search(r"[ãõçáéíóúâêô]", consulta or "", re.I))
    nomes_set = {n.lower() for n in nomes}
    saida: list[str] = []
    for bruto in brutos:
        b = bruto.strip(".-")
        a = re.sub(r"[^a-z0-9+#.-]", "", _ascii(b))
        if not a or a in nomes_set or len(a) < 3:
            continue
        tecnico = (any(c.isupper() for c in b[1:]) or any(c.isdigit() for c in b) or "+" in b or "#" in b)
        if em_pt:
            termo = _GLOSSARIO.get(a) or (a if tecnico else None)
        else:
            termo = None if (a in _PARADAS_EN or a in _GENERICAS) else a
        if termo and termo not in saida:
            saida.append(termo)
        if len(saida) >= maximo:
            break
    return saida


def relevante(resultado: dict, consulta: str, nomes: tuple[str, ...] | list[str] = ()) -> bool:
    """O resultado da busca fala de algum termo da subconsulta (título, trecho ou
    endereço)? Sem termo além dos nomes, tudo é relevante.

    Preferência sem relevância pôs na frente o CVE, o ftp e os e-mails de 2005 do
    postgresql.org (E2E 8df0a18b): é a lição da F2 (tier antes da relevância
    trouxe a Wikipédia de Franz Kafka), agora com "oficial" no lugar de tier.
    """
    termos = set(palavras_chave(consulta, nomes, maximo=8))
    brutos = re.findall(r"[\w]+", _ascii(consulta))
    termos |= {b for b in brutos if len(b) >= 5 and b not in _GENERICAS and b not in {n.lower() for n in nomes}}
    # Variação de um nome do tema também é o tema, não o assunto da subconsulta:
    # "industrialização" casava com a "Revolução Industrial" do trecho, e "Idade
    # Moderna" passava na frente numa subconsulta sobre carvão (E2E 5d9e9a05).
    raizes = {n.lower()[:6] for n in nomes if len(n) >= 6}
    termos = {t for t in termos if t[:6] not in raizes}
    if not termos:
        return True
    texto = " ".join(str(resultado.get(k) or "") for k in ("title", "snippet"))
    texto += " " + urlparse(str(resultado.get("url") or "")).path.replace("-", " ").replace("_", " ").replace("/", " ")
    tokens = set(re.findall(r"[a-z0-9+#]+", _ascii(texto)))

    def casa(t: str) -> bool:
        if t in tokens:
            return True
        raiz = t[:6] if len(t) >= 6 else None  # replication ~ replica, partitions ~ partitioning
        return bool(raiz) and any(tok.startswith(raiz) for tok in tokens)

    return any(casa(t) for t in termos)


def e_academica(url: str) -> bool:
    return tier_for(url) == TIER_ACADEMIC


def preferida(
    url: str, fontes: str, nomes: tuple[str, ...] | list[str] = (), hosts_oficiais: tuple[str, ...] | list[str] = ()
) -> bool:
    if fontes == "oficiais":
        return e_oficial(url, nomes, hosts_oficiais)
    if fontes == "academicas":
        return e_academica(url)
    if fontes == "referencia":
        return e_oficial(url, nomes, hosts_oficiais) or tier_for(url) <= TIER_REFERENCE
    return False

def preferida_aqui(
    resultado: dict, fontes: str, nomes: tuple[str, ...] | list[str], hosts_oficiais: tuple[str, ...] | list[str],
    consulta: str, ancoras: tuple[str, ...] | list[str],
) -> bool:
    """A fonte passa na frente NESTA subconsulta: é da origem preferida E fala do assunto.

    - oficial/acadêmica: da origem e ``relevante`` à subconsulta. Só "oficial" punha
      CVE e ftp do postgresql.org na frente (E2E 8df0a18b).
    - referência (tier 1–2, sem exigência no pedido): o artigo SOBRE o tema (título
      cobre o tema: en.wikipedia Industrial_Revolution, diário 7cb3a704), ou relevante
      E com dois nomes do tema no título/trecho. Relevante sozinho é frouxo: a raiz de
      "pioneirismo" casou com "Pioneiro" e a Wikipédia de Bill Gates passou na frente
      (E2E 054d0f32).
    """
    url = str(resultado.get("url") or "")
    if not preferida(url, fontes, nomes, hosts_oficiais):
        return False
    if fontes != "referencia" or e_oficial(url, nomes, hosts_oficiais):
        return relevante(resultado, consulta, nomes)
    return cobre_o_tema(resultado, ancoras) or (
        relevante(resultado, consulta, nomes) and cobre_o_tema(resultado, ancoras, so_titulo=False)
    )

#: Palavras de PEDIDO, não de assunto ("Quero um resumo…", "Pesquise a fundo…"):
#: maiúsculas por abrirem a frase, e não por serem nome.
_PEDIDO = frozenset(
    "quero queria preciso gostaria pesquise pesquisar pesquisa explique explica explicar mostre "
    "liste listar encontre encontrar busque buscar procure procurar traga faca faz diga conte".split()
)
#: Assunto que não tem nome próprio mas tem sigla com sinônimos ("Notícias do dia
#: sobre AI"): todos valem como a mesma âncora.
_SINONIMOS = (
    ("ia", "ai", "inteligencia artificial", "artificial intelligence", "chatgpt", "openai", "llm", "llms",
     "gpt", "machine learning", "aprendizado de maquina", "generativa", "generative"),
)


def ancoras_do_tema(*textos: str) -> tuple[str, ...]:
    """Os nomes FORTES do assunto: nome próprio (Redis, RabbitMQ, Revolução), sigla
    (AWS, LGPD) e os sinônimos de IA. Palavra comum não entra: "bancos vetoriais"
    não casaria com "vector databases" e derrubaria a página boa em inglês.

    Vazio = o tema não tem nome forte, e o filtro de assunto não se aplica.
    """
    ancoras: list[str] = []

    def por(a: str) -> None:
        for grupo in _SINONIMOS:
            if a in grupo:
                for s in grupo:
                    if s not in ancoras:
                        ancoras.append(s)
                return
        if a not in ancoras:
            ancoras.append(a)

    for texto in textos:
        if re.search(r"\b(?:inteligencia artificial|artificial intelligence)\b", _ascii(texto)):
            por("ia")
        for bruto in re.findall(r"[\w.+#-]+", texto or ""):
            for parte in re.split(r"[.\-]", bruto):
                p = re.sub(r"[^a-z0-9+#]", "", _ascii(parte))
                if not p or p.isdigit() or p in _GENERICAS or p in _PEDIDO:
                    continue
                sigla = parte.isupper() and 2 <= len(p) <= 6
                proprio = len(p) >= 3 and parte[:1].isupper()
                if sigla or proprio:
                    por(p)
    return tuple(ancoras)


def sobre_o_tema(resultado: dict, ancoras: tuple[str, ...] | list[str]) -> bool:
    """O resultado fala de alguma âncora do tema no título, no trecho ou no
    endereço (host e caminho)? Sem âncora, tudo passa.

    Sem isto, o retriever lia o que a busca trouxesse: scamadviser e um site de
    filme pirata para "Redis × Memcached" (E2E a6fbe5df), xnxx para a Revolução
    Industrial e GTA 6 para notícias de IA (régua da F5, 01/12).
    """
    if not ancoras:
        return True
    exatas, pela_raiz = _casamentos(resultado, ancoras)
    if exatas:
        return True
    # A raiz sozinha é frouxa: "pet industry" casava com "industrial" e a página de
    # vagas da Chewy entrou numa pesquisa sobre a Revolução Industrial (diário
    # 56ad932d). Com mais de uma âncora, a raiz precisa casar com duas.
    return pela_raiz >= min(2, len(ancoras)) if pela_raiz else False


def cobre_o_tema(resultado: dict, ancoras: tuple[str, ...] | list[str], *, so_titulo: bool = True) -> bool:
    """O resultado é sobre o tema INTEIRO, não sobre um dos nomes: casa com duas
    âncoras (ou com a única). É o artigo da enciclopédia sobre o assunto.

    ``relevante`` ignora os nomes do tema e olha só os outros termos da subconsulta
    ("causas", "começou"); por isso ``en.wikipedia.org/wiki/Industrial_Revolution``
    era lida mas não passava na frente (diário 7cb3a704). Casar com um nome só não
    basta: a Wikipédia de Franz Kafka numa pesquisa sobre Kafka × RabbitMQ (F2),
    a de ``Inglaterra`` numa sobre a Revolução Industrial.
    """
    if not ancoras:
        return False
    # Por padrão, título e endereço, sem o trecho: "História dos Estados Unidos" cita
    # a Revolução Industrial no trecho e passava na frente (E2E 054d0f32).
    alvo = {"title": resultado.get("title"), "url": resultado.get("url")} if so_titulo else resultado
    exatas, pela_raiz = _casamentos(alvo, ancoras)
    return exatas + pela_raiz >= min(2, len(ancoras))


def _casamentos(resultado: dict, ancoras: tuple[str, ...] | list[str]) -> tuple[int, int]:
    """(âncoras casadas por inteiro, âncoras casadas só pela raiz) no título, trecho
    e endereço. "industrial" ~ "industrialização", "revolucao" ~ "revolution"."""
    url = urlparse(str(resultado.get("url") or ""))
    texto = " ".join([
        str(resultado.get("title") or ""), str(resultado.get("snippet") or ""),
        url.hostname or "", url.path,
    ])
    tokens = re.findall(r"[a-z0-9+#]+", _ascii(texto))
    junto = f" {' '.join(tokens)} "
    exatas = pela_raiz = 0
    for a in ancoras:
        if f" {a} " in junto:
            exatas += 1
        elif " " not in a and len(a) >= 6 and any(t.startswith(a[:6]) for t in tokens):
            pela_raiz += 1
    return exatas, pela_raiz


def consulta_de_referencia(tema: str, consulta: str, maximo: int = 2) -> str:
    """Os nomes do TEMA, COM acento e no máximo 2, para achar o artigo do assunto na
    enciclopédia: "Revolução Industrial", não a frase da subconsulta. Com 3 nomes
    ("… Inglaterra") a busca devolvia o artigo da Inglaterra (diário 56ad932d), e
    sem acento o ddgs trouxe pornografia. Sem nome forte, a própria subconsulta."""
    fonte = tema or consulta
    ancoras = {a for a in ancoras_do_tema(fonte) if " " not in a}
    nomes: list[str] = []
    for bruto in re.findall(r"[\w+#-]+", fonte):
        if _ascii(bruto) in ancoras and bruto not in nomes:
            nomes.append(bruto)
        if len(nomes) >= maximo:
            break
    return " ".join(nomes) if nomes else consulta


_PEDE_OFICIAL = re.compile(
    r"\b(?:oficia(?:l|is)|official|document[aã]cao|documentation|docs|fontes? primarias?|primary sources?|site do|sites? d[eo]s?)\b"
)
_PEDE_ACADEMICA = re.compile(
    r"\b(?:academic[oa]s?|cientific[oa]s?|scientific|artigos?|papers?|estudos?|periodicos?|scielo|revistas? cientificas?|"
    r"revisad[oa]s? por pares|peer.reviewed|teses?|dissertacoes?|literatura)\b"
)


def exigencia_confirmada(fontes: str, mensagem: str) -> str:
    """``fontes`` que o cérebro mandou só vale se a MENSAGEM do usuário pede aquilo.

    Na régua da F5 (sessão f9e11169), "Quais foram as causas da Revolução Industrial
    e por que começou na Inglaterra?" virou ``fontes=academicas`` por conta do
    cérebro: a pesquisa leu arXiv e Semantic Scholar para uma pergunta de história
    geral. Sem a mensagem (agenda, ciclo sintetizado), não há como conferir e o valor
    fica como veio.
    """
    if fontes == "qualquer" or not (mensagem or "").strip():
        return fontes
    texto = _ascii(mensagem)
    rx = _PEDE_OFICIAL if fontes == "oficiais" else _PEDE_ACADEMICA
    return fontes if rx.search(texto) else "qualquer"


def e_ruido(url: str, hosts: tuple[str, ...] | list[str]) -> bool:
    """Host de lição pronta, slide de aluno ou cursinho (``[pesquisa] ruido_hosts``)."""
    h = (urlparse(url).hostname or "").lower().removeprefix("www.")
    return any(h == d or h.endswith("." + d) for d in hosts)


def ruido_liberado(liberado_por: tuple[str, ...] | list[str], *textos: str) -> bool:
    """O tema ou o pedido pede esse tipo de site de propósito."""
    junto = _ascii(" ".join(textos)).lower()
    return any(re.search(rf"\b{re.escape(_ascii(t).lower())}\b", junto) for t in liberado_por)


def so_referencia(
    candidatos: list[dict], ancoras: tuple[str, ...] | list[str]
) -> tuple[list[dict], list[dict]]:
    """Tema sem site próprio, e a busca trouxe referência: lê só ela.

    Lista de hosts não alcança a cauda (a régua P2 trocou brainly por aprovatotal,
    planejamentosdeaula e blogs de aluno). O critério é estrutural: havendo ao
    menos um candidato de referência (tier 1–2, ou a ``_preferida`` da subconsulta),
    ficam os de referência e as páginas sobre o tema INTEIRO (``cobre_o_tema`` no
    título/endereço, de qualquer tier). O resto sai sem leitura, nem para completar a
    cota. Sem nenhuma referência não há o que preferir: devolve tudo.

    Devolve ``(ficam, descartados)``.
    """
    def _referencia(r: dict) -> bool:
        return bool(r.get("_preferida")) or tier_for(str(r.get("url") or "")) <= TIER_REFERENCE

    if not any(_referencia(r) for r in candidatos):
        return candidatos, []
    ficam = [r for r in candidatos if _referencia(r) or cobre_o_tema(r, ancoras)]
    saem = [r for r in candidatos if r not in ficam]
    return ficam, saem
