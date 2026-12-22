# Oficina em tempo real — roteiro de system design

## Problema e cenário

Uma equipe mantém uma aplicação e acompanha um incidente pela Oficina. Durante um deploy, pessoas em vários dispositivos abrem a conversa do incidente. Elas veem mensagens, andamento e conclusão das tarefas. Ao trocar de rede, um dispositivo volta do último evento aplicado. Quando o deploy termina, a mudança de estado fica no histórico mesmo que alguém estivesse desconectado. Uma sala com muita audiência não pode atrasar as demais.

A primeira entrega usa a conversa de uma sala da Oficina. Duas sessões autenticadas abrem a mesma conversa. Uma cria uma tarefa real, a outra vê as transições ao vivo e ambas recuperam o mesmo resultado ao reconectar. O laboratório replica esse fluxo com contas, conversas, eventos e clientes sintéticos. Execuções de modelos e de ferramentas seguem o ciclo próprio da Oficina. Voz, vídeo e operação em várias regiões ficam fora da primeira entrega.

Hoje a Oficina exige a conta administradora, registra eventos com sequência por conversa e consulta o andamento periodicamente no Desktop. O piloto pode reaproveitar esses caminhos. O laboratório mede distribuição entre contas isoladas. Um produto público com múltiplas contas exige um contrato de identidade e associação a salas antes da abertura a terceiros. [Identidade e rotas da Oficina](../api/routes/crew.py#L63) · [Diário da conversa](../core/crew/threads.py#L164) · [Consulta de andamento](../../neo-desktop-tauri/src/components/CrewTaskCard.tsx#L197)

## Metas e perfil de carga

Conexão simultânea é um socket autenticado e aberto, com uma assinatura de conversa no perfil inicial. Uma pessoa pode ocupar vários sockets. Os valores abaixo são hipóteses para o laboratório. O relatório deve registrar o perfil que efetivamente rodou.

| Medida | Hipótese inicial |
| --- | --- |
| Conexões simultâneas | 2 milhões por 60 minutos, em uma região com três zonas |
| Escritas de eventos duráveis | 10% dos clientes ativos, cada um produzindo em média um evento a cada 10 s, para 20 mil eventos/s no pico modelado |
| Entregas normais | Média de dez assinantes por evento, para 200 mil entregas/s. Registrar também a distribuição por conversa |
| Conversa muito acessada | 100 mil assinantes e um evento por segundo durante 10 minutos, sobrepostos ao tráfego normal |
| Heartbeat | Um ping a cada 30 s com intervalo inicial distribuído, cerca de 67 mil pings/s e 67 mil pongs/s |
| Reconexão | Testar a volta de 20% dos clientes em dois minutos, em média 3,3 mil/s, e uma rajada de 10 mil novas tentativas/s |
| Latência de entrega saudável | Do commit à aplicação pelo cliente, p95 ≤ 250 ms e p99 ≤ 1 s, medidos em estado estável, inclusive no cenário de conversa muito acessada |
| Recuperação | Após perder uma zona, p95 das sessões afetadas com transporte e estado restabelecidos em até 120 s. Zero eventos duráveis confirmados perdidos e zero duplicatas visíveis nos testes |
| Disponibilidade mensal | Objetivo de 99,9% para assinatura e entrega. Aprovação da capacidade exige testes de carga e falha. A disponibilidade mensal exige observação em operação |

Com um corpo médio de 512 bytes, 200 mil entregas/s consomem cerca de 102 MB/s de payload, ou 0,82 Gbit/s. A conversa de 100 mil assinantes acrescenta até 51 MB/s nesse cenário. TLS, framing, heartbeats e replays entram na medição de rede. A 20 mil eventos/s, uma hora de pico soma cerca de 37 GB de payload persistido antes de índices e réplicas. A retenção depende do volume médio medido e do custo de recuperação.

Se uma instância sustentar 50 mil sockets no perfil misto, operar a 70% daria 35 mil conexões por instância. Isso pede 58 instâncias para 2 milhões de conexões ou 87 distribuídas em três zonas iguais para manter essa capacidade após perder uma zona, assumindo distribuição uniforme. É um exemplo de cálculo. A topologia final sairá do menor limite medido entre CPU, memória, descritores, rede, handshake, fan-out e recuperação. O ensaio registra também o custo por milhão de conexões-hora.

## Arquitetura e contrato

```mermaid
flowchart LR
    C["Desktop ou cliente de carga"] -->|"HTTPS · comandos e snapshot"| API["API da Oficina"]
    C <-->|"WebSocket · assinatura e eventos"| LB["Balanceador"]
    LB <--> G["Gateways de conexão"]
    G -->|"autorização e replay"| API
    API --> DB[("Postgres · estado, diário e outbox")]
    DB --> P["Publicador da outbox"]
    P --> B["Broker de eventos"]
    B --> G
```

- **Escrita.** HTTPS continua sendo o caminho de comandos. O servidor valida a identidade e o acesso à conversa. Operações repetíveis usam chave de idempotência por conta e operação. Uma transação grava o estado, o evento sequenciado e a entrada de outbox. O publicador entrega depois do commit e o reenvio usa o mesmo ID de evento. Para o ensaio de perda de zona, exigir confirmação de persistência fora da zona primária antes de responder sucesso.
- **Distribuição.** O gateway mantém as assinaturas e as filas dos sockets que atende. Após provar o fluxo em um processo, usar o broker para entregar uma cópia por gateway interessado, que distribui localmente. A unidade de ordenação é a conversa. NATS JetStream é o primeiro candidato a avaliar para o caminho entre processos. O Postgres mantém o histórico que permite recompor o estado.
- **Envelope.** Cada evento durável carrega versão do esquema, ID estável, ID da conversa, sequência, tipo, horário de commit e carga útil mínima. Mensagem criada e mudança de estado de tarefa são duráveis. A sequência exposta deve ser contígua dentro do fluxo autorizado. Se o diário interno tiver eventos privados, a projeção precisa de cursor próprio. Presença e indicadores transitórios, se entrarem no piloto, usam outro fluxo e podem ser descartados ou agregados.
- **Retomada.** O cliente envia o último número aplicado àquela conversa. O gateway começa a acompanhar o fluxo ao vivo com buffer limitado, obtém uma marca de corte e recupera do diário até essa marca. Depois elimina duplicatas e entrega o buffer em sequência. Uma lacuna dispara nova recuperação. Um cursor fora da janela de replay recebe um snapshot consistente com sua sequência, seguido dos eventos posteriores. O cliente só avança o cursor depois de aplicar o evento.
- **Limites e acesso.** Cada fila tem teto de bytes, de mensagens e de tempo. Ao exceder o limite com eventos duráveis, o gateway encerra a sessão e o cliente retoma com backoff exponencial e jitter. O gateway valida cada assinatura e replay dentro da conta. A revogação encerra a assinatura ativa, com prazo máximo medido no laboratório. Métricas agregam por zona, instância e rota. Payloads e credenciais ficam fora da telemetria.
- **Primeira escolha de implementação.** Provar o fluxo com o Core atual e Postgres, aproveitando a sequência existente e as rotas de leitura para reconciliação. Medir polling e WebSocket com a mesma carga. Se sockets e fan-out prejudicarem a API, isolar o gateway. Go é o candidato para essa avaliação, com decisão baseada em memória por conexão, throughput, latência e custo operacional.

## Etapas de desenvolvimento

| Fase | Entrega | Critério de saída |
| --- | --- | --- |
| F0 · Contrato e linha de base | Reproduzir o cenário na Oficina. Definir eventos, autorização, cursor e SLOs. Instrumentar o polling atual e escrever a decisão de transporte | Registrar o commit, o ambiente, o perfil de carga, as consultas/s, a latência observada e o estado final esperado |
| F1 · Fluxo completo | Uma conversa, dois clientes, um WebSocket autenticado, dois tipos de evento durável e retomada. Integrar a primeira assinatura no Desktop com retorno ao fluxo de leitura existente | Os dois clientes convergem após uma queda entre eventos. Testes cobrem duplicata, lacuna, cursor antigo, revogação e acesso entre contas |
| F2 · Várias réplicas | Outbox transacional, distribuição entre gateways, filas limitadas, drenagem em deploy e observabilidade. Versionar o gerador de carga e os cenários | Passar em 1 mil e 10 mil conexões com carga mista. Um cliente lento e a queda de um gateway não afetam o estado dos demais |
| F3 · Encontrar o limite | Medir uma instância até saturar. Rodar 100 mil e 500 mil conexões distribuídas. Usar conversas de tamanhos variados e forçar rajadas de reconexão | Identificar o primeiro recurso que satura e medir custo, folga e comportamento sob sobrecarga. Confirmar que os próprios geradores têm margem |
| F4 · Provar 2 milhões | Subir a 1 milhão e depois 2 milhões com geradores distribuídos. Rodar 60 min em carga mista e repetir com conversa muito acessada, reinício do publicador, falha do broker e perda de uma zona em ensaios controlados | Publicar o relatório por ensaio com conexões autenticadas, entregas/s, p95/p99, tempo de recuperação, contagem de perdas e duplicatas visíveis, custo, topologia e commit |
| F5 · Piloto operacional | Liberar para uma sala de teste por configuração, preparar alertas e procedimento de retorno ao caminho de leitura | Fazer um deploy com drenagem, exercitar rollback e registrar a variação de latência e erros antes e depois |

### Primeira sprint

1. Criar uma conversa de laboratório, dois clientes autenticados e uma tarefa reproduzível com dois estados observáveis. Guardar a sequência esperada como referência para o teste.
2. Medir o tempo do commit até a tela no caminho atual. Registrar consultas/s, custos de leitura no Postgres e quantas consultas ocorrem enquanto a conversa está ociosa.
3. Implementar assinatura da conversa e recuperação por cursor, com autenticação e limites. Exibir a mudança no segundo Desktop enquanto a tarefa roda.
4. Cortar a conexão depois do primeiro evento, registrar o segundo enquanto o cliente está fora e mostrar a retomada sem duplicar o primeiro. Encerrar com a gravação do cenário e a linha de base do benchmark.

O aceite da sprint é a demonstração reproduzível no Desktop. O aceite de escala é o relatório de F4, com o perfil efetivamente alcançado e os limites encontrados.
