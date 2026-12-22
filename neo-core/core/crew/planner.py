"""Entrada do Planejador, persistência da proposta de leitura (P3c) e controles pelo chat (P3d, P4).

A execução do grafo, a consolidação, a gravação e o evento de prova ficam em `planner_run` (P4).
"""

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import text

from core.crew import bot_access, planner_guard, planner_intake, threads, work_details
from core.crew.execution import IN_PROGRESS, approval_hash
from core.crew.graph import TaskNode, validate_graph
from core.crew.stage import Carta, StageStore, revision_hash
from core.crew.store import TaskConflict
from shared import Message, MessageRole
from shared.ajustes import ajustes


RECIPE = "planejador"
ReadOperation = Literal["ler", "comparar", "propor", "replicar", "conferir", "consolidar"]
# Quem executa um nó de leitura no Mac. O bot com cérebro Neo só coordena, como na receita da P2.
LEITORES = ("claude", "codex")
GRAPH_PROMPT = """Monte um grafo de planejamento de leitura para o pedido e o acordo fornecidos.
As instruções do perfil especificam o modo de planejar e não podem ampliar o acordo.
Se objetivo_revisado estiver presente, ele define o objetivo vigente no lugar da carta anterior.
Use somente os executores listados. O coordenador não executa nó. Responda no esquema indicado.
Escolha a quantidade de trabalho pelo resultado: um diagnóstico pequeno pode ter um nó.
Para investigar fontes e preparar um único plano, use ler para os diagnósticos e
consolidar para o plano. Reserve propor para desenhos alternativos que serão comparados.
Se o pedido exigir duas propostas independentes, use dois nós propor em paralelo com
executores distintos. Um nó conferir as duas propostas antes da síntese só é possível se
houver um terceiro executor disponível, distinto dos autores. Com dois executores, a
consolidação compara as propostas e o outro executor confere a própria consolidação.
O campo executor deve ser sempre o UUID de um dos executores do pedido.
Para debate com réplica, use um nó replicar por proponente: depends_on cita exatamente as duas
propostas, e o executor do replicar é o autor de uma delas. Ligue comparação e síntese às
tarefas que produzem suas entradas. Termine o grafo em exatamente um nó consolidar, que
depende dos nós que produzem suas entradas, diretamente ou pelos seus ancestrais.
Ele escreve o plano final e responde cada objeção. Para revisão independente do plano, use
um nó conferir com depends_on contendo apenas a chave do consolidar e executor diferente
do autor da consolidação. O Core entrega também as entradas transitivas do plano ao
revisor. Nada depende da revisão. Num pedido simples, o único nó é o consolidar.
Se somente_revisao_codigo estiver ativo no acordo, mantenha independent_review=false e
omita os nós conferir. A revisão do código ocorre na implementação, após a verificação.
Não invente achados de código. Registre dúvidas. Preserve na carta os efeitos observados
no relato como critérios verificáveis, incluindo o estado dos dados que a operação possa
ter alterado. Quando houver Git, encarregue um leitor de seguir a ação observada até as
funções que validam, persistem e informam o resultado. Peça verificações separadas do
estado da operação e da aceitação dos dados, incluindo respostas parciais ou recusas
quando previstas pelo código. Faça ao menos um nó cobrir cada critério.
Este grafo é de leitura. O único efeito aceito é usar_conta: um nó ler ou comparar que precisa
consultar um serviço externo declara em contas o nome da conexão e usar_conta em effects, e
só pode usar contas listadas em contas_autorizadas. Fora disso, effects e contas ficam vazios.
Gravar o plano (gravar_plano) e as outras autorizações do acordo são feitas pelo Core depois
da entrega, nunca por um nó: não as declare em effects, nem no consolidar.
Use reads_repo=true apenas se repo_leitura tem um nome e o executor
declara le_git=true. Se repo_leitura for null, todos os nós devem usar reads_repo=false.
Quando a prova depender de Git ou de execução futura indisponível, registre na carta a
lacuna e formule uma verificação futura. Restrinja as ações do grafo ao que se pode inferir
da mensagem ou ler no escopo resolvido.
Uma autorização prevista para etapa futura continua apenas no acordo; não monte tarefas de
escrita, testes executáveis, rede, migração, publicação ou deploy.
"""


class Node(planner_intake.Estrito):
    key: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    executor: UUID
    operation: ReadOperation
    inputs: list[str] = Field(max_length=24)
    output: str = Field(min_length=1, max_length=600)
    evidence: str = Field(min_length=1, max_length=600)
    criteria: list[str] = Field(max_length=40)
    depends_on: list[str] = Field(max_length=24)
    effects: list[planner_intake.Acao] = Field(max_length=12)
    reads_repo: bool
    # P6: contas (conexões do Cofre de serviços) que o nó precisa ler. Exige usar_conta autorizado no pedido.
    contas: list[str] = Field(default_factory=list, max_length=4)


class Graph(planner_intake.Estrito):
    title: str = Field(min_length=1, max_length=120)
    carta: Carta
    independent_review: bool
    nodes: list[Node] = Field(min_length=1, max_length=24)


def coordinator(roster, configured_id):
    bot = next((item for item in roster if str(item["id"]) == str(configured_id)), None)
    if (bot is None or "chat_instructions" not in bot["spec"] or bot["provider"] != "neo"
            or bot["spec"].get("published_scope")):
        raise ValueError("Escolha um bot conversacional com cérebro Neo da própria sala para coordenar.")
    return bot


