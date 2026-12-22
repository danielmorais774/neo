import pytest

from modules.desktop.busca_termos import decidir_profundidade, sanear_termos

_DOWNLOADS = "/Users/usuario/Downloads"
_RAIZ = "imagens de gato localizadas diretamente na raiz de Downloads"


@pytest.mark.parametrize(("significado", "variantes", "limite"), [
    ("imagens de gato na pasta Downloads", ["foto de gato", "imagem de gato"], 100),
    (_RAIZ, ["foto de gato", "imagem de gato"], 100),
    (_RAIZ, ["foto de gato na raiz de Downloads", "imagem de gato nos Downloads"], None),
    (_RAIZ, ["foto de gato", "imagem de gato"], 30),
])
def test_argumentos_da_sessao(significado, variantes, limite):
    args = {"pasta": _DOWNLOADS, "tipo": "imagem", "significado": significado, "variantes": variantes}
    if limite is not None:
        args["limite"] = limite
    removidos = sanear_termos(args, _DOWNLOADS)
    assert args["significado"] == "gato"
    assert args["variantes"] == []
    assert {"imagens", "foto", "imagem", "downloads"} <= set(removidos)
    assert args.get("limite") == limite


def test_t09_viagem_mantem_as_pistas_do_nome():
    args = {"tipo": "imagem", "significado": "fotos da viagem para Gramado e Canela"}
    sanear_termos(args, None)
    assert args["significado"].casefold() == "viagem gramado canela"


@pytest.mark.parametrize(("tipo", "descricao", "esperado"), [
    ("pdf", "PDF dentro da pasta sobre obsidiana", "obsidiana"),
    ("documento", "documentos na pasta Transferências sobre o relatório", "relatório"),
    ("planilha", "Planilha XLSX de reembolso", "reembolso"),
    ("video", "vídeos MP4 do recital", "recital"),
    ("audio", "gravação WAV de piano", "piano"),
    ("imagem", "print da fatura da Enel em Documentos", "fatura Enel"),
])
def test_vocabulario_de_tipo_e_pasta(tipo, descricao, esperado):
    args = {"tipo": tipo, "significado": descricao}
    sanear_termos(args, "~/Documents")
    assert args["significado"] == esperado


def test_pasta_expandida_e_variantes_equivalentes():
    args = {"significado": "entrega na pasta projeto-aurora", "variantes": ["ENTREGA", "entregá", ""]}
    sanear_termos(args, "/Users/usuario/Documents/Projeto-Aurora")
    assert args == {"significado": "entrega", "variantes": []}


def test_assunto_sem_pista_preserva_os_filtros_independentes():
    filtros = {"tipo": "imagem", "pasta": "~/Pictures", "modificado_desde": "2026-12-01", "nome": "gato",
               "conteudo": "texto exato", "valor": "10,40"}
    args = {**filtros, "significado": "Imagens de Pictures", "variantes": ["gato", ""]}
    sanear_termos(args, "~/Pictures")
    assert args == filtros


def test_saneamento_preserva_codigo_composto_e_elimina_variantes_vazias():
    args = {"tipo": "pdf", "significado": "PDF da nota fiscal",
            "variantes": ["PDF", "Empresa NFS-e", "empresa nfs-e"]}
    sanear_termos(args, None)
    assert args == {"tipo": "pdf", "significado": "nota fiscal", "variantes": ["Empresa NFS-e"]}


@pytest.mark.parametrize(("pedido", "modelo", "esperado"), [
    ("ta nas raiz de downloads", True, (False, "pedido_raiz")),
    ("olha de novo na raiz do project-gifts", None, (False, "pedido_raiz")),
    ("so as que estao direto nessa pasta, sem subpastas", True, (False, "pedido_raiz")),
    ("sem incluir as subpastas", True, (False, "pedido_raiz")),
    ("nao inclua subpastas", True, (False, "pedido_raiz")),
    ("so os arquivos diretamente na pasta Downloads", True, (False, "pedido_raiz")),
    ("quantos arquivos PDF tem em Downloads, contando as subpastas?", False, (True, "pedido_subpastas")),
    ("so na raiz, mas pode incluir as subpastas", False, (True, "pedido_subpastas")),
    ("encontre arquivos dentro da pasta", True, (None, "padrao")),
    ("rode direto na minha maquina", None, (None, "padrao")),
    ("deixa o zip na raiz da pasta work", True, (None, "padrao")),
    ("salva direto na pasta downloads", None, (None, "padrao")),
    ("encontra a raiz do problema", None, (None, "padrao")),
    ("procura na raiz do problema", None, (None, "padrao")),
    ("procura os arquivos, nao so na raiz", False, (True, "pedido_subpastas")),
    ("calcula a raiz quadrada", True, (None, "padrao")),
    ("eu tenho um arquivo na raiz", None, (None, "padrao")),
    ("procura por imagens de gato", False, (False, "modelo_restringiu")),
    ("procura por imagens de gato", "false", (None, "padrao")),
])
def test_profundidade_decidida_pelo_pedido(pedido, modelo, esperado):
    assert decidir_profundidade(pedido, modelo) == esperado



def test_profundidade_no_assunto_nao_engole_negacao_do_conteudo():
    args = {"tipo": "imagem", "significado": "fotos de gato sem coleira e sem incluir subpastas",
            "variantes": ["gato sem coleira contando as subpastas"]}
    sanear_termos(args, None)
    assert args == {"tipo": "imagem", "significado": "gato sem coleira", "variantes": []}
