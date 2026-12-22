"""O erro de validação diz ao modelo o que corrigir (C5 da régua da busca rápida, 10/12)."""

import pytest

from core.tools.validator import ToolValidator
from modules.web_search.tools import WEB_SEARCH_TOOLS
from shared import ToolValidationError


def test_mensagem_traz_o_campo_e_os_valores_aceitos():
    schema = next(t for t in WEB_SEARCH_TOOLS if t.name == "web_search")
    with pytest.raises(ToolValidationError) as erro:
        ToolValidator.validate_arguments(schema, {"query": "pix 2026", "recency": "year"})
    texto = str(erro.value)
    assert "recency" in texto and "day, week, month, any" in texto
