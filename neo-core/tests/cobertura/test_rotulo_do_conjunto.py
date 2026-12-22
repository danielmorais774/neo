"""O rótulo ``conjunto`` final: o classificador sugere, o código confere.

docs/cobertura-do-conjunto-plan.md §4.1. Os casos vêm da régua (``scripts/regua_por_item.py``):
o pedido canônico que o classificador de prod rotulou ``nao`` no E2E de 09/12/2026, e os falsos
positivos que ele deu (tamanho de arquivo, um anexo só).
"""

from __future__ import annotations

import pytest

from core.cobertura.rotulo import arquivos_nomeados, cita_pasta, conjunto_do_pedido


@pytest.mark.parametrize("sugerido", [None, "nao", "pasta"])
@pytest.mark.parametrize("pedido", [
    "Dá uma olhada nos arquivos .txt da pasta ~/Documents/neo-e2e-cob/padaria e me fala se as ideias fazem sentido",
    "Lista os arquivos .txt da pasta ~/Documents/x e me diz se as ideias deles fazem sentido",
    "lê todos os PDFs da pasta ~/Downloads/contratos e me faz um resumo de cada um",
    "resume os documentos que estão na pasta Relatórios da área de trabalho",
    "agora ta faltando a analise dos arquivos da pasta fichas né",
])
def test_pedido_de_ler_a_pasta_e_pasta_mesmo_sem_o_rotulo(pedido, sugerido):
    assert conjunto_do_pedido(sugerido, pedido, 0) == "pasta"


@pytest.mark.parametrize("pedido", [
    "vê quais são os 3 maiores arquivos da minha pasta Downloads e me diz a data do maior",
    "acha o .txt da pasta ~/Documents/ideias que fala de horário",
    "lê o arquivo ~/Documents/ideias/cafe.txt e me diz se faz sentido",
    "move os PDFs da área de trabalho para a pasta Documentos",
    "apaga os arquivos .tmp da pasta ~/projeto",
    "vamos criar uma pasta nova e coloca todos os arquivos lá da sua analise",
])
def test_pasta_do_classificador_e_vetada_quando_nao_e_ler_cada_arquivo(pedido):
    assert conjunto_do_pedido("pasta", pedido, 0) == "nao"


def test_pasta_do_classificador_sem_plural_passa_quando_cita_a_pasta():
    """O modelo entende "essa pasta tem várias infos, leia"; o código só confere que há pasta."""
    pedido = "preciso que pegue arquivo importante dessa pasta /Users/usuario/Documents/analise, preciso que leia"
    assert conjunto_do_pedido("pasta", pedido, 0) == "pasta"
    assert conjunto_do_pedido("nao", pedido, 0) == "nao"


@pytest.mark.parametrize("pedido", ["lista os arquivos da pasta ~/Downloads", "quantos arquivos tem na pasta ~/fotos?"])
def test_listar_ou_contar_nao_e_conjunto(pedido):
    assert conjunto_do_pedido("nao", pedido, 0) == "nao"
    assert conjunto_do_pedido(None, pedido, 0) is None


@pytest.mark.parametrize("pedido", [
    "aqui estão as notas fiscais do mês, soma tudo pra mim",
    "Aqui tem todas as receitas que estou tomando, monte um cronograma",
    "qual desses contratos tem a maior multa?",
    "resume esses três anexos",
])
def test_dois_anexos_ou_mais_pedem_o_conteudo_de_cada_um(pedido):
    assert conjunto_do_pedido("nao", pedido, 3) == "anexos"


@pytest.mark.parametrize("pedido,anexos", [
    ("resume esse anexo", 1),
    ("o que diz esse arquivo?", 1),
    ("salva esses anexos na área de trabalho", 3),
    ("transforma essas fotos em um PDF", 4),
    ("monte uma grade PNG com todos os itens do manifesto anexado", 3),
    ("valeu", 2),
])
def test_anexos_do_classificador_e_vetado(pedido, anexos):
    assert conjunto_do_pedido("anexos", pedido, anexos) == "nao"


def test_busca_por_item_passa_como_veio():
    assert conjunto_do_pedido("busca_imagem", "uma foto de cada raça, salva na pasta ~/x", 2) == "busca_imagem"


