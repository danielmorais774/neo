"""Livro do conjunto e trava de cobertura (docs/cobertura-do-conjunto-plan.md §7)."""

from __future__ import annotations

import json

import pytest

from core.cobertura.janela import PASSOS_COM_SAIDA, janela
from core.cobertura.livro import (
    COPIA, FALHOU, LIDO, LIDO_EM_PARTE, LISTADO, NAO_COUBE, ORCAMENTO, PROMPT, Contexto, montar,
)
from core.cobertura.trava import DESFECHO, LER, LISTAR, NADA, decidir

HOME = "/Users/usuario"
PASTA = "/Users/usuario/Documents/neo-e2e-ajh4"
PEDIDO = "Dá uma olhada nos arquivos .txt da pasta ~/Documents/neo-e2e-ajh4 e me fala se as ideias fazem sentido"
CTX = Contexto(home=HOME, prompt_chars=60000)


def _cmd(command: str, output: str = "", ok: bool = True, error: str | None = None) -> dict:
    return {"command": command, "ok": ok, "output": output if ok else "", "error": error, "tool": "run_command"}


def _ls(*nomes: str) -> dict:
    return _cmd(f"cd {PASTA} && ls", "\n".join(nomes))


def _read(nome: str, conteudo: str = "texto", continua: bool = False) -> dict:
    cab = "status=ok · sha256=x · linhas 1–3 de 3 · quebra de linha lf"
    if continua:
        cab += " · CONTINUA: leia o resto com offset=4"
    return {
        "command": f"read_user_file {PASTA}/{nome} (linhas 1–3 de 3)", "ok": True,
        "output": f"{cab}\n{conteudo}", "error": None, "kind": "file_read",
        "path": f"{PASTA}/{nome}", "tool": "read_user_file",
    }


def _decidir(livro, marca=None, pode_reabrir=True, orcamento=True):
    return decidir(livro, marca=marca, pode_reabrir=pode_reabrir, orcamento_do_mac=orcamento, home=HOME)


def test_pasta_e_filtro_saem_do_pedido():
    livro = montar("pasta", PEDIDO, [], CTX)
    assert livro.alvo == PASTA and livro.filtro == (".txt",)
    assert not livro.listado


def test_listou_e_leu_os_dois_com_cat_completo():
    passos = [_ls("ideias-cafeteria.txt", "numeros.txt", "foto.png"),
              _cmd(f"cat {PASTA}/numeros.txt {PASTA}/ideias-cafeteria.txt", "1\n2\nideias")]
    livro = montar("pasta", PEDIDO, passos, CTX)
    assert livro.listado and livro.completo()
    assert sorted(i.nome for i in livro.itens.values()) == ["ideias-cafeteria.txt", "numeros.txt"]
    assert _decidir(livro).acao == NADA


def test_cat_sem_listagem_pede_a_listagem_e_depois_o_que_falta():
    passos = [_cmd(f"cat {PASTA}/ideias-cafeteria.txt", "ideias")]
    livro = montar("pasta", PEDIDO, passos, CTX)
    decisao = _decidir(livro)
    # Já há um item conhecido, mas a pasta nunca foi listada.
    assert not livro.listado
    passos.append(_ls("ideias-cafeteria.txt", "numeros.txt"))
    livro = montar("pasta", PEDIDO, passos, CTX)
    decisao = _decidir(livro)
    assert decisao.acao == LER and "numeros.txt" in decisao.aviso
    assert "ideias-cafeteria.txt" not in decisao.aviso.split("Ainda não leu:")[1]


def test_sem_nada_listado_pede_a_listagem():
    livro = montar("pasta", PEDIDO, [], CTX)
    decisao = _decidir(livro)
    assert decisao.acao == LISTAR and "neo-e2e-ajh4" in decisao.aviso
    assert decisao.mesa == {"buscar_arquivos", "run_command"}


