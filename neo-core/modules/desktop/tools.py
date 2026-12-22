"""Desktop module tools - definições das tools do neo-desktop.

``list_directory``, ``read_file``, ``write_file``, ``create_directory``,
``delete_path``, ``search_files`` e ``get_system_info`` foram REMOVIDAS deste
catálogo (2026-07-24): estavam registradas — inclusive com descrição "USE
SEMPRE esta ferramenta em vez de run_command" — mas nunca tiveram NENHUMA
implementação no neo-desktop-tauri (nem Rust nem React; só apareciam como
rótulo cosmético no PlanTracker). Toda vez que o classificador escolhia
qualquer uma delas, o ToolRequest saía pro cliente e nunca voltava —
resultado: 300s de timeout garantido, e isso vinha se repetindo em sessões
reais (2afe5753: "relatório de finanças... na minha área de trabalho" →
list_directory → travou). Até serem implementadas de verdade (mesmo padrão de
``save_generated_file``: interceptar em ai_agent.rs, executar, devolver
ToolResult), NÃO devem voltar pro catálogo — `run_command` já cobre listar
(`ls`), ler (`cat`), escrever (`echo >`/`tee`), criar diretório (`mkdir`) e
apagar (`rm`) de ponta a ponta, comprovadamente.
"""

from shared import ToolParameter, ToolSchema

