"""Tools do Workbench — o ambiente de execução do PRÓPRIO Neo.

Prefixo ``neo_`` deixa explícito para o modelo (e para o router) que estas rodam
na MÁQUINA DO NEO (sandbox server-side), nunca no desktop do usuário — que tem as
tools ``run_command``/``write_file`` (client-side). Ver
``docs/workbench-background-jobs-plan.md``.

F1: só as tools síncronas (foreground). ``neo_bash_background`` + ``job_*`` entram
na F2 junto com o JobManager.
"""

from shared import ToolParameter, ToolSchema

WORKBENCH_TOOLS: list[ToolSchema] = [
    ToolSchema(
        name="neo_bash",
        description=(
            "Executa um comando de shell no SEU PRÓPRIO ambiente de execução (o "
            "sandbox do Neo — Linux, isolado, com internet e /workspace "
            "persistente). Use quando não existe uma tool específica e você precisa "
            "computar, processar dados, rodar scripts ou instalar pacotes para "
            "resolver a tarefa. NÃO é a máquina do usuário (para isso use "
            "run_command). O comando só é interrompido se ficar PARADO (sem CPU, "
            "disco nem saída); processamento pesado que está andando pode rodar até "
            "15 min aqui. Acima disso, use neo_bash_background. Saída grande (mais de "
            "60 KB: JSON de API, log, CSV) é guardada INTEIRA e você recebe a forma ou uma "
            "prévia + um nome em 'output': consulte com output_query, nunca repetindo o comando. "
            "Para EXPLORAR um arquivo grande do workspace (JSON, CSV, log que você baixou com "
            "curl -o ou gerou), use output_query, não python/head/cat aqui."
        ),
        module="workbench",
        execution="server-side",
        # Hard wall for a foreground call (the global executor kills execute() at
        # this). It must outlive the sandbox's own ceiling (WorkbenchExecutor's
        # _FOREGROUND_CEILING + 10s exec margin) so the sandbox's `timeout` fires
        # first (clean kill inside the container).
        timeout=960,
        parameters={
            "command": ToolParameter(
                type="string",
                description="Comando de shell completo (ex: 'python3 script.py', 'pip install pandas', 'curl -s URL | jq .')",
                required=True,
            ),
            "cwd": ToolParameter(
                type="string",
                description="Diretório de trabalho relativo a /workspace (padrão: raiz do workspace)",
                required=False,
            ),
            "timeout": ToolParameter(
                type="integer",
                description="Segundos SEM PROGRESSO tolerados antes de matar (padrão 90, entre 30 e 300). Não é prazo total: um comando que está trabalhando segue até 15 min",
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="neo_write_file",
        description=(
            "Escreve um arquivo no SEU workspace (/workspace, sandbox do Neo). Cria "
            "os diretórios pais automaticamente. Use para salvar scripts e projetos "
            "que você mesmo cria. É o SEU ambiente, não o do usuário."
        ),
        module="workbench",
        execution="server-side",
        timeout=30,
        parameters={
            "path": ToolParameter(
                type="string",
                description="Caminho do arquivo (relativo a /workspace ou absoluto sob /workspace)",
                required=True,
            ),
            "content": ToolParameter(
                type="string",
                description="Conteúdo completo do arquivo",
                required=True,
            ),
        },
    ),
    ToolSchema(
        name="neo_read_file",
        description=(
            "Lê um arquivo do SEU workspace (/workspace, sandbox do Neo). Use para "
            "reler scripts/resultados que você criou. Não acessa a máquina do usuário."
        ),
        module="workbench",
        execution="server-side",
        timeout=30,
        parameters={
            "path": ToolParameter(
                type="string",
                description="Caminho do arquivo (relativo a /workspace ou absoluto sob /workspace)",
                required=True,
            ),
        },
    ),
    ToolSchema(
        name="output_query",
        description=(
            "Consulta direta a uma saída guardada (o 'output' que veio num resultado grande "
            "do neo_bash) ou a um arquivo do SEU workspace (ex.: o JSON que você baixou com "
            "curl -o). É o jeito de explorar dado grande: uma chamada, sem neo_bash nem python: "
            "'jq' para JSON (ex.: '.history[-1]', '[.changes[] | .text]', "
            "'[.items[] | select(.nome | test(\"x\"; \"i\"))]'), 'grep' para achar linhas "
            "(regex, sem diferenciar maiúsculas) ou 'lines' para um trecho ('120-180'). Sem "
            "nenhum dos três, devolve a forma/prévia de novo. Resultado grande também volta "
            "guardado, com a forma. Para referências saida-servidor:, a saída é lida em "
            "linhas (cada campo de texto nas suas linhas reais); use lines, grep ou offset. "
            "Ali o grep devolve cada linha que casa, com o número, como no sandbox, mas é "
            "texto literal, com vários termos separados por | (ex.: 'preço|R$|parcel'). "
            "Para o contexto de um achado, peça lines em volta do número; para mais achados, "
            "o next_offset. Essas referências não aceitam jq."
        ),
        module="workbench",
        execution="server-side",
        timeout=90,
        parameters={
            "output": ToolParameter(
                type="string",
                description="O nome que veio em 'output' (ex.: '20261125-182440-a1b2c3.json') ou um caminho sob /workspace",
                required=True,
            ),
            "jq": ToolParameter(type="string", description="Filtro jq (para JSON)", required=False),
            "grep": ToolParameter(type="string", description="Regex para achar linhas (texto, log, CSV)", required=False),
            "lines": ToolParameter(type="string", description="Trecho de linhas, ex.: '120-180'", required=False),
            "offset": ToolParameter(type="integer", description="next_offset de uma saída privada do servidor", required=False),
        },
    ),
    ToolSchema(
        name="neo_list_files",
        description=(
            "Lista arquivos e diretórios do SEU workspace (/workspace, sandbox do "
            "Neo). Use para ver o que você já criou antes e reaproveitar."
        ),
        module="workbench",
        execution="server-side",
        timeout=30,
        parameters={
            "path": ToolParameter(
                type="string",
                description="Diretório a listar (relativo a /workspace; padrão: raiz)",
                required=False,
            ),
        },
    ),
]
