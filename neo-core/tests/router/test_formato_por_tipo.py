"""A recusa de um formato de saída não desliga os outros (provedor OpenAI-compatível).

O cache de recusa vive pelo processo. Com a chave só por modelo, um endpoint que recusasse
o ``json_schema`` do rótulo do índice tiraria o ``json_object`` do classificador de intenção
de todos os turnos até o próximo reinício.
"""

import types

import pytest

from core.llm import openai_provider
from core.llm.openai_provider import OpenAIProvider
from shared import Message, MessageRole


class _Recusa(Exception):
    status_code = 400


def _cliente(vistos: list) -> object:
    class _Completions:
        async def create(self, **params):
            formato = params.get("response_format")
            vistos.append(formato)
            if (formato or {}).get("type") == "json_schema":
                raise _Recusa("Invalid parameter: response_format")
            mensagem = types.SimpleNamespace(content="{}", tool_calls=None)
            return types.SimpleNamespace(
                choices=[types.SimpleNamespace(message=mensagem, finish_reason="stop")], usage=None,
            )

    class _Chat:
        completions = _Completions()

    class _Cliente:
        chat = _Chat()

        def with_options(self, **_kwargs):
            return self

    return _Cliente()


@pytest.mark.asyncio
async def test_recusa_do_schema_nao_tira_o_json_object(monkeypatch):
    monkeypatch.setattr(openai_provider, "_RESPONSE_FORMAT_UNSUPPORTED", set())
    vistos: list = []
    provider = OpenAIProvider(api_key="k")
    provider.client = _cliente(vistos)
    mensagens = [Message(role=MessageRole.USER, content="oi")]
    schema = {"type": "json_schema", "json_schema": {"name": "x", "strict": True, "schema": {"type": "object"}}}

    await provider.complete(messages=mensagens, tools=None, model="m", response_format=schema)
    await provider.complete(messages=mensagens, tools=None, model="m", response_format={"type": "json_object"})
    await provider.complete(messages=mensagens, tools=None, model="m", response_format=schema)

    # Recusado, refeito sem formato; o json_object segue indo; o schema já sai sem formato.
    assert vistos == [schema, None, {"type": "json_object"}, None]