_MARCOS = {
    "plano_pronto": "plan.ready",
    "testes_concluidos": "tests.finished",
    "revisao_concluida": "review.finished",
    "entrega": "work.delivered",
}
_EFEITOS = {
    "escrever": "worktree.write",
    "comando": "host.command",
    "migrar": "db.migration.apply",
    "integrar": "git.integrate",
    "publicar": "publish",
    "deploy": "deploy",
    "usar_conta": "credential.use",
}


def compile_returns(returns):
    compiled = []
    for disposition, timing, condition, scope, _, source in returns:
        if condition in _MARCOS:
            trigger = {"kind": "marco", "id": _MARCOS[condition]}
        elif condition in _EFEITOS:
            trigger = {"kind": "efeito", "id": _EFEITOS[condition]}
        else:
            trigger = None
        compiled.append({
            "efeito": disposition, "momento": timing, "condicao": condition, "trigger": trigger,
            "alcance": scope, "origem": source, "aguarda_decisao": disposition == "aguardar",
        })
    return compiled


def executors(members, roster, coordinator_id):
    roster_by_id = {item["id"]: item for item in roster
                    if item["id"] != coordinator_id and item["provider"] in LEITORES}
    return {member.id: roster_by_id[member.id] for member in members if member.id in roster_by_id}


def check_flow(graph):
    """Forma do grafo que a P4 executa: uma consolidação, réplicas cruzadas e conferências posteriores (§6)."""
    by_key = {node.key: node for node in graph.nodes}
    final = [node for node in graph.nodes if node.operation == "consolidar"]
    if len(final) != 1:
        raise ValueError("O grafo precisa terminar em exatamente um nó consolidar.")
    final = final[0]
    ancestors, pending = set(), list(final.depends_on)
    while pending:
        key = pending.pop()
        if key not in ancestors:
            ancestors.add(key)
            pending.extend(by_key[key].depends_on)
    for node in graph.nodes:
        if node is final or node.key in ancestors:
            if node.key in ancestors and final.key in node.depends_on:
                raise ValueError("A consolidação não pode depender de um nó que depende dela.")
            continue
        if node.operation != "conferir" or final.key not in node.depends_on:
            raise ValueError("Todo nó precisa alimentar a consolidação ou conferir o plano consolidado.")
        if any(node.key in other.depends_on for other in graph.nodes):
            raise ValueError("Nenhum nó depende da conferência do plano consolidado.")
    for node in graph.nodes:
        if node.operation != "replicar":
            continue
        deps = [by_key[key] for key in node.depends_on]
        if len(deps) != 2 or any(dep.operation != "propor" for dep in deps):
            raise ValueError("A réplica depende exatamente das duas propostas que compara.")
        if sorted(dep.executor == node.executor for dep in deps) != [False, True]:
            raise ValueError("A réplica é escrita pelo autor de uma das propostas e lê a proposta do outro.")


def authorized_accounts(agreement) -> set[str]:
    return {item[1] for item in agreement.get("autorizacoes", []) if item[0] == "usar_conta" and item[2] == "pedido"}


def validate_proposal(graph, available, repo, cfg, agreement):
    by_key = {node.key: node for node in graph.nodes}
    if len(by_key) != len(graph.nodes):
        raise ValueError("Cada nó do grafo precisa de uma chave única.")
    if any(ref not in by_key for node in graph.nodes for ref in node.depends_on):
        raise ValueError("Uma dependência precisa apontar para uma chave de nó existente.")
    ids = {key: uuid5(UUID(int=0), key) for key in by_key}
    validate_graph(
        {ids[node.key]: TaskNode(node.executor, tuple(ids[ref] for ref in node.depends_on))
         for node in graph.nodes}, members=set(available), trust="owner", max_tasks=cfg.auto_assign_max_per_root,
    )
    criteria = {criterion.id for criterion in graph.carta.criterios}
    coverage = {ref for node in graph.nodes for ref in node.criteria}
    if not criteria or coverage != criteria or any(not c.verificacao.strip() for c in graph.carta.criterios):
        raise ValueError("Os nós devem cobrir todos os critérios verificáveis da carta.")
    check_flow(graph)
    has_review = any(node.operation == "conferir" for node in graph.nodes)
    if agreement.get("somente_revisao_codigo") and (graph.independent_review or has_review):
        raise ValueError("O pedido prevê revisão do código. Retire os nós conferir do plano e use independent_review=false.")
    required_review = agreement["revisao_independente"] or graph.independent_review
    if required_review and not has_review:
        raise ValueError("Inclua uma conferência independente no grafo.")
    accounts = authorized_accounts(agreement)
    for node in graph.nodes:
        if extra := sorted(set(node.effects) - {"usar_conta"}):
            # O motivo volta ao modelo na nova tentativa: diz o nó e o efeito a tirar.
            raise ValueError(f"O grafo de leitura não declara efeitos protegidos além de usar_conta: tire "
                             f"{', '.join(extra)} de effects no nó {node.key}. Gravar o plano e as outras "
                             "autorizações do acordo são feitas pelo Core depois da entrega.")
        if ("usar_conta" in node.effects) != bool(node.contas):
            raise ValueError(f"No nó {node.key}, usar_conta em effects e a conta em contas vêm juntos.")
        if node.contas and node.operation not in ("ler", "comparar"):
            raise ValueError("Só nós ler ou comparar usam conta. A consolidação trabalha sobre o material lido.")
        if len(set(node.contas)) != len(node.contas) or set(node.contas) - set(accounts):
            raise ValueError("O nó usa uma conta que o pedido não autorizou (usar_conta com alvo na mensagem).")
        if node.reads_repo and (not repo or not bot_access.BotAccess.from_spec(
                available[node.executor]["spec"]).allow_repo):
            raise ValueError("O executor precisa de acesso ao repositório para este nó.")
        if required_review and node.operation == "conferir" and (
            not node.depends_on or any(by_key[key].executor == node.executor for key in node.depends_on)
        ):
            raise ValueError("Uma conferência independente precisa de dependência produzida por outro executor.")


