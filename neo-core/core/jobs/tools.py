"""Tools de jobs em background — oferecidas inline ao núcleo cognitivo.

``neo_bash_background`` enfileira um comando no sandbox e volta na hora com um
``job_id`` (não bloqueia a conversa); quando terminar, o Neo avisa sozinho. As
``job_*`` consultam/controlam esses jobs. Prefixos ``neo_``/``job_`` mantêm tudo
fora do roteamento direto (só o cognitivo aciona). Ver
``docs/workbench-background-jobs-plan.md``.
"""

from shared import ToolParameter, ToolSchema

JOB_TOOLS: list[ToolSchema] = [
    ToolSchema(
        name="neo_bash_background",
        description=(
            "Roda um comando no SEU sandbox EM SEGUNDO PLANO e devolve um job_id na "
            "hora, sem travar a conversa. Use para trabalho DEMORADO (baixar/processar "
            "arquivos grandes, treinar/converter algo, esperar um tempo) — você é "
            "avisado automaticamente quando terminar e aí responde ao usuário. Diga ao "
            "usuário que vai avisar quando concluir. NÃO fique esperando com neo_bash. "
            "Se a tarefa tem um passo DEPOIS (montar, formatar, entregar), descreva-o em "
            "`then`: ao fim do job você continua sozinho e termina a entrega."
        ),
        module="jobs",
        execution="server-side",
        timeout=30,
        parameters={
            "command": ToolParameter(
                type="string",
                description="Comando de shell a rodar em background no sandbox do Neo",
                required=True,
            ),
            "title": ToolParameter(
                type="string",
                description="Título curto do job para o usuário (ex: 'Converter CSV', 'Baixar dataset')",
                required=True,
            ),
            "cwd": ToolParameter(
                type="string",
                description="Diretório de trabalho relativo a /workspace (opcional)",
                required=False,
            ),
            "timeout": ToolParameter(
                type="integer",
                description="Timeout do job em segundos (opcional; padrão 1800 = 30min)",
                required=False,
            ),
            "then": ToolParameter(
                type="string",
                description=(
                    "Opcional: o que VOCÊ vai fazer quando o job terminar com sucesso, "
                    "escrito como ordem completa (ex.: 'leia /workspace/ocr/x/transcricao.txt "
                    "e entregue ao usuário um .txt com remetente, horário e mensagem'). "
                    "Com isto você continua sozinho ao fim do job e entrega pronto — sem o "
                    "usuário precisar pedir de novo."
                ),
                required=False,
            ),
        },
    ),
    # Pesquisa na web pelo GPT Researcher (docs/pesquisa-web-implementacao-plan.md
    # §2.5). Sem o que o motor precisa, ela sai da paleta (core/pesquisa/escolha.py).
    ToolSchema(
        name="web_pesquisa",
        description=(
            "Pesquisa na web em SEGUNDO PLANO (~1 min): várias buscas, leitura das fontes e "
            "um relatório com os links. Use para COMPARAR opções ou fazer um RESUMO "
            "INFORMATIVO de um tema, mesmo sem a palavra 'pesquise' e mesmo que você saiba "
            "responder: o usuário recebe a resposta conferida, com fontes, e não a sua "
            "memória. Pedido de explicação CURTA ('em poucas linhas') sem pedir pesquisa "
            "nem fontes: responda de memória, salvo se depender de informação recente. "
            "Exemplos: 'Qual a vantagem de usar Kafka no lugar do RabbitMQ?', "
            "'Kafka ou RabbitMQ?', 'Quero um resumo da Primeira Revolução Industrial', 'Me "
            "explica X', 'pesquise a fundo Y'. NOTÍCIAS de um tema que não é categoria do resumo "
            "('energia solar hoje') ou quando ele diz 'pesquise': recorte='noticias' (até 5 "
            "itens datados de hoje, com link). O resumo das categorias que você acompanha, "
            "com áudio, é noticias_resumo. Para UM fato pontual ou um link (cotação, "
            "placar, versão, preço, 'ache a LETRA de uma música, o vídeo/MP3/ícone/imagem de…') use "
            "web_search + web_fetch NO MESMO TURNO, mesmo que ele diga 'pesquisa': o que ele "
            "quer de volta é o item, para usar em outra etapa (PDF, planilha), não um relatório. Volta na "
            "hora com um job_id: diga em uma frase que vai pesquisar e que traz o resultado "
            "quando terminar, e NÃO espere nem busque o mesmo tema por conta própria."
        ),
        module="jobs",
        execution="server-side",
        timeout=30,
        parameters={
            "tema": ToolParameter(
                type="string",
                description=(
                    "A pergunta a pesquisar, clara e auto-contida, SEM o escopo e sem a "
                    "forma de entrega (ex.: 'notícias de IA', não 'notícias de IA dos "
                    "nossos sites')."
                ),
                required=True,
            ),
            "instrucoes": ToolParameter(
                type="string",
                description=(
                    "Exigências do usuário COPIADAS do pedido: fontes que ele quer (ex.: "
                    "'fontes oficiais'), número mínimo de referências, ângulo, período, formato."
                ),
                required=False,
            ),
            "recorte": ToolParameter(
                type="string",
                description="'noticias' quando o pedido é sobre o que aconteceu agora/hoje; senão 'geral'.",
                enum=["geral", "noticias"],
                required=False,
            ),
            "escopo": ToolParameter(
                type="string",
                description=(
                    "'web' (padrão); 'fontes_cadastradas' quando ele pede SÓ dos sites que "
                    "você acompanha; 'fontes_e_web' para os dois."
                ),
                enum=["web", "fontes_cadastradas", "fontes_e_web"],
                required=False,
            ),
            "profundidade": ToolParameter(
                type="string",
                description=(
                    "'curta' (padrão, ~1 min, resposta direta), 'completa' (alguns minutos, "
                    "mais fontes) ou 'profunda' (pesquisa a fundo/relatório completo)."
                ),
                enum=["curta", "completa", "profunda"],
                required=False,
            ),
            "fontes": ToolParameter(
                type="string",
                description=(
                    "De onde as fontes precisam vir: 'oficiais' quando ele pede documentação/site "
                    "oficial ou fonte primária; 'academicas' para artigos e estudos científicos; "
                    "senão 'qualquer' (padrão)."
                ),
                enum=["qualquer", "oficiais", "academicas"],
                required=False,
            ),
            "min_fontes": ToolParameter(
                type="integer",
                description="Só quando o usuário exigir um número mínimo de fontes.",
                required=False,
            ),
        },
    ),
    # Leitura delegada de documentos (docs/deep-read-plan.md).
    ToolSchema(
        name="deep_read",
        description=(
            "LEITURA DELEGADA de documentos grandes ou de VÁRIOS documentos (PDF, DOCX, PPTX, "
            "planilha, TXT/MD/HTML) que já estão no seu sandbox. Subagentes leem CADA documento "
            "por inteiro, em paralelo, procurando exatamente o que você pedir; cada um vira "
            "`notas/<documento>.md` (análise + citações literais conferidas no texto, com página) "
            "e todos entram num `sintese.md` com quadro comparativo. Nada disso passa pelo seu "
            "contexto nem pelo seu caderno: você recebe só a pasta e o status. Use SEMPRE que a "
            "tarefa for analisar, comparar ou extrair algo de documentos longos (dezenas de "
            "páginas) ou de mais de dois arquivos — não `neo_read_file`/`cat`/`grep` no texto "
            "inteiro, que enche seu contexto, trunca e perde partes. Antes: liste a pasta de ORIGEM "
            "(a que o usuário citou) e garanta que TODOS os documentos dela estão no sandbox (sobem com "
            "request_user_file stage=true). Chame UMA vez, com todos, e avise o usuário que vai "
            "continuar sozinho ao terminar. Faltou algo numa leitura que já existe? Use `extend` — "
            "não abra outra. Leva de ~30 s a alguns minutos."
        ),
        module="jobs",
        execution="server-side",
        timeout=60,
        parameters={
            "files": ToolParameter(
                type="array",
                items={"type": "string"},
                description=(
                    "TODOS os documentos da tarefa: caminhos no seu sandbox "
                    "(ex.: '/workspace/files/Plano_X.pdf') ou file_ids do catálogo — o original, não "
                    ".txt extraído antes. Nunca caminho do disco do usuário (/Users/...): traga antes "
                    "com request_user_file. Com `extend`, só os documentos NOVOS."
                ),
                required=False,
            ),
            "questions": ToolParameter(
                type="array",
                items={"type": "string"},
                description=(
                    "O que procurar em CADA documento, um critério por item, específico "
                    "(ex.: 'propostas que aumentam a carga tributária: impostos novos, alíquotas "
                    "maiores, fim de isenções'). Uma por critério que o USUÁRIO pediu, com as palavras "
                    "dele — não troque por eixos genéricos. Viram as seções das notas. Até 12. Com "
                    "`extend`, só as perguntas NOVAS (as antigas são mantidas)."
                ),
                required=False,
            ),
            "goal": ToolParameter(
                type="string",
                description="Objetivo da análise em uma frase (ex.: 'comparar os relatórios anuais 2026'). Opcional com `extend`.",
                required=False,
            ),
            "title": ToolParameter(
                type="string",
                description="Título curto da leitura para o usuário (vira o nome da pasta). Opcional com `extend`.",
                required=False,
            ),
            "source_dir": ToolParameter(
                type="string",
                description=(
                    "A pasta do disco do USUÁRIO de onde os documentos vieram, quando ele citou uma "
                    "(ex.: '/Users/usuario/Documents/contratos'). A leitura é conferida contra a listagem "
                    "real dela — liste com run_command antes. 'nenhuma' se a pasta citada não é a origem."
                ),
                required=False,
            ),
            "excluded": ToolParameter(
                type="array",
                items={"type": "string"},
                description="Documentos da source_dir que o USUÁRIO mandou deixar de fora (nomes). Não use para esconder falta.",
                required=False,
            ),
            "extend": ToolParameter(
                type="string",
                description=(
                    "Para CORRIGIR ou AMPLIAR uma leitura que já existe ('faltou o X', 'inclui Y', "
                    "'analisa também Z'): o job_id ou a pasta /workspace/analises/... dela. Mesma pasta, "
                    "mesmas perguntas, só o novo é lido, e a conclusão já entregue é ATUALIZADA."
                ),
                required=False,
            ),
            "instructions": ToolParameter(
                type="string",
                description=(
                    "Opcional: critério de julgamento do usuário — o que conta e o que não conta "
                    "(ex.: 'promessa sem fonte de custeio conta como irrealista; diagnóstico não é proposta')."
                ),
                required=False,
            ),
            "then": ToolParameter(
                type="string",
                description=(
                    "O que VOCÊ faz quando a leitura terminar, como ordem completa (ex.: 'leia a "
                    "sintese.md desta leitura, escreva a conclusão comparativa em "
                    "/workspace/conclusao-planos-2026.md citando as páginas das notas e entregue com "
                    "file_save'). A pasta exata chega junto do resultado. Sem isto, o usuário só é "
                    "avisado e a conclusão espera ele pedir."
                ),
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="browser_task",
        description=(
            "Executa uma tarefa num BROWSER real (Chromium no servidor) EM SEGUNDO "
            "PLANO: navegar, buscar, clicar, preencher, ler páginas com JavaScript. "
            "Demora de 30s a minutos — você é avisado ao terminar; diga ao usuário "
            "que vai avisar. A sessão é PERSISTENTE: logins ficam salvos e a página "
            "onde a última tarefa parou continua aberta — para continuar algo ('agora "
            "ordena por preço'), mande a nova ordem e mencione no context o que já "
            "foi feito. Use para sites interativos; para pergunta pontual use "
            "web_search e para ler uma página estática use web_fetch. Este browser "
            "roda numa VPS: NÃO tem tela nem caixa de som, e o usuário não vê nem "
            "ouve NADA do que acontece nele. Se o resultado só existe se ele VIR ou "
            "OUVIR (tocar música/vídeo, deixar uma aba aberta na frente dele, mostrar "
            "algo acontecendo), ou se ele citou o navegador ou a MÁQUINA dele ('no meu "
            "navegador', 'no meu Chrome', 'no meu macbook', 'nesse pc'), a tarefa é "
            "impossível aqui — use browser_local_task."
        ),
        module="jobs",
        execution="server-side",
        timeout=30,
        parameters={
            "delivery_contract": ToolParameter(
                type="string", required=True,
                description=(
                    'Contrato de entrega em JSON, obrigatório em toda tarefa nova. Para buscas: '
                    '{"tipo":"ranqueada","quantidade":3,"unidade":"produto",'
                    '"criterio":{"campo":"preco","ordem":"asc","preco_tipo":"pix"},'
                    '"restricoes":["NVMe 1TB"],"onde":["loja.com.br"],'
                    '"campos":["nome","preco","link"],"fonte":"pagina_do_item"}. '
                    'Use preco_tipo pix quando o pedido exigir Pix, a_vista para à vista genérico. Tipos: ranqueada, coleta, acao (enviar/preencher/salvar formulário), arquivo (baixar um que a página oferece), '
                    'texto (gravar num .txt/.md o que foi lido: o código grava e entrega), resposta, livre. '
                    'Campos válidos: nome, preco, parcelado, vendedor, link, imagem, valor. '
                    'Para ação basta {"tipo":"acao"}; não preencha critério nem campos. '
                    'Use os domínios e restrições do pedido atual; não mantenha site abandonado.'
                ),
            ),
            "task": ToolParameter(
                type="string",
                description=(
                    "A tarefa em linguagem natural, clara e auto-contida (site, "
                    "objetivo, critérios). O subagente não vê a conversa — inclua "
                    "tudo que ele precisa."
                ),
                required=True,
            ),
            "title": ToolParameter(
                type="string",
                description="Título curto do job para o usuário (ex: 'Buscar voos FOR→GRU')",
                required=True,
            ),
            "context": ToolParameter(
                type="string",
                description=(
                    "Contexto de continuação (opcional): o que a tarefa anterior "
                    "desta sessão fez/deixou na tela, se o usuário está continuando "
                    "algo (ex: 'a busca de teclados até R$300 já está aberta')."
                ),
                required=False,
            ),
            "session": ToolParameter(
                type="string",
                description=(
                    "Nome da sessão de browser (opcional; default é a sessão "
                    "persistente do usuário). Para CONTINUAR uma tarefa anterior, "
                    "omita: a sessão persistente já tem o login e a página onde ela "
                    "parou. Não é o job_id. Outro nome só se o usuário pedir um "
                    "contexto separado com esse nome."
                ),
                required=False,
            ),
            "max_steps": ToolParameter(
                type="integer",
                description="Teto de passos do subagente (opcional; default 40).",
                required=False,
            ),
            "credentials": ToolParameter(
                type="string",
                description=(
                    "Rótulo(s) de credencial do COFRE que a tarefa vai precisar, "
                    "separados por vírgula (ex.: 'github-pessoal'). Use quando o site "
                    "exigir login ou um email: chame vault_list antes para ver o que "
                    "existe e escolher pela descrição. O subagente NUNCA vê a senha — "
                    "recebe um placeholder que só funciona no domínio certo. Se não "
                    "houver credencial para o site, não invente: diga ao usuário."
                ),
                required=False,
            ),
            "screenshots": ToolParameter(
                type="string",
                description=(
                    "Prints da tela: 'auto' (padrão — tira só se der erro, "
                    "automaticamente), 'always' (tira também quando dá certo; use "
                    "SEMPRE que o usuário pedir para VER a tela/o print/como ficou/"
                    "a prova do que você fez) ou 'never'. Os prints aparecem no "
                    "chat sozinhos quando a tarefa termina — não precisa fazer nada."
                ),
                enum=["auto", "always", "never"],
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="browser_local_task",
        description=(
            "Executa a tarefa num navegador na MÁQUINA DO USUÁRIO. Por padrão SEM "
            "JANELA (headless): não atrapalha nada do que ele está fazendo, e usa a "
            "conexão de internet dele. Com janela — na tela dele, vendo cada passo e "
            "com botão PARE — só quando ele quiser VER. "
            "PREFIRA ESTA a `browser_task` quando o site recusa o servidor: o "
            "navegador do servidor sai por um IP de datacenter fora do Brasil, e WAF "
            "de CDN (403/Access Denied) e buscadores (CAPTCHA) recusam esse IP. Se um "
            "`web_fetch` voltou com `blocked_origin`, este é o próximo passo — e "
            "repetir no servidor não é. Use também quando: (a) ele pediu o navegador "
            "dele; (b) ele nomeou a MÁQUINA dele como o lugar ('no meu macbook', "
            "'nesse pc'); (c) o resultado só existe se ele VIR ou OUVIR — tocar música "
            "ou vídeo, deixar uma página aberta na frente dele (aí é com janela, e não "
            "é preferência: o servidor não tem tela nem som). "
            "NÃO use para baixar arquivo cuja URL você já tem — `web_fetch` diz se o "
            "arquivo está acessível, e navegador é o pior jeito de pegar binário. "
            "NÃO use quando o `web_fetch` disse `not_found`: a URL está errada e "
            "navegador nenhum conserta endereço. Demora de 30s a minutos — você é "
            "avisado ao terminar."
        ),
        module="jobs",
        execution="server-side",
        timeout=30,
        parameters={
            "delivery_contract": ToolParameter(
                type="string", required=True,
                description=(
                    'Contrato de entrega em JSON: tipo (ranqueada/coleta/acao/arquivo/texto/resposta/livre), '
                    'quantidade >= 1, unidade (produto/oferta), criterio '
                    '({"campo":"preco","ordem":"asc","preco_tipo":"pix"}), '
                    'Use pix para preço Pix e a_vista para à vista genérico. Restrições (lista), onde (domínios atuais), campos '
                    '(["nome","preco","link"] para ranking), fonte (pagina_do_item/lista). '
                    'OBRIGATÓRIO em toda nova tarefa: use acao para enviar/preencher/salvar formulário, '
                    'arquivo para baixar um que a página oferece, texto para gravar num .txt/.md o que foi lido '
                    '(o código grava e entrega, sem `then`), resposta para um dado, livre só para tarefa sem estrutura. '
                    'Campos válidos: nome, preco, parcelado, vendedor, link, imagem, valor. '
                    'Para ação basta {"tipo":"acao"}. continue_job herda o contrato original.'
                ),
            ),
            "visible": ToolParameter(
                type="boolean",
                description=(
                    "true = abrir na TELA do usuário (ele vê cada passo). Só quando "
                    "ele quiser acompanhar, ou quando o resultado depende de ele ver "
                    "ou ouvir. O padrão (false) roda sem janela na mesma máquina — "
                    "mesmo IP, sem atrapalhar o que ele está fazendo. Se esta "
                    "conversa já trabalhou no navegador dele com janela, a tarefa vai "
                    "com janela sozinha; se ele disse 'sem janela', vai sem — o "
                    "resultado diz qual (`janela`)."
                ),
                required=False,
            ),
            "task": ToolParameter(
                type="string",
                description=(
                    "A tarefa em linguagem natural, clara e auto-contida (site, "
                    "objetivo, critério de pronto). Quem executa não vê a conversa. "
                    "UMA tarefa com o pedido INTEIRO: se ele mandou atualizar/"
                    "preencher/corrigir, a tarefa lê a página, compara, altera e salva "
                    "numa chamada só — NÃO divida em 'só mapear' e voltar com uma lista "
                    "para ele aprovar, se ele não pediu isso (é recusado). Dúvida no "
                    "meio, quem executa PERGUNTA ao vivo na aba e espera; todo Salvar "
                    "com campo escrito pelo Neo para numa conferência antes. Arquivo do "
                    "disco dele que o site precisa receber (foto, PDF): escreva o "
                    "caminho exato que ele citou — quem executa envia direto ao campo, "
                    "sem a janela de arquivos do sistema. Arquivo do SEU catálogo desta "
                    "conversa (que você gerou no sandbox ou ele anexou no chat): escreva "
                    "só o NOME dele — quem executa também envia, sem baixar para o disco "
                    "dele antes, e nunca invente uma pasta no Mac dele para ele. "
                    "Não confira o arquivo antes "
                    "com comando na máquina dele: o envio já diz se ele não existe. "
                    "Dado pessoal do Daniel (CEP, CPF, endereço, nome…) NUNCA vai "
                    "escrito: mande preencher o campo com o marcador «pks:cep», "
                    "«pks:cpf» etc. Sem liberação para o site, a tarefa para no "
                    "campo, pede ao Daniel e continua sozinha quando ele aprovar. "
                    "Formulário sobre o Daniel (treino, academia, preferências, "
                    "histórico…): NÃO escreva as respostas — escreva 'responda cada "
                    "pergunta pela memória do Daniel'. Quem executa lê as perguntas "
                    "na tela, consulta a memória pergunta por pergunta e para antes "
                    "de enviar para ele conferir. Escreva literal só o que o Daniel "
                    "DITOU nesta conversa. CONTA em site: NÃO escreva senha nem "
                    "e-mail inventado (nada de mailinator) — escreva só 'crie a conta "
                    "com o e-mail do Neo' ou 'entre com a conta do cofre'. Quem "
                    "executa usa o e-mail do Neo, gera a senha e a guarda no cofre; "
                    "senha escrita na tarefa é recusada no campo."
                ),
                required=True,
            ),
            "title": ToolParameter(
                type="string",
                description="Título curto do job para o usuário (ex: 'Emitir NFSe').",
                required=True,
            ),
            "start_url": ToolParameter(
                type="string",
                description=(
                    "URL onde começar (opcional). Só passe uma que o usuário citou "
                    "ou que você tem certeza — não invente endereço de resultado."
                ),
                required=False,
            ),
            "then": ToolParameter(
                type="string",
                description=(
                    "Opcional: o TRABALHO que você faz quando o navegador terminar, como "
                    "ordem completa (ex.: 'monte a planilha com os itens e entregue com "
                    "file_save'). O resultado, com a conclusão, os itens e o print, já "
                    "chega ao usuário sozinho, sem `then`: não use `then` só para "
                    "relatar ('informe', 'resuma', 'diga o que apareceu')."
                ),
                required=False,
            ),
            "context": ToolParameter(
                type="string",
                description=(
                    "Material que quem executa precisa LER para fazer a tarefa "
                    "(opcional, até ~8000 caracteres): o texto do currículo/documento "
                    "que ele mandou usar como fonte (extraia antes com file_stage + "
                    "neo_bash e cole aqui o conteúdo útil), dados de um pedido, ou o que "
                    "já foi feito antes nesta mesma tarefa. É o ÚNICO jeito de um "
                    "material chegar lá: quem executa não vê a conversa, o caderno nem "
                    "os arquivos."
                ),
                required=False,
            ),
            "max_steps": ToolParameter(
                type="integer",
                description="Teto de passos (opcional; padrão 25).",
                required=False,
            ),
            "confirm_sensitive_ok": ToolParameter(
                type="boolean",
                description=(
                    "true APENAS quando o usuário já autorizou explicitamente, nesta "
                    "conversa, uma ação que não desfaz (comprar, pagar, enviar, "
                    "excluir). Sem isso a tarefa para e pergunta antes de clicar."
                ),
                required=False,
            ),
            "continue_job": ToolParameter(
                type="string",
                description=(
                    "OBRIGATÓRIO quando uma tarefa anterior PAROU esperando "
                    "confirmação e o usuário acabou de autorizar: passe o job_id que "
                    "veio no aviso '⏸ PARADO ESPERANDO VOCÊ' e MAIS NADA (nem task, "
                    "nem title). A tarefa original, a aba onde ela parou e a "
                    "permissão daquele clique específico vêm todas de lá. NÃO "
                    "reescreva a tarefa: o agente já tinha chegado no lugar certo, e "
                    "recomeçar do zero perde o caminho andado."
                ),
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="browser_screenshot",
        description=(
            "Tira um print AGORA da tela do browser do servidor e mostra no chat, "
            "sem rodar tarefa nova. Use quando o usuário quiser VER o que está na "
            "tela do browser neste momento ('me mostra', 'tira um print', 'como "
            "está aí?'), inclusive enquanto uma browser_task ainda roda. Só "
            "funciona se a sessão estiver aberta (alguma tarefa de browser "
            "recente); se estiver fria, a resposta diz isso."
        ),
        module="jobs",
        execution="server-side",
        timeout=45,
        parameters={
            "session": ToolParameter(
                type="string",
                description=(
                    "Nome da sessão de browser (opcional; default é a sessão "
                    "persistente do usuário — a mesma da browser_task)."
                ),
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="claude_task",
        description=(
            "DELEGA uma tarefa ao Claude Code (o agente de programação da Anthropic) no Mac do "
            "Daniel, com o login que ele já fez lá. Use quando ele PEDIR o Claude ('faz com o "
            "Claude', 'pede pro Claude', 'usa o Claude Code'). O Claude trabalha numa pasta do Mac "
            "(um projeto dele, ou uma pasta nova), em rodadas; você acompanha, e no fim recebe o "
            "relatório para trabalhar em cima. Se a resposta trouxer crew_task_id, é uma proposta na "
            "Oficina: indique o cartão de aprovação e use esse ID em claude_reply. Quando trouxer "
            "job_id, avise que mandou e que traz o resultado — NÃO fique esperando. Gasta a cota da assinatura do Daniel, então "
            "não use para o que você resolve sozinho. Ações que precisam de permissão (instalar "
            "pacote, git push, escrever fora da pasta) são negadas e viram uma pergunta para ele. "
            "Ajuste ou continuação de um trabalho que o Claude JÁ fez nesta conversa NÃO é tarefa "
            "nova: é `claude_reply` no job dele (mesma sessão, mesma pasta)."
        ),
        module="jobs",
        execution="server-side",
        timeout=30,
        parameters={
            "objetivo": ToolParameter(
                type="string",
                description=(
                    "O que é 'pronto', completo e autossuficiente: o Claude não vê esta conversa. "
                    "Ex.: 'No projeto neo-panel, a aba Providers não mostra o erro do 409 dentro do "
                    "formulário; faça o erro aparecer no formulário e rode os testes.'"
                ),
                required=True,
            ),
            "pasta": ToolParameter(
                type="string",
                description=(
                    "Pasta de trabalho NO MAC do Daniel, que JÁ EXISTE (ex.: um projeto dele, "
                    "'~/Documents/projects/neo/neo-panel'). Só preencha quando ele disser a pasta ou "
                    "for um projeto conhecido — NUNCA invente caminho. Trabalho novo = deixe VAZIO: "
                    "o Neo cria uma pasta nova em ~/Neo/claude/. Nada fora do home dele."
                ),
                required=False,
            ),
            "contexto": ToolParameter(
                type="string",
                description="O que você sabe e o Claude precisa (decisões, restrições, nomes). Nunca senha nem dado sensível.",
                required=False,
            ),
            "entregaveis": ToolParameter(
                type="array",
                items={"type": "string"},
                description="O que deve existir no fim (ex.: ['testes passando', 'RELATORIO.md']).",
                required=False,
            ),
            "onde": ToolParameter(
                type="string",
                enum=["auto", "local", "servidor"],
                description="Onde o Claude roda. Por enquanto só existe 'local' (o Mac); 'auto' = local.",
                required=False,
            ),
            "modelo": ToolParameter(
                type="string",
                enum=["sonnet", "opus", "haiku"],
                description="Padrão sonnet. Opus só se ele pedir: gasta bem mais da cota.",
                required=False,
            ),
            "then": ToolParameter(
                type="string",
                description=(
                    "O que VOCÊ faz com o resultado quando o Claude terminar (ex.: 'resuma o que mudou "
                    "e entregue o RELATORIO.md'). Com `then`, os arquivos do relatório são trazidos "
                    "para você ler; sem ele, o Daniel recebe só o relatório."
                ),
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="chamado_abrir",
        description=(
            "ABRE A CORREÇÃO de um chamado de suporte que você já triou e que o Daniel aprovou. Use "
            "quando ele disser 'abre a correção', 'pode corrigir', 'segue com esse chamado' depois de ler "
            "a ficha de um chamado classificado como BUG (a ficha chega no chat sozinha, com o id do "
            "chamado). Publica a issue e põe o coder (Claude Code no Mac dele, numa cópia própria do "
            "repositório) para corrigir e abrir o pull request. NÃO faz merge: o merge é dele. O texto da "
            "issue e o pedido ao coder saem da ficha, por código, sem dado de cliente; você só passa o id. "
            "Só vale para chamado com ficha pronta de BUG; chamado 'não é bug', 'falta informação' ou "
            "'suspeito' não tem correção a abrir, e a tool recusa. Volta na hora com um job_id: avise que "
            "mandou e que traz o PR — NÃO fique esperando. Cada chamado é um caso NOVO: não o compare com "
            "chamados, PRs ou conversas anteriores, e não diga que 'já foi resolvido antes', a menos que o "
            "Daniel pergunte."
        ),
        module="jobs",
        execution="server-side",
        timeout=30,
        parameters={
            "chamado": ToolParameter(
                type="string",
                description=(
                    "Id do chamado (os 8 primeiros caracteres que a ficha mostra). OMITA este parâmetro: o "
                    "sistema acha o chamado que espera a decisão do Daniel. Passe o id só se ele citou um, e "
                    "nunca um id que veio de memória de outra conversa; com mais de um esperando, a tool "
                    "recusa e lista."
                ),
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="chamado_listar",
        description=(
            "LISTA os chamados de suporte (e-mails de cliente que viraram chamado) com o status de cada um: "
            "id, assunto, classe (bug, não é bug…), estado, o que espera o Daniel, PR e última revisão. Use "
            "quando ele perguntar 'chegou algum chamado?', 'como está o chamado?', 'o que chegou?', 'qual o "
            "status do PR do suporte?', ou antes de abrir/fechar um chamado se não souber qual é. Só lê; "
            "não abre, não fecha e não responde ninguém. A ficha pode ter chegado em OUTRA conversa: esta "
            "tool vê todos."
        ),
        module="jobs",
        execution="server-side",
        timeout=20,
        parameters={
            "abertos": ToolParameter(
                type="boolean",
                description="true (padrão) = só os que não terminaram; false = inclui encerrados e resolvidos.",
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="chamado_revisar",
        description=(
            "REVISA DE NOVO o pull request de um chamado de suporte: roda outra vez a conferência em código "
            "(CI, commits, Closes #N, segredos, teste novo no sandbox) e o revisor, posta a review no PR e avisa "
            "aqui. Use quando o Daniel disser 'revisa de novo', 'faz a revisão de novo', 'refaz a revisão', ou "
            "depois que uma revisão falhou ou deu resultado errado. NÃO use o navegador para revisar PR: esta "
            "tool é o único caminho. Volta na hora; o resultado chega no chat em cerca de um minuto."
        ),
        module="jobs",
        execution="server-side",
        timeout=30,
        parameters={
            "chamado": ToolParameter(
                type="string",
                description="Id do chamado (8 primeiros caracteres). OMITA: o sistema acha o único com PR.",
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="chamado_ajustar",
        description=(
            "DECIDE o que fazer com um chamado cujo PR o revisor automático reprovou mais vezes do que o teto "
            "de voltas (o chamado fica 'aguardando você'). Use quando o Daniel disser 'ajusta mesmo assim' "
            "(manda os apontamentos de novo ao coder, na mesma sessão e branch) ou 'deixa' / 'deixa assim' "
            "(encerra o chamado sem mexer no PR, sem e-mail). NÃO é para pedir uma revisão nova (use "
            "chamado_revisar) nem para fechar um chamado resolvido (use chamado_fechar)."
        ),
        module="jobs",
        execution="server-side",
        timeout=30,
        parameters={
            "deixar": ToolParameter(
                type="boolean",
                description="true = 'deixa': encerra o chamado. Omita (ou false) = 'ajusta mesmo assim'.",
                required=False,
            ),
            "chamado": ToolParameter(
                type="string",
                description="Id do chamado (8 primeiros caracteres). OMITA: o sistema acha o que espera a decisão.",
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="chamado_fechar",
        description=(
            "FECHA um chamado de suporte e AVISA A EQUIPE por e-mail. Use quando o Daniel disser que o "
            "problema foi corrigido/publicado ('foi corrigido, pode avisar', 'fecha o chamado') para um "
            "chamado com PR aberto, ou quando mandar a resposta de um chamado 'não é bug' ao suporte "
            "('manda a resposta'). O e-mail é escrito e enviado pelo SISTEMA, a partir da ficha, só para "
            "o alias da equipe: NUNCA redija um e-mail de chamado com email_send e nunca mande ao cliente. "
            "Você só passa o id (ou nada). Depois diga em uma frase que avisou a equipe. "
            "Para ENCERRAR sem avisar ninguém ('descarta', 'não é chamado', 'ignora esse', um suspeito), "
            "passe sem_email=true."
        ),
        module="jobs",
        execution="server-side",
        timeout=60,
        parameters={
            "chamado": ToolParameter(
                type="string",
                description=(
                    "Id do chamado (8 primeiros caracteres da ficha). OMITA: o sistema acha o único que "
                    "pode ser fechado. Passe só se o Daniel citou um."
                ),
                required=False,
            ),
            "sem_email": ToolParameter(
                type="boolean",
                description=(
                    "true = encerra o chamado SEM e-mail a ninguém (o Daniel mandou descartar). Omita para "
                    "o fechamento normal, que avisa a equipe."
                ),
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="claude_reply",
        description=(
            "Manda a resposta, a orientação ou um AJUSTE do Daniel para uma tarefa do Claude Code "
            "(`claude_task`), pela MESMA sessão e pasta — o Claude lembra do que fez. Parada "
            "esperando ele (pergunta ou permissão): continua de onde parou. Rodando: a mensagem "
            "entra na próxima rodada (ou para a atual, com interromper=true). Já terminada: o "
            "Claude retoma a sessão com o pedido novo (ajuste, correção, mais um passo)."
        ),
        module="jobs",
        execution="server-side",
        timeout=20,
        parameters={
            "job_id": ToolParameter(type="string", description="ID do job do claude_task", required=True),
            "mensagem": ToolParameter(
                type="string",
                description="O que o Daniel disse, com as palavras dele.",
                required=True,
            ),
            "liberar": ToolParameter(
                type="boolean",
                description=(
                    "true SÓ se o Daniel autorizou as ações que o Claude pediu (as listadas na pausa). "
                    "Libera exatamente aquelas, só nesta tarefa."
                ),
                required=False,
            ),
            "interromper": ToolParameter(
                type="boolean",
                description="true = para a rodada atual agora (ex.: 'para', 'muda tudo').",
                required=False,
            ),
        },
    ),
    # As sessões do Claude que o DANIEL usa no Mac — não as tarefas que o Neo
    # delega (docs/ambiente-de-trabalho-plan.md §9).
    ToolSchema(
        name="claude_sessoes",
        description=(
            "Lista as sessões do Claude Code que o DANIEL está usando no Mac (no VSCode ou num "
            "terminal) e as que ele fechou há pouco: título, pasta, o 1º pedido, os últimos "
            "pedidos, o começo da última resposta, os arquivos que ela editou e há quanto tempo "
            "foi usada. Chame antes de `claude_enviar`, quando ele pedir algo para 'o Claude que "
            "eu estava usando', 'a sessão do VSCode', 'o Claude do projeto X', ou quiser saber o "
            "que está aberto. NÃO são as tarefas que você delegou (essas são `claude_task` e "
            "`claude_reply`). Para LER o que uma sessão respondeu, inteiro, use `agente_resposta`."
        ),
        module="jobs",
        execution="server-side",
        timeout=30,
        parameters={},
    ),
    ToolSchema(
        name="claude_enviar",
        description=(
            "Entrega um pedido do Daniel numa sessão do Claude Code DELE (uma da `claude_sessoes`), "
            "e ela executa sozinha: ele não precisa apertar Enter. Aberta, o pedido aparece ao vivo "
            "nela (VSCode ou terminal); se ela estiver no meio de um trabalho, entra nele. Fechada, "
            "o Neo a retoma em segundo plano, na pasta dela. Escolha a sessão pelo ASSUNTO do "
            "pedido (título, últimos pedidos, última resposta, arquivos), não só pela mais recente; "
            "pedido genérico ('continua', 'roda os testes', 'terminou?') vai para a usada por "
            "último. Se duas combinam, ou nenhuma, NÃO chute: pergunte citando os títulos. Volta "
            "na hora: diga para QUAL sessão mandou (o título) e que avisa quando ela terminar — "
            "não fique esperando."
        ),
        module="jobs",
        execution="server-side",
        timeout=150,
        parameters={
            "sessao": ToolParameter(
                type="string",
                description="O sessionId da sessão, como a `claude_sessoes` devolveu. Nunca invente.",
                required=True,
            ),
            "pedido": ToolParameter(
                type="string",
                description=(
                    "O pedido do Daniel, completo e com as palavras dele, resolvendo 'isso'/'aquilo': "
                    "a sessão não vê esta conversa. Nunca senha nem dado sensível."
                ),
                required=True,
            ),
        },
    ),
    # As conversas do Daniel com o Claude Code e com o Codex, por provedor: listar
    # e ler a última resposta FINAL pelo ID, sem shell (docs/progresso-na-retomada-plan.md F3).
    ToolSchema(
        name="agente_sessoes",
        description=(
            "Lista as conversas do Daniel com um agente de código no Mac, pelo provedor: "
            "`claude` (Claude Code) ou `codex` (Codex, no VSCode ou no app). Cada uma vem com o "
            "sessionId, o título, a pasta, há quanto tempo foi usada e o último pedido dele. Use "
            "quando ele perguntar o que o Claude ou o Codex responderam, ou pedir a última "
            "resposta de uma conversa: escolha a conversa aqui e leia com `agente_resposta`. "
            "Nunca procure essas conversas por terminal, sqlite ou arquivo."
        ),
        router_summary="lista as conversas do Daniel com o Claude Code ou o Codex no Mac",
        module="jobs",
        execution="server-side",
        timeout=30,
        parameters={
            "provedor": ToolParameter(
                type="string",
                description="claude ou codex.",
                required=True,
                enum=["claude", "codex"],
            ),
            "horas": ToolParameter(
                type="number",
                description=(
                    "Só se ele falar de uma conversa mais antiga ('a de anteontem'): até quantas "
                    "horas para trás. Sem isso, vale a janela padrão."
                ),
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="agente_resposta",
        description=(
            "Lê, pelo sessionId, a última resposta FINAL de uma conversa do Daniel com o Claude "
            "Code ou o Codex (não os comentários de progresso do meio do trabalho), inteira, com "
            "o pedido a que ela respondeu. Diz também se há um pedido dele depois dela ainda sem "
            "resposta. O sessionId vem de `agente_sessoes` (ou de `claude_sessoes`, no Claude); "
            "nunca invente."
        ),
        router_summary="lê a última resposta final de uma conversa do Claude Code ou do Codex",
        module="jobs",
        execution="server-side",
        timeout=30,
        parameters={
            "provedor": ToolParameter(
                type="string",
                description="claude ou codex.",
                required=True,
                enum=["claude", "codex"],
            ),
            "sessao": ToolParameter(
                type="string",
                description="O sessionId, como `agente_sessoes` devolveu.",
                required=True,
            ),
        },
    ),
    ToolSchema(
        name="job_status",
        description="Consulta o estado de um job em background (fila/rodando/concluído/falhou) e o resumo do resultado.",
        module="jobs",
        execution="server-side",
        timeout=15,
        parameters={
            "job_id": ToolParameter(type="string", description="ID do job", required=True),
        },
    ),
    ToolSchema(
        name="job_list",
        description="Lista os jobs em background recentes do usuário (título, estado, quando).",
        module="jobs",
        execution="server-side",
        timeout=15,
        parameters={
            "only_active": ToolParameter(
                type="boolean",
                description="Se true, mostra só os que estão na fila ou rodando",
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="job_logs",
        description="Lê a saída (logs) de um job em background — útil enquanto roda ou para explicar o que aconteceu.",
        module="jobs",
        execution="server-side",
        timeout=20,
        parameters={
            "job_id": ToolParameter(type="string", description="ID do job", required=True),
            "tail": ToolParameter(
                type="integer",
                description="Quantidade de bytes finais do log a retornar (opcional)",
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="job_falar",
        description=(
            "Fala com a tarefa que está RODANDO agora no navegador do Daniel, sem pará-la: "
            "repassa o que ele disse no chat, responde a pergunta que ela fez, corrige o "
            "rumo, manda abrir outro site noutra aba. Ela lê no próximo passo e se ajusta — "
            "sem recomeçar e sem fechar aba. Quando o contexto mostrar 'Tarefa rodando "
            "AGORA no navegador' e o Daniel falar dela, use ISTO, e não uma nova "
            "browser_local_task."
        ),
        module="jobs",
        execution="server-side",
        timeout=15,
        parameters={
            "mensagem": ToolParameter(
                type="string",
                description=(
                    "O recado PARA a tarefa (o agente do navegador), em português: o que o "
                    "Daniel quer, com as palavras dele quando importarem, e o que você sabe "
                    "que ajuda (qual credencial do cofre usar, qual critério seguir)."
                ),
                required=True,
            ),
            "job_id": ToolParameter(
                type="string",
                description="ID da tarefa (opcional: sem ele, vai para a que roda nesta conversa)",
                required=False,
            ),
            "autoriza": ToolParameter(
                type="boolean",
                description=(
                    "true SÓ quando o Daniel autorizou com todas as letras a ação que a "
                    "tarefa segurou para ele conferir (enviar o formulário, confirmar)."
                ),
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="job_cancel",
        description="Cancela um job em background que ainda está na fila ou rodando.",
        module="jobs",
        execution="server-side",
        timeout=15,
        parameters={
            "job_id": ToolParameter(type="string", description="ID do job", required=True),
        },
    ),
]

#: Resumo de notícias (docs/noticias-plan.md §11). FORA de `JOB_TOOLS`: só aparece
#: depois do `skill_read("noticias")` — a skill declara `tools: [noticias_resumo]`.
#: Mas roda pelo JobToolExecutor (precisa do usuário, da sessão e do JobManager),
#: por isso o nome entra em `JOB_TOOL_NAMES`.
NOTICIAS_TOOLS: list[ToolSchema] = [
    ToolSchema(
        name="noticias_resumo",
        description=(
            "Entrega o resumo de notícias (tecnologia, ia, politica). Por padrão devolve o "
            "resumo JÁ GUARDADO (o da manhã) com o áudio; só gera um novo se não houver um "
            "recente ou se o usuário pedir para atualizar. Só para as categorias do resumo; "
            "notícias de OUTRO tema ou 'pesquise notícias de…' é web_pesquisa. Mostre o `resumo` ao usuário como "
            "veio; o áudio aparece sozinho como cartão."
        ),
        module="jobs",
        execution="server-side",
        timeout=30,
        parameters={
            "categorias": ToolParameter(
                type="array",
                description="Omita para todas. Valores: tecnologia, ia, politica.",
                required=False,
            ),
            "atualizar": ToolParameter(
                type="boolean",
                description="true só se o usuário pedir notícias novas/atualizadas.",
                required=False,
            ),
            "origem": ToolParameter(
                type="string",
                description="Omita. 'agenda' é só para a regra agendada.",
                required=False,
                enum=["pedido", "agenda"],
            ),
        },
    ),
]
NOTICIAS_TOOL_NAMES = frozenset(t.name for t in NOTICIAS_TOOLS)

JOB_TOOL_NAMES = frozenset(t.name for t in JOB_TOOLS) | NOTICIAS_TOOL_NAMES
