"""Para qual bloco vai o que o Neo diz sozinho (docs/canais-plan.md §3.3, §4). Puro."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

from core.channels.keys import AGENDA, GERAL, contact_block, task_block

DIA = date(2026, 11, 25)


def _item(source: str, **over) -> dict:
    base = {"id": uuid4(), "source": source, "title": "Pesquisa", "line": "", "ref_json": {}, "dedup_key": None}
    base.update(over)
    return base


def test_bom_dia_vira_o_bloco_do_dia_mesmo_com_itens() -> None:
    b = contact_block("first_of_day", [_item("notification")], DIA)
    assert (b.channel, b.key, b.title) == (GERAL, "day:2026-11-25", "Bom dia · 25/11")
    assert "notícias" in b.keywords


def test_duas_voltas_no_mesmo_dia_caem_no_mesmo_bloco() -> None:
    manha = contact_block("arrival", [_item("notification", title="Resumo do Portwatch")], DIA)
    tarde = contact_block("mode_exit", [_item("email", title="Boleto"), _item("notification")], DIA)
    assert manha.key == tarde.key == "arrival:2026-11-25"
    assert manha.title == "Enquanto você estava fora · 25/11"
    assert contact_block("arrival", [_item("notification")], date(2026, 11, 26)).key == "arrival:2026-11-26"


def test_rotina_e_o_assunto_principal_da_volta() -> None:
    """O "como foi o treino?" é a pergunta que a resposta dele vai responder."""
    rotina = _item("routine", title="Academia", dedup_key="routine:ent-1:2026-11-25",
                   ref_json={"activity": "Academia", "detail": "perna", "entity_id": "ent-1"})
    b = contact_block("arrival", [_item("notification"), rotina], DIA)
    assert b.key == "routine:ent-1:2026-11-25"
    assert b.title == "Academia · 25/11"
    assert {"academia", "perna"} <= set(b.keywords)


def test_rotina_sem_dedup_key_monta_a_mesma_chave() -> None:
    rotina = _item("routine", ref_json={"activity": "Academia", "entity_id": "ent-1"})
    assert contact_block("arrival", [rotina], DIA).key == "routine:ent-1:2026-11-25"


def test_lembrete_sozinho_tem_bloco_proprio() -> None:
    lembrete = _item("reminder", title="Ligar pro João")
    b = contact_block("arrival", [lembrete], DIA)
    assert b.key == f"reminder:{lembrete['id']}"
    assert b.title == "Lembrete: Ligar pro João"
    assert "joão" in b.keywords


def test_lembrete_com_outras_coisas_vai_para_a_volta_do_dia() -> None:
    b = contact_block("arrival", [_item("reminder", title="Ligar"), _item("notification")], DIA)
    assert b.key == "arrival:2026-11-25"


def test_tarefa_tem_o_bloco_dela_no_agenda() -> None:
    b = task_block("b8d63018", "Portwatch GTA VI — status do port PC")
    assert (b.channel, b.key, b.title) == (AGENDA, "task:b8d63018", "Portwatch GTA VI — status do port PC")
    assert {"portwatch", "gta", "port"} <= set(b.keywords)