def test_head_e_leitura_em_parte():
    passos = [_ls("numeros.txt"), _cmd(f"head -n 20 {PASTA}/numeros.txt", "1\n2")]
    livro = montar("pasta", PEDIDO, passos, CTX)
    assert livro.itens[f"{PASTA}/numeros.txt".casefold()].estado == LIDO_EM_PARTE


def test_read_user_file_com_next_offset_nao_seguido():
    passos = [_ls("numeros.txt"), _read("numeros.txt", continua=True)]
    livro = montar("pasta", PEDIDO, passos, CTX)
    assert livro.itens[f"{PASTA}/numeros.txt".casefold()].estado == LIDO_EM_PARTE
    assert _decidir(livro).acao == LER


def test_cat_que_saiu_do_detalhe_sem_reserva_nao_coube():
    """Janela de hoje (sombra: prompt_chars=0): o 1º cat saiu do detalhe."""
    passos = [_ls("a.txt", "b.txt"), _cmd(f"cat {PASTA}/a.txt", "AAA")]
    passos += [_cmd(f"echo {n}", str(n)) for n in range(PASSOS_COM_SAIDA)]
    passos.append(_cmd(f"cat {PASTA}/b.txt", "BBB"))
    livro = montar("pasta", PEDIDO, passos, Contexto(home=HOME, prompt_chars=0))
    a = livro.itens[f"{PASTA}/a.txt".casefold()]
    assert (a.estado, a.motivo) == (NAO_COUBE, PROMPT)
    ligado = montar("pasta", PEDIDO, passos, CTX)
    assert ligado.itens[f"{PASTA}/a.txt".casefold()].estado == LIDO


def test_buscar_arquivos_parcial_diz_que_o_total_e_desconhecido():
    payload = {"status": "ok", "parcial": True, "cortes": ["limite_resultados"], "total": 2,
               "resultados": [{"caminho": f"{PASTA}/a.txt"}, {"caminho": f"{PASTA}/b.txt"}]}
    passos = [{"command": "buscar_arquivos", "ok": True, "output": json.dumps(payload),
               "tool": "buscar_arquivos", "kind": "file", "argumentos": {"pasta": PASTA, "tipo": "documento"}},
              _read("a.txt"), _read("b.txt")]
    livro = montar("pasta", PEDIDO, passos, CTX)
    assert livro.parcial
    decisao = _decidir(livro)
    assert decisao.acao == DESFECHO and "cortada" in decisao.desfecho[0]


def test_busca_por_nome_nao_conta_como_listagem():
    payload = {"status": "ok", "resultados": [{"caminho": f"{PASTA}/a.txt"}]}
    passos = [{"command": "buscar_arquivos", "ok": True, "output": json.dumps(payload),
               "tool": "buscar_arquivos", "kind": "file", "argumentos": {"pasta": PASTA, "nome": "a"}}]
    assert not montar("pasta", PEDIDO, passos, CTX).listado


def test_acesso_negado_vira_falha_com_motivo():
    passos = [_ls("a.txt", "b.txt"), _cmd(f"cat {PASTA}/a.txt", "AAA"),
              _cmd(f"cat {PASTA}/b.txt", ok=False, error=f"cat: {PASTA}/b.txt: Permission denied")]
    livro = montar("pasta", PEDIDO, passos, CTX)
    b = livro.itens[f"{PASTA}/b.txt".casefold()]
    assert b.estado == FALHOU and "Permission denied" in b.motivo
    decisao = _decidir(livro)
    assert decisao.acao == DESFECHO
    texto, fatos = decisao.desfecho
    assert "Li 1 de 2" in texto and "Não consegui ler `b.txt`: sem permissão de leitura." in texto
    assert fatos == ("b.txt",)


