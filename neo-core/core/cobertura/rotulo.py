"""O rótulo ``conjunto`` final: o classificador sugere, o código confere.

docs/cobertura-do-conjunto-plan.md §4.1. Medido na régua (``scripts/regua_por_item.py``)
em 09/12/2026 com o classificador de prod (``gemini-2.5-flash-lite``): o rótulo do modelo
achou 5 de 10 pedidos reais de pasta, marcou ``pasta`` em "os 3 maiores arquivos da pasta
Downloads" e ``anexos`` em pedidos de um anexo só. Reescrever o prompt mudou pouco. O que o
código sabe sem o modelo:

- ``anexos`` exige 2 anexos ou mais NESTA mensagem: um anexo só não é um conjunto. Com 2 ou
  mais, quase todo pedido precisa do conteúdo de cada um ("soma tudo", "monta um cronograma",
  "qual é melhor?"); as exceções são operações que não leem: salvar, enviar, zipar, juntar,
  converter;
- ``pasta`` exige que o pedido cite uma pasta (caminho, "pasta"/"diretório" ou uma pasta
  conhecida) e não fale de tamanho, de mover, apagar, zipar ou renomear: a trava só sabe
  cobrar LEITURA, e cobrar a leitura de cada arquivo de Downloads para achar "os 3 maiores"
  seria o erro mais caro dela;
- o pedido canônico ("dá uma olhada nos .txt da pasta X", "resume os PDFs de ~/y") se
  reconhece pelas palavras: pasta + arquivos no plural + verbo de leitura. É a rede para
  quando o modelo não rotula;
- pedido que escreve os nomes de 2 arquivos ou mais ("compara a.pdf e b.pdf da pasta X")
  enumera o próprio conjunto: não é a pasta, nem com o rótulo do modelo. Hash e duplicata
  ("shasum", "md5", "duplicados") comparam bytes num comando: também não cobram leitura.

Rótulos de busca (``busca_*``) passam como vieram: são da busca por item.
"""

from __future__ import annotations

import re

from core.cobertura.livro import (
    _EXT_DE_ARQUIVO,
    _PASTAS_PELO_NOME,
    _RE_CAMINHO_ENTRE_ASPAS,
    _RE_CAMINHO_SOLTO,
    _sem_acento,
)

PASTA = "pasta"
ANEXOS = "anexos"
NAO = "nao"

_PALAVRA_PASTA = re.compile(r"\b(?:pastas?|diretorios?|folders?)\b")

#: Arquivos no plural ("os arquivos", "os PDFs", "os .txt", "cada arquivo", "todos eles").
_PLURAL = re.compile(
    r"\b(?:arquivos|documentos|docs|pdfs|txts|csvs|planilhas|textos|fotos|imagens|prints|"
    r"anotacoes|curriculos|contratos|relatorios|notas fiscais|anexos)\b"
    r"|\b(?:os|nos|dos|esses|desses|nesses|estes|destes|todos os|todas as)\s+\.[a-z0-9]{2,5}\b"
    r"|\bcada\s+(?:um\s+dos\s+|uma\s+das\s+)?(?:arquivo|documento|pdf|txt|planilha|foto|imagem|anexo)s?\b"
    r"|\btod[oa]s (?:eles|elas)\b"
)

#: O pedido quer o CONTEÚDO: ler, resumir, analisar, revisar, comparar, opinar.
_LER = re.compile(
    r"\b(?:le|ler|leia|leiam|lendo|lidos?|olhada|olhe|analis[a-z]*|analise|resum[a-z]*|revis[a-z]*|"
    r"confer[a-z]*|compar[a-z]*|avali[a-z]*|explor[a-z]*|detalh[a-z]*|examin[a-z]*|estud[a-z]*|corrig[a-z]*|traduz[a-z]*)\b"
    r"|\bo que (?:tem|ha|diz|dizem|fala|falam|acha)\b"
    r"|\bfa[zc][a-z]* sentido\b"
    r"|\bme (?:diz|diga|fala|fale) (?:se|o que|qual|quais)\b"
)

