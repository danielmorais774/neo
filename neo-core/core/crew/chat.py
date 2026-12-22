"""Repasses explícitos feitos pelo dono no chat coletivo da Oficina."""
import re
import unicodedata
from dataclasses import dataclass

_RELAY = re.compile(
    r"^@(?P<sender>[a-z0-9_-]+)(?:\s*[:,]\s*|\s+)"
    r"(?:(?:você\s+)?(?:pode|consegue)\s+)?"
    r"(?P<verb>cham[ae]r?|pe[çc]a|ped[ei]r?|pergunt[ae]r?|repass[ae]r?|encaminh[ae]r?|mand[ae]r?|"
    r"fal[ae]r?\s+com)\s+"
    r"(?:(?:o|a|ao|à|pro|pra|para(?:\s+[oa])?)\s+)?"
    r"(?P<destination>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_MENTION = re.compile(r"^@([a-z0-9_-]+)", re.IGNORECASE)
_NAME_BOUNDARY = re.compile(r"\s+|(?=[:,;.!?]|$)")
_QUESTION = r"(?:qual|quem|como|quant[oa]s?|quando|onde|por\s+que|o\s+que)"
_ASK = re.compile(r"^(?:e\s+)?pergunt[ae]\s+(?:(?:a|pra|para)\s+el[ea]\s+)?", re.IGNORECASE)
_QUESTION_FILLER = re.compile(rf"^o\s+(?={_QUESTION}\b)", re.IGNORECASE)
_INTRO = re.compile(
    r"^(?:e\s+)?(?:(?:ped[ei]|pe[çc]a|diga|diz|pergunt[ae])\s+(?:a\s+el[ea]\s+)?)?"
    r"(?:(?:para|pra|que)\s+(?:el[ea]\s+)?|(?=qual\b|quem\b|como\b|quanto\b|o\s+que\b))",
    re.IGNORECASE,
)
_RETURN = re.compile(
    r"\s*[,]?\s+e\s+(?:depois\s+)?(?:me\s+(?:fal[ae]|dig[ae]|cont[ae]|respond[ae])|"
    r"(?:fal[ae]|dig[ae]|cont[ae])\s+(?:para|pra)\s+mim)(?:\s+(?:por\s+aqui|aqui|no\s+chat))?[.!?]*$",
    re.IGNORECASE,
)


def _without_accents(name: str) -> str:
    name = unicodedata.normalize("NFD", name)
    return "".join(char for char in name if not unicodedata.category(char).startswith("M"))


def _plain_name(name: str) -> str:
    return " ".join(_without_accents(name).casefold().split())


def agent_alias(agent: dict) -> str:
    """Mention derived from the name in the active profile or published revision."""
    return re.sub(r"[^a-z0-9]+", "-", _without_accents(agent["name"]).lower()).strip("-") or "bot"


def chat_agent(agent: dict) -> dict:
    return {**agent, "provider": agent["spec"].get("chat_provider", agent["provider"])}


@dataclass(frozen=True)
class Relay:
    sender: dict
    recipient: dict
    request: str

    def display(self) -> dict:
        return {"from": self.sender["name"], "to": self.recipient["name"]}


def forwarded_message(request: str) -> str | None:
    # Only older records lack the persisted payload. Preserve their original extraction.
    match = _RELAY.fullmatch(request.strip())
    mention = _MENTION.match(match["destination"]) if match else None
    return _forwarded_body(match["destination"][mention.end():], normalize_question=False) if mention else None


def _forwarded_body(body: str, *, normalize_question: bool = True) -> str:
    body = body.strip().lstrip(":,; ").strip()
    if normalize_question and (ask := _ASK.match(body)):
        body = _QUESTION_FILLER.sub("", body[ask.end():])
    forwarded = _RETURN.sub("", _INTRO.sub("", body)).strip()
    return forwarded if forwarded.strip(".!?") else "Você foi chamado nesta sala."


def room_handles(roster: list[dict]) -> dict[str, dict]:
    aliases = [agent_alias(agent) for agent in roster]
    short_aliases = [f"{alias}-{str(agent['id'])[:6]}" for agent, alias in zip(roster, aliases, strict=True)]
    handles = {}
    for agent, alias, short in zip(roster, aliases, short_aliases, strict=True):
        native_default = "chat_instructions" not in agent["spec"] and agent["handle"] == alias
        if alias in {"todos", "everyone"} or (aliases.count(alias) > 1 and not native_default):
            # A name normalizes to single hyphens, so the full UUID fallback cannot shadow a name.
            alias = short if short not in aliases and short_aliases.count(short) == 1 else f"{alias}--{agent['id']}"
        handles[alias] = agent
    return handles


def _named_destination(destination: str, handles: dict[str, dict]) -> tuple[str, list[dict], str]:
    names: dict[str, dict] = {}
    for handle, agent in handles.items():
        for name in (handle, _plain_name(agent["name"])):
            names.setdefault(name, {})[agent["id"]] = agent
    label, candidates, body = "", [], ""
    max_length = max(map(len, names), default=0)
    for boundary in _NAME_BOUNDARY.finditer(destination):
        end = boundary.start()
        name = destination[:end].strip()
        normalized = _plain_name(name)
        if len(normalized) > max_length:
            break
        if matches := names.get(normalized):
            label, candidates, body = name, list(matches.values()), destination[end:]
    return label, candidates, body


def resolve_relay(request: str, roster: list[dict]) -> Relay | None:
    match = _RELAY.fullmatch(request.strip())
    if not match:
        return None
    handles = room_handles(roster)
    destination = match["destination"]
    mention = _MENTION.match(destination)
    if mention:
        target = handles.get(mention[1].lower())
        label, candidates, body = mention[0], [target] if target else [], destination[mention.end():]
    else:
        label, candidates, body = _named_destination(destination, handles)
        if not candidates:
            return None
    body = body.strip()
    if body and body[0] not in ":,;.!?":
        indirect = re.match(r"^(?:e|para|pra|se|sobre|o\s+seguinte)\b", body, re.IGNORECASE)
        question = match["verb"].lower().startswith("pergunt") and re.match(rf"^{_QUESTION}\b", body, re.IGNORECASE)
        if not (indirect or question or _ASK.match(body)):
            return None
    sender = handles.get(match["sender"].lower())
    if sender is None or not candidates:
        unknown = f"@{match['sender']}" if sender is None else label
        raise ValueError(f"{unknown} não está entre os membros da sala.")
    if len(candidates) > 1:
        raise ValueError(f"Mais de um bot corresponde a {label}. Use a menção @ do bot desejado.")
    recipient, = candidates
    if sender["id"] == recipient["id"]:
        raise ValueError("Escolha outro bot da sala para receber o repasse.")
    return Relay(sender, recipient, _forwarded_body(body))