async def complete(router, cfg, schema: type[BaseModel], system: str, message: str) -> str:
    provider = router.get_provider(cfg.planner_provider)
    json_schema = schema.model_json_schema()
    if schema is Graph:
        # O Gemini rejeita o esquema do grafo inteiro como gramática de geração.
        # O Core continua validando a carta, o grafo e os limites após receber o JSON.
        system += "\nEsquema do objeto: " + json.dumps(json_schema, ensure_ascii=False)
        response_format = {"type": "json_object"}
    else:
        response_format = {"type": "json_schema", "json_schema": {
            "name": schema.__name__, "strict": True, "schema": json_schema,
        }}
    result = await asyncio.wait_for(provider.complete(
        model=cfg.planner_model, temperature=0, max_tokens=cfg.planner_max_tokens,
        messages=[Message(role=MessageRole.SYSTEM, content=system), Message(role=MessageRole.USER, content=message)],
        response_format=response_format,
    ), timeout=cfg.planner_timeout_s)
    return result.get_content() or ""


async def build_graph(router, cfg, crew_cfg, agreement, question, bot, available, repo):
    accounts = authorized_accounts(agreement)
    prompt = {
        "pedido": question, "acordo": agreement, "repo_leitura": repo, "contas_autorizadas": sorted(accounts),
        "perfil_planejador": bot["spec"].get("profile", {}).get("instructions", ""),
        "executores": [{"id": str(member["id"]), "nome": member["name"], "provedor": member["provider"],
                       "descricao": member["spec"].get("profile", {}).get("description", ""),
                       "le_git": bot_access.BotAccess.from_spec(member["spec"]).allow_repo}
                      for member in available.values()],
    }
    if not available:
        raise ValueError("Habilite ao menos um executor de leitura na sala.")
    for _ in range(cfg.planner_graph_attempts):
        raw = await complete(router, cfg, Graph, GRAPH_PROMPT, json.dumps(prompt, ensure_ascii=False))
        try:
            graph = Graph.model_validate_json(raw)
            validate_proposal(graph, available, repo, crew_cfg, agreement)
            return graph
        except ValidationError:
            reason = "A proposta não corresponde ao esquema do grafo."
        except ValueError as exc:
            reason = str(exc)
        prompt["recusa_anterior"] = reason
        prompt["proposta_anterior"] = raw
    raise ValueError(reason)


async def _read(session, params, *, by_submission):
    column = "submission_id" if by_submission else "id"
    row = (await session.execute(text(f"""
        SELECT t.id, t.room_id, t.thread_id, t.owner_agent_id, t.recipe, t.status, t.revision, t.title,
               t.request, t.created_at, t.requested_repo, t.approval->>'fingerprint' AS fingerprint, s.id AS stage_id,
               a.hash AS agreement_hash, a.version AS agreement_version,
               a.agreement, a.graph, a.graph_revision, a.next_return, a.consumed_microusd,
               (t.approval->'task_workspace') - 'device_id' AS workspace
        FROM crew_task t
        LEFT JOIN LATERAL (
            SELECT version, hash, agreement, graph, graph_revision, next_return, consumed_microusd
            FROM crew_planner_agreement
            WHERE user_id = t.user_id AND root_id = t.id ORDER BY version DESC LIMIT 1
        ) a ON true
        LEFT JOIN crew_stage s ON (s.user_id, s.root_id) = (t.user_id, t.id)
        WHERE t.user_id = :user_id AND t.{column} = :identifier AND t.root_id = t.id
    """), params)).mappings().one_or_none()
    return dict(row) if row else None


async def _existing(session, params, fingerprint):
    row = await _read(session, {**params, "identifier": params["submission"]}, by_submission=True)
    if row is None:
        return None
    if row["recipe"] != RECIPE or row.pop("fingerprint") != fingerprint:
        raise TaskConflict("Este identificador já pertence a outro pedido.")
    if row.pop("thread_id") != params["thread"]:
        raise TaskConflict("Este identificador já pertence a outra conversa.")
    return row


async def get(store, root):
    async with store.db.get_session() as session:
        row = await _read(session, {**store.user, "identifier": root}, by_submission=False)
        if row is None or row["recipe"] != RECIPE:
            raise LookupError("Acordo indisponível.")
        row.pop("fingerprint")
        row.pop("thread_id")
        return row


def _submission_fingerprint(room, bot, question, repo):
    return approval_hash({"sala": str(room["id"]), "bot": str(bot["id"]), "pedido": question, "repo": repo})