#: Operações sobre os arquivos que não são leitura do conteúdo.
_OUTRA_OPERACAO = re.compile(
    r"\b(?:maior|maiores|menor|menores|quant[oa]s|quantidade|tamanhos?|peso|pesa|pesam|"
    r"ocup[a-z]*|espaco|mov[a-z]*|apag[a-z]*|delet[a-z]*|remov[a-z]*|exclu[a-z]*|zip[a-z]*|compact[a-z]*|descompact[a-z]*|"
    r"renome[a-z]*|organiz[a-z]*|coloc[a-z]*|copi[a-z]*|transfer[a-z]*|baix[a-z]*|instal[a-z]*|lixeira)\b"
    # Achar QUAIS arquivos (uma busca), não ler cada um.
    r"|\bqua(?:is|l) (?:dos |das |deles |delas )?(?:arquivos?|documentos?|pdfs?|txts?|planilhas?|fotos?|imagens?)\b"
    r"|\b(?:grep|rg|find|mdfind)\b"
    # Hash e duplicata comparam bytes num comando; o conteúdo não precisa chegar ao prompt
    # (session-795475aa, fai_20261209_57hd: `shasum` nos PDFs cobrou a leitura de cada um).
    r"|\b(?:sha\d*(?:sum)?|sha-\d+|md5(?:sum)?|hash(?:es)?|checksums?|duplica[a-z]*)\b"
)

#: Extensões que, coladas num nome, dizem que o pedido escreveu o nome de um arquivo.
_EXTENSOES_DE_NOME = (
    "pdf|txt|md|rtf|docx?|odt|pages|xlsx?|xlsm|csv|tsv|ods|numbers|pptx?|key|odp|epub|"
    "json|xml|ya?ml|toml|ini|log|html?|sql|ipynb|py|js|jsx|ts|tsx|rs|go|java|kt|swift|sh|"
    "jpe?g|png|heic|webp|gif|svg|bmp|tiff?|mp3|m4a|wav|ogg|opus|flac|aac|mp4|mov|mkv|webm|avi|m4v|"
    "zip|rar|7z|tar|gz|eml|vcf|ics"
)
#: "A.pdf", "A (1).pdf", "~/x/notas.txt": extensão colada num nome. ".txt" e "*.pdf"
#: sozinhos não casam: são filtro, não nome.
_NOME_DE_ARQUIVO = re.compile(rf"\S*[\w)\]]\.(?:{_EXTENSOES_DE_NOME})\b")

#: O que se faz com anexos sem ler o conteúdo deles.
_ANEXO_SEM_LEITURA = re.compile(
    r"\b(?:salv[a-z]*|guard[a-z]*|envi[a-z]*|encaminh[a-z]*|manda (?:pra|para|pro|por)|zip[a-z]*|compact[a-z]*|"
    r"junt[a-z]*|mescl[a-z]*|unific[a-z]*|convert[a-z]*|transform[a-z]*|renome[a-z]*|apag[a-z]*|delet[a-z]*|exclu[a-z]*|"
    r"grade|colagem|mosaico)\b"
)

#: Mensagem que só agradece ou confirma: não pede nada dos anexos.
_SO_CONVERSA = re.compile(
    r"^\W*(?:valeu|vlw|obrigad[oa]|brigad[oa]|ok|okay|beleza|blz|show|top|massa|perfeito|certo|"
    r"isso|pronto|segue|seguem|aqui|ai|ta|tá|kk+|ha(?:ha)+)(?:\W+(?:valeu|vlw|obrigad[oa]|ok|"
    r"show|top|neo|mano|cara|ai|aqui|estao|esta|eles|elas|os arquivos|os anexos))*\W*$"
)

