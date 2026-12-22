"""Saneamento das pistas de assunto que o Desktop consulta no disco."""

import ntpath
import posixpath
import re
import unicodedata
from typing import Any

# Grafias compostas e códigos como NFS-e também são pistas.
_TERMO = re.compile(r"[^\W_]+(?:[-_./][^\W_]+)*[+#]*")
_TIPOS = {
    "imagem": "imagem imagens image images foto fotos figura figuras print prints screenshot screenshots captura capturas png jpg jpeg heic",
    "pdf": "pdf pdfs",
    "planilha": "planilha planilhas spreadsheet spreadsheets xls xlsx ods csv",
    "documento": "documento documentos document documents doc docx odt rtf",
    "video": "video videos filme filmes mp4 mov mkv avi",
    "audio": "audio audios gravacao gravacoes mp3 wav m4a flac",
}
_PASTAS = set("downloads transferencias documentos documents mesa desktop imagens pictures".split())
_ALIAS_MESA = re.compile(r"\b[áa]rea (?:de )?trabalho\b", re.IGNORECASE)
_LUGARES = set(
    "raiz pasta pastas subpasta subpastas diretamente direto direta dentro localizado localizada "
    "localizados localizadas incluindo incluir".split()
)
_VAZIAS = set(
    "a ao aos aquele aquela aqueles aquelas arquivo arquivos as ate com como da das de dela dele "
    "deles delas do dos e ela elas ele eles em essa essas esse esses esta estas este estes eu "
    "isso minha minhas meu meus na nas no nos numa num o os ou para pela pelas pelo pelos por "
    "qual quando que se sua suas seu seus sobre um uma uns umas".split()
)

_PROFUNDIDADE_NO_ASSUNTO = re.compile(
    r"\b(?:sem (?:incluir |entrar nas? )?|contando |n[aã]o (?:inclua|inclui|incluir|conte|contar) )"
    r"(?:as )?subpastas?\b",
    re.IGNORECASE,
)


def _dobrar(texto: str) -> str:
    """Compara pistas e componentes sem depender de caixa ou acento."""
    return "".join(
        letra for letra in unicodedata.normalize("NFKD", texto.casefold())
        if not unicodedata.combining(letra)
    )


def sanear_termos(args: dict[str, Any], pasta_expandida: Any) -> list[str]:
    """Remove ruído de significado e variantes no lugar e devolve os termos removidos."""
    if "significado" not in args and "variantes" not in args:
        return []

    tipo = _dobrar(str(args.get("tipo") or ""))
    pastas = _TERMO.findall(_dobrar(str(pasta_expandida or "")).replace("/", " ").replace("\\", " "))
    imagem_na_mesa = tipo == "imagem" and bool(set(pastas) & {"desktop", "mesa"})
    ignoradas = _VAZIAS | _LUGARES | _PASTAS | set(_TIPOS.get(tipo, "").split()) | set(pastas)
    removidas: dict[str, None] = {}

    def limpar(texto: Any) -> str:
        if not isinstance(texto, str):
            return ""
        texto = unicodedata.normalize("NFC", texto[:300])
        if imagem_na_mesa:
            for trecho in _ALIAS_MESA.finditer(texto):
                removidas.update(dict.fromkeys(_TERMO.findall(_dobrar(trecho.group()))))
            texto = _ALIAS_MESA.sub(" ", texto)
        for trecho in _PROFUNDIDADE_NO_ASSUNTO.finditer(texto):
            removidas.update(dict.fromkeys(_TERMO.findall(_dobrar(trecho.group()))))
        pistas = []
        for termo in _TERMO.findall(_PROFUNDIDADE_NO_ASSUNTO.sub(" ", texto)):
            chave = _dobrar(termo)
            partes = re.split(r"[-_./]", chave)
            if chave in ignoradas:
                removidas.setdefault(chave)
            elif all(parte in ignoradas for parte in partes):
                removidas.update(dict.fromkeys(partes))
            else:
                pistas.append(termo)
        return " ".join(pistas)

    significado = limpar(args.get("significado"))
    variantes = args.pop("variantes", None)
    propostas = [limpar(variante) for variante in variantes[:8]] if isinstance(variantes, list) else []
    if significado:
        args["significado"] = significado
        vistos = {_dobrar(significado)}
        distintas = []
        for proposta in propostas:
            chave = _dobrar(proposta)
            if chave and chave not in vistos:
                vistos.add(chave)
                distintas.append(proposta)
        if isinstance(variantes, list):
            args["variantes"] = distintas
    else:
        args.pop("significado", None)
    return list(removidas)


