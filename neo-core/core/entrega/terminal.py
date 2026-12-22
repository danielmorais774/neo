"""Uma borda de saída também para erro de conexão, timeout e parada antecipada."""
from .adapter import DeliverySession
from .redacao import fallback


def attach_terminal(terminal: dict, spec: dict, *, result: dict | None = None) -> dict:
    metadata = terminal.setdefault("extra_metadata", {})
    result = result or metadata.get("delivery_result")
    if result is None:
        delivery = DeliverySession(spec.get("delivery_contract"))
        result = delivery.finish("done" if terminal.get("status") == "completed" else str(terminal.get("status") or "error"))
    metadata["delivery_result"] = result
    metadata["delivery_contract_notes"] = spec.get("delivery_contract_notes", [])
    if result["contract"]["tipo"] == "livre":
        if metadata["delivery_contract_notes"]:
            terminal["result_summary"] = str(terminal.get("result_summary") or "") + "\n\nA consulta seguiu sem conferência estruturada do resultado."
        return terminal
    conclusion, report = fallback(result)
    if metadata["delivery_contract_notes"]:
        report += "\n\nAlguns detalhes do pedido ficaram sem conferência estruturada."
    original = metadata.get("entrega") or {}
    metadata["entrega"] = {**original, "conclusao": conclusion, "relatorio": report, "itens": [],
                           "conferencia": {"outcome": result["outcome"], "result": result,
                                           "checks": original.get("conferencia", {}).get("checks", []),
                                           "raw_notes": original.get("conferencia", {}).get("raw_notes", []),
                                           "raw_report": original.get("relatorio", "")}}
    terminal["result_summary"] = conclusion + ("\n\n" + report if report else "")
    # Print é bastidor quando o resultado já tem tabela/itens.
    if result["items"]:
        metadata["images"] = [{**i, "where": "backstage"} for i in metadata.get("images", [])]
    return terminal