def test_falha_do_request_user_file_vira_falha_legivel():
    """E2E 73ebc687: o passo que a retomada grava quando o `request_user_file` falha."""
    puxado = {"command": f"request_user_file {PASTA}/b.txt", "caminho_puxado": f"{PASTA}/b.txt", "ok": False,
              "output": "", "error": "Não consegui ler o arquivo: Permission denied (os error 13)"}
    livro = montar("pasta", PEDIDO, [_ls("a.txt", "b.txt"), puxado, _read("a.txt")], CTX)
    assert livro.itens[f"{PASTA}/b.txt".casefold()].estado == FALHOU
    texto, _ = _decidir(livro).desfecho
    assert texto.endswith("Não consegui ler `b.txt`: sem permissão de leitura.")


def test_onze_arquivos_um_por_ida_chegam_inteiros():
    nomes = [f"f{n:02d}.txt" for n in range(11)]
    passos = [_ls(*nomes)] + [_read(n, conteudo=f"conteudo {n}\n" * 30) for n in nomes]
    livro = montar("pasta", PEDIDO, passos, CTX)
    assert len(livro.lidos()) == 11, livro.resumo()
    assert _decidir(livro).acao == NADA
    # Todas as leituras ficam no detalhe da retomada.
    orc = janela(passos, manter=livro.manter)
    assert all(i in orc for i in range(1, 12))
    # Sem a reserva, a janela de 6 passos deixa os primeiros de fora.
    assert len(montar("pasta", PEDIDO, passos, Contexto(home=HOME, prompt_chars=0)).lidos()) < 11


def test_trinta_arquivos_com_orcamento_esgotado():
    nomes = [f"f{n:02d}.txt" for n in range(30)]
    passos = [_ls(*nomes)] + [_read(n) for n in nomes[:11]]
    livro = montar("pasta", PEDIDO, passos, CTX)
    decisao = _decidir(livro, orcamento=False)
    assert decisao.acao == DESFECHO
    texto, fatos = decisao.desfecho
    assert texto.startswith("Li 11 de 30")
    assert all(n in texto for n in nomes[11:]) and "limite de leituras" in texto
    assert set(fatos) == set(nomes[11:])
    assert all(livro.itens[f"{PASTA}/{n}".casefold()].motivo == ORCAMENTO for n in nomes[11:])


def test_leituras_que_passam_do_espaco_ficam_de_fora():
    nomes = [f"f{n}.txt" for n in range(9)]
    passos = [_ls(*nomes)] + [_read(n, conteudo="x" * 900) for n in nomes]
    livro = montar("pasta", PEDIDO, passos, Contexto(home=HOME, prompt_chars=3000))
    fora = [i for i in livro.itens.values() if i.estado == NAO_COUBE]
    assert fora and all(i.motivo == PROMPT for i in fora)
    # Os mais recentes ficam; os antigos saem.
    assert livro.itens[f"{PASTA}/f8.txt".casefold()].estado == LIDO
    decisao = _decidir(livro)
    assert decisao.acao == DESFECHO and "não couberam" in decisao.desfecho[0]


def test_reabertura_sem_avanco_encerra_com_desfecho():
    passos = [_ls("a.txt", "b.txt"), _read("a.txt")]
    livro = montar("pasta", PEDIDO, passos, CTX)
    primeira = _decidir(livro)
    assert primeira.acao == LER
    marca = livro.marca()
    # O modelo releu o mesmo arquivo: nenhum item novo resolvido.
    passos.append(_read("a.txt"))
    livro = montar("pasta", PEDIDO, passos, CTX)
    segunda = _decidir(livro, marca=marca)
    assert segunda.acao == DESFECHO and "b.txt" in segunda.desfecho[0]


def test_reabertura_com_avanco_reabre_de_novo():
    nomes = [f"{c}.txt" for c in "abcdefg"]
    passos = [_ls(*nomes), _read("a.txt"), _read("b.txt")]
    livro = montar("pasta", PEDIDO, passos, CTX)
    marca = livro.marca()
    passos += [_read("c.txt"), _read("d.txt"), _read("e.txt")]
    livro = montar("pasta", PEDIDO, passos, CTX)
    decisao = _decidir(livro, marca=marca)
    assert decisao.acao == LER and "f.txt" in decisao.aviso and "g.txt" in decisao.aviso