def test_sem_rotulo_e_sem_sinal_fica_como_veio():
    assert conjunto_do_pedido(None, "que horas são?", 0) is None
    assert conjunto_do_pedido("nao", "que horas são?", 0) == "nao"


@pytest.mark.parametrize("pedido,cita", [
    ("os .txt de ~/Documents/x", True),
    ('na pasta "/Users/usuario/Desktop/teste de analise/"', True),
    ("os arquivos do meu Downloads", True),
    ("lê ~/Documents/x/a.txt", False),
    ("os arquivos do Codex em ~/.codex", False),
    ("resume os anexos", False),
])
def test_cita_pasta(pedido, cita):
    assert cita_pasta(pedido) is cita


# ── fai_20261209_57hd: o pedido escreve os nomes, ou só compara bytes ────────────────────

_GUIAS = (
    "na pasta ~/Downloads/documents, roda o shasum -a 256 nos tres guias de pro labore usando so os "
    "nomes dos arquivos (Guia_Completo_Prolabore_eSocial_DAS.pdf, Guia_Completo_Prolabore_eSocial_DAS (1).pdf "
    "e Guia_Completo_Prolabore_eSocial_DAS (2).pdf), sem o caminho completo, e me diz se sao iguais"
)


@pytest.mark.parametrize("sugerido,esperado", [(None, None), ("nao", "nao"), ("pasta", "nao")])
@pytest.mark.parametrize("pedido", [
    # session-795475aa: a pasta tinha 76 PDFs e a trava cobrou a leitura de todos.
    _GUIAS,
    "compara o contrato.pdf e o aditivo.pdf da pasta ~/Documents/juridico e me diz o que mudou",
    "lê o pyproject.toml e o package.json da pasta ~/projeto e me diz as versões dos arquivos",
    "resume os arquivos ata-janeiro.docx, ata-fevereiro.docx e ata-marco.docx da pasta Reuniões",
])
def test_pedido_que_nomeia_os_arquivos_nao_e_a_pasta(pedido, sugerido, esperado):
    assert conjunto_do_pedido(sugerido, pedido, 0) == esperado


@pytest.mark.parametrize("pedido", [
    "roda o sha256 em todos os PDFs da pasta ~/Downloads e me diz se algum é igual",
    "confere se tem arquivos duplicados na pasta Downloads",
    "calcula o md5 dos arquivos da pasta ~/fotos e me diz quais se repetem",
    "lê os hashes dos arquivos da pasta ~/backup e compara com o checksum do manifesto",
])
def test_hash_e_duplicata_nao_cobram_leitura(pedido):
    assert conjunto_do_pedido(None, pedido, 0) is None
    assert conjunto_do_pedido("pasta", pedido, 0) == "nao"


@pytest.mark.parametrize("pedido", [
    # Um nome só não enumera o conjunto.
    "resume os arquivos da pasta ~/Documents/x, o principal é o contrato.pdf",
    # Extensão solta e glob são filtro, não nome.
    "lê os .txt e os .md da pasta ~/Documents/notas e me diz o que tem",
    "lê os arquivos *.pdf e *.docx da pasta ~/Downloads/contratos e resume cada um",
])
def test_filtro_ou_um_nome_continua_sendo_a_pasta(pedido):
    assert conjunto_do_pedido(None, pedido, 0) == "pasta"


@pytest.mark.parametrize("pedido,nomes", [
    (_GUIAS, 3),
    ("lê ~/x/a.txt e ~/x/b.txt", 2),
    ("o a.pdf, de novo o a.pdf", 1),
    ("os .txt e os *.pdf", 0),
    ("abre o mercadolivre.com.br e o v2.0 do app", 0),
])
def test_arquivos_nomeados(pedido, nomes):
    assert len(arquivos_nomeados(pedido)) == nomes


def test_anexos_com_nomes_continuam_anexos():
    """Os anexos já são o conjunto enumerado; os nomes não mudam isso."""
    assert conjunto_do_pedido("nao", "compara o a.pdf e o b.pdf que te mandei", 2) == "anexos"