#: UM arquivo ("o .txt que fala de horário", "lê o arquivo ~/x/a.txt", "esse anexo").
_SINGULAR = re.compile(
    r"\b(?:o|um|uma|qual|algum|alguma|aquele|aquela|esse|essa|este|esta|desse|dessa|deste|desta)\s+"
    r"(?:arquivo|documento|pdf|txt|planilha|foto|imagem|texto|anexo|\.[a-z0-9]{2,5})\b(?!s)"
)


def cita_pasta(pedido: str) -> bool:
    """O pedido cita uma pasta: caminho que não é de arquivo, a palavra, ou uma pasta conhecida."""
    texto = pedido or ""
    candidatos = [m.group(1) for m in _RE_CAMINHO_ENTRE_ASPAS.finditer(texto)]
    candidatos += [m.group(1) for m in _RE_CAMINHO_SOLTO.finditer(texto)]
    for bruto in candidatos:
        bruto = bruto.rstrip(".:")
        if len(bruto) >= 2 and not bruto.startswith("//") and not _EXT_DE_ARQUIVO.search(bruto.rstrip("/")):
            return True
    # Sem os caminhos: o "Documents" de "~/Documents/x/a.txt" é de um arquivo, não uma pasta citada.
    sem_acento = _sem_acento(_RE_CAMINHO_SOLTO.sub(" ", _RE_CAMINHO_ENTRE_ASPAS.sub(" ", texto)))
    return bool(_PALAVRA_PASTA.search(sem_acento) or any(p.search(sem_acento) for p, _ in _PASTAS_PELO_NOME))


def _so_um(texto: str) -> bool:
    return bool(_SINGULAR.search(texto)) and not _PLURAL.search(texto)


def arquivos_nomeados(pedido: str) -> set[str]:
    """Os nomes de arquivo escritos no pedido, sem repetição."""
    return set(_NOME_DE_ARQUIVO.findall(_sem_acento(pedido or "")))


def _enumera_os_arquivos(pedido: str) -> bool:
    """O pedido escreve os nomes de 2 arquivos ou mais: o conjunto são eles, não a pasta.

    "roda o shasum nos três guias (A.pdf, A (1).pdf e A (2).pdf) da pasta X" tem pasta,
    plural e "me diz se", e a pasta tinha 76 PDFs (session-795475aa, fai_20261209_57hd).
    A trava cobrou a listagem e a leitura dos 76 e anexou "Li 0 de 76" a uma resposta
    certa. Um nome só não decide: "resume os arquivos da pasta X, o principal é o a.pdf"
    ainda é a pasta.
    """
    return len(arquivos_nomeados(pedido)) >= 2


def conjunto_do_pedido(sugerido: str | None, pedido: str, anexos_frescos: int) -> str | None:
    """O rótulo final. ``sugerido`` é o do classificador (``None`` = não disse).

    ``anexos_frescos``: quantos anexos chegaram NESTA mensagem (os de turnos anteriores não
    contam). Devolve ``None`` só quando o classificador não disse e o código não achou nada.
    """
    if sugerido and sugerido.startswith("busca_"):
        return sugerido
    # As palavras se procuram fora dos caminhos ("~/analises/resumos" não pede um resumo).
    frase = _sem_acento(_RE_CAMINHO_SOLTO.sub(" ", _RE_CAMINHO_ENTRE_ASPAS.sub(" ", pedido or "")))
    if anexos_frescos >= 2 and not _ANEXO_SEM_LEITURA.search(frase) and not _SO_CONVERSA.match(frase):
        return ANEXOS
    if (
        cita_pasta(pedido) and not _OUTRA_OPERACAO.search(frase) and not _so_um(frase)
        and not _enumera_os_arquivos(pedido)
    ):
        if sugerido == PASTA or (_PLURAL.search(frase) and _LER.search(frase)):
            return PASTA
    if sugerido in (PASTA, ANEXOS):
        return NAO
    return sugerido
