# Entrada externa do desktop: `POST /v1/input`

Um processo da máquina (curl, Claude Code, Codex, um script de E2E) põe uma
mensagem no chat do neo-desktop-tauri como se o Daniel tivesse digitado. Sem
`sessionId` abre uma conversa nova e devolve o id dela. Com `sessionId` manda numa
conversa existente.

Implementado em 03/12/2026. Código:

- `neo-desktop-tauri/src-tauri/src/entrada.rs`: servidor HTTP, credencial, regras.
- `neo-desktop-tauri/src/lib/externalInput.ts`: fila e listener único no front.
- `neo-desktop-tauri/src/pages/ChatPage.tsx`: o handler que roda o envio.
- `neo-desktop-tauri/src/App.tsx`: traz o chat para a frente.

## Como chamar

```sh
TOKEN=$(cat ~/Library/Application\ Support/neo-desktop/input-token)

# conversa nova
curl -s -X POST http://127.0.0.1:17873/v1/input \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"text": "que horas são em Tóquio?"}'
# → 202 {"sessionId":"5f0c…","created":true}

# mesma conversa, próxima mensagem
curl -s -X POST http://127.0.0.1:17873/v1/input \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"text": "e em Lisboa?", "sessionId": "5f0c…"}'
# → 202 {"sessionId":"5f0c…","created":false}

# mensagem de texto no Live
curl -s -X POST http://127.0.0.1:17873/v1/input \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"text": "Hoje foi puxado.", "mode": "live"}'
```

`mode: "live"` envia o turno de texto pelo Live. O microfone continua sob
controle do aplicativo. Se o campo for omitido, vale o modo do compositor.
Outros valores de `mode` retornam 400.

O token nasce na primeira vez que o app sobe com este código: arquivo `input-token`,
0600, sem expiração. Para trocar, apague o arquivo e reinicie o app.

O 202 sai quando o chat aceitou, não quando o Neo respondeu. A resposta aparece no
chat e fica no histórico da sessão (`GET /api/v1/desktop/session/{id}/history`) e no
diário do turno, como qualquer turno.

## Respostas

| HTTP | `code` | Quando |
|---|---|---|
| 202 | — | Aceita. `{"sessionId", "created"}` |
| 400 | `bad_request` | JSON inválido, `text` vazio, `sessionId` que não é UUID |
| 401 | `unauthorized` | Sem `Authorization: Bearer`, ou token errado |
| 403 | `forbidden` | Veio com `Origin` (navegador), `Host` fora de loopback, ou conversa de outro dono |
| 404 | `not_found` | `sessionId` sem nenhuma mensagem no core |
| 409 | `busy` | Turno em andamento no chat. O corpo traz o `sessionId` aberto |
| 413 | `too_large` | `text` com mais de 20.000 caracteres |
| 502 | `core_unreachable` | Não deu para conferir a conversa no neo-core |
| 503 | `ui_unavailable` | O chat não respondeu em 10 s (janela carregando ou fechada) |

## Por que o turno passa pela tela

A conversa aberta pertence ao ChatPage. Ele gera o id do "Novo chat", troca de
sessão, desenha a bolha do usuário e trata o `agent-event`, que sempre vai para a
conversa aberta. Rodar o turno direto pelo gRPC, por baixo da tela, desenharia a
resposta numa conversa que não é a dela.

Por isso o Rust só valida e decide o que é dele: credencial, formato, se a conversa
existe e o id da conversa nova. Depois manda o pedido ao chat (evento
`external-input`, só para a janela `main`). O chat repete os passos de um envio
digitado e responde se aceitou (`external_input_ack`):

- conversa nova: os passos do "Novo chat" (`resetAgent`, limpar), com o id que o
  Rust gerou;
- conversa existente e fechada: os passos do seletor de sessões (`resetAgent` antes
  de `loadHistory`);
- depois, o mesmo `handleSendMessage` do compositor.

O turno também não pode ir para o neo-core direto (`/api/v1/desktop/execute`). As
tools de cliente (comando, arquivo, navegador local) rodam no desktop, pelo stream
bidi do turno.

## Regras

Todas em código, nenhuma no modelo.

- **Ocupado → 409.** O "Novo chat" para o turno em andamento. Uma entrada externa
  nunca para o turno do Daniel. A decisão usa `executingRef`, um espelho síncrono de
  `isExecuting` que todo set atualiza. Um espelho por efeito ficava velho quando o
  turno falhava logo (true → false sem render no meio).
- **Uma por vez.** O Rust serializa os pedidos até o chat responder. O chat reserva
  o "ocupado" antes de responder, então o pedido seguinte da fila recebe 409 em vez
  de disputar a troca de conversa.
- **Conversa existente precisa existir.** Com um id desconhecido, o core criaria uma
  sessão nova com esse id, e "mandei na conversa X" viraria uma conversa vazia X. A
  conferência usa a rota do histórico, que também confere o dono (403). A conversa
  aberta passa sem consulta, porque pode estar vazia (chat recém-aberto).
- **Prazo.** O HTTP espera 10 s pela resposta do chat. O chat só começa um pedido
  até 8 s depois da emissão. Um pedido que chega depois disso já recebeu 503 e é
  descartado sem rodar.
- **Origem marcada.** O turno vai com `input_source=external` no metadata. O core só
  muda de comportamento com `voice` (tolerância a ASR). `external` só separa estes
  turnos dos digitados no corpus (medições, réguas).

## Credencial

Loopback não é fronteira de confiança (ver `ext_bridge.rs` e `api-auth-plan.md`
§11). Qualquer processo da máquina alcança a porta, e uma página abre conexão para
127.0.0.1. Por isso:

- o token é obrigatório e comparado em tempo constante;
- qualquer `Origin` é recusado, inclusive `null`: navegador manda `Origin` em todo
  POST, e curl e agentes não mandam;
- `Host` fora de `127.0.0.1`, `localhost` ou `[::1]` é recusado (DNS rebinding);
- o bind é só em 127.0.0.1.

Quem tem o token escreve no chat como o Daniel. O token vale tanto quanto o
`device-token`.

## Fora (por enquanto)

- Esperar a resposta do Neo no próprio HTTP (`wait`). Hoje quem chama lê o histórico.
- Anexos e modelo por pedido. Valem os do compositor.
- Turno em conversa fechada sem trocar a tela. O desktop tem um stream de turno por
  vez (`stream_tx`), e os eventos vão para a conversa aberta.
- Sessão trocada pelo core no meio do turno (`session_changed`). O id devolvido é o
  pedido. Desde a sessão permanente isso não deveria acontecer.

## Teste

- `cargo test --lib entrada` cobre credencial, Origin, Host, formato, UUID, modo e ack.
- E2E: as duas chamadas de "Como chamar". Conferir no chat a bolha e a resposta, e
  no histórico que a mensagem do usuário tem `input_source=external`.