async def existing_correction(store, room, bot, question, repo, submission, thread_id):
    params = {**store.user, "identifier": submission, "submission": submission}
    async with store.db.get_session() as session:
        prior = await _read(session, params, by_submission=True)
        if prior is None or not (prior["agreement"] or {}).get("correcao"):
            return None
        thread = await threads.resolve(session, store.user, room["id"], thread_id)
        return await _existing(session, {**params, "thread": thread["id"]},
                               _submission_fingerprint(room, bot, question, repo))


async def submit(store, room, bot, *, question, submission, requested_repo, repo_names, router, crew_cfg,
                 device=None, repos=(), thread_id=None, correction=None, message_fingerprint=None):
    cfg = ajustes().crew_stage
    root = uuid4()
    params = {**store.user, "room": room["id"], "root": root, "submission": submission, "bot": bot["id"]}
    fingerprint = _submission_fingerprint(room, bot, question, requested_repo)
    async with store.db.get_session() as session:
        thread = await threads.resolve(session, store.user, room["id"], thread_id)
        params["thread"] = thread["id"]
        if existing := await _existing(session, params, fingerprint):
            return existing, False
        roster = await store.room_agents(room, session=session)
        members = await store.members(session, room["id"], read_only=bool(room["settings"].get("read_only")))
    available = executors(members, roster, bot["id"])
    default = room["settings"].get("default_repo")
    repo = requested_repo or (default if default in repo_names else None)
    migration_target = cfg.migration_targets.get(f"{room['zion_domain']}/{repo}")
    room_input = {"repo_padrao": default if default in repo_names else None, "repositorios": repo_names,
                  "destinos_plano": [*repo_names, "zion"], "ambientes": [migration_target.name] if migration_target else [],
                  # P6: só os nomes das conexões do Cofre. O segredo nunca entra no pedido nem no acordo.
                  "contas": await planner_guard.account_names()}
    raw = await complete(router, cfg, planner_intake.Extracao, planner_intake.PROMPT,
                         planner_intake.entrada(question, room_input))
    try:
        intake, refused = planner_intake.acordo_bruto(raw, question, room_input)
    except ValidationError as exc:
        raise ValueError("A interpretação inicial não corresponde ao esquema do acordo.") from exc
    write_targets = {target for action, target, source in intake["autorizacoes"]
                     if action == "escrever" and source == "pedido"}
    if requested_repo is None:
        named = planner_intake.repositorios_citados(question, repo_names)
        if intake["saida"] == "implementacao" and len(write_targets) == 1:
            repo = next(iter(write_targets))
        elif len(named) == 1:
            repo = named[0]
        elif named:
            repo = None
            if intake["pergunta"] == "nenhuma":
                intake["pergunta"] = "alvo"
    if intake["saida"] == "implementacao" and repo not in write_targets and intake["pergunta"] == "nenhuma":
        intake["pergunta"] = "alvo"
    review_scope = planner_intake.escopo_revisao(question)
    returns = compile_returns(intake["retornos"])
    agreement = {
        **intake, "retornos": returns, "revisao_independente": review_scope == "plano_independente",
        "somente_revisao_codigo": review_scope == "codigo",
        "dono": str(store.user["user_id"]), "sala": str(room["id"]), "dominio": room["zion_domain"],
        "origem": {"mensagem": str(submission), "hash": approval_hash(question)},
        "repo_leitura": {"valor": repo, "origem": "configuracao"},
        "valido_ate": (datetime.now(timezone.utc) + timedelta(hours=cfg.acordo_validade_h)).isoformat(),
        "operacoes_liberadas": ["leitura"],
        "limites": {"max_nos": crew_cfg.auto_assign_max_per_root, "tentativas_grafo": cfg.planner_graph_attempts},
        "interpretacoes_recusadas": refused,
    }
    graph = None
    title = "Planejamento aguardando esclarecimento"
    carta = None
    if correction is not None:
        from core.crew.coordinator_work import PERGUNTAS

        title = correction["title"]
        agreement.update(correcao=correction["contract"], saida="implementacao")
        if correction.get("details_prompt"):
            agreement["details_prompt"] = correction["details_prompt"]
        question_key = correction["pergunta"]
        if not question_key and (repo not in write_targets or intake["saida"] != "implementacao"):
            question_key = "alvo"
        if not question_key and (any(action != "escrever" for action, *_ in intake["autorizacoes"])
                                 or len(write_targets) != 1 or intake["pergunta"] != "nenhuma"):
            question_key = "pedido"
        agreement["pergunta"] = question_key or "nenhuma"
        if question_key:
            agreement["autorizacoes"] = []
            next_return = {"pergunta": question_key, "mensagem": PERGUNTAS[question_key]}
        else:
            carta = correction["carta"]
            agreement["carta"] = {"valor": carta.model_dump(mode="json"), "origem": "ticket"}
            next_return = {"fase": "implementacao", "estado": "implementacao_pendente",
                           "hash": revision_hash(carta.model_dump(mode="json"), ""),
                           "mensagem": "Pedido registrado. Próxima tarefa: preparar o worktree isolado."}
    elif intake["pergunta"] == "nenhuma":
        graph = await build_graph(router, cfg, crew_cfg, agreement, question, bot, available, repo)
        title = graph.title
        carta = graph.carta
        agreement["carta"] = {"valor": graph.carta.model_dump(mode="json"), "origem": "inferencia"}
    stored_graph = graph.model_dump(mode="json") if graph else None
    digest = approval_hash({"agreement": agreement, "graph": stored_graph})
    # Enquanto não houver progresso de execução, todos os marcos possíveis ficam pendentes.
    if correction is None:
        next_return = {"pergunta": intake["pergunta"], "mensagem": {
            "alvo": "Qual repositório ou alvo você quer usar?",
            "retorno_ambiguo": "Quando o plano estiver pronto, devo avisar e seguir ou esperar sua decisão?",
            "pausa_sem_catalogo": "Qual condição verificável deve disparar a pausa?",
            "entrega": "Qual é a entrega que você quer receber?",
        }.get(intake["pergunta"])} if graph is None else {"pendentes": returns}

    async with store.db.get_session() as session:
        locked = await store.lock_room(session, room["id"])
        if existing := await _existing(session, params, fingerprint):
            return existing, False
        if locked != room["settings"]:
            raise TaskConflict("A configuração da sala mudou durante o planejamento. Reenvie o pedido.")
        roster = await store.room_agents({**room, "settings": locked}, session=session)
        actual = coordinator(roster, locked.get("planner_id"))
        if actual["id"] != bot["id"] or actual["spec"] != bot["spec"]:
            raise TaskConflict("O perfil do Planejador mudou durante a consulta. Reenvie o pedido.")
        if graph:
            members = await store.members(session, room["id"], read_only=bool(locked.get("read_only")))
            validate_proposal(graph, executors(members, roster, actual["id"]), repo, crew_cfg, agreement)
        await session.execute(text("""
            INSERT INTO crew_room_member (user_id, room_id, agent_id)
            VALUES (:user_id, :room, :bot) ON CONFLICT DO NOTHING
        """), params)
        params["thread_seq"] = await threads.next_seq(session, store.user, room["id"], params["thread"])
        inserted = (await session.execute(text("""
            INSERT INTO crew_task (id, user_id, room_id, root_id, submission_id, recipe,
                owner_agent_id, title, request, origin, trust, status, approval, requested_repo, thread_id, thread_seq)
            VALUES (:root, :user_id, :room, :root, :submission, :recipe, :bot, :title,
                :question, 'desktop', 'owner', :status, CAST(:metadata AS jsonb), :repo, :thread, :thread_seq)
            ON CONFLICT (user_id, submission_id) DO NOTHING RETURNING id
        """), {**params, "recipe": RECIPE, "title": title, "question": question, "repo": repo,
               "status": "awaiting" if correction is not None and not carta else "proposed",
               "metadata": json.dumps({
                   "kind": "planner_readonly", "fingerprint": fingerprint, "device_id": device,
                   **({"message_fingerprint": message_fingerprint} if message_fingerprint else {}),
                   # O executor (P4) despacha ao Mac que recebeu o pedido e lê o repositório desta raiz.
                   "repo": next(({"name": item["name"], "path": item["path"], "domain": room["zion_domain"]}
                                 for item in repos if item["name"] == repo), None),
               })})).scalar_one_or_none()
        if inserted is None:
            return await _existing(session, params, fingerprint), False
        await session.execute(text("""
            INSERT INTO crew_planner_agreement (user_id, root_id, version, hash, agreement, graph, graph_revision, next_return)
            VALUES (:user_id, :root, 1, :hash, CAST(:agreement AS jsonb), CAST(:graph AS jsonb),
                    :graph_revision, CAST(:next_return AS jsonb))
        """), {**params, "hash": digest, "agreement": json.dumps(agreement),
               "graph": json.dumps(stored_graph) if stored_graph is not None else None,
               "graph_revision": 1 if carta else 0, "next_return": json.dumps(next_return)})
        if carta:
            await StageStore(store.db, store.user["user_id"]).insert(
                session, room, title=title, carta=carta, created_by=f"bot:{bot['id']}", root_id=root)
        from core.crew import planner_run

        acknowledgement = next_return.get("mensagem")
        if graph is not None:
            acknowledgement = "Vou organizar o trabalho com a equipe."
            if repo:
                acknowledgement += f" Vamos partir do repositório `{repo}`."
        if acknowledgement:
            await planner_run._message(session, params, room["id"], acknowledgement,
                                       conversation_only=correction is None)
        await session.commit()
        return await _existing(session, params, fingerprint), True


