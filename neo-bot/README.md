# Neo Bot

Serviço independente para a F1 do bot conversacional. O Core continua sendo a entrada do Live e a fonte da sessão e da memória. A sombra roda em paralelo para turnos digitados no Live que chegaram pelo gRPC do Desktop pareado. O Core envia uma cópia assinada do turno depois de salvar a mensagem original e resolver a sessão ou o bloco. [Plano](../neo-core/docs/bot-conversacional-neo-plan.md)

## Rodar a sombra

Defina `NEO_BOT_CORE_SHARED_KEY` com no mínimo 32 bytes no Core e no bot, usando o gerenciador de segredos do ambiente de teste. Configure `OPENROUTER_API_KEY` no bot. No Core, `NEO_BOT_SHADOW_USER_ID` indica o único dono autorizado para o teste e `NEO_BOT_SHADOW_URL` aponta para a origem do serviço. Use HTTP em loopback ou HTTPS privado. As variáveis partem vazias. Rode um worker do bot para manter o controle de duplicatas e cotas no mesmo processo.

```sh
pip install -r neo-bot/requirements.txt
uvicorn --app-dir neo-bot neo_bot.app:app --host 127.0.0.1 --port 8092
```

O modelo inicial de sombra é `google/gemini-2.5-flash-lite` no provedor `google-ai-studio`. Defina `NEO_BOT_MODEL` e `NEO_BOT_PROVIDER` para repetir a comparação com outra opção. `NEO_BOT_CALLS_HOUR` e `NEO_BOT_CALLS_DAY` controlam as cotas do processo, com padrão de 30 e 120. O Core limita o trabalho em paralelo e as leituras de contexto em `bot_conversacional.f1`. [Ajustes do Core](../neo-core/config/neo.toml)

O `POST /bot/v1/turns/shadow` recebe uma janela da sessão, resultados lexicais dessa sessão e campos pessoais do PKS. As três fontes carregam status independente. A assinatura HMAC cobre o corpo inteiro, incluindo aparelho, dono, turno, origem e validade de 30 segundos. O modelo recebe os trechos com autoria como dados. A resposta em fluxo passa pelo validador de cabeçalho e o serviço devolve somente a decisão para diagnóstico. A resposta normal continua no stream já iniciado pelo Desktop.

Procure `Bot conversacional em sombra` no diário da sessão e `neo-bot-shadow` no log do Core. O `trace_id` correlaciona essas linhas. Resposta inválida, timeout e cota atingida ficam no diagnóstico. A sombra usa o histórico e o PKS em leitura. A abertura autônoma de um turno pelo bot e o commit de sua fala entram com a promoção da rota.

## Experimentar a prévia por voz

Com `OPENROUTER_API_KEY` no ambiente e o Voice acessível por `127.0.0.1:5002`, rode na raiz do repositório:

```sh
PYTHONPATH=neo-bot python -m neo_bot.preview
```

Abra [a prévia local](http://127.0.0.1:19196/), clique em **Ativar microfone** e conceda a permissão. O Voice entrega a transcrição e o navegador lê a resposta. O microfone fica ativo entre turnos até você desativá-lo. Com o Qwen3-ASR ativo no Voice, o reconhecimento usa a RTX do PC gamer. A prévia envia a transcrição e até seis mensagens da aba ao modelo conversacional pelo OpenRouter. O botão **Limpar conversa** descarta esse contexto local. A prévia registra na tela os pedidos que seriam encaminhados ao Core.

Com fones, marque **Interromper por voz com fones (experimental)** para enviar áudio ao Voice durante a leitura. “Pare” pausa quando chega a transcrição final e “continua” retoma da palavra marcada pelo navegador. Quando o navegador só informa o início da frase, a retomada começa pela frase interrompida. “Repita de novo” toca a última resposta desde o começo.

O modelo entrega a resposta em fluxo. Depois de validar a decisão inicial, a prévia envia cada frase completa à fila de voz do navegador. O botão **Parar resposta** cancela a geração e a leitura pendente. Uma falha no final da geração pode ocorrer depois de alguma frase já ter sido ouvida.

O campo de texto aceita mensagens de até 12.000 caracteres, incluindo colagens com várias linhas. A resposta aparece conforme as frases chegam. Se o envio falhar, o campo conserva o rascunho para que você possa ajustar ou tentar novamente.

Abra **Abrir diagnóstico** para acompanhar os eventos da mesma sessão em outra aba. A linha do tempo correlaciona STT, decisão do modelo, frases e reprodução pelo identificador do turno. Também registra pausas, retomadas e descartes por eco. O início da voz é o evento de reprodução do navegador. O tempo de STT e o motor efetivo aparecem quando a versão do Voice envia esses dados. O painel mostra a rota anunciada pelo Voice à parte.

Os logs ficam em `~/Library/Logs/Neo Bot/preview-trace.ndjson`, com rotação de arquivos. Por padrão, registram métricas e estados. Marque **Incluir trechos de texto nos logs locais** para investigar transcrições e respostas específicas. O painel permite filtrar e baixar os eventos da sessão ou do turno.

## Testes

```sh
PYTHONPATH=neo-core python -m pytest -q neo-core/tests/test_conversation_shadow.py
```

No ensaio isolado de 9 de dezembro, o Core de teste enviou seis entradas sintéticas ao serviço local com Gemini. As seis geraram cabeçalhos válidos. Desabafo, memória, citação e negação saíram como conversa. Os dois pedidos de leitura saíram como delegação em sombra. O p50 até o cabeçalho válido foi 1.113 ms e o p95 foi 1.193 ms. O ensaio usou contexto de fixture. A leitura lexical também foi verificada separadamente em PostgreSQL embutido com sessões e donos sintéticos. A validação final usa texto digitado no Live com o Core e o bot ligados no ambiente de teste.
