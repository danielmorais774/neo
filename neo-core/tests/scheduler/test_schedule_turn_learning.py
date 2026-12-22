"""Turno da agenda não ensina preferência nem PKS (fai_20261125_56bi).

Medido em 25/11 (Portwatch #13): o texto da tarefa, reenviado como mensagem, virou
preferência de comportamento do Daniel e upsert no PKS de sistema, a cada disparo.
"""

from modules.desktop.ai_service import AIService


def test_turno_da_agenda_nao_aprende() -> None:
    assert AIService._learns_from_turn({"source": "schedule", "unattended": True}) is False


def test_turno_normal_aprende() -> None:
    assert AIService._learns_from_turn({"channel": "agenda"}) is True
    assert AIService._learns_from_turn(None) is True


def test_o_pos_turno_passa_pela_decisao() -> None:
    import inspect

    fonte = inspect.getsource(AIService._handle_direct_response)
    assert "if self._learns_from_turn(metadata):" in fonte
    antes = fonte.split("if self._learns_from_turn(metadata):")[0]
    assert '_spawn_bg(_bg_prefs()' not in antes and '_spawn_bg(_bg_pks()' not in antes