# Tools disponíveis para o neo-desktop
DESKTOP_TOOLS: list[ToolSchema] = [
    ToolSchema(
        name="run_command",
        description=(
            "Executa qualquer comando shell no terminal do usuário. "
            "Use esta ferramenta sempre que precisar: rodar scripts, instalar pacotes, "
            "verificar processos (ps, top), espaço em disco (df -h, du), "
            "variáveis de ambiente (env), versões de software (python --version, node -v), "
            "gerenciar serviços, compilar código, mover/copiar arquivos via shell, "
            "ou qualquer outra operação que requeira o terminal do usuário. "
            "O terminal está SEMPRE disponível: você chama, o usuário aprova, e a saída "
            "REAL volta pra você responder. Nunca diga que não tem acesso ao terminal e "
            "nunca peça pro usuário rodar o comando e colar a saída — rode você."
        ),
        # O classificador só precisa saber QUANDO cair aqui; o "como usar" (e o
        # "nunca diga que não tem terminal", que é regra de comportamento do
        # cérebro) continua na description, que vai como schema da função.
        router_summary="Executa um comando shell no terminal do usuário.",
        module="desktop",
        execution="client-side",
        parameters={
            "command": ToolParameter(
                type="string",
                description="Comando shell completo a executar (ex: 'ls -la ~/Downloads', 'df -h', 'python --version')",
                required=True,
            ),
            "working_dir": ToolParameter(
                type="string",
                description="Diretório de trabalho (padrão: home do usuário)",
                required=False,
            ),
            "timeout": ToolParameter(
                type="integer",
                description="Timeout em segundos (padrão: 30)",
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="save_generated_file",
        description=(
            "Baixa um arquivo que o Neo já gerou/catalogou (via file_save no sandbox) e "
            "salva DIRETO num local do disco do usuário. USE SEMPRE esta ferramenta — nunca "
            "run_command/cp/mv/curl — quando o usuário pedir pra 'colocar', 'salvar' ou "
            "'baixar' localmente um arquivo que o Neo criou: o cliente (não o modelo) resolve "
            "a URL certa do catálogo e escreve o arquivo; um comando shell nunca alcança o "
            "arquivo (ele existe só no sandbox remoto, não no disco do usuário, e nenhum "
            "caminho ou domínio inventado por você vai funcionar). NUNCA sobrescreve às cegas: "
            "se já existir um arquivo no destino, ela NÃO grava e devolve os dados do arquivo "
            "existente (nome, tamanho, data) com status='conflict' — aí VOCÊ decide (só quando "
            "for obviamente seguro, ex.: o arquivo que você acabou de gerar nesta conversa) ou "
            "PERGUNTA ao usuário citando nome/tamanho/data antes de reenviar com overwrite=true. "
            "NÃO serve pra gravar a versão EDITADA de um arquivo: editar a cópia no /workspace "
            "não muda file_id nenhum, e o id antigo entrega a versão VELHA — pra isso é "
            "`write_file` com `source_path`."
        ),
        # A regra "sem file_id no histórico não é CLIENT_TOOL" e o mapa de
        # `destination` já estão no prompt do classificador; a política de
        # colisão/overwrite é do cérebro e fica só na description.
        router_summary=(
            "Entrega no disco do usuário um arquivo que o cérebro já publicou "
            "no catálogo (exige um file_id real do histórico)."
        ),
        module="desktop",
        execution="client-side",
        parameters={
            "file_id": ToolParameter(
                type="string",
                description="O file_id devolvido pela tool file_save do sandbox",
                required=True,
            ),
            "file_name": ToolParameter(
                type="string",
                description="Nome do arquivo (com extensão) a salvar",
                required=True,
            ),
            "destination": ToolParameter(
                type="string",
                description=(
                    "Onde salvar. Atalhos conhecidos: 'desktop' (área de trabalho — padrão "
                    "quando o usuário não especifica), 'downloads', 'documents', 'home'. Pasta "
                    "DENTRO de um deles: 'atalho/subpasta' (\"pasta relatorios da área de "
                    "trabalho\" → 'desktop/relatorios'). Caminho literal (ex: '~/Projetos/financas') "
                    "só quando ele citar o caminho."
                ),
                required=False,
            ),
            "overwrite": ToolParameter(
                type="boolean",
                description=(
                    "Só passe true DEPOIS de um status='conflict' (arquivo já existia) e você "
                    "ter certeza ou o usuário ter confirmado a sobrescrita. Padrão false: na "
                    "primeira tentativa NUNCA mande true — deixe a ferramenta detectar colisão."
                ),
                required=False,
            ),
        },
    ),
    # ── Pull: o núcleo cognitivo PEDE um arquivo do disco do usuário ──
    # (docs/... plano "arquivos sob iniciativa do cérebro"). Client-actuating:
    # NÃO roda in-process — o loop cognitivo levanta ClientActuationRequested e o
    # desktop executa (abre o picker OU sobe o caminho citado), devolvendo o
    # file_id do File Store. Gated por neo_file_actuation_enabled em read_tools.
    ToolSchema(
        name="request_user_file",
        description=(
            "Pede ao usuário um arquivo do computador DELE e o traz pro SEU catálogo "
            "(File Store) — use quando você precisa de um arquivo que só existe na máquina "
            "dele (uma planilha, um PDF, um script) e ele NÃO anexou. Depois que chegar, você "
            "recebe um file_id e lê por fatia (file_read) ou materializa no sandbox (file_stage) "
            "pra processar. NÃO é pra arquivos que o usuário já anexou (esses já estão no "
            "catálogo) nem pra arquivos que VOCÊ gerou (esses saem por file_save/download). "
            "Prefira mode='pick' (o usuário escolhe na hora, seguro). Só use mode='path' se o "
            "usuário citou LITERALMENTE um caminho nesta conversa — NUNCA invente um caminho a "
            "partir do nome do arquivo."
        ),
        module="desktop",
        execution="client-side",
        parameters={
            "mode": ToolParameter(
                type="string",
                description=(
                    "'pick' (padrão): abre o seletor de arquivos nativo pro usuário escolher. "
                    "'path': sobe um caminho EXATO que o usuário citou nesta conversa."
                ),
                required=False,
                enum=["pick", "path"],
            ),
            "path": ToolParameter(
                type="string",
                description=(
                    "Só com mode='path': o caminho literal que o usuário citou (ex: "
                    "'~/Desktop/vendas.csv'). Nunca invente — se não foi citado, use mode='pick'."
                ),
                required=False,
            ),
            "reason": ToolParameter(
                type="string",
                description="Frase curta dita ao usuário sobre por que você precisa do arquivo.",
                required=False,
            ),
            "stage": ToolParameter(
                type="boolean",
                description=(
                    "true quando você vai MANIPULAR o arquivo (rodar script, processar) — assim "
                    "ele já é materializado no seu /workspace e você recebe o caminho pronto pro "
                    "neo_bash. false (padrão) quando só vai LER o conteúdo (file_read)."
                ),
                required=False,
            ),
        },
    ),
    # ── Escrita direta no disco do usuário, sem shell ──
    # Existiu no catálogo até 2026-08-02 e foi REMOVIDA por ser schema sem
    # executor: o ToolRequest saía e nunca voltava, travando o turno pelos 300s
    # do timeout do cliente (sessão 2afe5753). Voltou em 2026-08-30 COM o
    # handler em ai_agent.rs (`write_text_file` em commands/mod.rs) — a ordem
    # que o teste do catálogo exige.
    ToolSchema(
        name="write_file",
        description=(
            "Escreve conteúdo de texto num arquivo no computador DO USUÁRIO, em uma "
            "chamada. USE ESTA em vez de `run_command` com `cat <<EOF`/`echo >` sempre "
            "que for gravar texto que você mesmo escreveu: pelo shell o conteúdo vira "
            "heredoc, e aspas, crase, cifrão ou a palavra EOF dentro do texto corrompem "
            "o arquivo sem erro nenhum. Serve pra criar script, anotação, .env, config, "
            "csv, markdown. NÃO serve pra entregar arquivo que você gerou no seu sandbox "
            "e já publicou no catálogo — esse é o `save_generated_file` (que carrega os "
            "bytes originais, inclusive binário). Nunca sobrescreve às cegas: se o "
            "arquivo já existir com mode='write', devolve status='conflict' com os dados "
            "do que está lá pra você decidir ou perguntar. "
            "Pra ALTERAR um arquivo que já existe prefira `edit_user_file` (troca só os "
            "trechos, com conferência de versão). Sem ela: `request_user_file` "
            "(mode='path', stage=true) → altere a cópia no /workspace → esta tool com "
            "`source_path` e overwrite=true."
        ),
        module="desktop",
        execution="client-side",
        parameters={
            "path": ToolParameter(
                type="string",
                description=(
                    "Caminho ABSOLUTO, começando com '~/' (ex: '~/Projetos/notas.md') ou com "
                    "um atalho de pasta: 'desktop/', 'downloads/', 'documents/' (\"notas.md na "
                    "pasta X da área de trabalho\" → 'desktop/X/notas.md'). Outro caminho "
                    "relativo é recusado — o diretório de trabalho do app não é o do usuário. "
                    "Só escreva onde o usuário pediu; não invente pasta."
                ),
                required=True,
            ),
            # Não é obrigatório porque `source_path` é a outra forma de dizer o
            # texto — e a certa pra arquivo editado no sandbox (sessão 30b1e484).
            "content": ToolParameter(
                type="string",
                description=(
                    "O texto a gravar, exatamente como deve ficar no arquivo. Passe ESTE "
                    "ou `source_path`, nunca os dois."
                ),
                required=False,
            ),
            "source_path": ToolParameter(
                type="string",
                description=(
                    "Caminho de um arquivo de TEXTO no SEU /workspace cujo conteúdo vai ser "
                    "gravado no disco do usuário (em vez de `content`). É o jeito certo de "
                    "devolver um arquivo que você editou no sandbox: o texto vai inteiro, "
                    "sem você precisar reescrevê-lo na chamada."
                ),
                required=False,
            ),
            "mode": ToolParameter(
                type="string",
                description=(
                    "'write' (padrão) substitui o arquivo; 'append' acrescenta ao fim. "
                    "'append' nunca dá conflito — acrescentar não destrói o que existe."
                ),
                required=False,
                enum=["write", "append"],
            ),
            "overwrite": ToolParameter(
                type="boolean",
                description=(
                    "true quando o pedido é EDITAR/ATUALIZAR/SUBSTITUIR este arquivo e você "
                    "leu a versão atual dele nesta conversa (request_user_file), ou depois de "
                    "um status='conflict' com certeza de que é seguro. Arquivo novo, ou sem ter "
                    "lido o que está lá: deixe false — se existir, volta status='conflict'. "
                    "Sem essa leitura o true é ignorado."
                ),
                required=False,
            ),
            "expected_sha256": ToolParameter(
                type="string",
                description=(
                    "sha256 da versão atual (vem do read_user_file). Com ele o arquivo "
                    "existente é substituído só se ainda for essa versão — dispensa overwrite."
                ),
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="buscar_arquivos",
        description=(
            "Procura arquivos, pastas ou apps no computador DO USUÁRIO, por nome, tipo "
            "ou texto de documentos. Use para localizar um caminho antes de ler ou editar "
            "e para responder a pedidos de busca no Mac. Use significado quando a pessoa "
            "descrever o assunto e valor quando houver uma quantia. "
            "Para imagens por assunto, informe tipo imagem e preserve o assunto em significado. "
            "A pasta vai em pasta. O Neo consulta o Argus antes da análise visual, "
            "salvo quando a pessoa pede para examinar as imagens. "
            "Uma listagem só por tipo não comprova o assunto de uma imagem. "
            "Informe ao menos nome, conteúdo, significado, valor ou tipo. "
            "Uma busca parcial pode ter outros resultados."
        ),
        module="desktop",
        execution="client-side",
        parameters={
            "fontes": ToolParameter(
                type="array",
                items={"type": "string"},
                description=(
                    "Use somente seletores que a pessoa indicou no pedido atual: local, "
                    "drive-local:ID ou drive-hospedado:ID. Os seletores hospedados aparecem em Integrações no Neo Panel."
                ),
            ),
            "nome": ToolParameter(
                type="string",
                description="Palavras do nome do arquivo quando conhecidas. Pistas sobre o assunto vão em significado.",
            ),
            "conteudo": ToolParameter(type="string", description="Texto para encontrar no documento ou código."),
            "conteudo_exato": ToolParameter(
                type="boolean",
                description=(
                    "Use true somente quando a pessoa pedir comparação literal, com a mesma caixa e acentos. "
                    "Com tipo pdf ou documento, busca texto extraível e retorna a posição no arquivo."
                ),
            ),
            "valor": ToolParameter(
                type="string",
                description=(
                    "Quantia monetária. Use dígitos sem separador de milhar e vírgula para centavos, "
                    "por exemplo '3250,40'. Se o pedido só deu '3250 e pouco', envie '3250' "
                    "sem inventar centavos. Combine com significado para preservar nome de empresa, "
                    "pessoa e tipo documental. Use conteudo para códigos e outros textos literais."
                ),
            ),
            "sem_indice": ToolParameter(
                type="boolean",
                description=(
                    "O Desktop com Argus pesquisa direto no disco. Campo de compatibilidade com clientes "
                    "anteriores. Deixe ausente em pedidos comuns."
                ),
            ),
            "significado": ToolParameter(
                type="string",
                description=(
                    "Assunto do arquivo, sem incluir pasta, tipo ou instruções de busca. "
                    "Para encontrar uma imagem de gato na Mesa, use significado gato. "
                    "Pode acompanhar valor ou conteúdo literal."
                ),
            ),
            "rotulos_visuais": ToolParameter(
                type="array",
                items={"type": "string"},
                description=(
                    "Com tipo imagem e significado, até três nomes em inglês no singular "
                    "do que precisa aparecer na imagem, como cat. Para buscar texto escrito "
                    "na imagem, use conteudo."
                ),
            ),
            "variantes": ToolParameter(
                type="array",
                items={"type": "string"},
                description=(
                    "Com imagem e um assunto de uma palavra, deixe ausente para consultar o nome diretamente. "
                    "Com significado, proponha uma expressão em português com 2 a 4 palavras "
                    "distintivas que costumam aparecer juntas no documento. Faça a segunda "
                    "menos restritiva ou use um sinônimo. Exemplo: 'dinheiro que gastei quando "
                    "trabalhei em outra cidade' → ['reembolso de despesas', 'ressarcimento de viagem']. "
                    "Preserve entidades específicas em cada expressão. Se houver tipo documental, "
                    "inclua sua grafia ou sigla mais distintiva na primeira variante "
                    "(por exemplo, 'Empresa Exemplo NFS-e' para nota fiscal de serviço). "
                    "Quando usar valor, deixe a quantia fora das variantes e de conteudo. "
                    "Mantenha extensão, pasta e data nos próprios filtros."
                ),
            ),
            "tipo": ToolParameter(
                type="string",
                description=(
                    "Use tipo quando o pedido identificar o tipo de item. Markdown e texto comum "
                    "são documentos. Use pdf para buscar só PDFs."
                ),
                enum=["pdf", "planilha", "documento", "imagem", "video", "audio", "app", "pasta", "codigo"],
            ),
            "pasta": ToolParameter(type="string", description="Restringe a busca a uma pasta absoluta ou ~/pasta."),
            "recursivo": ToolParameter(
                type="boolean",
                description="false = só os arquivos diretamente na pasta. Omitido = inclui as subpastas.",
            ),
            "modificado_desde": ToolParameter(type="string", description="Data ISO YYYY-MM-DD ou instante RFC 3339."),
            "limite": ToolParameter(type="integer", description="Máximo de resultados exibidos (padrão 20, teto 100)."),
        },
    ),
    # ── Texto do disco do usuário lido/alterado direto pelo desktop ──
    # services/file_ops.rs no neo-desktop-tauri. Só são oferecidas quando o cliente
    # anuncia que as executa (`client_tools` no metadata) — ver
    # `_gate_local_file_tools` em ai_service.py.
    ToolSchema(
        name="read_user_file",
        description=(
            "Lê um arquivo de TEXTO do computador DO USUÁRIO direto do disco dele (código, "
            "markdown, csv, config, log) e devolve o conteúdo, o total de linhas e o "
            "`sha256` da versão lida. Nada sobe pro catálogo nem pro sandbox. Use pra "
            "analisar um arquivo dele e SEMPRE antes de alterar. Arquivo grande vem em "
            "partes: continue com `offset`. Binário (PDF, planilha, imagem) não serve — "
            "pra esses é request_user_file. Caminho só o que o usuário citou ou que "
            "apareceu numa saída real; nunca invente."
        ),
        module="desktop",
        execution="client-side",
        parameters={
            "path": ToolParameter(
                type="string",
                description="Caminho absoluto ou começando com '~/'.",
                required=True,
            ),
            "offset": ToolParameter(
                type="integer",
                description="Primeira linha a ler (1 = início). Use o next_offset da leitura anterior.",
                required=False,
            ),
            "limit": ToolParameter(
                type="integer",
                description="Quantas linhas (padrão 400).",
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="edit_user_file",
        description=(
            "Altera um arquivo de TEXTO do computador DO USUÁRIO trocando trechos exatos — "
            "sem reescrever o resto. Antes, leia com read_user_file e passe o `sha256` que "
            "veio em `expected_sha256` (se o arquivo mudou desde a leitura, nada é gravado). "
            "Cada `old_string` precisa aparecer UMA vez, copiado exatamente como veio na "
            "leitura (espaços e indentação inclusos) — inclua uma linha de contexto pra "
            "ficar único. Vários trechos numa chamada só. O desktop grava com backup e "
            "mostra o diff ao usuário com Desfazer; fora de Desktop/Documentos/Downloads "
            "ele pede aprovação. Pra criar arquivo novo é write_file."
        ),
        module="desktop",
        execution="client-side",
        parameters={
            "path": ToolParameter(
                type="string",
                description="O mesmo caminho da leitura.",
                required=True,
            ),
            "expected_sha256": ToolParameter(
                type="string",
                description="O sha256 que veio do read_user_file.",
                required=True,
            ),
            "edits": ToolParameter(
                type="array",
                description=(
                    "Trechos a trocar, aplicados em ordem: "
                    "[{\"old_string\": \"texto exato atual\", \"new_string\": \"texto novo\"}]. "
                    "replace_all=true troca todas as ocorrências."
                ),
                required=True,
                items={
                    "type": "object",
                    "properties": {
                        "old_string": {"type": "string"},
                        "new_string": {"type": "string"},
                        "replace_all": {"type": "boolean"},
                    },
                    "required": ["old_string", "new_string"],
                },
            ),
        },
    ),
    ToolSchema(
        name="delegate_file_edit",
        description=(
            "Manda o opencode (instalado no computador do usuário) editar um arquivo de "
            "TEXTO dele. Você ORQUESTRA: escreva a instrução COMPLETA e autocontida — o "
            "opencode não vê esta conversa, então inclua o que mudar, o tom e os dados que "
            "o usuário deu. Ele trabalha numa cópia; o desktop aplica o resultado com "
            "backup e mostra o diff ao usuário com Desfazer. Quando voltar, CONFIRA o diff "
            "contra o pedido; se faltou algo, chame de novo só com a correção passando o "
            "`session_id` que veio. Pra só ler o arquivo use read_user_file."
        ),
        module="desktop",
        execution="client-side",
        parameters={
            "path": ToolParameter(
                type="string",
                description="Caminho absoluto ou começando com '~/'.",
                required=True,
            ),
            "instruction": ToolParameter(
                type="string",
                description="O que mudar, completo e autocontido.",
                required=True,
            ),
            "session_id": ToolParameter(
                type="string",
                description="Pra continuar a mesma sessão do opencode numa correção.",
                required=False,
            ),
            "expected_sha256": ToolParameter(
                type="string",
                description="sha256 da leitura, se você leu antes (garante que é a mesma versão).",
                required=False,
            ),
        },
    ),
    # Player de notícias no notch do Mac (docs/noticias-plan.md §15.7–15.8). O
    # desktop baixa as faixas que o SERVIDOR escolhe (GET /api/v1/noticias/faixas)
    # e devolve o estado do player — o modelo nunca vê URL nem file_id, só escolhe
    # a ação e o número da faixa (que ele tira da lista que o estado devolve).
    # Só vai à mesa se o desktop anunciar em `client_tools` (_gate_local_file_tools).
    ToolSchema(
        name="player_noticias",
        description=(
            "Controla o player do resumo de notícias no notch do Mac do usuário (uma faixa "
            "por notícia). `tocar` carrega o resumo guardado mais novo (com `categorias`, só "
            "as dessas categorias); `categoria` troca a lista para as categorias pedidas. Nos "
            "dois, o player PULA o que ele já ouviu e, se a faixa atual for das categorias "
            "pedidas, CONTINUA nela; só com `incluir_ouvidas=true` (ele pediu 'do começo', "
            "'repete tudo') a lista volta inteira. O player é uma FILA: `faixa` toca a faixa N "
            "AGORA (mesmo já ouvida) e, quando ela termina, a fila continua de onde parou — a "
            "interrompida volta para a frente da fila. `proxima` dispensa a atual; `anterior` "
            "volta; `enfileirar` põe as `faixas` dadas como próximas (`onde=\"proxima\"`) ou no "
            "fim (`onde=\"fim\"`); `tirar` tira `faixas` da fila; `pausar`, `continuar`, `parar` "
            "fazem o óbvio; `estado` só diz o que está tocando. Toda chamada devolve o estado: "
            "catálogo numerado de títulos + o que vem a seguir. Para escolher uma faixa pelo "
            "assunto, use os números do catálogo (chame `estado` se ainda não o tem). Nunca "
            "diga que pausou/pulou sem chamar esta tool."
        ),
        module="desktop",
        execution="client-side",
        parameters={
            "acao": ToolParameter(
                type="string",
                description="O que fazer no player.",
                enum=["tocar", "pausar", "continuar", "proxima", "anterior", "faixa",
                      "categoria", "estado", "parar", "enfileirar", "tirar"],
                required=True,
            ),
            "faixa": ToolParameter(
                type="integer",
                description="Com acao=faixa: o número da faixa na lista do estado (1 = a primeira).",
                required=False,
            ),
            "faixas": ToolParameter(
                type="array",
                description="Com acao=enfileirar ou tirar: números do catálogo, na ordem desejada.",
                items={"type": "integer"},
                required=False,
            ),
            "onde": ToolParameter(
                type="string",
                description="Com acao=enfileirar: 'proxima' (padrão) ou 'fim' da fila.",
                enum=["proxima", "fim"],
                required=False,
            ),
            "incluir_ouvidas": ToolParameter(
                type="boolean",
                description=(
                    "Com acao=tocar ou categoria: true SÓ quando ele pedir para ouvir de novo o "
                    "que já tocou ('do começo', 'repete tudo'). Padrão: pula as já ouvidas."
                ),
                required=False,
            ),
            "categorias": ToolParameter(
                type="array",
                description="Com acao=tocar ou categoria: só estas categorias.",
                items={"type": "string", "enum": ["tecnologia", "ia", "politica"]},
                required=False,
            ),
        },
    ),
    # Playlist que a EXTENSÃO do navegador toca sozinha (docs/musica-playlist-ext-plan.md).
    # O modelo escolhe a ação e o NOME da playlist; a lista de vídeos sai do cadastro
    # por código (core/skills/music/playlist_ext.py) e a extensão emenda as faixas sem
    # passar pelo servidor. Só vai à mesa se o desktop anunciar em `client_tools`
    # (ele só anuncia com a extensão conectada).
    ToolSchema(
        name="playlist_youtube",
        description=(
            "Toca e controla a playlist do usuário no YouTube, numa guia do navegador que a "
            "extensão do Neo dirige sozinha: terminou a faixa, ela toca a próxima, sem você. "
            "`tocar` com `playlist` (o nome salvo) monta a lista inteira a partir do cadastro "
            "— não liste músicas, não monte fila, não use event_subscribe; com `musicas` "
            "(links ou 'artista - título') toca só essas. `adicionar` põe `musicas` no fim ou "
            "como `onde='proxima'` (ou acrescenta outra `playlist` inteira). `proxima`, "
            "`anterior`, `pausar`, `continuar` fazem o óbvio; `faixa` toca a `posicao` N; "
            "`tirar` remove a `posicao` N; `mover` leva `posicao` para `para`; `repetir` com "
            "`modo` nao/tudo/uma; `limpar` esvazia; `estado` diz o que toca e a lista "
            "numerada. Posições começam em 1 e são as da lista que o estado devolve. Toda "
            "chamada devolve o estado real da playlist. Nunca diga que tocou/pulou/pausou "
            "sem chamar esta tool."
        ),
        module="desktop",
        execution="client-side",
        parameters={
            "acao": ToolParameter(
                type="string",
                description="O que fazer na playlist.",
                enum=["tocar", "adicionar", "proxima", "anterior", "pausar", "continuar",
                      "faixa", "tirar", "mover", "repetir", "limpar", "estado"],
                required=True,
            ),
            "playlist": ToolParameter(
                type="string",
                description="Com acao=tocar (ou adicionar): o nome da playlist salva, como ele disse.",
                required=False,
            ),
            "musicas": ToolParameter(
                type="array",
                description=(
                    "Com acao=tocar ou adicionar: músicas avulsas — link do YouTube ou "
                    "'artista - título' (o sistema busca o vídeo)."
                ),
                items={"type": "string"},
                required=False,
            ),
            "posicao": ToolParameter(
                type="integer",
                description=(
                    "Com faixa/tirar/mover: a posição na lista do estado (1 = a primeira). "
                    "Com tocar: começar desta posição."
                ),
                required=False,
            ),
            "para": ToolParameter(
                type="integer",
                description="Com acao=mover: a posição nova.",
                required=False,
            ),
            "onde": ToolParameter(
                type="string",
                description="Com acao=adicionar: 'proxima' (logo depois da atual) ou 'fim' (padrão).",
                enum=["proxima", "fim"],
                required=False,
            ),
            "modo": ToolParameter(
                type="string",
                description="Com acao=repetir (ou tocar): 'nao', 'tudo' ou 'uma' (repete a atual).",
                enum=["nao", "tudo", "uma"],
                required=False,
            ),
            "parar": ToolParameter(
                type="boolean",
                description="Com acao=limpar: true para parar a música atual na hora (padrão: ela termina).",
                required=False,
            ),
        },
    ),
]

# Tools "client-actuating" que o núcleo cognitivo aciona no meio do turno: elas
# NÃO executam no processo do core — o loop cognitivo levanta
# ClientActuationRequested e o resultado volta pelo round-trip
# tool_request/tool_result (mesmo trilho de save_generated_file/execute_command).
FILE_ACTUATION_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "request_user_file", "save_generated_file", "write_file",
        "read_user_file", "edit_user_file", "delegate_file_edit", "buscar_arquivos",
    }
)

# Shell no MESMO trilho client-actuating (gated por neo_brain_shell_enabled): o
# núcleo cognitivo chama `run_command`, o loop levanta ClientActuationRequested e
# _emit_client_actuation emite um `command_request` (a MESMA aprovação do fluxo
# CLIENT_TOOL do classificador). O resultado volta como `execute_command` e o turno
# cognitivo é retomado com a saída real em mãos.
SHELL_ACTUATION_TOOL_NAMES: frozenset[str] = frozenset({"run_command"})

# Player de notícias no notch (docs/noticias-plan.md §15.8): mesmo trilho
# client-actuating; o resultado (estado do player) volta ao turno cognitivo.
PLAYER_ACTUATION_TOOL_NAMES: frozenset[str] = frozenset({"player_noticias"})

# Playlist da extensão do navegador (docs/musica-playlist-ext-plan.md): mesmo trilho;
# o estado da playlist volta ao turno cognitivo.
PLAYLIST_ACTUATION_TOOL_NAMES: frozenset[str] = frozenset({"playlist_youtube"})

#: Ações que o desktop executa (services/noticias_player.rs).
PLAYER_ACOES: frozenset[str] = frozenset(
    {"tocar", "pausar", "continuar", "proxima", "anterior", "faixa", "categoria", "estado", "parar",
     "enfileirar", "tirar"}
)

# Media actuation tools (open_url / launch_uri / media_command) are intentionally
# NOT in DESKTOP_TOOLS: they must never be agent-selectable, or the LLM picks
# launch_uri and INVENTS a spotify: URI (→ "música não encontrada"). They are
# dispatched ONLY by _handle_music after a real Spotify/YouTube search, executed by
# name on the desktop (neo-desktop-tauri: is_media_tool) and confirmed by name in
# process_tool_result (_MUSIC_ACTUATION_TOOLS). See neo-music-feature.