# Frases do corpus da F0. "Dentro da pasta" delimita o lugar, e comandos
# como "salva na raiz" descrevem o destino de uma operação de escrita.
_RAIZ = r"raiz\b(?! (?:quadrada|cubica|do problema)\b)"
_SO_RAIZ = re.compile(
    r"\b(?:sem (?:incluir |entrar nas? )?(?:as )?subpastas?"
    r"|(?:(?:so|apenas|somente) (?:(?:os|as) (?:arquivos|fotos|imagens) )?"
    r"|(?:liste|listar|procura|busca) |(?:as que )?(?:estao|estiverem) )diret[oa]s?(?:mente)? "
    r"(?:ness[ae]|nest[ae]|na minha|na|nos?) (?:pasta|diretorio|downloads)"
    rf"|(?:so|apenas|somente) (?:na|a) {_RAIZ}"
    rf"|(?:ta|esta|estao) nas? {_RAIZ}"
    r"|nao (?:inclua|inclui|incluir|conte|contar) (?:as )?subpastas"
    r"|(?:procura(?:r)?|busca(?:r)?|olha(?:r)?|liste|listar|veja|acha|ache)"
    rf"(?: de novo)? (?:so |apenas )?na {_RAIZ})\b"
)
_COM_SUBPASTAS = re.compile(
    r"\b(?:nao (?:so|apenas|somente) na raiz"
    r"|contando (?:as )?subpastas"
    r"|inclu(?:i|a|ir|indo) (?:as )?subpastas"
    r"|(?:tambem|ate) nas? subpastas"
    r"|(?:com|em) todas as (?:sub)?pastas"
    r"|com (?:as )?subpastas)\b"
)
_NEGACAO = re.compile(r"\b(?:sem|nao)(?: (?:e|para|precisa|quero|deve|inclua|inclui|incluir|incluiria|conte|contar))* $")


def decidir_profundidade(pedido_dobrado: str, recursivo: Any) -> tuple[bool | None, str]:
    """O modelo pode restringir a busca. Ampliá-la exige uma frase do usuário."""
    pedido = " ".join(pedido_dobrado.split())
    if any(not _NEGACAO.search(pedido[:m.start()]) for m in _COM_SUBPASTAS.finditer(pedido)):
        return True, "pedido_subpastas"
    if _SO_RAIZ.search(pedido):
        return False, "pedido_raiz"
    if recursivo is False:
        return False, "modelo_restringiu"
    return None, "padrao"


def _caminho_local(path: str) -> str:
    if ntpath.splitdrive(path)[0] and ntpath.isabs(path):
        return ntpath.normcase(ntpath.normpath(path))
    if path.startswith("/"):
        return posixpath.normpath(path)
    return ""


def filtrar_profundidade(
    payload: dict[str, Any], pasta: str, raizes_padrao: tuple[str, ...],
) -> None:
    """Compatibilidade com clientes anteriores. O Core só conhece caminhos textuais."""
    raizes = {_caminho_local(raiz) for raiz in ((pasta,) if pasta else raizes_padrao)}
    raizes.discard("")
    resultados = []
    for item in payload.get("resultados") or ():
        if not isinstance(item, dict) or not isinstance(item.get("caminho"), str):
            continue
        caminho = _caminho_local(item["caminho"])
        pai = (posixpath if caminho.startswith("/") else ntpath).dirname(caminho)
        if caminho and pai in raizes and caminho != pai:
            resultados.append(item)
    payload["resultados"] = resultados
    payload["total"] = len(resultados)
    payload["escopo"] = {"pasta": pasta or None, "recursivo": False}
    payload["parcial"] = True
    payload["cortes"] = list(dict.fromkeys([*(payload.get("cortes") or ()), "profundidade_filtrada_no_core"]))
    cobertura = [dict(entrada) for entrada in payload.get("cobertura") or () if isinstance(entrada, dict)]
    if not cobertura:
        cobertura = [{"pasta": raiz, "outcome": "truncated"} for raiz in sorted(raizes)] or [
            {"pasta": pasta or None, "outcome": "truncated"}
        ]
    for entrada in cobertura:
        entrada["profundidade"] = "filtrada_no_core"
        if entrada.get("outcome") == "completed":
            entrada["outcome"] = "truncated"
    payload["cobertura"] = cobertura
