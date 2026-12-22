"""Número literal num comando que gera dado, sem fonte lida no turno.

E2E bb69e7c4 (01/12): na continuação de um job que falhou, o Neo fez três buscas
que acharam a tabela oficial do IPCA (cajud, BCB SGS 433), não leu nenhuma, e
escreveu a planilha com 12 números digitados de cabeça (`'IPCA_2025': [0.59,
0.83, …]`; o oficial de janeiro de 2025 é 0,16). A entrega saiu "gerada e
disponível". Número sem fonte numa planilha é pior que planilha nenhuma.

A conferência é código: os decimais literais do comando contra o texto que o
turno viu (pedido, resultados de tool). Separador e zeros à direita não importam
(0.590 = 0,59).
"""

from __future__ import annotations

import re

#: Decimal literal (ponto ou vírgula), fora de identificador, de versão (1.2.3) e
#: de medida com unidade (1.6em, 4mm, 0.5%): estilo e geometria não são dado.
_DECIMAL = re.compile(
    r"(?<![\w.,])-?\d{1,9}[.,]\d{1,6}(?![\w]|[.,]\d|\s*(?:px|pt|mm|cm|em|rem|vh|vw|%|deg)\b)"
)

#: O comando GERA dado tabular (planilha, CSV, JSON): é onde número inventado vira entrega.
_GERA_DADO = re.compile(
    r"to_excel|to_csv|to_json|DataFrame|openpyxl|xlsxwriter|csv\.writer|json\.dump|\.xlsx\b|\.csv\b"
)


def _canonico(numero: str) -> str:
    n = numero.lstrip("-").replace(",", ".")
    inteiro, _, frac = n.partition(".")
    frac = frac.rstrip("0")
    return f"{int(inteiro)}.{frac}" if frac else str(int(inteiro))


def decimais(texto: str) -> list[str]:
    """Decimais do texto, na forma canônica, sem repetir."""
    vistos: dict[str, None] = {}
    for m in _DECIMAL.findall(texto or ""):
        try:
            vistos.setdefault(_canonico(m), None)
        except ValueError:
            continue
    return list(vistos)


def sem_fonte(comando: str, evidencia: str, *, minimo: int = 4, fracao: float = 0.5) -> list[str]:
    """Decimais do comando que não aparecem na evidência, quando são muitos.

    Devolve a lista só se o comando tem ``minimo`` decimais ou mais e a fração dos
    que faltam na evidência passa de ``fracao``; senão, lista vazia.
    """
    if not _GERA_DADO.search(comando or ""):
        return []
    nums = decimais(comando)
    if len(nums) < minimo:
        return []
    # A fonte escreve "1 558 704,331" ou "1.558.704,331": junta os grupos de milhar
    # numa cópia (a original continua valendo para "1.234" decimal).
    juntos = re.sub(r"(?<=\d)[ \u00a0.](?=\d{3}(?!\d))", "", evidencia or "")
    conhecidos = set(decimais(evidencia)) | set(decimais(juntos))
    faltam = [n for n in nums if n not in conhecidos]
    return faltam if len(faltam) / len(nums) > fracao else []
