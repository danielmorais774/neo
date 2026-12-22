"""Imagens com licença: Openverse (catálogo aberto da WordPress.org).

F10 do plano de pesquisa. A busca comum devolve a imagem, não o direito de usá-la.
O Openverse indexa só obras com licença aberta (Creative Commons, domínio público)
e traz, por imagem, a licença, a versão, o autor e a página de origem. Aqui o código
monta a ATRIBUIÇÃO e confere que o link serve uma imagem: o modelo não escreve
licença de cabeça (a classe do defeito do ``fai_20261202_ptxj`` vale também para
"é CC BY?").

API anônima, sem chave (``api.openverse.org/v1/images``): limite baixo, então 429 vira
erro claro e não é repetido.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

logger = logging.getLogger(__name__)

URL = "https://api.openverse.org/v1/images/"
#: Erro de cota: quem busca em lote para de chamar, em vez de repetir.
SEM_COTA = "Openverse recusou por excesso de pedidos (limite da API anônima): tente de novo em alguns minutos"

#: Licença → o que ela exige, em uma frase que o modelo repete sem interpretar.
_EXIGE = {
    "cc0": "domínio público: sem exigência",
    "pdm": "domínio público: sem exigência",
    "by": "dar crédito ao autor",
    "by-sa": "dar crédito ao autor e publicar derivados com a mesma licença",
    "by-nd": "dar crédito ao autor; sem modificar",
    "by-nc": "dar crédito ao autor; só uso NÃO comercial",
    "by-nc-sa": "dar crédito ao autor; só uso não comercial; derivados com a mesma licença",
    "by-nc-nd": "dar crédito ao autor; só uso não comercial; sem modificar",
}

USO = {
    # uso → valor de `license_type` da API
    "comercial": "commercial",
    "modificar": "modification",
    "qualquer": "",
}


def rotulo_licenca(codigo: str, versao: str | None) -> str:
    """``("by-sa", "4.0")`` → ``CC BY-SA 4.0``; ``cc0`` → ``CC0 1.0``; ``pdm`` → domínio público."""
    c = (codigo or "").lower()
    if c == "cc0":
        return f"CC0 {versao or '1.0'}"
    if c == "pdm":
        return f"Domínio público (PDM {versao or '1.0'})"
    return f"CC {c.upper()} {versao}".strip() if c else "licença não informada"


def atribuicao(titulo: str, autor: str, licenca: str, licenca_url: str, pagina: str) -> str:
    """Linha de crédito pronta para colar ao lado da imagem."""
    partes = [f"“{titulo}”" if titulo else "Imagem"]
    if autor:
        partes.append(f"de {autor}")
    partes.append(f"({pagina})" if pagina else "")
    base = " ".join(p for p in partes if p)
    return f"{base}, licença {licenca}" + (f" — {licenca_url}" if licenca_url else "")


def itens_de(resposta: dict[str, Any], max_itens: int) -> list[dict[str, Any]]:
    """Reduz a resposta da API aos campos que importam; descarta o que não tem arquivo."""
    saida: list[dict[str, Any]] = []
    for r in (resposta.get("results") or []):
        arquivo = r.get("url") or ""
        if not arquivo.startswith(("http://", "https://")):
            continue
        codigo = str(r.get("license") or "")
        licenca = rotulo_licenca(codigo, r.get("license_version"))
        titulo = re.sub(r"\s+", " ", str(r.get("title") or "")).strip()
        autor = re.sub(r"\s+", " ", str(r.get("creator") or "")).strip()
        pagina = r.get("foreign_landing_url") or ""
        lic_url = r.get("license_url") or ""
        item: dict[str, Any] = {
            "titulo": titulo or None,
            "autor": autor or None,
            "licenca": licenca,
            "licenca_url": lic_url or None,
            "exige": _EXIGE.get(codigo.lower(), "veja a licença"),
            "arquivo": arquivo,
            "pagina": pagina or None,
            "miniatura": r.get("thumbnail") or None,
            # Só para conferir o assunto em código: `neo_imagem_licenciada` não as devolve.
            "etiquetas": " ".join(str((t or {}).get("name") or "") for t in r.get("tags") or [])[:600] or None,
            "acervo": r.get("source") or r.get("provider") or None,
            "largura": r.get("width"),
            "altura": r.get("height"),
            "atribuicao": atribuicao(titulo, autor, licenca, lic_url, pagina),
        }
        saida.append({k: v for k, v in item.items() if v not in (None, "")})
        if len(saida) >= max_itens:
            break
    return saida


async def buscar(
    consulta: str, *, uso: str, n: int, prazo_s: float, user_agent: str, extensao: str | None = None
) -> tuple[list[dict[str, Any]], int, str]:
    """``(itens, total_no_catalogo, erro)``. Erro vazio = a API respondeu."""
    params: dict[str, Any] = {"q": consulta, "page_size": max(1, min(n * 2, 20)), "mature": "false"}
    tipo = USO.get(uso, "")
    if tipo:
        params["license_type"] = tipo
    if extensao:
        params["extension"] = extensao
    try:
        async with httpx.AsyncClient(
            timeout=prazo_s, headers={"User-Agent": user_agent, "Accept": "application/json"}
        ) as cli:
            r = await cli.get(URL, params=params)
        if r.status_code == 429:
            return [], 0, SEM_COTA
        r.raise_for_status()
        dados = r.json()
    except (httpx.HTTPError, ValueError) as e:
        return [], 0, f"{type(e).__name__}: {str(e)[:120]}"
    return itens_de(dados, n * 2), int(dados.get("result_count") or 0), ""