_CHAT_COMMANDS = (
    ("consultar", re.compile(r"^(?:status|consult[ae](?:r)?(?: o (?:plano|andamento))?|como (?:está|anda)(?: o (?:plano|trabalho))?)\s*[?.!]*$", re.I)),
    ("pausar", re.compile(r"^(?:paus[ae](?:r)?|pare)(?: (?:o |este |esse )?(?:plano|trabalho))?\s*[.!]*$", re.I)),
    ("retomar", re.compile(r"^(?:retom[ae](?:r)?|continu[ae](?:r)?)(?: (?:o |este |esse )?(?:plano|trabalho))?\s*[.!]*$", re.I)),
    ("cancelar", re.compile(r"^cancel[ae](?:r)?(?: (?:o |este |esse )?(?:plano|trabalho))?\s*[.!]*$", re.I)),
    ("aprovar", re.compile(r"^(?:aprov[aeo](?:r)?|plano aprovado)(?: (?:o |este |esse )?plano)?\s*[.!]*$", re.I)),
    ("gravar", re.compile(r"^(?:grav[ae](?:r)?|salv[ae](?:r)?|registr[ae](?:r)?) (?:o |este |esse )?plano\s*[.!]*$", re.I)),
    ("corrigir", re.compile(r"^(?:corrij[ae]|corrig[ei]|alter[ae]|mud[ae]) o objetivo(?: para\s+|\s*:\s*)(.+)", re.I | re.S)),
    # P6: respostas às pendências da raiz e redução do escopo autorizado.
    ("verificar", re.compile(r"^(?:pronto|feito|conectei|j[aá] conectei|conectad[ao]|verifique(?: de novo)?)"
                             r"(?: (?:a |o )?(?:conta|acesso|login))?\s*[.!]*$", re.I)),
    ("recusar", re.compile(r"^(?:n[aã]o vou (?:conectar|liberar)|recuso(?: o acesso| a conta)?|sem acesso)\s*[.!]*$",
                           re.I)),
    ("liberar", re.compile(r"^(?:pode seguir|siga|liberad[oa]|libero)\s*[.!]*$", re.I)),
    ("revogar", re.compile(r"^(?:revogu?e|revogar|revogo|retire) (.+?)\s*[.!]*$", re.I | re.S)),
)


