# Wake word Axios no Neo Desktop

Plano de implementação · 30/11/2026

Treinar `axios.onnx` com o LiveKit WakeWord v2 e substituir o detector que ativa o Modo Live. “Axios” é o único gatilho de ativação proposto, com pronúncia validada em português brasileiro. O corte depende de medir quantas vezes ele abre o Live por engano e quantas chamadas intencionais reconhece no Mac.

## Ponto de partida

- O supervisor Rust usa `neo_wake_oww.py` por padrão. O sidecar abre o microfone, roda openWakeWord com `ei_neo.onnx` e usa EfficientWord-Net para as referências de “pare”. O limiar, o modelo e a regra de frames podem ser sobrescritos no ambiente. A linha de base precisa refletir os valores do processo realmente em uso. [Supervisor Rust](../../neo-desktop-tauri/src-tauri/src/services/wake.rs#L151) · [Sidecar atual](../../neo-desktop-tauri/sidecar/wake/neo_wake_oww.py#L139)
- O Rust já recebe eventos JSON, suprime o despertar durante a fala do Neo e encaminha a abertura para a janela principal em foco ou para o notch. O Modo Live acionado por voz entra no `#geral`. O painel de teste tem um evento próprio que permite observar disparos sem abrir o Live. [Eventos do sidecar](../../neo-desktop-tauri/src-tauri/src/services/wake.rs#L851) · [Roteamento](../../neo-desktop-tauri/src-tauri/src/lib.rs#L670) · [Live no chat](../../neo-desktop-tauri/src/pages/ChatPage.tsx#L509)
- Os modelos treinados com o pipeline antigo não são compatíveis com o encoder atual da LiveKit. O modelo `standard` exporta ONNX e roda localmente em CPU. O LiveKit Cloud entra na geração de fala sintética para o treino. O benchmark publicado mede “hey livekit” e serve como referência do método de avaliação. [LiveKit WakeWord](https://github.com/livekit/livekit-wakeword) · [Release v2.1.3](https://github.com/livekit/livekit-wakeword/releases/tag/v2.1.3)

## F0 · Linha de base e corpus

1. Fixar a revisão e registrar a configuração efetiva do detector atual, o hash do modelo, o dispositivo de entrada e a regra de disparo. Reproduzir os WAVs pelo mesmo caminho de decisão usado ao vivo e contar **aberturas indevidas por hora armada**, com o mesmo protocolo para openWakeWord e LiveKit. Usar os mesmos negativos para ambos e positivos da frase própria de cada versão. Contar um disparo por ocorrência após o debounce, com silêncio e fala contínua preservados dentro de cada gravação.
2. Montar dois conjuntos locais, um para calibrar e outro para validar após congelar modelo e limiar. Incluir fala espontânea em pt-BR, silêncio, TV, podcasts, reuniões, vídeos técnicos, TTS do Neo e palavras próximas como “acesso”, “ações” e “eixos”, conforme o que soar parecido com a pronúncia usada. Registrar menções incidentais à palavra exata “Axios” em uma categoria própria e contar as que abrirem o Live como ativações indevidas no cenário de uso. Um detector acústico pode reconhecer a mesma palavra com qualquer intenção.
3. Gravar positivos reais em dias e condições diferentes, com o mic interno, as rotas de áudio usadas no dia a dia, distância variada e fala natural. Incluir “Axios” isolado, seguido de uma pausa e falado imediatamente antes de um comando. Separar por sessão de gravação e, quando houver mais locutores, por locutor para evitar vazamento entre calibração e validação.

### Gravador do Neo Panel e roteiro de voz real

Atualizar a aba **Wake · Treino** (`/wake`) na F0, antes de coletar o corpus. Hoje o teleprompter divide uma tomada de 100 segundos em linhas de “Ei Neo” e “Ei”. A exportação é local e gera WAV de 16 kHz a partir do áudio do `MediaRecorder`. A versão para “Axios” deve guiar a gravação frase por frase, permitindo ouvir e regravar cada clipe. Capturar PCM com `AudioWorklet` e exportar WAV mono PCM 16-bit a 16 kHz. Converter a taxa real da captura quando necessário, preservar uma folga de silêncio antes e depois da fala e sinalizar áudio muito baixo ou saturado para regravação. O WAV atual é decodificado do formato gravado pelo navegador. Converter esse áudio para WAV não recupera o que o codec descartou. [Aba Wake · Treino](../../neo-panel/src/WakeTrainingPanel.tsx#L5) · [Captura PCM no desktop](../../neo-desktop-tauri/src/lib/wakeRecorder.ts) · [Gravador nativo de referência](../../neo-desktop-tauri/sidecar/wake/record_dataset.py)

| Grupo e quantidade por rodada | O que dizer | Como usar |
| --- | --- | --- |
| **20 chamadas de ativação** | **10** “Axios” isolados. **5** com uma pausa antes do comando e **5** com o comando emendado, usando “Axios, que horas são?”, “Axios, como está o tempo?”, “Axios, qual é a data de hoje?”, “Axios, me conta uma curiosidade” e “Axios, o que você consegue fazer?”. | “Axios” é a única palavra-gatilho nova. Usar a pronúncia habitual em pt-BR nas três formas. Distribuir as tomadas a cerca de 20 cm, 60 cm, 2–3 m e de lado, em tom normal, baixo e rápido. Gravar uma segunda pronúncia como positivo somente se ela também for natural para quem vai usar o app. |
| **12 confusores fonéticos** | Dizer **duas vezes** cada um de “acesso”, “ações”, “eixos”, “óxidos”, “axioma” e “aí, ó”. Em uma passada, palavra isolada. Na outra, em fala natural, por exemplo “O acesso caiu”, “Essas ações subiram” e “Olha os eixos do gráfico”. | Nenhuma abertura esperada. Manter os exemplos que de fato soem parecidos na voz real e registrar os que produzirem picos para calibrar ou revisar `--hard-negative`. |
| **6 controles de fala comum** | “Ei”, “Neo”, “Ei Neo”, “pare”, “Que horas são?” e “Liga a luz da sala”, cada um uma vez. | Exercitar o gatilho antigo, a palavra de interrupção e comandos sem invocação. “Ei Neo” tem papel de positivo quando medido no motor antigo. “Pare” é um controle de não abertura e também é testado separadamente durante a fala do Live na F3. |
| **6 menções incidentais a Axios** | Dizer duas vezes cada uma de “Eu instalei o Axios ontem”, “O Axios devolveu um erro” e “Compara Axios e Fetch”, como parte de uma conversa, sem tom de chamada. | Medir à parte das confusões acústicas. As menções contêm a própria palavra-alvo. Contar como abertura indevida quando dispararem fora do Live. |

Começar com duas rodadas de calibração, em sessões diferentes. Reservar cinco rodadas de 20 chamadas, gravadas em outras sessões e em mais de um dia, para as 100 tentativas da F3. Alternar distância, ruído e microfone entre rodadas de calibração e validação. Começar pelo microfone que o sidecar usa no Mac. As 30 horas negativas da F3 vêm de gravações contínuas e de escuta armada, incluindo mídia, conversas e períodos de silêncio. Os clipes guiados medem os casos difíceis em separado.

O painel exporta localmente cada clipe e um manifesto com versão do roteiro, frase, classe, sessão, destino (`calibracao` ou `validacao`), distância, estilo e entrada usada. Manter o progresso por sessão e distinguir no download os clipes de chamada, confusor, fala comum e menção incidental. Reutilizar o áudio antigo de “Ei Neo” como acervo da linha de base. Antes de usar os clipes do navegador para fechar o limiar, comparar uma rodada equivalente com o gravador nativo, usando a mesma entrada, e confirmar os resultados no desktop ao vivo. Se houver diferença relevante de score ou recall, o PCM do caminho nativo é a referência para o aceite. Gravações e manifesto permanecem locais.

## F1 · Treino e calibração

Usar a v2.1.3 com Python 3.13 para treino, em um diretório de trabalho fora do app. O Mac Apple Silicon pode treinar via MPS. Uma máquina CUDA pode executar o mesmo fluxo se necessário. Conferir cota de TTS antes de gerar os dados e escutar uma amostra das vozes do `setup` para validar como pronunciam a marca. `--language pt` seleciona o idioma das vozes e a escuta confirma se elas representam a pronúncia brasileira desejada. Os negativos fonéticos são explícitos nesse idioma. [Guia de treinamento v2.1.3](https://github.com/livekit/livekit-wakeword/blob/v2.1.3/client/python/TRAINING.md)

```sh
uv tool install --python 3.13 'livekit-wakeword[train]==2.1.3'
livekit-wakeword setup --wakeword axios --language pt --eval \
  --hard-negative acesso --hard-negative ações --hard-negative eixos
livekit-wakeword train --wakeword axios --type standard
livekit-wakeword eval --wakeword axios
```

O `setup` usa `LIVEKIT_URL`, `LIVEKIT_API_KEY` e `LIVEKIT_API_SECRET` no ambiente de treino. Versionar a receita, a revisão do trainer, o hash do ONNX e o relatório de validação. As gravações reais de calibração e validação ficam locais. O app recebe o ONNX, as dependências de inferência e a configuração do limiar. [Requisitos e cotas de TTS](https://github.com/livekit/livekit-wakeword/blob/v2.1.3/client/python/TRAINING.md#livekit-usage-and-quota)

Usar o `eval` como primeiro diagnóstico e varrer limiares no conjunto local de calibração. Partir de um cruzamento de limiar com debounce e reset do estado. Só acrescentar confirmação por múltiplos passos ou filtros se a comparação mostrar menos falsos disparos com perda aceitável de chamadas reais. Congelar a política antes de avaliar a reserva. O `0,5` da LiveKit é um ponto de partida calibrado no corpus do treino. [Calibração do trainer](https://github.com/livekit/livekit-wakeword/blob/v2.1.3/client/python/TRAINING.md)

Rodar o primeiro ONNX sobre as chamadas reais exportadas pelo painel antes de ajustar o limiar. Se a fala sintética for reconhecida e a fala real ficar abaixo da régua, investigar pronúncia e diferença de captura primeiro. Se ainda for preciso incorporar voz real ao treino, validar como o trainer aceita um dataset local e criar um conjunto de treino separado das gravações de calibração e validação.

## F2 · Integração com o desktop

- **Detector.** Usar `WakeWordModel` em um módulo LiveKit sob o supervisor atual, com PCM mono `int16` a 16 kHz em blocos de 1.280 amostras. O LiveKit usa um ambiente Python 3.11 com versões fixadas. O EfficientWord-Net importa uma dependência TFLite indisponível nesse ambiente no Mac. Quando há referências de “pare”, um subprocesso no Python original recebe os blocos PCM da mesma captura. O sidecar confirma a abertura do microfone e o carregamento dos detectores antes de sinalizar `ready`. [Cliente Python v2.1.3](https://github.com/livekit/livekit-wakeword/blob/v2.1.3/client/python/README.md)
- **Ciclo de vida.** Reaproveitar seleção de entrada, IPC e roteamento `#geral`. Limpar o estado do modelo quando a escuta de wake for pausada ou reaberta, após um disparo e após trocar de dispositivo. Preservar a supressão durante TTS e sua cauda, manter `interrupt` com estado e cooldown próprios e proteger a abertura do Live contra eventos duplicados. Serializar a troca de processo para garantir um único sidecar de escuta. Erros fixos de modelo, configuração ou permissão devem aparecer na interface. Para falhas transitórias de captura, aplicar a política de recuperação do supervisor com limite de tentativas. [Rota de áudio](../../neo-desktop-tauri/src-tauri/src/services/audio_route.rs) · [Supervisor](../../neo-desktop-tauri/src-tauri/src/services/wake.rs#L700)
- **Configuração e interface.** Declarar limiar, debounce e tempos da política de wake em `[wake_word]` no `neo.toml`, com tipos em `shared/ajustes.py`. Disponibilizar esses valores ao desktop e persistir a última configuração válida localmente, com um padrão empacotado para o primeiro boot offline. Separar os ajustes do novo modelo dos overrides `NEO_WAKE_OWW_*` usados na linha de base. Exibir o gatilho em uso e o estado do detector em **Palavra de despertar**, com ações para testar o reconhecimento e cadastrar frases de interrupção como “pare”. [Ajustes do Neo](../shared/ajustes.py) · [Configuração do desktop](../../neo-desktop-tauri/src/components/WakeSettings.tsx)
- **Primeira fala após acordar.** Medir se o ASR captura apenas o gatilho, perde o começo do comando ou entrega “Axios, que horas são?” inteiro. Se o eco aparecer, tratar somente a abertura de uma sessão disparada por wake e com evidência das transcrições reais. Preservar o comando depois do gatilho e menções legítimas a Axios em sessões manuais ou turnos seguintes. O filtro atual de ecos fica no normalizador do `neo-voice`. [Normalizador de STT](../../neo-voice/service/stt_text.py#L92)
- **Diagnóstico.** Registrar localmente modelo, versão, rota de entrada, tempo armado, disparos aceitos, disparos suprimidos, falhas e latência. Amostrar scores sob o modo de teste e manter a captura de áudio fora dos logs de uso normal. Medir CPU e memória em repouso, além de verificar a rota do fone Bluetooth e a reconexão após suspensão.

## F3 · Piloto e critérios de promoção

Rodar primeiro em modo de teste, com o candidato recebendo áudio sem abrir o Live. Usar a mesma captura para comparar detectores quando fizer sentido ou reproduzir o mesmo corpus offline. Fazer a última rodada com o candidato como único motor de ativação em `tauri dev`, nos dois caminhos do Live e no uso real do Mac.

| Medida | Aceite inicial proposto |
| --- | --- |
| Falsos disparos | Meta de até 0,1 por hora. Reservar 30 horas de áudio negativo/escuta armada sem disparo indevido para o primeiro corte. Com zero em 30 horas, o limite superior unilateral de 95% fica em cerca de 0,1/h sob a hipótese de Poisson. Publicar contagem, horas e comparação com a linha de base. Se a linha de base também der zero, ampliar os cenários que costumam disparar antes de alegar ganho. |
| Chamadas reconhecidas | Pelo menos 90% em 100 tentativas reais reservadas, informando o resultado por condição. Medir separado para “Axios” isolado e seguido de comando. |
| Tempo e abertura | p95 de até 500 ms do fim da palavra ao evento de wake no desktop. Medir também até o microfone do Live estar pronto e conferir se a primeira fala chega completa. Uma abertura por chamada, no `#geral`, com a janela em foco e com o notch. |
| Regressões | “Pare” interrompe a fala nos dois caminhos do Live com as referências existentes. TTS do Neo, alternância rápida do toggle, wake desativado, modo teste, falta de rede, sono e troca de dispositivo têm comportamento verificável. Registrar CPU e memória comparadas ao atual. |

Roteiro manual mínimo. Dizer “Axios”, esperar o Live e perguntar “Que horas são?”. Repetir com “Axios, que horas são?” de uma vez. Durante uma resposta longa, dizer “pare”. No Live aberto manualmente, dizer “Me explica como Axios funciona” e conferir a transcrição. Fora do Live, tocar um vídeo que mencione Axios e anotar se houve ativação. Repetir com a janela em foco, em segundo plano e com fone Bluetooth. Registrar horário, rota, resultado no diário e trecho do log que confirma o caminho.

## F4 · Migração e limpeza

Promover LiveKit como motor padrão só após o aceite do piloto. Durante a observação, manter a configuração anterior como reversão explícita, com um detector de ativação por vez. Modelo ausente, erro persistente ou qualidade abaixo do critério deixam a ativação por voz indisponível ou em teste e o Live manual segue acessível. Depois do período de observação, remover o caminho de openWakeWord da execução e atualizar os scripts, a documentação local e `.env.example`. Preservar as referências e amostras do “pare” e deixar os dados históricos de wake no disco.

## Execução do piloto

O gravador em `/wake` exporta o roteiro em PCM. A bancada `bench_wake.py` avalia os WAVs dos dois motores. Inicie o desktop com `NEO_WAKE_ENGINE=livekit` para registrar detecções de Axios em modo piloto. O padrão continua em “Ei Neo” até o aceite da F3. [Comandos de instalação e teste](../../neo-desktop-tauri/sidecar/wake/README.md#piloto-axios-com-livekit)

### Primeiro modelo de Axios

Em 30/11/2026, o LiveKit WakeWord v2.1.3 gerou 825 clipes com `--language pt --clips 0.5`, usando “acesso”, “ações” e “eixos” como confusores. O `setup` usou apenas os pools do split de treino (`musan_noise`, `dns_noise`, `mit_rir` e `librispeech`). O ajuste no Metal usou 1.200 passos com lotes de 64 (`16` wake, `4` confusores, `36` fala, `8` ruído), aquecimento de 120 passos e três workers. A calibração do exportador usou 20 minutos de fala e 10 de ruído. Artefato local em `neo-desktop-tauri/sidecar/wake/models/axios.onnx`, SHA-256 `76a3ba43cc0750ca4a4c805cb6ba0c010f1c717a41e01d1bf7e7b75e3463ce45`.

| Limiar | Chamadas reconhecidas | Confusores | Fala comum | Menções incidentais |
| --- | --- | --- | --- | --- |
| 0,20 | 19/20 | 1/12 | 0/6 | 0/6 |
| 0,25 | 19/20 | 0/12 | 0/6 | 0/6 |
| 0,30 | 18/20 | 0/12 | 0/6 | 0/6 |
| 0,50 | 16/20 | 0/12 | 0/6 | 0/6 |

O piloto começa em `NEO_WAKE_LIVEKIT_THRESHOLD=0.25`. Foram 44 clipes de voz real da mesma sessão, com 3,7 minutos de áudio. O sidecar também emitiu uma detecção de piloto ao reproduzir um desses clipes com o arquivo instalado. O aceite depende das gravações reservadas, da escuta contínua e dos testes com microfone no Mac previstos na F3.
