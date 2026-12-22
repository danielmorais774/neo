"""Catálogo por capacidade e um jeito só de acionar skill (F1 e F1b).

docs/descoberta-de-ferramentas-plan.md §8.1 (F0, 27/11, 729 replays):

* mostrar toda skill habilitada levou o acerto de 7/33 para 22/33: `discovery:
  keyword` escondia `noticias`, `playlists`, `clientes`, `produtos` e
  `criar-cadastro` até a mensagem casar uma palavra;
* a frase "o que a tool solta não faz" (`instead:`) levou de 22 para 27/33;
* 11% dos erros eram mecanismo trocado: `[[HANDOFF:contato]]` (skill de
  biblioteca) e `skill_read("music")` (pipeline).

E a falha de 26/11 (bloco 2042934b): "quais software venho usando muito?" — o
`activity_summary` morava no `contato` e o catálogo não dizia que existia.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from core.skills.library import _MAX_DESCRIPTION_CHARS, _MAX_INSTEAD_CHARS, SkillLibrary
from modules.skills_library.executor import SkillsLibraryExecutor

_SKILLS = Path(__file__).resolve().parents[1] / "skills"


def _skill(raiz: Path, nome: str, extra: str = "", descricao: str = "Faz a coisa.") -> None:
    d = raiz / nome
    d.mkdir()
    (d / "SKILL.md").write_text(
        f"---\nname: {nome}\ndescription: {descricao}\nkind: instructional\n{extra}---\ncorpo de {nome}\n",
        encoding="utf-8",
    )


def _lib(raiz: Path) -> SkillLibrary:
    lib = SkillLibrary(raiz, SimpleNamespace(skills_discovery_default="always", skills_catalog_max_entries=30))
    lib.maybe_reload()
    return lib


# ── catálogo ─────────────────────────────────────────────────────────────────

def test_skill_keyword_aparece_sem_a_palavra_e_oculta_nao(tmp_path):
    _skill(tmp_path, "playlists", "discovery: keyword\nkeywords: [playlist]\n", "Fila de reprodução e playlists.")
    _skill(tmp_path, "secreta", "discovery: oculta\n")
    nota = _lib(tmp_path).catalog_note("como tá minha fila?") or ""
    assert "- playlists — Fila de reprodução" in nota
    assert "secreta" not in nota


def test_instead_entra_na_linha_da_skill(tmp_path):
    _skill(tmp_path, "contato", "instead: dizer \"fico quieto\" não liga nada.\n")
    nota = _lib(tmp_path).catalog_note("fica quieto") or ""
    assert '- contato — Faz a coisa. Não confundir: dizer "fico quieto" não liga nada.' in nota


def test_grupo_pequeno_sai_uma_linha_por_skill_e_grande_colapsa(tmp_path, monkeypatch):
    for nome in ("clientes", "produtos"):
        _skill(tmp_path, nome, "group: cadastros\n", f"Cadastro de {nome}.")
    nota = _lib(tmp_path).catalog_note("oi") or ""
    assert "- clientes — Cadastro de clientes." in nota and "- produtos — Cadastro de produtos." in nota

    import shared.ajustes as mod

    base = mod.ajustes()
    cfg = base.model_copy(update={"skills": base.skills.model_copy(update={"grupo_expandido_ate": 1})})
    monkeypatch.setattr(mod, "ajustes", lambda: cfg)
    nota = _lib(tmp_path).catalog_note("oi") or ""
    assert "cadastros (2) — clientes, produtos" in nota


def _frontmatter(caminho: Path) -> dict:
    texto = caminho.read_text(encoding="utf-8")
    return yaml.safe_load(texto.split("\n---", 1)[0].lstrip("-")) or {}


@pytest.mark.parametrize(
    "skill", sorted(p.parent.name for p in _SKILLS.glob("*/SKILL.md") if not p.parent.name.startswith("_"))
)
def test_linha_das_skills_do_repo_cabe_sem_corte(skill):
    """O loader corta com aviso no log; aqui o corte calado vira teste vermelho."""
    meta = _frontmatter(_SKILLS / skill / "SKILL.md")
    assert len(" ".join(str(meta.get("description") or "").split())) <= _MAX_DESCRIPTION_CHARS
    assert len(" ".join(str(meta.get("instead") or "").split())) <= _MAX_INSTEAD_CHARS


def test_uso_de_apps_tem_casa_propria():
    uso = _frontmatter(_SKILLS / "uso-de-apps" / "SKILL.md")
    contato = _frontmatter(_SKILLS / "contato" / "SKILL.md")
    assert uso["tools"] == ["activity_summary"]
    assert "activity_summary" not in contato["tools"]
    assert "fluxo de trabalho" in uso["description"]


# ── um jeito só de acionar ──────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_skill_read_de_pipeline_responde_com_o_handoff(tmp_path, monkeypatch):
    from core.skills.manifest import SkillManifest

    _skill(tmp_path, "contato")
    monkeypatch.setattr(SkillManifest, "all", classmethod(lambda cls: {"music": SimpleNamespace(handoff=True)}))
    ex = SkillsLibraryExecutor(_lib(tmp_path))
    texto = await ex.execute("skill_read", {"name": "music"})
    assert "[[HANDOFF:music]]" in texto
    # Skill da biblioteca continua sendo lida normalmente.
    assert "corpo de contato" in await ex.execute("skill_read", {"name": "contato"})


@pytest.mark.asyncio
async def test_handoff_para_skill_da_biblioteca_vira_skill_read(tmp_path, monkeypatch):
    from core.skills.manifest import SkillManifest
    from modules.desktop.ai_service import AIService
    from modules.skills_library.tools import SKILLS_LIBRARY_TOOLS
    from shared import ToolResult
    from shared.types import Message, MessageRole

    _skill(tmp_path, "contato")
    lib = _lib(tmp_path)
    monkeypatch.setattr(SkillManifest, "all", classmethod(lambda cls: {"music": SimpleNamespace(handoff=True)}))

    class _Resp:
        def __init__(self, content="", tool_calls=None):
            self._c, self._tc = content, tool_calls or []

        def get_content(self):
            return self._c

        def get_tool_calls(self):
            return self._tc

    class _Provider:
        def __init__(self, respostas):
            self.respostas, self.rodadas = list(respostas), []

        async def complete(self, *, messages, tools=None, **kw):
            self.rodadas.append(list(messages))
            return self.respostas.pop(0)

    class _Exec:
        def __init__(self):
            self.calls = []

        async def execute_tool_call(self, tc):
            self.calls.append((tc.name, tc.arguments))
            res = await SkillsLibraryExecutor(lib).execute(tc.name, tc.arguments)
            return ToolResult(tool_call_id=tc.id, name=tc.name, result=res, execution_time=0.0)

    svc = object.__new__(AIService)

    class _S:
        cognitive_max_tool_rounds = 8
        default_max_tokens = 1024
        cognitive_stream_enabled = False
        cognitive_reasoning_enabled = False

    svc.settings = _S()
    svc.skill_library = lib
    provider = _Provider([
        _Resp(content="Beleza. [[HANDOFF:contato]]fica quieto até as 15h[[/HANDOFF]]"),
        _Resp(content="Pronto, silêncio até as 15h."),
    ])
    ex = _Exec()
    out = await svc._run_cognitive_tool_loop(
        provider=provider, messages=[Message(role=MessageRole.USER, content="fica quieto até as 15h")],
        req_model=None, model_name="m", provider_name="p",
        tools=list(SKILLS_LIBRARY_TOOLS), tool_executor=ex, slog=None, trace=None,
    )
    assert ex.calls == [("skill_read", {"name": "contato"})]
    assert out == "Pronto, silêncio até as 15h."
    assert "corpo de contato" in "\n".join(m.content or "" for m in provider.rodadas[-1])