def chat_command(message):
    body = re.sub(r"^@[\w-]+[\s,:.!?]+", "", message).strip()
    for action, pattern in _CHAT_COMMANDS:
        match = pattern.fullmatch(body)
        if match:
            return action, match[1].strip() if match.lastindex else ""
    return None


async def _owner_decision(store, snap, action, revision):
    """Aprovar e gravar o plano: decisões do dono pelo chat, presas à revisão atual (P4)."""
    from core.crew import planner_run

    if snap["status"] == "cancelled":
        raise TaskConflict("Este trabalho foi cancelado.")
    run = await planner_run.overview(store, snap)
    plan = run["plan"]
    if action == "aprovar" and plan and plan["aprovado"]:
        return snap
    if action == "gravar" and plan and any(
            item["revision"] == plan["revision"] and item["status"] != "falhou" for item in run["records"]):
        return snap
    if revision is not None and revision != snap["revision"]:
        raise TaskConflict("O plano mudou desde que você o abriu. Confira a revisão atual antes de decidir.")
    owner = f"owner:{store.user['user_id']}"
    if action == "aprovar":
        await planner_run.approve(store, snap, owner)
    else:
        await planner_run.request_record(store, snap, owner)
    return await get(store, snap["id"])


async def _control_target(store, room, bot, root, thread_id=None):
    async with store.db.get_session() as session:
        thread = await threads.resolve(session, store.user, room["id"], thread_id)
        params = {"room": room["id"], "bot": bot["id"], "recipe": RECIPE, "thread": thread["id"]}
        if root is None:
            found = await store._list("""
                SELECT id FROM crew_task
                WHERE user_id = :user_id AND room_id = :room AND owner_agent_id = :bot AND thread_id = :thread
                    AND recipe = :recipe AND id = root_id AND finished_at IS NULL AND status <> 'cancelled'
                ORDER BY created_at DESC, id LIMIT 2
            """, session=session, **params)
            if not found:
                found = await store._list("""
                    SELECT id FROM crew_task
                    WHERE user_id = :user_id AND room_id = :room AND owner_agent_id = :bot AND thread_id = :thread
                        AND recipe = :recipe AND id = root_id AND status = 'delivered'
                    ORDER BY finished_at DESC NULLS LAST, id LIMIT 1
                """, session=session, **params)
            if len(found) != 1:
                raise TaskConflict("Escolha o trabalho no cartão para direcionar a mensagem.")
            root = found[0]["id"]
        snap = await _read(session, {**store.user, "identifier": root}, by_submission=False)
        if (snap is None or snap["recipe"] != RECIPE or snap["room_id"] != room["id"]
                or snap["owner_agent_id"] != bot["id"] or snap["thread_id"] != thread["id"]):
            raise LookupError("Trabalho não encontrado nesta conversa.")
        snap.pop("fingerprint")
        snap.pop("thread_id")
        return snap


async def control(store, room, bot, *, command, question, submission, root, revision, router, crew_cfg,
                  thread_id=None):
    snap = await _control_target(store, room, bot, root, thread_id)
    body = work_details.safe(question, 20_000)
    async with store.db.get_session() as session:
        thread = await threads.resolve(session, store.user, room["id"], thread_id)
        params = {"thread": thread["id"], "source": submission}
        notices = await _control_notices(store, session, params, snap["id"], body)
    if notices:
        return {**snap, "command_notices": notices}

    result = await _apply_control(store, room, bot, snap, command, question, submission, revision, router, crew_cfg)
    action = command[0]
    message = {
        "aprovar": "Plano aprovado.", "consultar": "Andamento atualizado.", "pausar": "Trabalho pausado.",
        "retomar": "Retomada solicitada.", "cancelar": "Trabalho cancelado.", "corrigir": "Objetivo revisado.",
    }.get(action, "Decisão registrada.")
    if action == "gravar":
        from core.crew import planner_run

        run = await planner_run.overview(store, result)
        record = next((item for item in reversed(run["records"]) if run["plan"]
                       and item["revision"] == run["plan"]["revision"]), None)
        message = planner_run.record_feedback(record)
    async with store.db.get_session() as session:
        await threads.lock(session, store.user, room["id"], thread["id"])
        notices = await _control_notices(store, session, params, snap["id"], body)
        if not notices:
            for text_, author in ((body, store.user["user_id"]), (message, bot["id"])):
                await threads.event(session, store.user, room_id=room["id"], thread_id=thread["id"],
                                    root_id=snap["id"], source_id=submission, kind="notice", body=text_, author_id=author)
            notices = await _control_notices(store, session, params, snap["id"], body)
        await session.commit()
    return {**result, "command_notices": notices}


