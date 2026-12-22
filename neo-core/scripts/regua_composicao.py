"""Régua da F0 da composição como tool do cérebro.

docs/composicao-como-tool-do-cerebro-plan.md · resultado em docs/composicao-como-tool-do-cerebro-f0.md

Mede, sobre o corpus de tests/replay/composition/f0/corpus.json:

1. Resolução do nome para a entidade do Wikidata, em quatro braços:
   nome curto ou nome próprio × top-1 da busca ou escolha coerente pelo tipo
   (o P31 que cobre mais itens da lista entre os candidatos de cada um).
2. Cadeia de mídia por entidade: propriedade do Wikidata (P154/P94, P41, P18)
   → imagem principal do artigo ligado por sitelink (ptwiki, enwiki).
3. Seleção de lista: entidades ligadas pela página-fonte com o mesmo tipo do
   ouro, contra o ouro (precisão e cobertura).

Modos:
  descobrir  imprime os candidatos de cada nome (para conferir o ouro à mão)
  medir      roda os braços e imprime as tabelas

  --gravar http.json   grava as respostas (aparadas às propriedades usadas)
  --repetir http.json  lê só do arquivo, sem rede (testes da F1)
  --folha DIR          baixa miniaturas da mídia escolhida para conferência visual

Rodar no container (mesma rede de produção):
  docker exec -w /app neo-core python scripts/regua_composicao.py medir --gravar /tmp/http.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlencode

import httpx

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "tests" / "replay" / "composition" / "f0" / "corpus.json"
WD = "https://www.wikidata.org/w/api.php"
UA = "neo-composicao-regua/0.1"
LANGS = ("pt", "en")
WIKIS = ("ptwiki", "enwiki")
KEEP_PROPS = {"P31", "P279", "P154", "P94", "P41", "P18", "P856", "P17", "P30"}
MEDIA_PROP = {"logo": ("P154", "P94"), "coat": ("P94", "P154"), "flag": ("P41",), "image": ("P18",)}
CANDIDATES = 7
ARMS = ("curto_top1", "curto_coerente", "curto_superclasse", "proprio_top1", "proprio_coerente", "proprio_superclasse")
BATCH = 50
#: Erros do MediaWiki que chegam com HTTP 200 e passam com espera.
TRANSIENT = {"ratelimited", "maxlag", "readonly", "cirrussearch-too-busy-error", "internal_api_error_DBQueryError"}


class Http:
    """GET com gravação e repetição. A chave ignora a ordem dos parâmetros."""

    def __init__(self, record: Path | None, replay: Path | None, offline: bool = False, pause: float = 0.5):
        self.record, self.replay, self.pause = record, replay, pause
        self.store: dict[str, object] = json.loads(replay.read_text()) if replay else {}
        self.client = None if offline else httpx.Client(headers={"User-Agent": UA}, timeout=30)
        self.requests = self.retries = 0
        self.seconds = 0.0

    @staticmethod
    def key(url: str, params: dict) -> str:
        return url + "?" + urlencode(sorted(params.items()))

    def get(self, url: str, trim=None, **params):
        params = {**params, "format": "json"}
        key = self.key(url, params)
        if key in self.store:
            return self.store[key]
        if self.client is None:
            raise KeyError(f"sem gravação para {key}")
        for attempt in range(8):
            start = time.monotonic()
            response = self.client.get(url, params=params)
            self.seconds += time.monotonic() - start
            self.requests += 1
            if response.status_code == 429:
                self.retries += 1
                time.sleep(min(float(response.headers.get("retry-after", 5)), 30) + 0.5)
                continue
            response.raise_for_status()
            body = response.json()
            # O MediaWiki devolve erro com HTTP 200 ({"error": {"code": "ratelimited"}}).
            # Gravar esse corpo como resposta vira "busca sem resultado".
            error = body.get("error") if isinstance(body, dict) else None
            if error:
                if error.get("code") in TRANSIENT or "too-busy" in str(error.get("code")):
                    self.retries += 1
                    time.sleep(min(float(response.headers.get("retry-after", 0)) or 2 ** attempt, 30) + 0.5)
                    continue
                raise RuntimeError(f"{url}: {error.get('code')} {error.get('info')}")
            body = trim(body) if trim else body
            self.store[key] = body
            time.sleep(self.pause)
            return body
        raise RuntimeError(f"429 persistente em {url}")

    def save(self):
        if self.record:
            self.record.write_text(json.dumps(self.store, ensure_ascii=False, sort_keys=True))


def _trim_entities(body):
    for entity in body.get("entities", {}).values():
        entity["claims"] = {k: v for k, v in entity.get("claims", {}).items() if k in KEEP_PROPS}
        for key in ("labels", "descriptions", "aliases"):
            entity[key] = {k: v for k, v in entity.get(key, {}).items() if k in LANGS}
        entity["sitelinks"] = {k: {"title": v["title"]} for k, v in entity.get("sitelinks", {}).items() if k in WIKIS}
        for key in ("pageid", "ns", "title", "lastrevid", "modified", "type"):
            entity.pop(key, None)
    return body


def _trim_search(body):
    return {"search": [
        {k: hit.get(k) for k in ("id", "label", "description")} for hit in body.get("search", [])
    ]}


class Wikimedia:
    def __init__(self, http: Http):
        self.http = http
        self.entities: dict[str, dict] = {}
        # Cache por entidade: a chave da requisição depende da composição do lote,
        # que muda com a ordem de carregamento. Repetir pelo lote quebraria à toa.
        for key, body in http.store.items():
            if "action=wbgetentities" in key and isinstance(body, dict):
                self.entities.update({k: v for k, v in body.get("entities", {}).items() if "missing" not in v})

    def search(self, name: str, lang: str = "pt") -> list[dict]:
        body = self.http.get(
            WD, trim=_trim_search, action="wbsearchentities", search=name, language=lang,
            uselang=lang, type="item", limit=CANDIDATES,
        )
        return body["search"]

    def load(self, qids):
        missing = sorted({q for q in qids if q and q not in self.entities})
        for i in range(0, len(missing), BATCH):
            body = self.http.get(
                WD, trim=_trim_entities, action="wbgetentities", ids="|".join(missing[i:i + BATCH]),
                props="labels|descriptions|aliases|claims|sitelinks", languages="|".join(LANGS),
            )
            self.entities.update({k: v for k, v in body.get("entities", {}).items() if "missing" not in v})
        return [self.entities.get(q) for q in qids]

    def values(self, qid: str, prop: str, best: bool = False) -> list:
        """Valores não deprecados. ``best`` fica só com o rank mais alto: na mídia, com
        'preferred' presente, os 'normal' são histórico (a bandeira medieval da França).
        No tipo (P31) vale tudo: o 'preferred' do Python é um subtipo e esconderia Q9143."""
        claims = [c for c in self.entities.get(qid, {}).get("claims", {}).get(prop, []) if c.get("rank") != "deprecated"]
        preferred = [c for c in claims if c.get("rank") == "preferred"]
        out = []
        for claim in (preferred or claims) if best else claims:
            value = claim.get("mainsnak", {}).get("datavalue", {}).get("value")
            out.append(value.get("id") if isinstance(value, dict) else value)
        return [v for v in out if v]

    def label(self, qid: str) -> str:
        entity = self.entities.get(qid, {})
        for lang in LANGS:
            if lang in entity.get("labels", {}):
                return entity["labels"][lang]["value"]
        return qid

    def description(self, qid: str) -> str:
        entity = self.entities.get(qid, {})
        for lang in LANGS:
            if lang in entity.get("descriptions", {}):
                return entity["descriptions"][lang]["value"]
        return ""

    def page_images(self, wiki: str, titles: list[str]) -> dict[str, dict]:
        host = f"https://{wiki.removesuffix('wiki')}.wikipedia.org/w/api.php"
        out = {}
        unique = sorted(set(t for t in titles if t))
        for i in range(0, len(unique), BATCH):
            body = self.http.get(
                host, action="query", prop="pageimages|pageprops", titles="|".join(unique[i:i + BATCH]),
                piprop="name|thumbnail", pithumbsize=200, pilicense="any",
                ppprop="page_image_free|page_image", redirects=1,
            )
            query = body.get("query", {})
            rename = {r["from"]: r["to"] for r in query.get("normalized", []) + query.get("redirects", [])}
            pages = {page["title"]: page for page in query.get("pages", {}).values()}
            for title in unique[i:i + BATCH]:
                final = rename.get(rename.get(title, title), rename.get(title, title))
                page = pages.get(final) or {}
                props = page.get("pageprops", {})
                if page.get("pageimage"):
                    out[title] = {
                        "file": page["pageimage"],
                        "free": props.get("page_image_free") == page["pageimage"],
                        "thumb": (page.get("thumbnail") or {}).get("source"),
                    }
        return out

    def links(self, wiki: str, title: str) -> list[str]:
        host = f"https://{wiki.removesuffix('wiki')}.wikipedia.org/w/api.php"
        qids, cont = [], {}
        while True:
            body = self.http.get(
                host, action="query", generator="links", titles=title, gpllimit="max", gplnamespace=0,
                prop="pageprops", ppprop="wikibase_item", redirects=1, **cont,
            )
            for page in body.get("query", {}).get("pages", {}).values():
                qid = page.get("pageprops", {}).get("wikibase_item")
                if qid:
                    qids.append(qid)
            if "continue" not in body:
                return sorted(set(qids))
            cont = {k: v for k, v in body["continue"].items() if k != "continue"}


def kinds(wm: Wikimedia, qid: str, up: bool) -> list[str]:
    """P31 do item e, com ``up``, a superclasse direta (P279) de cada P31."""
    direct = wm.values(qid, "P31")
    if not up:
        return direct
    return list(dict.fromkeys(direct + [sup for kind in direct for sup in wm.values(kind, "P279")]))


def coherent(wm: Wikimedia, candidate_lists: list[list[str]], up: bool = False):
    """Tipo que cobre mais itens; cada item fica com o melhor candidato desse tipo."""
    if up:
        wm.load([kind for candidates in candidate_lists for q in candidates for kind in wm.values(q, "P31")])
    cover, rank = Counter(), Counter()
    for candidates in candidate_lists:
        seen = set()
        for position, qid in enumerate(candidates):
            for kind in kinds(wm, qid, up):
                if kind not in seen:
                    seen.add(kind)
                    cover[kind] += 1
                    rank[kind] += position
    if not cover:
        return None, [None] * len(candidate_lists)
    kind = min(cover, key=lambda k: (-cover[k], rank[k]))
    chosen = [next((q for q in candidates if kind in kinds(wm, q, up)), None) for candidates in candidate_lists]
    return kind, chosen


def media(wm: Wikimedia, qid: str, kind: str, images: dict) -> dict:
    props = {}
    for prop in MEDIA_PROP[kind]:
        found = wm.values(qid, prop, best=True)
        if found:
            props[prop] = found[0]
    sitelinks = wm.entities.get(qid, {}).get("sitelinks", {})
    pages = {wiki: images[wiki].get(sitelinks.get(wiki, {}).get("title")) for wiki in WIKIS}
    chain = None
    if props:
        prop, file = next(iter(props.items()))
        chain = {"source": prop, "file": file, "free": True,
                 "thumb": "https://commons.wikimedia.org/w/thumb.php?" + urlencode({"f": file, "w": 200})}
    else:
        for wiki in WIKIS:
            if pages[wiki]:
                chain = {"source": wiki, **pages[wiki]}
                break
    return {"props": props, "pages": pages, "chain": chain, "official_site": bool(wm.values(qid, "P856"))}


def discover(wm: Wikimedia, corpus: dict):
    for category in corpus["categorias"]:
        print(f"\n## {category['id']} ({category['midia']})")
        for item in category["itens"]:
            for form in ("curto", "proprio"):
                hits = wm.search(item[form])
                wm.load([hit["id"] for hit in hits])
                shown = [f"{h['id']} {wm.label(h['id'])} — {wm.description(h['id'])[:45]}" for h in hits[:5]]
                print(f"- {form}: {item[form]!r} ouro={item['ouro']}")
                for line in shown:
                    print(f"    {line}")


def measure(wm: Wikimedia, corpus: dict, sheet: Path | None):
    report = {"categorias": [], "selecoes": []}
    for category in corpus["categorias"]:
        items = category["itens"]
        golds = [item["ouro"] for item in items]
        arms = {}
        for form in ("curto", "proprio"):
            lists = [[hit["id"] for hit in wm.search(item[form])] for item in items]
            wm.load([q for candidates in lists for q in candidates] + golds)
            kind, chosen = coherent(wm, lists)
            kind_up, chosen_up = coherent(wm, lists, up=True)
            arms[f"{form}_top1"] = [candidates[0] if candidates else None for candidates in lists]
            arms[f"{form}_coerente"] = chosen
            arms[f"{form}_superclasse"] = chosen_up
            arms[f"{form}_tipo"] = kind
            arms[f"{form}_tipo_superclasse"] = kind_up
        images = {}
        for wiki in WIKIS:
            titles = [wm.entities.get(q, {}).get("sitelinks", {}).get(wiki, {}).get("title") for q in golds]
            images[wiki] = wm.page_images(wiki, titles)
        rows = []
        for i, item in enumerate(items):
            rows.append({
                "curto": item["curto"], "proprio": item["proprio"], "ouro": item["ouro"],
                "rotulo": wm.label(item["ouro"]),
                **{arm: arms[arm][i] for arm in ARMS},
                "midia": media(wm, item["ouro"], category["midia"], images),
            })
        report["categorias"].append({
            "id": category["id"], "midia": category["midia"], "tipo_curto": arms["curto_tipo"],
            "tipo_proprio": arms["proprio_tipo"], "tipo_proprio_superclasse": arms["proprio_tipo_superclasse"],
            "itens": rows,
        })
    for selection in corpus.get("selecoes_de_lista", []):
        gold = selection["ouro"] or []
        wm.load(gold)
        kinds = Counter(kind for q in gold for kind in wm.values(q, "P31"))
        # Tipo da lista = P31 presente em pelo menos metade do ouro (clube de
        # futebol e clube poliesportivo convivem nos clubes brasileiros).
        gold_kinds = {k for k, n in kinds.items() if 2 * n >= len(gold)} if gold else set()
        countries = set()
        if selection.get("filtro_paises"):
            for name in selection["filtro_paises"]:
                hits = wm.search(name)
                countries.add(hits[0]["id"] if hits else None)
        for wiki, title in selection["fontes"].items():
            linked = wm.links(wiki, title)
            wm.load(linked)
            same = [q for q in linked if gold_kinds & set(wm.values(q, "P31"))]
            if countries:
                same = [q for q in same if countries & set(wm.values(q, "P17"))]
            hit = set(same) & set(gold)
            report["selecoes"].append({
                "id": selection["id"], "wiki": wiki, "pagina": title, "ligadas": len(linked),
                "mesmo_tipo": len(same), "ouro": len(gold), "acertos": len(hit),
                "sobram": [wm.label(q) for q in same if q not in gold][:12],
                "faltam": [wm.label(q) for q in gold if q not in hit],
            })
    if sheet:
        contact_sheet(report, sheet)
    return report


def contact_sheet(report: dict, folder: Path):
    from io import BytesIO

    from PIL import Image, ImageDraw

    folder.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=True)
    for category in report["categorias"]:
        tiles = []
        for row in category["itens"]:
            chain = row["midia"]["chain"]
            tile = Image.new("RGB", (220, 250), "white")
            if chain and chain.get("thumb"):
                for _ in range(4):
                    response = client.get(chain["thumb"])
                    if response.status_code != 429:
                        break
                    time.sleep(float(response.headers.get("retry-after", 5)) + 0.5)
                try:
                    image = Image.open(BytesIO(response.content)).convert("RGBA")
                    image.thumbnail((200, 200))
                    tile.paste(image, (10, 10), image)
                except Exception:  # noqa: BLE001 — a folha é só para olhar
                    pass
            ImageDraw.Draw(tile).text((10, 215), f"{row['curto']} ({chain['source'] if chain else '-'})", fill="black")
            tiles.append(tile)
        sheet = Image.new("RGB", (220 * len(tiles), 250), "#cccccc")
        for i, tile in enumerate(tiles):
            sheet.paste(tile, (220 * i, 0))
        sheet.save(folder / f"{category['id']}.png")


def print_tables(report: dict, http: Http):
    def ok(row, arm):
        return row[arm] == row["ouro"]

    print("\n| Categoria | Itens | curto top-1 | curto coerente | curto +P279 | próprio top-1 | próprio coerente | próprio +P279 | Mídia no Wikidata | Artigo (pt ou en) | Cadeia |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    total = Counter()
    for category in report["categorias"]:
        rows = category["itens"]
        n = len(rows)
        counts = {arm: sum(ok(r, arm) for r in rows) for arm in ARMS}
        prop = sum(bool(r["midia"]["props"]) for r in rows)
        page = sum(any(r["midia"]["pages"].values()) for r in rows)
        chain = sum(bool(r["midia"]["chain"]) for r in rows)
        total.update({"n": n, "prop": prop, "page": page, "chain": chain, **counts})
        print(f"| {category['id']} | {n} | " + " | ".join(str(counts[arm]) for arm in ARMS) + f" | {prop} | {page} | {chain} |")
    print(f"| **total** | {total['n']} | " + " | ".join(str(total[arm]) for arm in ARMS) + f" | {total['prop']} | {total['page']} | {total['chain']} |")
    print("\nErros por braço:")
    for category in report["categorias"]:
        for row in category["itens"]:
            wrong = [arm for arm in ARMS if not ok(row, arm)]
            if wrong:
                print(f"- {category['id']}/{row['curto']}: " + ", ".join(f"{arm}={row[arm]}" for arm in wrong))
    print("\nMídia escolhida pela cadeia:")
    for category in report["categorias"]:
        for row in category["itens"]:
            chain = row["midia"]["chain"]
            desc = f"{chain['source']}: {chain['file']}{'' if chain.get('free') else ' (não livre)'}" if chain else "nada"
            print(f"- {category['id']}/{row['curto']}: {desc}")
    print("\n| Seleção | Página | Ligadas | Mesmo tipo | Acertos/ouro | Sobram (amostra) | Faltam |")
    print("| --- | --- | ---: | ---: | ---: | --- | --- |")
    for sel in report["selecoes"]:
        print(f"| {sel['id']} | {sel['wiki']}: {sel['pagina']} | {sel['ligadas']} | {sel['mesmo_tipo']} | "
              f"{sel['acertos']}/{sel['ouro']} | {', '.join(sel['sobram'][:6])} | {', '.join(sel['faltam'])} |")
    print(f"\nHTTP: {http.requests} requisições, {http.retries} respostas 429, {http.seconds:.1f} s em rede")


def snapshot(http: Http, corpus: dict) -> dict:
    """Retrato compacto, independente do formato da requisição, para os testes da F1.

    A F1 vai buscar os fatos por SPARQL (220x menos bytes que a entidade inteira),
    então o teste não pode depender da chave da requisição gravada aqui: ele lê
    nome → candidatos, QID → fatos e página → imagem.
    """
    wm = Wikimedia(http)
    searches = {}
    for key, body in http.store.items():
        if "action=wbsearchentities" in key:
            params = dict(p.split("=", 1) for p in key.split("?", 1)[1].split("&"))
            from urllib.parse import unquote_plus

            searches[f"{params['language']}|{unquote_plus(params['search'])}"] = body["search"]
    wanted = {hit["id"] for hits in searches.values() for hit in hits}
    for category in corpus["categorias"]:
        wanted |= {item["ouro"] for item in category["itens"]}
    wanted |= {kind for q in list(wanted) for kind in wm.values(q, "P31")}
    links = {}
    for selection in corpus.get("selecoes_de_lista", []):
        gold = selection["ouro"] or []
        kinds = Counter(k for q in gold for k in wm.values(q, "P31"))
        gold_kinds = {k for k, n in kinds.items() if 2 * n >= len(gold)}
        for wiki, title in selection["fontes"].items():
            linked = wm.links(wiki, title)
            links[f"{wiki}|{title}"] = linked
            wanted |= {q for q in linked if gold_kinds & set(wm.values(q, "P31"))}
    facts = {}
    for qid in sorted(wanted):
        entity = wm.entities.get(qid)
        if not entity:
            continue
        facts[qid] = {
            "labels": {k: v["value"] for k, v in entity.get("labels", {}).items()},
            "descriptions": {k: v["value"] for k, v in entity.get("descriptions", {}).items()},
            "claims": {
                prop: [[c.get("rank"), (lambda v: v.get("id") if isinstance(v, dict) else v)(
                    c.get("mainsnak", {}).get("datavalue", {}).get("value"))] for c in claims]
                for prop, claims in entity.get("claims", {}).items()
            },
            "sitelinks": {k: v["title"] for k, v in entity.get("sitelinks", {}).items()},
        }
    images = {}
    for key, body in http.store.items():
        if "prop=pageimages" in key:
            wiki = key.split("//", 1)[1].split(".", 1)[0] + "wiki"
            for page in body.get("query", {}).get("pages", {}).values():
                props = page.get("pageprops", {})
                if page.get("title"):
                    images[f"{wiki}|{page['title']}"] = {
                        "any": props.get("page_image") or page.get("pageimage"),
                        "free": props.get("page_image_free"),
                    }
    return {"versao": 1, "buscas": searches, "fatos": facts, "imagens": images, "ligacoes": links}


def live_resolver(corpus: dict, rounds: int, download: bool) -> None:
    """F1: o resolvedor de produção (core/composition/resolver.py) na rede real.

    Mede QID certo, primeira fonte igual à conferida a olho, requisições, esperas,
    recursos e tempo por etapa; com ``download`` baixa e decodifica a primeira fonte
    pela coleta de verdade (PublicSources). A segunda rodada usa o cache em memória
    da primeira, para mostrar o ganho do cache.
    """
    import asyncio

    sys.path.insert(0, str(ROOT))
    from core.composition.collect import PublicSources
    from core.composition.png import CompositionError
    from core.composition.resolver import HttpWikimedia, MemoryCache, resolve
    from shared.ajustes import ajustes
    from shared.config import get_settings

    cfg = ajustes().composicao
    contact = get_settings().neo_wikimedia_contact

    async def run():
        cache = MemoryCache()
        for rnd in range(rounds):
            print(f"\n### rodada {rnd + 1} ({'cache da rodada anterior' if rnd else 'sem cache'})")
            print("| Categoria | QID certo | 1ª fonte certa | Baixou e decodificou | Requisições | Esperas | Recursos | Tempo |")
            print("| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |")
            for category in corpus["categorias"]:
                async with HttpWikimedia(cfg, contact=contact) as client:
                    try:
                        result = await resolve([i["proprio"] for i in category["itens"]], category["midia"], client, cfg, cache)
                    except CompositionError as exc:
                        print(f"| {category['id']} | falhou: {exc.code} | | | {client.requests} | {client.waits} | | |")
                        continue
                rows = list(zip(category["itens"], result.itens))
                qid_ok = sum(r.qid == i["ouro"] for i, r in rows)
                media_ok = sum(bool(r.fontes) and r.fontes[0].arquivo == i["midia_ouro"] for i, r in rows)
                fetched = "-"
                if download and rnd == 0:
                    good, errors = 0, []
                    async with PublicSources(cfg) as public:
                        for item, resolved in rows:
                            if resolved.estado != "resolvido" or not resolved.fontes:
                                errors.append(f"{item['proprio']}: sem fonte")
                                continue
                            built = resolved.item(category["midia"])
                            try:
                                await public.asset(built, built.sources[0])
                                good += 1
                            except CompositionError as exc:
                                errors.append(f"{item['proprio']}: {exc.code}")
                    fetched = f"{good}/{len(rows)}" + (f" ({'; '.join(errors)})" if errors else "")
                print(f"| {category['id']} | {qid_ok}/{len(rows)} | {media_ok}/{len(rows)} | {fetched} | "
                      f"{result.requisicoes} | {result.esperas} | {', '.join(result.recursos) or '-'} | "
                      f"{result.ms['total'] / 1000:.1f} s |")

    asyncio.run(run())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("modo", choices=("descobrir", "medir", "instantaneo", "resolvedor"))
    parser.add_argument("--rodadas", type=int, default=2, help="resolvedor: rodadas (a 2ª usa o cache da 1ª)")
    parser.add_argument("--baixar", action="store_true", help="resolvedor: baixa e decodifica a 1ª fonte")
    parser.add_argument("--saida", type=Path, help="instantaneo: arquivo do retrato compacto")
    parser.add_argument("--corpus", type=Path, default=CORPUS)
    parser.add_argument("--gravar", type=Path)
    parser.add_argument("--repetir", type=Path)
    parser.add_argument("--offline", action="store_true", help="com --repetir: falha em vez de buscar o que faltar")
    parser.add_argument("--folha", type=Path)
    parser.add_argument("--json", type=Path, help="grava o relatório completo")
    args = parser.parse_args()
    corpus = json.loads(args.corpus.read_text())
    if args.modo == "resolvedor":
        live_resolver(corpus, args.rodadas, args.baixar)
        return 0
    http = Http(args.gravar, args.repetir, offline=args.offline)
    wm = Wikimedia(http)
    try:
        if args.modo == "descobrir":
            discover(wm, corpus)
        elif args.modo == "instantaneo":
            data = snapshot(http, corpus)
            args.saida.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
            print({k: len(v) for k, v in data.items() if isinstance(v, dict)}, f"{args.saida.stat().st_size / 1e3:.0f} KB")
        else:
            report = measure(wm, corpus, args.folha)
            print_tables(report, http)
            if args.json:
                args.json.write_text(json.dumps(report, ensure_ascii=False, indent=1))
    finally:
        http.save()
    return 0


if __name__ == "__main__":
    sys.exit(main())
