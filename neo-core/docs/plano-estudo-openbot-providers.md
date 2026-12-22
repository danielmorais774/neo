# Plano de estudo: providers, contas e agentes no OpenBot

Data: 2026-12-13
Referência estudada: [nightly-labs/openbot](https://github.com/nightly-labs/openbot), commit [`308077436e00bd7ee133861770dbebf992eef3eb`](https://github.com/nightly-labs/openbot/tree/308077436e00bd7ee133861770dbebf992eef3eb). O repositório muda rapidamente; conferir a versão instalada antes de aplicar conclusões.

## 1. Objetivo e alcance

Estudar como reproduzir a arquitetura que permite instalar ou detectar CLIs, conectar várias contas por provider, criar agentes e conversas, executar turnos e apresentar eventos em uma interface única. O resultado desejado é um protótipo verificável, começando por Codex e depois Claude Code.

Este documento é um plano de estudo e implementação, não afirma que o Neo já possui esses recursos nem que a implantação da VPS usa Docker. Os trechos marcados **Proposta** são escolhas para uma réplica; não são necessariamente a implementação exata do OpenBot. Comandos e estruturas demonstrativos exigem adaptação à versão oficial dos protocolos e à plataforma.

## 2. Modelo mental

```text
Interface / API do produto
  └── Orquestrador: agentes, fila, sessões, eventos, cancelamento
       ├── Gerenciador de runtime: detectar, baixar, verificar, atualizar
       ├── Gerenciador de contas: login, diretório, credenciais, seleção
       ├── Contrato comum de provider
       │    ├── Driver Codex → processo codex app-server ↔ JSON por stdio
       │    ├── Driver Claude → Claude Agent SDK ↔ Claude Code
       │    └── Driver ACP → cliente e agente compatível com ACP
       └── Ferramentas: integrações locais e MCP
```

Cinco identidades precisam ser distintas:

| Entidade | Função | Exemplo |
| --- | --- | --- |
| Provider | Família de integração e protocolo | Codex, Claude |
| Runtime | Executável e versão disponíveis na máquina | CLI Codex instalada |
| Conta | Credenciais e configuração de um usuário no provider | Conta Codex A |
| Agente | Configuração do produto: instruções, acesso, modelo e conta/pool | Pesquisador |
| Sessão | Conversa no produto vinculada à sessão externa do provider | Conversa 42 → thread externa X |

Um runtime pode ser compartilhado por várias contas; uma conta pode atender vários agentes, e um agente pode ter várias sessões. Essas relações não significam que todas as combinações de provedores, contas ou paralelismo sejam suportadas igualmente.

### Limites de isolamento

- **Pasta de conta** separa o estado que a CLI escolhe ler; não é uma barreira de segurança contra outro processo com permissão sobre os mesmos arquivos.
- **Processo separado** permite ambientes e ciclos de vida diferentes; não garante isolamento de arquivos ou rede.
- **Workspace por agente** organiza arquivos e contexto; só restringe acesso quando uma sandbox efetiva o aplica.
- **Container Docker** pode isolar a instância OpenBot do host, conforme volumes, rede, usuário e privilégios. Um container para o OpenBot não significa um container por agente ou conta.
- **Cgroups** limitam recursos, não isolam credenciais. A [documentação Docker](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/docker.md) descreve particularidades da imagem.

## 3. Fluxo observado: da escolha do provider à resposta

### 3.1 Runtime e instalação

1. O aplicativo obtém o estado do runtime: disponível, ausente, baixando, pronto ou com falha. Ele pode detectar uma CLI existente ou gerenciar uma cópia própria; a escolha entre versões depende das regras do provider e da configuração.
2. O [gerenciador de runtimes](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/main/provider-runtime-manager.ts) determina plataforma, arquitetura, versão e fonte. Os [descritores](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/main/provider-runtime-descriptors.ts) especificam o tratamento de cada pacote.
3. No caminho gerenciado, baixa o artefato, verifica o que é aplicável à fonte — tamanho, digest quando disponível, conteúdo e versão —, prepara em staging e ativa a instalação. Não assumir que toda versão ou fonte tem o mesmo tipo de digest.
4. A CLI é um recurso do provider/runtime, não uma instalação necessariamente duplicada dentro de cada conta.

**Proposta:** guardar runtimes em diretórios versionados e ativá-los por referência; instalação interrompida não pode substituir uma versão funcional. Manter inventário `provider`, `versão`, `origem`, `plataforma`, `caminho`, `status` e integridade verificada. Desativar atualização enquanto um processo depende da cópia, ou manter a cópia antiga até os processos terminarem.

### 3.2 Registro e login de várias contas

O OpenBot armazena metadados de contas e cria uma pasta por conta. Em `application-services.ts`, o arquivo de metadados e a raiz `provider-accounts` ficam em `userData`; o [store](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/provider-account-store.ts) constrói a pasta a partir do ID e cria diretórios com modo restrito.

Para contas adicionais, [`ProviderAccounts.environment`](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/provider-accounts.ts#L175) monta o ambiente apropriado. Os [drivers](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/provider-drivers.ts#L845) especificam, entre outros:

| Provider | Variável para estado de conta | Exemplos de fluxo no código |
| --- | --- | --- |
| Codex | `CODEX_HOME` | `login`, autenticação por dispositivo, chave e `logout` |
| Claude | `CLAUDE_CONFIG_DIR` | login pela CLI, fluxo por código e conta com chave |
| Grok | `GROK_HOME` | Consultar driver e comportamento específico |
| Gemini | `GEMINI_HOME` | Consultar driver e restrições de login na plataforma |

A conta padrão pode usar o ambiente/configuração padrão do provider; não supor que ela percorra exatamente o mesmo caminho das contas adicionais. Para providers baseados em chave, o código pode construir variáveis de ambiente específicas em vez de depender apenas de um diretório. Não presumir que todos os providers suportem os mesmos recursos.

Fluxo de referência para uma segunda conta Codex:

```text
Adicionar conta → gerar ID → criar diretório privado
→ iniciar fluxo oficial de login com CODEX_HOME apontando para essa conta
→ usuário conclui a autenticação do provider
→ verificar estado do login → marcar conta conectada
→ iniciar cliente da conta usando o mesmo ambiente
```

Exemplo ilustrativo, não uma receita de deploy nem caminhos reais do OpenBot:

```bash
CODEX_HOME=/dados/exemplo/conta-a codex login
CODEX_HOME=/dados/exemplo/conta-b codex login
```

**Proposta:** os metadados devem guardar ID, provider, nome, estado e referência ao diretório, nunca copiar tokens para campos comuns ou logs. O fluxo de login deve expor ao usuário somente a URL/código necessários, ter prazo e cancelamento e limpar artefatos temporários. Usar a autenticação e os formatos suportados pelo fornecedor; verificar compatibilidade de contas e termos atuais antes de implementar pool ou automação de login.

### 3.3 Seleção de conta e pool

O agente pode referenciar uma conta ou, quando suportado e configurado, um pool. O OpenBot registra conta por agente e possui estratégias descritas na [documentação do pool](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/providers.md#how-the-account-pool-picks-an-account): `fillFirst` concentra o uso e `spread` distribui conforme capacidade estimada e agentes atribuídos. O modelo precisa estar disponível na conta selecionada. O tratamento de limites e a migração de sessões variam por caso; não assumir que toda falha reexecuta automaticamente um turno.

**Proposta para começar:** selecionar conta explicitamente e adicionar pool depois. Primeiro garantir que uma sessão permaneça vinculada à conta que a criou. Se trocar de conta, definir e testar a política do provider: retomar quando suportado ou criar sessão nova com transferência explícita de contexto. Nunca executar novamente um turno que já possa ter produzido efeitos externos sem verificação apropriada.

### 3.4 Contrato comum e drivers

A interface interna [`AgentClient`](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent-client.ts) expõe, entre outras coisas, inicialização/parada, requisições, notificações, respostas e eventos. Os [drivers](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/provider-drivers.ts) constroem implementações para cada provider.

**Proposta de contrato mínimo**, pseudocódigo conceitual, não API do OpenBot:

```ts
interface ProviderDriver {
  inspectRuntime(): Promise<RuntimeStatus>;
  beginLogin(account: Account): Promise<LoginFlow>;
  startClient(account: Account): Promise<ProviderClient>;
}
interface ProviderClient {
  createSession(config: SessionConfig): Promise<ExternalSession>;
  resumeSession(id: string, config: SessionConfig): Promise<void>;
  startTurn(id: string, input: UserInput): Promise<TurnHandle>;
  cancelTurn(handle: TurnHandle): Promise<void>;
  events(): AsyncIterable<ProviderEvent>;
  close(): Promise<void>;
}
```

Definir capacidades em vez de fingir que todos os providers suportam a mesma coisa: retomada, imagens, modelos, MCP, permissões, execução paralela e interrupção. Mapear respostas e erros específicos para eventos comuns, preservando dados originais necessários ao diagnóstico sem registrar segredos.

### 3.5 Exemplo concreto: Codex App Server

O [cliente Codex](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/app-server-client.ts#L215) monta o comando `codex app-server --listen stdio://`, inicia o processo e lê `stdout`. O método de escrita envia JSON serializado seguido por quebra de linha em `stdin`. O cliente mantém IDs de requisição e lida com respostas, notificações e solicitações vindas do servidor.

Sequência conceitual a confirmar na documentação da versão de CLI usada:

```text
iniciar processo com CODEX_HOME da conta
→ handshake / inicialização do protocolo
→ thread/start OU thread/resume
→ turn/start com entrada e configuração
→ receber notificações de texto, ferramentas e estado
→ responder pedidos de ferramenta/permissão quando houver
→ registrar conclusão ou erro
→ turn/interrupt quando houver cancelamento
```

O código do OpenBot usa esses nomes de métodos em [`thread-lifecycle.ts`](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/thread-lifecycle.ts), [`drain-scheduler.ts`](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/drain-scheduler.ts) e [`turn-lifecycle.ts`](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/turn-lifecycle.ts). Não inventar payloads: obter schema e capacidades da versão escolhida do App Server.

O leitor precisa tratar chunks parciais, várias linhas por chunk, limites de tamanho, JSON inválido, `stderr` separado de `stdout`, EOF, processo encerrado e requisições pendentes. Se o provider enviar uma requisição ao host, esta precisa de resposta correlacionada, inclusive em caso de erro ou cancelamento.

### 3.6 Claude e ACP

O [cliente Claude](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/claude-client.ts#L2120) usa o Claude Agent SDK e passa opções como `cwd`, modelo, instruções, `resume` ou `sessionId`, MCP, permissões e ambiente. Sua integração não deve ser implementada supondo que o protocolo seja igual ao App Server do Codex.

O [cliente ACP](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/acp-client.ts) atende agentes que implementam esse protocolo. Estudar capacidade e extensões por agente: usar ACP não garante comportamento idêntico de autenticação, modelos, histórico ou ferramentas.

### 3.7 Sessões, eventos e ferramentas

O [store de sessões](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/database/provider-sessions.ts) mantém a relação entre conversa e sessão externa. O OpenBot pode liberar sessões/processos ociosos e retomá-los; ver [idle provider sessions](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/providers.md#idle-provider-sessions). Uma sessão persistida e um processo vivo são entidades diferentes.

Para ferramentas do produto, o OpenBot fornece integrações e pontes MCP. O agente solicita uma chamada, a camada responsável executa a ferramenta permitida e devolve resultado ou erro ao agente. A configuração e o transporte diferem entre Claude, Codex e ACP. A execução precisa estar associada à conta, sessão e turno corretos; cancelamento deve alcançar trabalho ativo quando possível.

## 4. Proposta de componentes e dados para uma réplica

```text
provider_runtimes: provider, versão, executável, origem, integridade, estado
provider_accounts: id, provider, rótulo, tipo, diretório/referência, estado
agents: id, provider, conta/pool, modelo, instruções, workspace, acesso
conversations: id, agent_id, estado
provider_sessions: conversation_id, provider, account_id, external_id, estado
turns: id, conversation_id, external_turn_id, estado, timestamps
messages/events: conversation_id, turn_id, sequência, tipo, payload sanitizado
```

Modelo inicial, sujeito a adaptação. Guardar separadamente metadados e segredos. Os IDs externos não devem ser usados como caminhos sem validação. Cada processo recebe apenas o ambiente que precisa; filtros e permissões de arquivo devem ser compatíveis com a plataforma. Isolamento contra processos do mesmo usuário requer mecanismos adicionais, como usuários ou containers separados.

```text
Cliente → API → fila por conversa → escolher conta → obter cliente da conta
→ abrir/retomar sessão externa → iniciar turno → normalizar eventos
→ persistir e transmitir → concluir / interromper
```

**Concorrência:** serializar turnos da mesma conversa enquanto o provider exigir; permitir conversas independentes quando suportado. Usar uma única fonte de verdade para estado do turno, transições atômicas e IDs de correlação. Tratar eventos duplicados e atrasados e definir recuperação após queda. Uma fila persistida não garante execução exatamente uma vez: registrar se a operação começou e se existem efeitos externos antes de decidir reexecutar.

**Ciclo de vida:** o gerenciador deve conhecer os processos por provider e conta, sua versão e sessões ativas; drenar `stderr`, impor tempo de inicialização e limpar processos filhos de forma apropriada ao sistema operacional. Fechar um processo ocioso só quando não houver turno nem trabalho de fundo que precise dele.

## 5. Plano por fases

### F0 — Delimitar a referência e o laboratório

- Fixar commit OpenBot, versão de CLI/SDK, sistema operacional e modo de instalação; guardar links e limitações.
- Ler README, documentação Docker e servidor, drivers, cliente Codex e store de contas.
- Preparar laboratório com dados e contas de teste, sem tocar contas de produção. Se usar Docker, definir volume persistente e configuração de rede.
- **Aceite:** mapa das entidades e tabela de suporte por provider revisados; diferenças entre pasta, processo, sandbox e container documentadas.

### F1 — Runtime e inventário

- Detectar executável e versão; implementar estados de instalação e erros.
- Implementar download gerenciado para uma plataforma, verificação disponível na origem oficial, extração segura e staging.
- Testar interrupção de download e atualização enquanto um cliente está ativo.
- **Aceite:** versão correta detectada; falhas não ativam instalação incompleta; reinício conserva uma versão funcional.

### F2 — Duas contas Codex

- Criar ID e diretório privado por conta adicional; iniciar login oficial com `CODEX_HOME` correto.
- Consultar estado de cada conta e permitir seleção explícita em cada agente. Não expor tokens na interface ou logs.
- Testar logins A e B, reinício do serviço e logout apenas de B.
- **Aceite:** ambas as contas ficam identificáveis e utilizáveis independentemente; login/logout B não altera o estado de A. Verificar efetivamente a identidade pelo resultado oficial de cada CLI, sem imprimir segredos.

### F3 — Processo e protocolo Codex

- Iniciar `app-server` para a conta escolhida; completar handshake da versão instalada.
- Implementar transporte JSON por linha, correlação de IDs, timeouts, pedidos do servidor e eventos de erro.
- Usar um servidor falso determinístico para fragmentação de mensagens, erro de protocolo, queda e timeout; fazer uma rodada real com conta de teste.
- **Aceite:** mensagens são correlacionadas sem mistura entre contas; processos mortos e requisições pendentes têm desfecho claro.

### F4 — Conversas persistentes e turnos

- Persistir vínculo entre conversa, conta e sessão externa; criar, retomar e interromper turnos.
- Apresentar streaming de eventos; definir concorrência por conversa e guardar conclusão/erro.
- Testar restart do orquestrador, fim de processo ocioso, retomada e cancelamento durante uma ferramenta.
- **Aceite:** uma segunda mensagem retoma a conversa correta após reinício; não há resposta de A em B nem reexecução silenciosa de efeito externo.

### F5 — Ferramentas e sandbox

- Conectar uma ferramenta MCP de teste, com autorização e resultado vinculados ao turno.
- Escolher e implementar o nível efetivo de acesso ao workspace para cada provider; verificar acesso a caminhos fora da área permitida e casos de links simbólicos.
- Testar falha, timeout, cancelamento e tentativas de acesso fora do escopo. Avaliar proteção de credenciais entre contas separadamente do workspace.
- **Aceite:** uma ferramenta aprovada funciona de ponta a ponta; chamadas negadas falham de forma observável e o limite de acesso anunciado corresponde ao que foi testado.

### F6 — Claude e outros providers

- Implementar driver Claude com SDK e fluxo de autenticação suportados; mapear sessão e eventos para o contrato comum.
- Rodar a mesma matriz de testes de conta, reinício e cancelamento, documentando diferenças e capacidades ausentes.
- Só então avaliar ACP para um agente específico e testar suas extensões.
- **Aceite:** a interface comum opera com ambos os providers sem esconder limitações reais de cada um.

### F7 — Pool e operação

- Adicionar pool somente depois de estabilizar conta explícita; testar seleção por disponibilidade e modelo, limites e concorrência.
- Definir comportamento de troca de conta/sessão e política para erros antes e depois de efeitos externos.
- Adicionar métricas de estado, diagnóstico sanitizado, gestão de versões e procedimentos de recuperação.
- **Aceite:** uma simulação de limite demonstra a política escolhida sem misturar histórico ou executar duas vezes uma ação já realizada.

## 6. Matriz mínima de verificação

| Cenário | Resultado esperado |
| --- | --- |
| Dois logins do mesmo provider | Identidades e diretórios distintos; o mesmo binário pode ser usado |
| Login B depois de A | A continua conectada e não passa a usar as credenciais de B |
| Agentes A e B simultâneos | Eventos, modelo, conta e sessão corretos em cada conversa |
| Reinício do serviço | Metadados e sessões persistem; processos são recriados quando necessário |
| CLI encerra durante resposta | Turno termina em erro ou estado recuperável explícito; requisições não ficam pendentes indefinidamente |
| Interrupção com ferramenta ativa | Comportamento observado e descrito; confirmar se processo e trabalho remoto realmente param |
| Logout de B | B deixa de autenticar; A continua funcional |
| Atualização interrompida | Runtime válido anterior continua utilizável |
| Workspace restrito | Testes reais de leitura/escrita dentro e fora do escopo, incluindo links simbólicos |
| Troca de conta por pool | Política de sessão e de reexecução aplicada sem misturar históricos |

## 7. Questões a decidir antes de produção

1. O objetivo é apenas controlar contas autorizadas do próprio usuário, ou haverá usuários distintos compartilhando a infraestrutura? Isso define a necessidade de isolamento entre usuários.
2. A instalação alvo usa serviço no host ou Docker? Qual usuário executa os agentes, quais volumes são montados e qual rede é exposta?
3. Quais providers e versões oferecem APIs/SDKs estáveis e compatíveis com o tipo de login desejado? Validar também as condições de uso vigentes.
4. Que política será adotada para acesso a arquivos, rede, ferramentas, logs e credenciais? Quais garantias são realmente verificáveis em cada plataforma?
5. Qual comportamento é aceitável quando uma conta atinge limite, uma sessão não pode ser retomada ou um turno cai depois de executar uma ação?
6. Quais partes devem ser integradas ao Neo e quais devem ser apenas estudadas? Este plano não pressupõe mudança arquitetural aprovada.

## 8. Fontes prioritárias

- [README e alerta de permissões](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/README.md)
- [Servidor self-hosted](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/self-hosted-server.md) e [Docker](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/docker.md)
- [Arquitetura dos providers](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/providers.md)
- [Runtime manager](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/main/provider-runtime-manager.ts) e [descritores](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/main/provider-runtime-descriptors.ts)
- [Contas](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/provider-accounts.ts), [store](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/provider-account-store.ts) e [pool](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/provider-account-pool.ts)
- [Contrato AgentClient](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent-client.ts), [drivers](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/provider-drivers.ts), [Codex](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/app-server-client.ts), [Claude](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/claude-client.ts) e [ACP](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/acp-client.ts)
- [Sandbox de workspace](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/workspace-sandbox.ts) e [sessões do provider](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/database/provider-sessions.ts)

## 9. Criação do bot: perfil, workspace e configuração

Nesta seção, **bot** e **agente** significam o mesmo objeto do OpenBot. A referência continua sendo o commit fixado no início do documento. O fluxo descrito nesta seção deve ser lido junto de [Agent profiles](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/agents.md#prompt-driven-agent-profiles) e do [código de instruções](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/developer-instructions.ts).

### 9.1. O que compõe um bot

Um bot não é apenas uma pasta ou um arquivo de prompt. Ele reúne dados em diferentes camadas:

| Camada | Conteúdo | Escopo e localização observados |
| --- | --- | --- |
| Perfil | ID, nome, título, descrição, avatar e opções do agente | Registro do aplicativo; a projeção SQLite `projection_agents` contém `agent_json` |
| Execução | Provider, modelo, esforço, conta, permissões e outras opções | Configuração do agente e serviços de execução |
| Instruções permanentes | Persona, estilo e orientações de trabalho detalhadas | `AGENTS.md` no workspace; `CLAUDE.md` se for o arquivo existente aplicável |
| Memórias | Informações persistentes e escolhas de inclusão no contexto | Armazenamento de memórias do agente, separado do arquivo de instruções |
| Skills | Competências instaladas ou encontradas no workspace, mais aquelas disponibilizadas pelo ambiente do host | Pastas de skills e biblioteca compartilhada, conforme seção 10 |
| Conversas e sessões | Mensagens, turnos e IDs externos | Banco e armazenamento dos providers; ver seções anteriores |
| Apps e ferramentas | Servidores MCP e ferramentas internas disponibilizados para o agente | Configuração do host e regras de acesso por agente |

A tabela de projeção e sua leitura podem ser verificadas em [agent-roster.ts](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/database/agent-roster.ts) e na [migração inicial](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/migrations/0008-baseline.ts). O banco não é o único local relevante: o workspace, as skills e outros dados têm seus próprios arquivos.

### 9.2. Como o agente é criado

O OpenBot permite criar agentes a partir de uma conversa por `openbot.create_agent`. A ferramenta cria um colega persistente com instruções e uma primeira tarefa; a configuração pode ser alterada depois por `openbot.update_profile`. O serviço valida os parâmetros e os modelos antes de efetivar a criação. O agente criador também pode instalar skills locais para outro agente usando o respectivo `agentId`.

Um fluxo conceitual para estudar é:

```text
Pessoa descreve o papel desejado
→ agente existente prepara nome, título e instruções
→ chama create_agent com os dados aceitos
→ serviço valida provider, modelo e opções
→ cria o workspace e o registro persistente
→ organiza o perfil / primeira mensagem segundo o fluxo de criação
→ outras ferramentas instalam skills e configuram recursos
→ na primeira conversa, o driver recebe contexto e configurações do bot
```

Se provider e modelo não forem especificados, a documentação descreve a herança do provider, modelo e esforço do agente chamador, sujeita às verificações de disponibilidade; há exceções quando o catálogo não está disponível. Um bot criado por outro herda limites de acesso e Computer Use do criador; o agente não pode ampliar permissões por si mesmo.

**Detalhe importante:** a documentação também descreve endpoints de geração de perfil com uma etapa de rascunho/revisão e recuperação de falhas. Esses endpoints são um caminho específico; não generalizar que toda criação usa o mesmo diálogo de revisão. Nesse fluxo, há marcador de criação, limpeza de criações incompletas e recibos para repetição após perda da resposta. Ver [agents.md](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/agents.md#agent-instruction-file) e [profile-generation.ts](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/profile-generation.ts).

**Para replicar:** definir uma operação `createAgent` que gere ID estável, valide entradas, crie pasta e registro, aplique limites iniciais e registre o resultado de modo recuperável. Em falha entre criação de pasta e gravação do banco, limpar ou reconciliar o que ficou incompleto. `createAgent` deve ser idempotente quando o mesmo pedido for repetido após timeout.

### 9.3. Papel, personalidade e “soul”

**Não encontrei evidência de que o OpenBot use um `SOUL.md` próprio como arquivo universal para todos os bots.** No commit analisado, a documentação diz que as regras permanentes do agente — persona, estilo e passos — ficam em **`AGENTS.md`**, ou em `CLAUDE.md` quando esse é o arquivo existente aplicável. O provider Hermes pode ter seu próprio `SOUL.md`; é estado específico do Hermes, não prova de um formato geral do OpenBot. Fontes: [agent instruction file](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/agents.md#agent-instruction-file) e [Hermes](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/providers.md#hermes).

A identidade é composta por várias fontes:

1. **Comportamento base do produto:** instruções definidas no código, inclusive orientações gerais, regras e estilo. Ver [openbot-personality.ts](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/openbot-personality.ts).
2. **Perfil do bot:** nome, título e descrição entram em um bloco `agent_profile` das instruções. A descrição é um resumo curto, também apresentado a outros agentes; a documentação informa limite de 2.000 caracteres.
3. **Arquivo do workspace:** as regras detalhadas de persona e trabalho ficam em `AGENTS.md`/`CLAUDE.md`. Ao salvar, OpenBot usa o arquivo existente apropriado ou cria `AGENTS.md`; recusa links que saem do workspace e controla conflitos de edição.
4. **Comportamento compartilhado do servidor:** configurações opcionais “About me” e “Rules for every agent” são armazenadas em `openbot-server-shared-instructions-v1.json` e incluídas no contexto quando habilitadas. O perfil e o arquivo do agente prevalecem sobre essas instruções compartilhadas onde há divergência, conforme o prompt descrito na documentação.
5. **Memórias e contexto do turno:** o OpenBot pode acrescentar memórias e informações dinâmicas ao contexto. Isto não equivale a alterar automaticamente a persona em arquivo.

Quando o provider lê o arquivo de instruções por conta própria, o OpenBot aproveita esse comportamento. Quando não lê, o ciclo de vida pode acrescentar o texto às instruções, sujeito ao limite descrito na documentação. Mudanças relevantes podem exigir descarregar/renovar uma sessão para que o próximo turno receba o novo contexto. Ver [workspace-instructions.ts](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/workspace-instructions.ts) e [developer-instructions.ts](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/developer-instructions.ts#L489).

**Para replicar:** separar `profile` estruturado, arquivo de instruções longas, regras globais e memória. Montar o contexto de forma determinística e com precedência explícita. Detectar alteração concorrente no arquivo; evitar sobrescrever edições do usuário. Se um provider mantiver instruções em cache, invalidar ou recriar a sessão conforme sua API.

## 10. Skills: arquivos, instalação e compartilhamento

### 10.1. O que é uma skill e quantos arquivos ela tem

Uma skill segue a especificação Agent Skills: é **uma pasta com pelo menos um arquivo `SKILL.md`**. Não existe um número fixo de arquivos. Uma skill simples pode ter somente `SKILL.md`; outra pode incluir scripts, referências, templates, dados e outros recursos necessários à tarefa.

Exemplo ilustrativo, não um diretório obrigatório nem contagem fixa do OpenBot:

```text
pesquisa-contratos/
├── SKILL.md                  # obrigatório: identificação e instruções
├── references/               # opcional: documentação para consulta
│   └── criterios.md
├── scripts/                  # opcional: programas auxiliares
│   └── extrair.py
└── assets/                   # opcional: modelos ou outros recursos
    └── modelo.md
```

`SKILL.md` contém frontmatter YAML com `name` e `description`, seguido pelo corpo em Markdown com orientações de uso. No OpenBot, a documentação exige `name` correspondente ao nome da pasta e `description` de 1 a 1.024 caracteres. Os outros arquivos só existem quando a skill precisa deles; seu nome e conteúdo dependem da própria skill. Ver [skill folders](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/skills-and-plugins.md#skill-folders-and-mcp-configuration).

Exemplo mínimo ilustrativo:

```markdown
---
name: pesquisa-contratos
description: Use para localizar e organizar informações em contratos.
---

# Pesquisa de contratos

Leia o documento indicado, registre as cláusulas relevantes e cite a origem.
```

Uma skill é principalmente instrução e recursos para o agente; ela não cria automaticamente uma conexão autenticada com um serviço externo. Isso é papel de uma integração ou ferramenta disponível ao agente.

### 10.2. Onde ficam e como são vinculadas a cada bot

Para skills que o OpenBot instala, ele copia os arquivos para **dois diretórios dentro do workspace daquele agente**, para atender à descoberta dos providers:

```text
<workspace-do-bot>/
├── .agents/skills/<slug>/SKILL.md   # cópia para providers que leem .agents
├── .claude/skills/<slug>/SKILL.md   # cópia para Claude e outros compatíveis
└── .openbot/skills-lock.json        # registro de instalação e hashes
```

As duas pastas são **cópias**, não links, segundo a documentação. A skill pode ter outros arquivos além do `SKILL.md` em ambas as cópias. Skills desativadas ficam em `.openbot/skills-disabled/`; uma skill bundled pode ter marcador `.openbot-managed.json`. Esses arquivos de gestão não são uma contagem universal do conteúdo de uma skill, nem existem obrigatoriamente em uma skill criada fora do instalador.

Assim, se instalar a skill X para o bot A, isso não significa que o bot B receba automaticamente a instalação no workspace dele. Cada bot pode ter conjunto e revisão diferentes. O instalador registra hashes e evita remover arquivos de skill que tenham sido modificados pelo usuário.

### 10.3. O que é compartilhado entre bots

Há três situações diferentes:

| Origem | Compartilhamento | Como chega ao bot |
| --- | --- | --- |
| Skill instalada no workspace | Instalação específica do agente | Cópias nas pastas `.agents` e `.claude` daquele workspace |
| Biblioteca local do OpenBot | Catálogo e revisões compartilhados no host; instalação é por agente | Publica uma revisão em `local-skills/<id>/<revisão>/bundle.zip`; instala a revisão escolhida no workspace do agente |
| Skill do home do usuário, como `~/.agents/skills` | Compartilhada no ambiente do host para agentes que a recebem | Provider lê nativamente, recebe via plugin ou por instruções, conforme o driver |

A [biblioteca local](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/skills-and-plugins.md#local-skill-library) mantém revisões imutáveis; publicar uma revisão nova **não atualiza automaticamente** as cópias já instaladas nos outros agentes. Há verificação de revisão esperada e serialização de operações. As skills da pasta home são lidas, mas o OpenBot não as escreve nesse fluxo.

Os providers têm regras diferentes de descoberta. Para Claude, OpenBot constrói um plugin para disponibilizar skills de `~/.agents/skills`; para alguns clientes que não as descobrem nativamente, inclui uma lista e caminhos nas instruções. A descoberta não garante que o modelo usará a skill em todo pedido. Skills colocadas manualmente no workspace são detectadas como skills de workspace, com comportamento de gestão diferente das instaladas pelo OpenBot.

Em canais com vários bots, a interface pode listar skills dos participantes. Uma referência chega pelo nome: um bot que não tenha aquela skill não passa a possuí-la apenas porque outro membro do canal a tem.

### 10.4. Ciclo de criação e distribuição para replicar

```text
Autor prepara pasta com SKILL.md e recursos opcionais
→ validar frontmatter, nomes, limites e caminhos
→ empacotar revisão imutável na biblioteca compartilhada
→ usuário escolhe quais bots receberão a revisão
→ copiar para os diretórios necessários ao provider
→ registrar versão e hashes por bot
→ habilitar/desabilitar/atualizar de forma controlada
```

**Proposta:** um manifesto por instalação deve identificar origem, revisão, arquivos e hashes; instalação deve ser atômica e evitar links ou caminhos que escapem da pasta destino. Atualização deve detectar mudanças locais e oferecer um resultado explícito de conflito. Manter cópias isoladas por bot e permitir compartilhar a *origem* na biblioteca, sem confundir catálogo compartilhado com instalação automática.

## 11. Exportação, importação e compartilhamento do bot

Existem dois recursos distintos no OpenBot:

### 11.1. Transferência por arquivo ZIP

[Instance transfer](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/agents.md#instance-transfer) exporta agentes selecionados e, opcionalmente, arquivos e configurações do servidor. O formato contém um manifesto `openbot-transfer.json` e pastas de agentes. Estrutura conceitual:

```text
transferencia.zip
├── openbot-transfer.json
├── agents/<chave>/
│   ├── avatar.<ext>          # se existir
│   ├── skills/<slug>/...     # conteúdo exportado das skills
│   └── workspace/...         # quando arquivos forem incluídos
└── shared/...                # quando aplicável
```

O manifesto identifica formato e versão e descreve agentes, configurações e outros itens. Pode incluir perfil, provider/modelo, rotinas e memórias; arquivos do workspace dependem da opção selecionada. O conteúdo e os limites variam conforme tipo de exportação, opções e versão do cliente. O histórico também é opcional e, no commit analisado, sua disponibilidade difere entre transferência local e remota.

**Atenção para a personalidade:** o perfil faz parte dos dados do agente, mas o `AGENTS.md` é um arquivo do workspace. Portanto, ao planejar uma transferência, conferir se a opção de incluir arquivos foi escolhida e se o arquivo está presente no pacote; não presumir que exportar somente o perfil leve todas as instruções detalhadas.

O export tenta excluir segredos: valores sensíveis de MCP e providers são limpos, e sessões de contas, tokens, dados de navegador e outras conexões não são exportados. O importador valida o arquivo e recria recursos; servidores MCP importados entram desativados e podem precisar de nova configuração/login. Alguns caminhos e tipos de arquivo são excluídos. O pacote precisa ser tratado como dados vindos de fora, nunca como autorização para executar comandos nele contidos.

### 11.2. Template compartilhável por link

Um [agent template](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/agents.md#agent-templates) é outra forma de distribuição: publica um snapshot com nome, título, instruções, avatar, rotinas, referências de versões de skills do Marketplace e texto `SKILL.md` de skills locais. **Não inclui arquivos do workspace nem memórias**; não equivale a um backup integral do bot. O link abre uma prévia e não instala sozinho.

**Para replicar:** criar formatos separados para backup/transferência e template público. Versionar o manifesto, listar inclusões e exclusões, validar os arquivos antes de importar, recriar IDs e relacionamentos, oferecer prévia e deixar integrações importadas desabilitadas até serem revisadas. Não exportar credenciais; pedir novo login. Testar especificamente se as instruções detalhadas estão incluídas quando arquivos do workspace forem selecionados.

## 12. Apps e integrações para vários bots

### 12.1. Catálogo, app e servidor MCP

No OpenBot, um plugin de catálogo pode agrupar um **app/servidor MCP**, skills associadas e informações de apresentação. O catálogo é distribuído pelo serviço de contas e armazenado em cache. Ao instalar uma entrada, o OpenBot registra o app como servidor MCP de escopo do host e instala as skills fixadas no agente escolhido. Isso não significa que as skills do plugin sejam automaticamente instaladas em todos os demais bots. Ver [plugin distribution](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/skills-and-plugins.md#plugin-distribution).

Os servidores MCP cadastrados são mantidos em `projection_mcp_servers` no SQLite. Na inicialização da sessão, o OpenBot entrega ao driver as configurações aplicáveis ao agente, em vez de simplesmente gravar o mesmo arquivo de configuração nativo em cada provider. O formato de entrega muda conforme Codex, Claude ou ACP.

```text
Catálogo → instalar app → registrar servidor MCP no host
                           ├── autenticação e estado no host
                           ├── política: quais bots podem usar
                           └── skills instaladas no bot escolhido

Bot autorizado → sessão do provider recebe servidor/ferramentas
               → chama ferramenta → resultado volta ao mesmo turno
```

### 12.2. Compartilhamento e controle de acesso

O servidor MCP é um recurso do host, mas sua distribuição para agentes é controlada por [MCP access](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/integrations.md#who-gets-each-mcp-server): `agents: null` permite o servidor a todos os agentes, inclusive novos; uma lista explícita o limita aos agentes nela presentes. As regras de quem pode administrar ou usar o servidor também dependem de membro e papel. As capacidades disponíveis e o comportamento de versões antigas devem ser conferidos no host real.

Para apps HTTP com OAuth, o host mantém a autorização e pode entregar ao provider uma rota de proxy local por agente. O proxy acrescenta a credencial necessária ao contato com o servidor remoto; o token OAuth bruto não é entregue ao agente nesse fluxo. Alterar a lista de agentes pode exigir uma nova sessão do provider. Detalhes, exceções e servidores internos estão em [integrations.md](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/integrations.md#how-an-agent-reaches-a-signed-in-mcp-server). Não extrapolar essa proteção para qualquer comando `stdio` ou outra integração: cada transporte tem seu tratamento.

Uma mesma integração HTTP compatível pode ter várias contas de serviço. O OpenBot mantém registros e logins separados; o fragmento local usado para distinguir a conta não é enviado ao servidor remoto. Isso é diferente de várias contas **do provider de IA**: uma é a conta do modelo; outra é a conta de um app conectado, como um serviço externo.

**Para replicar:** manter registro único do app, conexões separadas por identidade, política explícita `app × agente`, armazenamento seguro de credenciais e uma camada de entrega compatível com cada driver. Validar o acesso no servidor, não apenas na interface. Revogar ou desabilitar deve impedir novas chamadas; auditar por agente e operação sem registrar tokens nem conteúdo sensível desnecessário.

## 13. Etapas adicionais para replicar bots, skills e apps

### F8 — Criação e identidade do bot

- Implementar cadastro de perfil, workspace, instruções permanentes e memória como componentes distintos.
- Construir o contexto do provider com precedência documentada, perfil, regras compartilhadas e leitura do arquivo de instruções quando necessário.
- Testar criação interrompida, repetição após timeout, edição concorrente e atualização de instruções numa sessão já aberta.
- **Aceite:** dois bots com papéis diferentes respondem com o próprio perfil; reinício mantém identidade; alteração de um não muda o outro.

### F9 — Biblioteca e skills por bot

- Validar e versionar bundles com `SKILL.md` e recursos opcionais; registrar hashes de instalação por bot.
- Instalar uma mesma revisão para A e B e uma segunda skill só para A. Prever descoberta específica de cada provider.
- Testar revisão nova, alteração local, desabilitação, remoção e skills globais do home.
- **Aceite:** A e B podem ter versões diferentes; atualizar A não altera B; skill exclusiva de A não aparece como instalada em B; conflitos não apagam edição local.

### F10 — Transferência e templates

- Definir manifesto versionado e opção explícita de incluir workspace; exportar perfil, instruções, skills, memórias e histórico conforme as escolhas do usuário.
- Separar template público de backup; eliminar segredos e validar ZIP e caminhos.
- Importar em ambiente de teste sem conexões ativas; reconstruir IDs e pedir novos logins.
- **Aceite:** comparar antes/depois perfil, arquivo de instruções incluído, skills e memórias escolhidas; verificar que tokens não estão no arquivo e apps não executam na importação.

### F11 — Apps compartilhados com acesso por bot

- Criar catálogo, registro de servidor MCP, conexão autenticada e lista de agentes autorizados.
- Entregar o servidor apenas às sessões permitidas, por protocolo apropriado; revogação deve impedir chamadas seguintes.
- Testar app disponível para A e negado para B; depois liberar B, renovar a sessão e testar novamente. Separar duas contas da integração quando suportado.
- **Aceite:** o controle é aplicado pelo host, não apenas escondido na UI; credenciais não aparecem em respostas, logs ou pacote de exportação.

## 14. Camada que controla a CLI: caminho completo do chat

A análise abaixo acompanha o OpenBot no commit fixado na abertura. Os nomes de métodos externos e capacidades dependem da versão do provider; os trechos de fluxo são conceituais, não um contrato universal entre CLIs.

### 14.1. Visão geral: não é automação de terminal

Para Codex e Claude, o OpenBot conversa com interfaces programáticas, sem precisar reconhecer texto pintado no terminal:

```text
Chat / evento recebido
  → mailbox e fila persistente
  → selecionar agente, conta, provider e sessão
  → preparar conteúdo, anexos e contexto
  → driver do provider
      Codex: App Server ↔ JSON-RPC por stdio
      Claude: SDK ↔ processo Claude Code
      ACP: cliente ACP ↔ processo de agente/adaptador
  → receber respostas, notificações e solicitações
  → atualizar estado, mensagens e interface
  → quando necessário responder ao provider com aprovação, resposta ou resultado
```

O [contrato AgentClient](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent-client.ts) oferece `request`, `notify`, `respond` e eventos de `request` e `notification`. Cada driver implementa a tradução para o mecanismo do seu provider. Isso é uma abstração própria do OpenBot, sobre os protocolos e SDKs existentes.

### 14.2. Da mensagem à fila e à sessão

1. A mensagem vira uma **delivery** com ID, remetente, destinatário, texto e possíveis anexos; o mailbox/fila coordena a ordem de processamento.
2. O [DrainScheduler](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/drain-scheduler.ts) busca o próximo trabalho, marca a entrega como iniciando, valida anexos, obtém o agente e o cliente apropriado.
3. O [ThreadLifecycle](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/thread-lifecycle.ts) cria ou retoma a sessão externa e resolve seu vínculo com a conversa do OpenBot.
4. O scheduler prepara `input`, diretório de trabalho, modelo, esforço, permissões e política de sandbox e chama `turn/start` através do cliente. Campos internos comuns são traduzidos pelo cliente apropriado; não assumir que todos eles chegam literalmente a todos os providers.
5. Para uma sessão substituída, troca de provider ou recuperação que exija handoff, o código pode acrescentar um pacote de histórico/contexto antes da mensagem atual. Isso é uma construção do OpenBot e não uma garantia de que o estado privado da CLI original seja transferível.

O scheduler também diferencia mensagens de pessoa, agente, rotina e canal; o texto exibido na conversa e a entrada construída para execução não precisam ser idênticos. Para investigar os detalhes: [drain-scheduler.ts, preparação e início do turno](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/drain-scheduler.ts#L1038) e [delivery-content.ts](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/delivery-content.ts).

### 14.3. Onde e como o contexto extra é injetado

Há mais de um ponto de enriquecimento. Não é um único interceptador genérico que concatena tudo sempre:

| Momento | Conteúdo | Caminho observado |
| --- | --- | --- |
| Início ou configuração da sessão | Instruções de produto, perfil, identidade, regras, workspace e opções do agente | `developerInstructionParts` e `ThreadLifecycle` |
| Antes de um turno | Mensagem, anexos, contexto de canal/rotina e eventual handoff | `DrainScheduler`, `deliveryPromptInput` e `inputForThread` |
| Antes de escrever `turn/start` do Codex | Blocos de contexto variáveis ainda necessários para aquela sessão | `CodexAppServerClient.#wireParams` e `TurnContext` |
| Em interação de ferramenta | Dados ou resultados trazidos por ferramenta/MCP | chamada do provider → roteador/servidor → resposta correlacionada |

No caso concreto do Codex, [`#wireParams`](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/app-server-client.ts#L652) chama `TurnContext.take(threadId)` antes de enviar `turn/start`. Se houver blocos, insere itens de texto **antes** dos itens de entrada que já estavam no pedido. Esses blocos podem abranger atualizações de identidade/contexto do agente, memórias, colegas de seção, instruções do workspace, disponibilidade de logins, lembretes e notas de parada, conforme o estado aplicável.

[`TurnContext`](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/turn-context.ts) acompanha, por thread, o valor atual e o já entregue de várias dessas categorias. Após certas situações, como retomada, reversão ou compactação, há lógica para reenviar ou restaurar o que for necessário. A documentação explica um motivo: `thread/resume` do Codex não aplica `developerInstructions` como uma criação nova, então o contexto variável é tratado também nos turnos. Ver [providers.md](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/providers.md).

Exemplo ilustrativo da intenção, **não payload oficial nem formato exato de todas as tags**:

```text
[bloco preparado pelo produto: perfil ou mudança relevante]
[bloco preparado pelo produto: memória permitida e atualizada]
[mensagem do usuário: "Analise este contrato"]
[anexo, quando suportado]
```

O OpenBot também redige/escapa algumas informações ao construir instruções. Isso reduz problemas específicos, mas não transforma conteúdo externo ou mensagens de usuário em instruções confiáveis. Na réplica, manter origem e prioridade de cada conteúdo explícitas e tratar arquivos e resultados externos como dados não confiáveis.

### 14.4. Transporte do Codex e correlação

O [CodexAppServerClient](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/app-server-client.ts#L215) inicia `codex app-server --listen stdio://`; escreve JSON com quebra de linha em `stdin`, recebe chunks de `stdout`, os divide em mensagens e trata `stderr` como diagnóstico. Em termos de JSON-RPC:

- **Pedido do OpenBot com ID:** o cliente registra uma operação pendente; quando chega a resposta de mesmo ID, resolve ou rejeita a operação.
- **Notificação sem ID enviada pelo provider:** representa um evento, como início ou conclusão de item ou trecho de mensagem; segue para o ciclo de vida e a interface.
- **Pedido do provider com ID:** exige uma resposta do OpenBot. O cliente associa o ID externo a um ID interno e emite `request` para o roteador; depois, `respond` ou `respondError` devolve o resultado ao ID original.

O cliente associa pedidos a `threadId` e `turnId` quando disponíveis. Para chamadas `item/tool/call`, cria sinal de cancelamento, permitindo encerrar trabalho do lado do host quando o turno é interrompido. Pedidos ou eventos que chegam depois de um turno abandonado recebem tratamento específico. Ver [tratamento de mensagens](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/app-server-client.ts#L780).

**Para replicar:** não ler `stdout` como se cada chunk fosse uma mensagem completa. Preservar buffer, limite de tamanho, IDs em ambos os sentidos, timeouts e limpeza de operações pendentes. Tratar resultado/erro, EOF, encerramento inesperado, chamadas tardias e concorrência entre sessões. `stderr` não deve ser concatenado ao fluxo JSON.

### 14.5. Como monitora resposta e progresso

[`TurnLifecycle`](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/turn-lifecycle.ts#L1943) recebe notificações normalizadas e as associa ao turno/conversa. Exemplos observados no caminho Codex:

- `turn/started`: turno em andamento;
- `item/agentMessage/delta`: fragmento de texto da resposta;
- `item/started` e `item/completed`: início e fim de itens, que podem representar ferramentas ou outras atividades;
- eventos de uso de tokens, avisos e erros;
- `turn/completed`: conclusão com estado do turno.

O lifecycle mantém e atualiza o estado do chat, agrupa fragmentos, acompanha itens e propaga eventos para a camada de conversa. Há eventos também para reasoning/summary, mas disponibilidade, conteúdo e exibição variam por provider e configuração; não assumir que se recebe raciocínio privado completo. O código possui ainda tratamento para falhas, estado incompleto, interrupção e eventos atrasados.

### 14.6. Como trata interações pedidas pela CLI

O [OpenBotToolRouter](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/openbot-tool-router.ts#L864) recebe requisições do provider e encaminha conforme o método:

| Solicitação | Tratamento observado |
| --- | --- |
| Aprovação de comando | `item/commandExecution/requestApproval` → registro/superfície de aprovação |
| Aprovação de alteração de arquivo | `item/fileChange/requestApproval` → aprovação de file change |
| Aprovação de permissões | `item/permissions/requestApproval` → tratamento de permissão |
| Chamada de ferramenta do host | `item/tool/call` → validar parâmetros, localizar ferramenta, executar e responder |
| Pergunta ao usuário | `item/tool/requestUserInput` → apresentar pergunta e devolver resposta |
| Formulário ou consentimento MCP | `mcpServer/elicitation/request` → tratamento de elicitation |
| Método não reconhecido | responder erro de método não implementado |

A [`AttentionRegistry`](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/attention-registry.ts) mantém e apresenta interações pendentes. Políticas de permissão podem levar a decisões diferentes; a existência do roteador não significa que toda ação sempre peça confirmação.

No Claude, callbacks do SDK como `canUseTool`, pedidos de input e elicitation são convertidos para pedidos internos compatíveis com a mesma camada de roteamento. O [cliente ACP](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/acp-client.ts) também traduz pedidos de aprovação e input. A semântica de uma aprovação depende do provider; não presumir que as opções sejam intercambiáveis sem tradução.

**Para replicar:** cada solicitação pendente deve guardar ID, provider, conta, sessão, turno, tipo, prazo e opções; aceitar resposta apenas uma vez e somente de quem pode responder. Cancelamento ou morte do processo deve encerrar a espera e evitar resposta tardia aplicada ao turno errado. Em ferramentas externas, o resultado deve voltar ao provider, não apenas aparecer no chat.

### 14.7. Cancelamento, queda e retomada

O cancelamento pede `turn/interrupt` no caminho Codex e também sinaliza chamadas do host associadas ao turno. Um pedido de interrupção pode falhar ou não parar um processo remoto ou trabalho destacado; o resultado precisa ser observado. O OpenBot rastreia sessões ociosas e processos e possui procedimentos de liberação e retomada; isso não equivale a garantir execução exatamente uma vez depois de uma queda.

Para uma réplica, testar separadamente: interromper geração; interromper ferramenta local; interromper chamada MCP externa; CLI morrer com pergunta aguardando resposta; reconectar ao chat; reiniciar o serviço; retomar sessão existente; e lidar com evento atrasado. Quando uma ação externa já pode ter acontecido, reconciliar seu estado antes de tentar novamente.

## 15. Bibliotecas e projetos existentes para essa camada

Pesquisa em repositórios e READMEs no momento deste estudo. Os itens abaixo resolvem partes diferentes do problema; a lista não prova cobertura total nem equivalência com o OpenBot. Confirmar versão publicada, compatibilidade e licença antes de adotar.

| Projeto | O que oferece | Limite para o caso do Neo |
| --- | --- | --- |
| [ACP TypeScript SDK](https://github.com/agentclientprotocol/typescript-sdk) | SDK oficial para implementar cliente e agente ACP, com tipos, conexão, requisições e notificações. O OpenBot já usa esse SDK em seu cliente ACP. | É protocolo/SDK, não um produto que gerencia automaticamente contas, instalação, filas, contexto, persistência e UI. Negociar capacidades; ACP v2 está em preview no README consultado. |
| [codex-acp](https://github.com/agentclientprotocol/codex-acp) | Adaptador ACP que inicia o Codex App Server e traduz solicitações e eventos; README lista autenticação, ferramentas, permissões, sessões e MCP. | Uma camada adicional e possíveis diferenças/extensões em relação ao acesso direto ao App Server. Algumas capacidades dependem de negociação e versão. |
| [claude-agent-acp](https://github.com/agentclientprotocol/claude-agent-acp) | Adaptador ACP sobre Claude Agent SDK; README lista ferramentas, permissões, imagens, MCP e sessões. | Também exige verificar capacidades por versão, autenticação e licença/termos do SDK e do provider. Não elimina a gestão de bot, conta ou UI do produto. |
| [Codex SDK TypeScript](https://github.com/openai/codex/tree/main/sdk/typescript) | SDK oficial que inicia a CLI, mantém threads e fornece `runStreamed` com eventos estruturados. | É específico de Codex. O README consultado não prova paridade com o App Server para todas as interações e aprovações necessárias; validar antes de escolhê-lo como substituto. |
| [Claude Agent SDK TypeScript](https://github.com/anthropics/claude-agent-sdk-typescript) | SDK oficial para incorporar capacidades do Claude Code. O próprio OpenBot o usa para Claude. | Específico de Claude; verificar termos comerciais e capacidades da versão utilizada. |
| [Coder AgentAPI](https://github.com/coder/agentapi) | Projeto que expõe uma API HTTP para várias CLIs. | O README informa que está **descontinuado e sem manutenção**; serve como referência histórica, não como primeira escolha para uma integração nova. |

### 15.1. Caminhos práticos a comparar

**Opção A — ACP como camada comum:** cliente ACP + `codex-acp` + `claude-agent-acp`. Reduz a quantidade de protocolos que o Neo precisa implementar. O Neo ainda precisa gerenciar processos, autenticação por conta, escolha de sessão, estado, injeção de contexto, aprovação na interface, ferramentas, isolamento e recuperação. As funções extras ou proprietárias podem exigir extensões ou caminhos específicos.

**Opção B — Drivers nativos por provider:** Codex App Server diretamente e Claude Agent SDK, como no caminho principal observado no OpenBot. Permite acesso mais direto a recursos de cada provider, mas exige manter adaptadores e testes próprios para cada versão.

**Opção C — combinação:** ACP como interface padrão e drivers nativos apenas para capacidades que não forem adequadamente expostas por adaptadores. Isso requer matriz de capacidades e testes para evitar resultados diferentes sem aviso.

**Recomendação de estudo, não decisão final:** fazer uma prova de conceito pequena com ACP v1 e os dois adaptadores, usando duas contas de teste do mesmo provider; em paralelo, testar o App Server do Codex diretamente como referência. Comparar retomada, streaming, input do usuário, permissões, MCP, cancelamento, escolha de modelo, isolamento por conta e recuperação de falhas. Escolher depois de medir o que funciona nas versões fixadas. Não instalar nem executar esses projetos automaticamente em produção.

## 16. Fases adicionais para a camada de execução

### F12 — Rastrear mensagem e contexto

- Instrumentar IDs de mensagem, agente, conta, sessão e turno em ambiente de teste, sem registrar segredos.
- Registrar separadamente o texto exibido, a origem dos blocos injetados e o evento de despacho; não armazenar contexto sensível em log comum.
- Testar alteração de memória/instruções antes de um turno e após retomada ou compactação.
- **Aceite:** é possível demonstrar qual contexto foi enviado, em qual ordem e para qual sessão; A nunca recebe contexto de B.

### F13 — Prova de conceito ACP versus nativo

- Fixar versões e documentar plataformas, licenças e capacidades negociadas.
- Com cada caminho, criar sessão, enviar mensagem, receber streaming, executar ferramenta de teste, responder uma pergunta e cancelar.
- Repetir com duas contas e depois de encerrar/reiniciar o processo; registrar diferenças e recursos não suportados.
- **Aceite:** tabela baseada em testes reais, com comandos, versões e resultados, sem afirmar suporte apenas pelo README.

### F14 — Interações e falhas

- Criar simulador de provider que envie respostas fragmentadas, requisições concorrentes, aprovação, ferramenta, erro, EOF e resposta tardia.
- Implementar correlação bidirecional e estado durável de turno; testar cancelamento, timeout e execução externa parcialmente concluída.
- **Aceite:** cada pedido recebe no máximo uma resposta válida; não há mistura entre turnos, espera infinita ou repetição silenciosa de operação externa.

## 17. Canais: comunicação entre bots, respostas e memória

Esta seção examina o mesmo commit fixado no início. Trata-se de leitura estática do código e da documentação da versão, não de um teste da instalação da VPS. Canal é uma conversa compartilhada com membros, tarefas e um líder configurável; não é um processo único que contém todos os bots. Cada par canal/agente possui uma thread de execução própria, distinta da conversa direta do agente. O histórico da thread do provider também não é a fonte única do canal. Referências principais: [arquitetura de canais](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/channels-and-messaging.md#shared-channel-chats), [ChannelService](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/channel-service.ts), [ChannelStore](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/channel-store.ts) e [ferramentas do canal](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/channel-tools.ts).

### 17.1. Quem coordena e como um pedido chega a um bot

Há duas responsabilidades diferentes:

1. **Host/serviço do canal:** `ChannelService`, `ChannelStore`, mailbox e o scheduler de cada agente mantêm tarefas, responsáveis, dependências, filas, estados e recuperação. Essa coordenação continua sendo responsabilidade de código, mesmo que um bot decida o conteúdo de uma delegação.
2. **Líder do canal:** é um agente escolhido na configuração, não um processo especial permanentemente ouvindo todas as mensagens. Quando as regras diretas não resolvem o destino, o serviço usa provider, modelo e esforço do líder numa sessão separada, sem ferramentas de trabalho, para obter uma decisão estruturada de roteamento. O líder também pode receber e realizar trabalho como membro. Algumas escolhas do roteamento ficam visíveis como mensagem atribuída ao líder; isso não significa que ele executou todas as tarefas.

O serviço primeiro tenta seleção por destinatário explícito, contexto da resposta/tarefa, seguimento identificável e canal com um único membro disponível. Menções no começo, inclusive `@everyone`, podem selecionar vários membros sem essa chamada ao modelo. Quando precisa do modelo, o resultado é validado contra membros disponíveis; pedido ambíguo ou resultado inválido pode ir ao líder. Se o pedido exige roteamento e não há líder, fica bloqueado até existir um. As regras completas e exceções mudam com a versão; ver [seleção e roteamento](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/channels-and-messaging.md#shared-channel-chats).

Um pedido dirigido a vários membros cria **uma tarefa raiz por membro**, cada um com sua resposta. Inicialmente o pacote de um deles omite as respostas dos outros ao mesmo pedido, para permitir opiniões independentes. Isso é diferente de escolher um único responsável que recebe partes e as integra. Em uma delegação, o agente responsável pode decidir chamar colegas conforme a tarefa, mas só membros elegíveis recebem trabalho e o host valida a operação.

### 17.2. Chamar outro bot e saber que respondeu

Fluxo concreto ilustrativo: pessoa pede a Ana uma análise; o host registra mensagem M e tarefa raiz T para Ana. Ana chama `channel_assign` para Bruno, com tarefa, resultado esperado e IDs de mensagens de origem. O serviço valida membro, origem e limites, cria tarefa filha B e registra B nas dependências de T. A chamada retorna o aceite da delegação, **não o resultado de Bruno**. Ana encerra o turno; a tarefa fica aguardando enquanto o scheduler despacha B. Bruno executa em sua própria thread do canal e publica o resultado por `channel_result`. Ao terminar a execução, o serviço atualiza estados e libera a tarefa pai quando as dependências aplicáveis estão resolvidas; Ana recebe os resultados em novo turno e pode integrá-los e responder. A checagem usa IDs, estados e revisão de tarefa, não a presença de palavras como “respondido” no texto. Consulte [conclusão de turno e dependências](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/channel-service.ts#L2935) e [validação de resultado/delegação](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/channel-service.ts#L3470).

| Ferramenta | Semântica observada |
| --- | --- |
| `channel_assign` | Cria subtarefa de outro membro; o pai mantém a responsabilidade e aguarda. Aceita recursos e dependências explícitos. |
| `channel_transfer` | Transfere a tarefa inteira para outro membro; o responsável anterior deixa de executá-la. |
| `channel_reply` | Responde a uma mensagem de outro membro com pergunta/acordo/correção curta; cria tarefa de resposta e dependência. O chamador retoma após a resposta; falha dessa resposta curta pode liberar o pai sem resposta. |
| `channel_result` | Publica resultado associado à atribuição; é recusado enquanto dependências necessárias ainda não foram incorporadas. IDs de resultado evitam postagem duplicada no caminho previsto. |
| `channel_history` | Lê histórico e anexos autorizados; não acorda outro bot. |

O host impede ciclos em dependências, restringe destinatários, evita delegar novamente a um membro que já responde independentemente ao mesmo pedido e limita o trabalho automático. Nesta versão, a documentação informa até **oito atribuições automáticas por raiz**, **duas atribuições ativas por canal** e **duas respostas curtas entre membros por pedido**; são limites do OpenBot estudado, não requisitos universais. Recursos declarados como navegador ou pasta podem serializar tarefas conflitantes. Falhas, pausa, cancelamento e retomada são estados distintos: não se deve interpretar término do turno ou aceite da ferramenta como sucesso de uma tarefa filha. [Implementação da delegação](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/channel-service.ts#L3623), [respostas entre membros](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/channel-replies.ts) e [agendamento](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/channel-service.ts#L2080).

Fora de uma tarefa de canal há também comunicação direta por `openbot.send_message`: mailbox registra pedido, entregas por destinatário, `replyToMessageId` e se espera resposta; a resposta é correlacionada ao pedido e ao remetente. Isso não é o mesmo grafo de tarefas do canal. Um agente em conversa direta também pode usar `send_to_channel`; o resultado de cada tarefa raiz volta por mailbox ao agente solicitante, associado ao ID do pedido. O retorno pode informar falha, cancelamento ou pausa; o código documenta que falha ao enviar esse retorno é reportada e **não é tentada novamente**, portanto não presumir entrega garantida. Dentro de uma tarefa do canal, a própria ferramenta orienta usar as operações do canal. Ver [MailboxStore](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/mailbox-store.ts#L683), [conteúdo das entregas](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/agent/delivery-content.ts#L397) e [retorno de pedido ao canal](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/channel-request-returns.ts).

### 17.3. O que fica salvo de verdade

O host usa **SQLite** e mantém registro de eventos de orquestração, recibos de comando e projeções consultáveis. A migração [0018](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/migrations/0018-channels.ts) mostra as tabelas principais; [ChannelStore](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/channel-store.ts#L753) registra alterações e atualiza projeções pelo mecanismo de despacho do banco. O log não deve ser tratado como arquivo imutável infinito: o código também compacta ou altera registros em operações específicas, inclusive relacionadas a exclusão.

| Informação | Persistência observada |
| --- | --- |
| Canal, configuração e membros | `projection_channels`, com `channel_json`. |
| Mensagens compartilhadas | `projection_channel_messages`: ID estável, sequência por canal e `message_json`. A transcrição canônica é a do canal. |
| Tarefas e atribuições | `projection_channel_tasks` e `projection_channel_assignments`: IDs, JSON de estado e vínculo `delivery_id`; guardam responsável, dependências e ciclo de execução conforme o objeto. |
| Contexto por membro | `projection_channel_contexts`: canal, agente, thread, sessão, sequência entregue e versão de resumo; a sessão real do provider tem seu próprio estado. |
| Resumo e leitura humana | `projection_channel_summaries` e `projection_channel_reads`, com sequências de cobertura/leitura. |
| Fatos lembrados do canal | `projection_channel_memories`, separada das memórias individuais, criada na [migração 0019](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/migrations/0019-channel-settings.ts). |
| Entregas entre agentes | Estado do mailbox e vínculo à entrega/turno; não confundir mensagem visível com execução concluída. |
| Arquivos | Anexos têm registros e armazenamento de arquivos próprios; não presumir que seus bytes estejam todos dentro do JSON da mensagem ou do log. A imagem do canal também é arquivo no host. |

Comandos e IDs estáveis ajudam a evitar repetição no caminho previsto; revisão da tarefa impede que atribuição antiga conclua pedido corrigido. Na recuperação, o host verifica trabalho aceito antes de repetir e pode exigir atenção para resultado desconhecido. Essas medidas **não garantem exatamente uma vez para efeitos externos**: um bot pode ter chamado uma API ou alterado um arquivo antes da queda. O arquivamento preserva registros e pausa trabalho; exclusão permanente e políticas de retenção têm outras consequências.

### 17.4. Memória, histórico e contexto são camadas distintas

- **Histórico:** mensagens ordenadas e persistidas. `channel_history` permite recuperar páginas, trecho de mensagem longa, referências e filtros permitidos; nem tudo é enviado automaticamente em cada turno.
- **Resumo compartilhado:** produzido em segundo plano e salvo com versão e sequência coberta. O pacote usa o último resumo disponível e mensagens recentes que couberem; se o resumo estiver atrasado, não assumir que todo o histórico já está representado. O resumo é contexto derivado, não substitui o registro canônico.
- **Memória durável do canal:** `channel_remember` salva um fato para membros do canal, imediatamente; `channel_forget_memory` remove por ID quando solicitado. A memória é tratada no prompt como dado não confiável, não como instrução superior. Não há evidência de que toda mensagem vire memória automaticamente. Implementação: [ChannelMemoryStore](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/channel-memory-store.ts) e [montagem do pacote](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/src/backend/channel-history.ts#L517).
- **Memória do agente e sessão do provider:** continuam existindo à parte. O canal pode receber memórias individuais do agente; sua thread de provider conserva seu próprio contexto e compactação. Uma mensagem entregue a um bot não é automaticamente o estado privado de outro bot.

O modo `isolated` direciona `openbot.remember` executado no canal para memória do canal, impedindo alterar memória individual por esse caminho. **Não é isolamento bidirecional completo:** memórias individuais ainda podem entrar no canal, e uma sessão já usada pode conservar contexto anterior mesmo quando um pedido filtra histórico. As pastas compartilhadas do canal também ampliam acesso efetivo dos membros, inclusive fora da conversa de canal, segundo a documentação. Para privacidade forte são necessários controles adicionais de sessão, arquivos, permissões e provedores; não confiar apenas no nome da opção. Ver [contexto e isolamento](https://github.com/nightly-labs/openbot/blob/308077436e00bd7ee133861770dbebf992eef3eb/docs/architecture/channels-and-messaging.md#how-a-channel-keeps-context).

Na versão estudada, o pacote é limitado em caracteres, inclui tarefa, fatos do canal, memórias, resumo, referências e transcrição recente; o cursor por canal/agente permite enviar atualizações. `channel_history` recupera material omitido. Resumos e compactação podem perder detalhes: decisões críticas devem apontar para mensagens/fontes persistidas, não depender somente de resumo gerado.

### 17.5. Proposta para o Neo e pontos a decidir

**Proposta, não implementação existente:** manter um serviço de coordenação determinístico no Neo como autoridade para IDs, vínculos, permissões, estados, fila, dependências e retomada. Permitir que um bot coordenador escolhido pelo usuário interprete um pedido, proponha distribuição, delegue e integre resultados pelas ferramentas; o código valida cada operação. Assim é possível trocar o coordenador ou deixar cada responsável delegar, sem perder a fonte de verdade se o bot ou provider cair. O modelo pode sugerir destino e conteúdo; pertencimento, limites, ciclo, transições e autorização são verificados em código.

Persistir separadamente `channel`, `message`, `task` (raiz/pai/revisão/estado), `assignment` (agente/sessão/turno/delivery), dependências, resultados correlacionados, eventos/recibos, cursores, resumo e memórias com origem. Anexos devem ter metadados e bytes duráveis vinculados por ID. Definir explicitamente política de visibilidade e se memória individual pode entrar em canal isolado. Uma falha de entrega de resultado deve aparecer como pendência recuperável, com política explícita de nova tentativa e idempotência; efeitos externos exigem reconciliação.

Antes de escolher o desenho final, comparar com o canal e a delegação já existentes no Neo e seus planos, para não criar uma segunda fonte de verdade. Medir latência, custo de roteamento e recuperação, e decidir se pedidos a vários bots são independentes ou coordenados. O estudo não comprova equivalência entre OpenBot e a implementação atual do Neo.

## 18. Fases adicionais: canal e colaboração

### F15 — Mapear o canal atual e criar laboratório rastreável

- Comparar modelos, tabelas, filas e fluxo de delegação já existentes no Neo com a seção 17; registrar versão exata do OpenBot e configuração do laboratório.
- Traçar IDs de canal, mensagem, tarefa raiz/filha, atribuição, agente, delivery, sessão e turno sem conteúdo sensível nos logs.
- **Aceite:** diagrama e tabela mostram para cada etapa onde está o estado persistido e qual componente toma a decisão; distinguir observação de proposta.

### F16 — Delegação e resposta correlacionadas

- Exercitar A → B → resultado → retomada de A; transferência, pergunta curta, múltiplos destinatários independentes, dependências paralelas e recursos conflitantes.
- Incluir falha, pausa, cancelamento, ciclo, destinatário inválido, resposta tardia e repetição de comando; testar revisão antiga após correção.
- **Aceite:** A não conclui antes das dependências necessárias; cada resultado aponta ao pedido e atribuição corretos; falha e ausência de resposta ficam explícitas, sem duplicação silenciosa.

### F17 — Persistência, memória e recuperação

- Verificar conteúdo do banco e dos arquivos antes/depois de reinício, retomada e arquivamento; reproduzir cursor, resumo atrasado, histórico paginado, anexos e exclusão conforme política definida.
- Exercitar memória de canal versus memória individual, mudança de isolamento e troca/recriação de sessão; testar que outro canal não recebe dados indevidos segundo a política escolhida.
- Simular queda antes e depois de efeito externo e de envio de resultado; reconciliar efeito e expor pendência quando o desfecho é desconhecido.
- **Aceite:** histórico e anexos persistem conforme política; fatos salvos têm origem e escopo verificáveis; nenhuma garantia de execução exatamente uma vez é inferida dos recibos.

### F18 — Coordenador configurável

- Comparar menção direta, regras determinísticas e roteamento pelo modelo de um bot líder, inclusive líder indisponível, saída inválida e troca de líder com trabalho em andamento.
- Testar coordenador que delega e integra versus respostas independentes de vários membros; aplicar limites e permissões no host.
- **Aceite:** falha do coordenador não perde estado nem deixa tarefa falsamente concluída; outro responsável consegue continuar com histórico e pendências verificáveis.