def test_sem_rodada_para_reabrir_vai_ao_desfecho():
    livro = montar("pasta", PEDIDO, [_ls("a.txt", "b.txt"), _read("a.txt")], CTX)
    decisao = _decidir(livro, pode_reabrir=False)
    assert decisao.acao == DESFECHO and "Li 1 de 2" in decisao.desfecho[0]


def test_caso_real_56c09623_request_user_file_e_file_read():
    """Listou com buscar_arquivos, puxou e leu um dos dois, respondeu."""
    busca = {"cortes": [], "motor": "varredura_local", "parcial": False, "status": "ok", "total": 2,
             "resultados": [{"caminho": f"{PASTA}/numeros.txt", "tipo": "documento"},
                            {"caminho": f"{PASTA}/ideias-cafeteria.txt", "tipo": "documento"}]}
    fid = "8a7a539a-2b6b-4a57-a846-5541ce4c1f58"
    passos = [
        {"command": "buscar_arquivos", "ok": True, "output": json.dumps(busca), "error": None,
         "kind": "file", "path": "", "tool": "buscar_arquivos"},
        {"command": f"request_user_file {PASTA}/ideias-cafeteria.txt", "caminho_puxado": f"{PASTA}/ideias-cafeteria.txt",
         "ok": True, "output": f"chegou 'ideias-cafeteria.txt' (file_id={fid})", "error": None},
        {"kind": "servidor", "tool": "file_read", "command": f'file_read {{"file_id": "{fid}"}}',
         "argumentos": {"file_id": fid, "start_line": 1, "max_lines": 20}, "ok": True,
         "output": "{'content': 'Ideias...', 'start_line': 1, 'end_line': 6, 'has_more': False, "
                   "'truncated_by_cap': False, 'name': 'ideias-cafeteria.txt'}"},
    ]
    # O file_read rodou na passada que respondeu: está nas mensagens.
    livro = montar("pasta", PEDIDO, passos, CTX, atuais_desde=2)
    estados = {i.nome: i.estado for i in livro.itens.values()}
    assert estados == {"numeros.txt": LISTADO, "ideias-cafeteria.txt": LIDO}
    decisao = _decidir(livro)
    assert decisao.acao == LER and f"{PASTA}/numeros.txt" in decisao.aviso


def test_copia_do_catalogo_nao_conta_como_leitura():
    passos = [_ls("ideias-cafeteria.txt"),
              {"kind": "servidor", "tool": "file_read", "command": "file_read x",
               "argumentos": {"file_id": "velho-123456"}, "ok": True,
               "output": "{'content': 'x', 'start_line': 1, 'has_more': False, 'name': 'ideias-cafeteria.txt'}"}]
    livro = montar("pasta", PEDIDO, passos, CTX)
    assert next(iter(livro.itens.values())).estado == COPIA


def test_find_com_cd_e_listagem_misturada():
    passos = [_cmd(f"cd {PASTA} && find . -maxdepth 1 -iname '*.txt'", "./numeros.txt\n./ideias-cafeteria.txt"),
              _cmd(f"ls {PASTA}; cat {PASTA}/numeros.txt", "numeros.txt\nideias-cafeteria.txt\nlinha: com dois pontos\n42")]
    livro = montar("pasta", PEDIDO, passos, CTX)
    assert livro.listado and len(livro.itens) == 2
    assert livro.itens[f"{PASTA}/numeros.txt".casefold()].estado == LIDO


def test_ls_com_glob_na_pasta_do_cd_lista_os_nomes_soltos():
    """E2E 52832497: o plano rodou `cd X && ls -1 *.txt` e o livro via a pasta listada sem itens."""
    passos = [_cmd(f"cd {PASTA} && ls -1 *.txt", "fornecedores.txt\nhorarios-feira.txt\nideias-barraca.txt\n"),
              _read("ideias-barraca.txt")]
    livro = montar("pasta", PEDIDO, passos, CTX)
    assert livro.listado and len(livro.itens) == 3
    assert _decidir(livro).acao == LER
    # Dois globs na mesma pasta: os nomes soltos também são dela.
    livro = montar("pasta", PEDIDO, [_cmd(f"cd {PASTA} && ls *.txt *.md", "a.txt\nb.md")], CTX)
    assert [i.nome for i in livro.itens.values()] == ["a.txt"]


