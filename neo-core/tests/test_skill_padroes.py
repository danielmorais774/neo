"""`padroes:` no SKILL.md: regex sobre a mensagem normalizada (caso 89ff536d, 02/12)."""
from pathlib import Path
from types import SimpleNamespace

from core.skills.library import SkillLibrary, _norm

_SKILL = """---
name: emblemas-teste
description: Junta emblemas numa imagem.
keywords: [bandeiras]
padroes:
  - '(?<!\\w)(?:bandeira|brasao)s?(?!\\w).*?(?<!\\w)(?:bandeira|brasao)s?(?!\\w)'
  - '(inválido'
kind: instructional
---
corpo
"""


def _lib(tmp_path: Path) -> SkillLibrary:
    d = tmp_path / "emblemas-teste"
    d.mkdir()
    (d / "SKILL.md").write_text(_SKILL, encoding="utf-8")
    lib = SkillLibrary(tmp_path, SimpleNamespace(skills_discovery_default="always"))
    lib.maybe_reload()
    return lib


def test_padrao_casa_dois_simbolos_no_singular(tmp_path):
    e = _lib(tmp_path).get("emblemas-teste")
    assert e.padroes and len(e.padroes) == 1  # o inválido é ignorado, a skill carrega
    msg = _norm("quero uma imagem do brasão de Portugal e abaixo coloca a bandeira de Portugal")
    assert e.acertos(msg) and "bandeiras" not in e.acertos(msg)
    assert e.acertos(_norm("qual a bandeira do Japão?")) == []
    assert e.acertos(_norm("monta as bandeiras")) == ["bandeiras"]


def test_padrao_nao_vai_para_a_nota_do_classificador(tmp_path):
    nota = _lib(tmp_path).router_note() or ""
    assert "(?<!" not in nota


def test_edicao_pelo_painel_preserva_os_padroes(tmp_path):
    lib = _lib(tmp_path)
    lib.write_skill("emblemas-teste", description="Junta emblemas numa imagem.", body="novo corpo",
                    keywords=["bandeiras"])
    lib.maybe_reload()
    assert len(lib.get("emblemas-teste").padroes) == 1
