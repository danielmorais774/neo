# Cliente MCP do Neo com Home Assistant como primeira integração

**2 de dezembro de 2026 · Proposta de implementação**

O neo-core passa a hospedar um cliente MCP reutilizável. A primeira entrega é instalar o conector do Home Assistant, testar a conexão e descobrir quais ferramentas a conta autenticada pode usar. A segunda é disponibilizar essas ferramentas nas conversas do Neo, começando pela leitura e chegando ao controle com verificação do efeito.

O critério de arquitetura é cadastrar um segundo servidor Streamable HTTP apenas com configuração e política, usando o mesmo cliente e o mesmo caminho de execução. A skill é opcional. O manifesto pode empacotar um conector e um `SKILL.md` juntos, como os plugins de Claude Code e Codex fazem com instruções e conexões MCP. [Claude Code Plugins](https://code.claude.com/docs/en/plugins/overview) · [Codex MCP](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

## O que já existe no Neo

| Caminho atual | O que a migração precisa levar em conta |
|---|---|
| `core/zion/cliente.py` já fala MCP via HTTP para três tools de leitura. Exige um identificador de sessão e refaz a chamada após um 404 de sessão. | Aproveitar as fixtures e a experiência operacional do Zion. A camada compartilhada precisa aceitar servidores sem sessão, descobrir catálogo e distinguir recuperação de conexão de repetição de uma ação. |
| `core/skills/home_assistant/` usa REST para leitura e controle e WebSocket para renomear. O roteador e o handoff cognitivo chegam ao pipeline da skill. | Preservar a resolução de dispositivos, o histórico dos follow-ups e o resultado da verificação enquanto o transporte de cada operação é migrado. |
| `modules/desktop/ai_service.py` tem leitura independente para o snapshot de contexto. `api/main.py` inicia a reversão do modo Birra com o adapter direto. O Service Gateway também tem uma conexão REST de Home Assistant. | Inventariar as entradas e a origem das permissões. Migrar leitura, efeito e reversão conscientemente, com uma rota de escrita por operação e por etapa do rollout. |
| `core/tools/` concentra catálogo e despacho, `core/authority/` aplica a política do turno e `core/skills/` já oferece biblioteca e instalador de skills. | Estender esses pontos. O Gateway REST decide por método e caminho. Em MCP, catálogo e execução chegam pelo mesmo endpoint HTTP e a decisão precisa enxergar servidor, tool e argumentos. |

O cliente fica em `neo-core/core/mcp/`, com inicialização e encerramento no lifespan do core. Texto e voz acessam o mesmo catálogo quando chegam ao fluxo do neo-core. LiveKit oferece seu próprio `MCPToolset` para Agents. Nesta proposta o Neo controla a conexão no core, onde já existem roteamento, provedores de LLM e autoridade para as ferramentas. [LiveKit MCP](https://docs.livekit.io/agents/logic/tools/mcp/)

## Contrato de instalação e de uso

| Peça | Responsabilidade |
|---|---|
| Cliente MCP | Transporte, compatibilidade do protocolo, descoberta paginada, cancelamento, timeouts, resposta estruturada e encerramento. Verificar o SDK Python oficial e fixar a versão compatível no lock após o teste com Home Assistant e servidor de referência. |
| Conector | Configuração operada pelo dono. Declara id estável, endpoint, transporte, estratégia e referência de credencial, estado habilitado e política por tool. Chaves de isolamento incluem o escopo da conexão e a identidade ou versão da credencial. |
| Plugin | Pacote declarativo versionado. Traz modelo de conector, guia de instalação para o operador, política inicial e, quando fizer sentido, vínculo com a biblioteca de skills do Neo. O primeiro fica junto à integração do Home Assistant. |
| `SKILL.md` | Ensina o agente a reconhecer pedidos, resolver nomes de dispositivos, tratar ambiguidade, consultar estado e narrar resultados. Carrega quando relevante. Credenciais, habilitação e decisões de autorização pertencem à configuração e ao código. |

Fluxo proposto para o dono: **instalar → configurar endpoint e credencial → testar conexão → revisar catálogo e permissões → habilitar**. Desabilitar ou revogar encerra a conexão e retira as tools do catálogo imediatamente, inclusive se já estavam visíveis em um turno aberto. Uma ação já enviada ao serviço pode ter produzido efeito e continua registrada como tal.

O manifesto do Home Assistant pede um endpoint informado pelo operador, `streamable_http`, um `credential_ref` e permissões aprovadas para o catálogo real. Começar com uma configuração administrada localmente e perfil de dono, reaproveitando `CredentialResolver` e o store existentes onde couber. Endereços, flags e referências seguem o padrão de configuração do core. Limites e prazos ajustáveis ficam em `config/neo.toml` e `shared/ajustes.py`. A primeira interface pode ser um comando administrativo que lista status, executa o teste e exibe o catálogo com motivo de indisponibilidade.

## Catálogo e execução

1. A conexão descobre capacidades e lista as tools por páginas. O Neo publica um snapshot filtrado, com identidade local estável por conector e nome remoto, revisão e hash do schema. Nomes enviados ao provedor respeitam seus limites e têm mapeamento reversível pelo catálogo. Duas tools de mesmo nome em servidores diferentes continuam independentes.
2. O catálogo distingue **descoberta** de **autorização**. Tool nova, schema alterado ou política sem classificação ficam indisponíveis até revisão. Atualizar por TTL, ação administrativa e, quando suportado, notificação do servidor. Proteger o refresh contra concorrência e impedir uso de permissões antigas após revogação.
3. A descoberta no turno usa o catálogo de tools e o escopo da skill ou do pedido explícito. Turnos fora da integração não fazem chamada de setup. Preservar o `inputSchema` original, validar argumentos localmente e testar a representação nos provedores que o Neo usa. O `ToolSchema` atual simplifica objetos, listas e campos obrigatórios. Usar uma extensão opcional para JSON Schema, com os formatadores correspondentes, e indicar incompatibilidade quando a projeção de um provedor mudaria a semântica.
4. O executor recebe o `ToolCall` normal, revalida revisão e permissões contra a autoridade real do turno, valida os argumentos e só então faz `tools/call`. Integrar a decisão ao portão existente com classificação por tool e destino emitida pelo host. Metadados e descrições remotas contam como dados externos. Os modos de observação do portão atual servem de diagnóstico. O executor MCP aplica obrigatoriamente a política do conector e da origem antes de enviar a chamada. O modelo pode propor uma ação. O código decide se aquele usuário, canal, turno e destino podem executá-la.
5. Normalizar o resultado em `ToolResult`, respeitando `isError`, conteúdo estruturado e limites de saída. Registrar no diário conector, operação, duração, decisão de política, estado do despacho e verificação, com dados sensíveis omitidos. Distinguir **bloqueada**, **falhou antes do envio**, **respondida pelo servidor**, **efeito verificado** e **efeito indeterminado**.

O cliente faz as trocas previstas pela revisão acordada com o servidor, com suporte a JSON e SSE no Streamable HTTP e a conexões com e sem identificador de sessão. A recuperação pode repetir descoberta e leituras classificadas quando couber no prazo. Timeout, cancelamento ou perda de conexão depois do envio de uma escrita terminam em efeito indeterminado até consulta de estado ou nova decisão do usuário. A mesma escrita não é reenviada automaticamente por MCP, REST, job ou continuação do turno. [SDK Python do MCP](https://github.com/modelcontextprotocol/python-sdk) · [Transporte Streamable HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) · [Catálogo e respostas de tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)

## Primeiro plugin · Home Assistant

Habilitar **Model Context Protocol Server** no Home Assistant e conferir a URL de Device control que a instalação anuncia. A documentação atual lista `/api/mcp/assist` para essa superfície e permite configurar a URL principal para outros conjuntos de ferramentas. O código oficial implementa Streamable HTTP sem exigir id de sessão nesse endpoint. Confirmar a versão e o alcance de rede a partir de onde o neo-core roda. Para o piloto, testar Bearer com credencial dedicada de conta sem privilégios administrativos e entidades de teste expostas ao Assist. Se a versão ou a configuração exigir OAuth, validar a necessidade na F0 e antecipar o suporte correspondente. [Servidor MCP do Home Assistant](https://www.home-assistant.io/integrations/mcp_server/) · [Implementação do endpoint](https://github.com/home-assistant/core/blob/dev/homeassistant/components/mcp_server/http.py) · [Autenticação do Home Assistant](https://www.home-assistant.io/docs/authentication/)

O plugin reaproveita a skill de casa inteligente e mantém uma matriz de capacidades observadas. Avaliar consulta de estado, iluminação, climatização, cenas, renomeação e operações de reversão. Durante a transição, fixar a seleção do backend no início do turno. Só migra para MCP a capacidade que tem equivalência medida. Administração e reversões existentes exigem prova própria antes da retirada da rota direta. Para o snapshot contextual, usar dados obtidos pela rota autorizada de leitura e conservar o filtro por relevância. Para controlar, vincular o alvo a uma entidade exposta e à evidência da conversa. Confirmar o efeito com releitura independente quando a operação tiver um estado verificável. Para cenas e operações sem pós-condição confiável, apresentar o que o serviço reportou e o grau de confirmação. Uma resposta do protocolo por si só comprova apenas a resposta do protocolo.

## F0 — Linha de base e contrato da instância

- Rodar a suíte de HA, roteador e Zion. Inventariar REST, WebSocket, snapshot cognitivo, Gateway, reversão e handoffs a partir do código. Medir no diário o caminho atual de leitura e escrita, registrando sucesso observado e latência.
- Pela rede do neo-core, confirmar no HA versão, endpoint, autenticação com o menor escopo, catálogo e schemas apresentados. Só fazer descoberta e consulta de estado nesta fase.
- Saída da fase: evidência de descoberta na instância real, matriz de capacidades e linha de base. O recorte local rodado ao escrever este plano teve 93 testes verdes. Dois testes de WebSocket ficaram pendentes de validação porque o sandbox bloqueou o bind local.

## F1 — Cliente, conector e teste de conexão

- Fixar a versão do SDK após o teste de compatibilidade. Implementar o transporte Streamable HTTP, gestão de conexão, resolução de credencial e catálogo com refresh. Adicionar o primeiro manifesto e a interface administrativa mínima.
- Testar servidor sem sessão e servidor com sessão, paginação, JSON e SSE, reinício, credencial inválida ou revogada, resposta fora do prazo, colisão de nomes e indisponibilidade isolada. Reusar cenários do Zion como regressão de protocolo.
- Saída da fase: o Neo instala o manifesto, testa conexão e lista as tools que o Home Assistant apresenta à credencial configurada. O catálogo também funciona com um segundo servidor configurado sem alterações no cliente. A publicação ao LLM fica para F2.

## F2 — Leitura por MCP no turno

- Ligar descoberta e execução ao catálogo do Neo, com política, isolamento e trilha no diário. Publicar apenas as leituras aprovadas, incluindo a consulta do Home Assistant. Comparar com a rota REST em ambiente controlado.
- Exercitar dois conectores com tool homônima, schema com objetos aninhados, saída marcada como erro, alteração de catálogo durante um turno, dados externos com instruções, origem sem autoridade e troca de credencial. Medir chamadas e latência p50/p95, incluindo turnos sem relação com integrações.
- Saída da fase: uma leitura real por texto e uma pelo caminho de voz do Neo têm tool e origem identificáveis no diário. Turnos sem integração fazem zero chamadas MCP. Revogação e mudança incompatível de schema bloqueiam o despacho.

## F3 — Controle doméstico e migração gradual

- Habilitar um comando reversível para uma entidade de teste. Exercitar nome ambíguo, alvo ausente, follow-up, falha na releitura, timeout após envio, cancelamento e reconexão. Conferir efeito no Home Assistant e execução única entre todos os backends.
- Liberar por operação e flag após medir equivalência. Usar rollback explícito para turnos novos e manter ações em andamento vinculadas à rota original. Mapear renomeação, reversões pendentes e bypasses pelo Gateway antes de retirar caminhos diretos. Conferir a trilha no diário e o estado no HA.
- Saída da fase: comandos migrados passam pelo mesmo executor e pela mesma política a partir das entradas expostas. Ações com verificação inconclusiva aparecem como tais e a suíte de compatibilidade das capacidades legadas continua passando.

## F4 — Segundo conector e extensões

- Exercitar o mesmo ciclo de instalação e uso com o Zion de leitura em ambiente de teste, preservando `clientInfo.name`, as restrições de domínio, a barreira de turnos externos e o endpoint somente leitura. Avaliar a troca do cliente particular depois da paridade.
- Adicionar OAuth como estratégia de credencial e `stdio` como transporte quando houver conector que os exija. Fazer o mesmo para Resources e Prompts, com escopos e ingestão explícitos. O fluxo de OAuth pode subir de fase se o piloto exigir. O empacotamento avançado e o painel podem evoluir em cima do mesmo contrato.
- Saída da fase: Home Assistant e Zion convivem usando o cliente comum, com falhas e permissões independentes. Cadastrar outro servidor com transporte e autenticação já suportados exige configuração e política. O servidor ganha skill própria quando seu domínio precisar de instruções adicionais.

## Roteiro de teste pelo Neo após F2/F3

Preparar uma entidade de teste exposta ao Assist, com nome distinto e estado inicial conhecido. Começar na F2 com o primeiro prompt. Na F3, enviar os demais em sequência na mesma conversa. Conferir o estado no Home Assistant e guardar os IDs das sessões para correlacionar o diário com o efeito.

```text
A lâmpada de teste do Home Assistant está ligada ou desligada agora?
```

```text
Liga a lâmpada de teste e confere se ela ficou ligada.
```

```text
Agora desliga ela e me diz em que estado ficou.
```

Como controle, perguntar a previsão do tempo ou enviar outra solicitação fora de casa inteligente e conferir que o turno não conectou ao Home Assistant. No laboratório, repetir o caso de timeout após envio com o servidor simulado e conferir um único despacho e estado indeterminado antes de qualquer releitura.