@pytest.mark.parametrize("comando,estado", [
    # E2E 0da5903f: o modelo trocou as leituras de uma em uma por um laço.
    (f"for f in {PASTA}/*.txt; do printf '\\n--- %s ---\\n' \"$(basename \"$f\")\"; cat \"$f\"; done", LIDO),
    (f'find "{PASTA}" -iname "*.txt" -exec cat {{}} \\;', LIDO),
    (f'find {PASTA} -name "*.txt" | xargs cat', LIDO),
    (f'find {PASTA} -name "*.txt" | xargs cat | head -5', LIDO_EM_PARTE),
    # O que o classificador montou no E2E 32123e01: cat filtrado por grep.
    (f"cd {PASTA} && find . -maxdepth 1 -iname '*.txt' -print0 | xargs -0 -I {{}} sh -c 'cat \"{{}}\" | grep -E \"x\"'",
     LIDO_EM_PARTE),
])
def test_comando_que_le_cada_arquivo_do_glob(comando, estado):
    livro = montar("pasta", PEDIDO, [_ls("a.txt", "b.txt", "c.md"), _cmd(comando, "AAA\nBBB")], CTX)
    assert {i.nome: i.estado for i in livro.itens.values()} == {"a.txt": estado, "b.txt": estado}


def test_find_que_le_nao_vira_inventario():
    """A saída de `find -exec cat` é conteúdo: uma linha "x.txt" nela não é um arquivo da pasta."""
    livro = montar("pasta", PEDIDO, [_cmd(f'find "{PASTA}" -iname "*.txt" -exec cat {{}} \\;', "AAA\nx.txt")], CTX)
    assert not livro.listado and not livro.itens


def test_subpasta_nao_entra():
    passos = [_cmd(f"find {PASTA} -iname '*.txt'", f"{PASTA}/a.txt\n{PASTA}/sub/b.txt")]
    livro = montar("pasta", PEDIDO, passos, CTX)
    assert [i.nome for i in livro.itens.values()] == ["a.txt"]


def test_anexos_le_por_file_id():
    ctx = Contexto(anexos={"f1": "a.png", "f2": "b.png", "f3": "c.pdf"})
    passos = [{"kind": "servidor", "tool": "file_olhar", "command": "file_olhar", "ok": True,
               "argumentos": {"file_ids": ["f1", "f2"]}, "imagens_lidas": ["f1", "f2"], "output": "ok"}]
    livro = montar("anexos", "resume esses anexos", passos, ctx)
    decisao = _decidir(livro)
    assert decisao.acao == LER and "c.pdf" in decisao.aviso and "f3" in decisao.aviso
    assert decisao.mesa == {"file_read", "file_olhar", "deep_read"}
    passos.append({"kind": "servidor", "tool": "file_read", "command": "file_read", "ok": True,
                   "argumentos": {"file_id": "f3"}, "output": "{'has_more': False, 'name': 'c.pdf'}"})
    assert _decidir(montar("anexos", "resume esses anexos", passos, ctx)).acao == NADA


def test_rotulo_sem_adaptador_nao_monta_livro():
    assert montar("nao", PEDIDO, [], CTX) is None
    assert montar(None, PEDIDO, [], CTX) is None
    assert montar("busca_imagem", PEDIDO, [], CTX) is None
    assert _decidir(None).acao == NADA


def test_pastas_conhecidas_pelo_nome():
    ctx = Contexto(home=HOME, pastas={"downloads": f"{HOME}/Downloads"})
    livro = montar("pasta", "resume os PDFs da minha pasta Downloads", [], ctx)
    assert livro.alvo == f"{HOME}/Downloads" and livro.filtro == (".pdf",)