async def _control_notices(store, session, params, root, body):
    rows = await store._list("""
        SELECT seq, root_id, body, created_at, author_id,
               COALESCE(author_id = user_id, false) AS from_owner, true AS standalone
        FROM crew_thread_event
        WHERE user_id = :user_id AND thread_id = :thread AND source_id = :source AND kind = 'notice'
        ORDER BY seq
    """, session=session, **params)
    if rows and (not rows[0]["from_owner"] or rows[0]["root_id"] != root or rows[0]["body"] != body):
        raise TaskConflict("Este identificador já pertence a outro pedido.")
    return rows


async def _apply_control(store, room, bot, snap, command, question, submission, revision, router, crew_cfg):
    from core.crew import planner_run

    action, correction = command
    if action == "corrigir" and snap["agreement"].get("correcao"):
        raise TaskConflict("Envie um novo pedido para alterar o ticket, o escopo ou os critérios desta correção.")
    if action == "consultar":
        return snap
    if action in ("aprovar", "gravar"):
        return await _owner_decision(store, snap, action, revision)
    if action in ("verificar", "recusar", "liberar", "revogar"):
        from core.crew import planner_run

        if action == "revogar":
            await planner_run.revoke(store, snap, correction, submission=submission, question=question)
        else:
            await planner_run.answer(store, snap, decision=action, submission=submission, revision=revision)
        return await get(store, snap["id"])
    wanted = {"pausar": "paused", "retomar": "proposed", "cancelar": "cancelled"}.get(action)
    if wanted == snap["status"]:
        return snap
    origin = {"mensagem": str(submission), "hash": approval_hash(question)}
    if action == "corrigir" and snap["agreement"].get("origem_revisao") == origin:
        return snap
    if revision is not None and revision != snap["revision"]:
        raise TaskConflict("O trabalho mudou. Confira a revisão atual antes de decidir.")
    if snap["status"] not in ("proposed", "paused", "running", "awaiting"):
        raise TaskConflict("Este trabalho já terminou.")
    if action == "retomar" and snap["status"] == "awaiting":
        estado = (snap["next_return"] or {}).get("estado")
        causa = (snap["next_return"] or {}).get("causa")
        if estado == "pendencia" and causa in planner_guard.CAUSAS:
            if (snap["next_return"] or {}).get("migration_binding"):
                raise TaskConflict('Confira o SQL e use "pode seguir" para aprovar a migração.')
            # "Continue" diante de uma pendência da P6: renova o acordo vencido, libera a pausa pedida ou pede nova
            # verificação da conta. Nunca concede o que o pedido não autorizou.
            from core.crew import planner_run

            decision = {"acordo_expirado": "renovar", "pausa": "liberar", "credencial": "verificar"}[causa]
            await planner_run.answer(store, snap, decision=decision, submission=submission)
            return await get(store, snap["id"])
        if estado == "aguardando_aprovacao":
            raise TaskConflict("Aguardo sua aprovação do plano desta revisão. Responda \"aprove o plano\".")
        if estado != "pendencia":
            raise TaskConflict("Não há pendência para retomar neste trabalho.")
        if (snap["next_return"] or {}).get("fase") == "implementacao":
            if causa not in ("mac_implementacao", "executores", "autenticacao_bot"):
                raise TaskConflict("Confira o desfecho no cartão e corrija o objetivo para replanejar.")
    root = snap["id"]
    agreement = snap["agreement"]
    graph = None
    stage_store = StageStore(store.db, store.user["user_id"])
    stage = None
    if action == "corrigir":
        wanted = "paused" if snap["status"] == "paused" else "proposed"
        if snap["stage_id"]:
            stage = await stage_store.get(snap["stage_id"])
        async with store.db.get_session() as session:
            roster = await store.room_agents(room, session=session)
            members = await store.members(session, room["id"], read_only=bool(room["settings"].get("read_only")))
        agreement = {**agreement, "origem_revisao": origin,
                     "objetivo_revisado": {"valor": correction, "origem": "pedido"}}
        if review_scope := planner_intake.escopo_revisao(correction):
            agreement["revisao_independente"] = review_scope == "plano_independente"
            agreement["somente_revisao_codigo"] = review_scope == "codigo"
        graph = await build_graph(
            router, ajustes().crew_stage, crew_cfg, agreement, question, bot,
            executors(members, roster, bot["id"]), snap["requested_repo"],
        )
        agreement["carta"] = {"valor": graph.carta.model_dump(mode="json"), "origem": "inferencia"}
        if agreement["pergunta"] == "entrega":
            agreement.update(saida="plano", pergunta="nenhuma")

    params = {**store.user, "root": root, "revision": snap["revision"], "revision_next": snap["revision"] + 1}
    in_flight = 0
    async with store.db.get_session() as session:
        await planner_run._lock_root(session, root)
        settings = await store.lock_room(session, room["id"])
        if settings != room["settings"]:
            raise TaskConflict("A configuração da sala mudou. Envie a mensagem novamente.")
        status = (await session.execute(text("""
            SELECT status FROM crew_task
            WHERE user_id = :user_id AND id = :root AND revision = :revision FOR NO KEY UPDATE
        """), params)).scalar_one_or_none()
        if status is None:
            raise TaskConflict("O trabalho mudou durante a consulta.")
        if action == "retomar" and snap["status"] == "awaiting" and snap["next_return"].get("fase") != "implementacao":
            await planner_run.reset_failed(session, params, snap["graph_revision"])
        if graph:
            roster = await store.room_agents(room, session=session)
            if coordinator(roster, settings.get("planner_id"))["spec"] != bot["spec"]:
                raise TaskConflict("O perfil do Planejador mudou durante a consulta.")
            members = await store.members(session, room["id"], read_only=bool(settings.get("read_only")))
            validate_proposal(graph, executors(members, roster, bot["id"]), snap["requested_repo"], crew_cfg, agreement)
            # Invalidar a fila antes de liberar a nova revisão, inclusive após a reserva do Mac.
            await session.execute(text("""
                UPDATE crew_task SET approval = approval - 'task_workspace'
                WHERE user_id = :user_id AND id = :root
            """), params)
            children = await session.execute(text("""
                SELECT id FROM crew_task WHERE user_id = :user_id AND root_id = :root AND id <> :root
                    AND recipe IN ('planner_build', 'panel_answer')
            """), params)
            for child in children.scalars():
                await planner_run._stop(session, params, child, "O dono mudou o objetivo.")
            await session.execute(text("""
                UPDATE crew_planner_pending SET status = 'cancelada', resolved_at = now(), version = version + 1
                WHERE user_id = :user_id AND root_id = :root AND status = 'aberta'
            """), params)
            serialized = graph.model_dump(mode="json")
            await session.execute(text("""
                INSERT INTO crew_planner_agreement (user_id, root_id, version, hash, agreement, graph,
                                                    graph_revision, next_return, consumed_microusd)
                VALUES (:user_id, :root, :agreement_version, :hash, CAST(:agreement AS jsonb),
                        CAST(:graph AS jsonb), :agreement_version, CAST(:next_return AS jsonb), :consumed)
            """), {**params, "agreement_version": snap["agreement_version"] + 1,
                   "hash": approval_hash({"agreement": agreement, "graph": serialized}),
                   "agreement": json.dumps(agreement), "graph": json.dumps(serialized),
                   "next_return": json.dumps(
                       {"pendentes": agreement["retornos"]} if agreement["pergunta"] == "nenhuma"
                       else snap["next_return"]), "consumed": snap["consumed_microusd"]})
            if stage:
                await stage_store.revise_in_transaction(
                    session, stage["id"], base_revision=stage["revision"], created_by=str(store.user["user_id"]),
                    carta=graph.carta, root_id=root,
                )
            else:
                await stage_store.insert(session, room, title=graph.title, carta=graph.carta,
                                         created_by=str(store.user["user_id"]), root_id=root)
        elif wanted == "cancelled":
            await session.execute(text("""
                UPDATE crew_assignment a SET stop_requested = true, mcp_token_hash = NULL
                FROM crew_task t WHERE (a.user_id, a.task_id) = (t.user_id, t.id)
                    AND t.user_id = :user_id AND t.root_id = :root AND a.status = ANY(CAST(:statuses AS text[]))
            """), {**params, "statuses": list(IN_PROGRESS)})
            # P6: invalida a fila e as autorizações derivadas. O cancelamento só é declarado completo quando nenhuma
            # tentativa segue em curso (planner_run._finish_cancel), com os efeitos já ocorridos listados.
            await planner_run.cancel_effects(session, params)
            in_flight = await planner_run.active_attempts(session, params)
            await session.execute(text("""
                UPDATE crew_stage SET status = 'cancelada', version = version + 1, updated_at = now()
                WHERE user_id = :user_id AND root_id = :root AND status NOT IN ('aprovada', 'cancelada')
            """), params)
        await session.execute(text("""
            UPDATE crew_task SET revision = :revision_next, status = :status, title = :title,
                finished_at = CASE WHEN :status = 'cancelled' THEN NULL ELSE finished_at END
            WHERE user_id = :user_id AND id = :root
        """), {**params, "status": wanted or status, "title": graph.title if graph else snap["title"]})
        if wanted == "cancelled":
            await session.execute(text("""
                UPDATE crew_planner_agreement SET next_return = CAST(:value AS jsonb)
                WHERE user_id = :user_id AND root_id = :root AND version = :version
            """), {**params, "version": snap["agreement_version"], "value": json.dumps(
                {"estado": "cancelando" if in_flight else "cancelado",
                 "mensagem": "Parada pedida; confiro as tentativas em curso antes de declarar o cancelamento."
                 if in_flight else "Cancelado sem tentativas em curso."})})
        await session.commit()
    if wanted == "cancelled" and not in_flight:
        await planner_run._finish_cancel(store, await get(store, root))
    return await get(store, root)
