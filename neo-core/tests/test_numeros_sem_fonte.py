"""E2E bb69e7c4 (01/12): planilha do IPCA com 12 números de cabeça. Medido em 664
comandos reais de 30 dias: só este seria barrado (CSS, SVG e PIL ficam de fora)."""

from types import SimpleNamespace

from core.entrega.numeros_sem_fonte import decimais, sem_fonte
from modules.desktop.ai_service import _numeros_sem_fonte
from shared.types import MessageRole

IPCA = ("python3 -c \"import pandas as pd; data = {'Mes': ['Jan','Fev','Mar','Abr'], "
        "'IPCA_2025': [0.59, 0.83, 0.16, 0.38]}; pd.DataFrame(data).to_excel('/workspace/ipca.xlsx')\"")


def test_numeros_inventados_em_planilha_sao_pegos():
    assert sem_fonte(IPCA, "busca: IPCA de 2025 mês a mês, cajud tabela completa") == ["0.59", "0.83", "0.16", "0.38"]


def test_numeros_lidos_passam_com_qualquer_formato():
    fonte = "jan 0,59% | fev 0,83 | mar 0,160 | abr 0,38"
    assert sem_fonte(IPCA, fonte) == []
    area = "IPCA = DataFrame(); x.to_excel(); [1558704.331, 1245831.512, 903208.027, 586514.008]"
    assert sem_fonte(area, "| Amazonas | 1 558 704,331 | Pará | 1.245.831,512 | 903 208,027 | 586 514,008 |") == []


def test_estilo_geometria_e_comando_sem_dado_ficam_fora():
    css = "cat > a.html <<EOF\n.a{line-height:1.6em;margin:1.08mm} .b{opacity:0.82} .c{top:1.55%} EOF"
    assert sem_fonte(css, "") == []  # não gera dado tabular
    svg = "pd.DataFrame(); x.to_csv(); <rect x=\"75.105\" y=\"1.5em\" width=\"2.2px\" height=\"3.3pt\"/>"
    assert decimais(svg) == ["75.105"]
    assert sem_fonte(svg, "") == []  # menos de 4 decimais


def test_no_laco_le_a_conversa_sem_o_prompt_de_sistema():
    msgs = [
        SimpleNamespace(role=MessageRole.SYSTEM, content="exemplo: 0.59 0.83 0.16 0.38"),
        SimpleNamespace(role=MessageRole.USER, content="monte a planilha do IPCA"),
    ]
    assert _numeros_sem_fonte("neo_bash", {"command": IPCA}, msgs, []) == ["0.59", "0.83", "0.16", "0.38"]
    assert _numeros_sem_fonte("neo_bash", {"command": IPCA}, msgs, ["Result: jan 0,59 fev 0,83 mar 0,16 abr 0,38"]) == []
    assert _numeros_sem_fonte("web_search", {"command": IPCA}, msgs, []) == []
