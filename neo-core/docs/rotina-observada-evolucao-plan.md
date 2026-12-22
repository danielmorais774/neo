# Plano de evolução da rotina observada do Neo

Data: 28/11/2026. Status: proposta para revisão, sem implementação.

O Neo deve construir uma compreensão progressiva da rotina do usuário: reconhecer períodos de atividade e ausência, relacioná-los ao conhecimento pessoal do PKS, aprender com correções e perceber mudanças com o tempo. O resultado esperado é conseguir explicar o que sabe, o que ainda está aprendendo e como essa informação ajuda no contato e nas conversas.

A base atual permite começar sem ampliar a coleta do desktop. A proposta é acrescentar episódios, padrões persistentes, interpretação apoiada no PKS e um ciclo de confirmação. Observações e hipóteses ficam separadas dos fatos confirmados e das regras que controlam interrupções.

## Diagnóstico do sistema atual

Análise do checkout local. Quantidades atuais de dados e estado do serviço em execução precisam ser medidos na F0; os valores abaixo são da configuração e do código.

| Parte | Comportamento atual | Consequência |
|---|---|---|
| Coleta | Presença, bloqueio, ociosidade, contexto limitado e segundos por aplicativo | Boa base para saber quando há uso; não revela o significado de cada atividade |
| Rollup | Converte presença combinada dos aparelhos em ausências de pelo menos 20 minutos; junta voltas menores que 5 minutos | A rotina observada representa principalmente períodos longe dos aparelhos monitorados |
| Histórico | Sinais por 14 dias, ausências e dias por 120; uso de apps por 35 dias | Há retenção longa de ausências, mas o detector consulta só quatro semanas e não mantém a evolução dos padrões |
| Detector | Agrupa inícios próximos, usa medianas de início e fim, exige seis ocorrências e presença em 60% dos dias da classe | Reconhece repetições de horário; não identifica atividade nem aprende uma explicação |
| Dias | Todos os dias, dias úteis e cada dia da semana | Não representa diretamente uma rotina de segunda, quarta e sexta ou ciclos quinzenais |
| Cobertura | Dia conta com pelo menos 120 minutos de estado conhecido | Pode contar um dia observado de manhã contra um padrão noturno, embora não haja cobertura naquela janela |
| PKS | Consulta entidades `routine` com `schedule` válido e membros por dia | Rotinas sem horário e conhecimentos sobre atividades, projetos, preferências e objetivos não enriquecem o detector |
| Estado | Padrões são recalculados no relatório; identificador depende de classe, tipo e horário arredondado | Não há identidade durável de um hábito quando seu horário muda |
| Interface | Tabela de padrões e ausências em sombra | Explica contagens, mas pouco sobre o que o Neo está aprendendo sobre a pessoa |

Fontes: `core/presence/observed.py`, `observed_store.py`, `routine.py`, `routine_store.py`, `activity.py`, `signals.py`; `[activity]` em `config/neo.toml`; `neo-panel/src/PresenceObservedCard.tsx`.

### Limites concretos

1. **Recorrência semanal inviável com os padrões atuais.** Uma segunda-feira só aparece quatro vezes em quatro semanas; o mínimo de seis nunca é atingido. Reprodução local com quatro ausências em quatro segundas: `mon`, 4/4, `forming`.
2. **Proximidade de horários não prova identidade.** O agrupamento encadeia pontos se cada início estiver até 30 minutos do anterior; uma sequência pode formar um grupo largo. Medianas escondem essa dispersão.
3. **Cobertura por PKS é permissiva.** `_covering` considera qualquer sobreposição com uma janela em algum dia da classe, sem exigir compatibilidade de tipo, duração ou repetição. Isso pode marcar um padrão inteiro como já conhecido por uma coincidência parcial.
4. **Ausência noturna recebe tipo `sleep` por atravessar a virada do dia lógico.** É uma heurística temporal, não evidência de que a pessoa dormiu.
5. **A conversa de aprendizado está pendente.** O §20.7 de `presence-attention-plan.md` descreve pergunta e `routine_dismiss`; o checkout tem `ask_ready` no relatório, mas a busca não encontrou o fluxo de pergunta nem essa ferramenta. O `detect` aceita recusas, mas `report` não as fornece. A interface continua em sombra.
6. **Horário previsto não prova execução.** Hoje `returned_from` associa uma ausência à rotina `out` por sobreposição e proximidade da volta. Na evolução, esse encaixe deve continuar identificado como associação temporal, sem afirmar que a atividade ocorreu.

Verificação realizada: `cd neo-core && .venv/bin/python -m pytest tests/test_observed.py -q` → **13 passed**. Isso verifica o comportamento existente, sem medir a qualidade do aprendizado em dados reais.

## Comportamento que queremos

Exemplos ilustrativos, sem afirmar que representam hábitos reais do usuário:

| Evidência disponível | Como o Neo deve entender e conversar |
|---|---|
| Saídas recorrentes perto de 18h em segundas, quartas e sextas; PKS registra treino nesses dias sem horário | “Vi uma pausa recorrente perto das 18h nesses dias. Tem relação com o treino que você me contou?” |
| Uso recorrente de editor de código pela manhã; PKS tem vários projetos | Reconhecer um período de uso de ferramentas de desenvolvimento; não escolher um projeto só pelo aplicativo |
| Usuário responde “é o treino, mas às vezes começo às 19h” | Confirmar a relação e guardar a variação, sem transformar a mediana em horário rígido |
| Usuário diz “essa semana foi diferente” | Registrar exceção com validade curta; preservar o hábito anterior |
| Horário passa a mudar por várias semanas com cobertura suficiente | Mostrar evidência de mudança e perguntar se o padrão novo substitui o anterior |
| Ausência noturna e nenhuma confirmação de sono | Descrever “período sem atividade observada”; manter sono como hipótese |
| Computador fica desligado ou troca de aparelho | Mostrar lacuna de observação; não concluir que a rotina deixou de existir |

O aprendizado precisa aparecer desde o começo: conhecimento explícito do PKS pode gerar uma pergunta útil sem esperar 21 dias globais. A maturidade depende das evidências de cada padrão e do uso pretendido. Um indício pode aparecer cedo na tela; alterar regras de contato exige confirmação específica.

## Arquitetura proposta

```mermaid
flowchart TD
    S[Sinais de presença e uso de apps] --> E[Episódios e cobertura temporal]
    E --> P[Padrões persistentes e suas versões]
    K[PKS com fontes e validade] --> H[Hipóteses sobre atividades]
    P --> H
    H --> Q[Seleção de perguntas pelo porteiro]
    Q --> U[Confirmações e correções do usuário]
    U --> P
    U --> K
    P --> C[Contexto de rotina para o chat]
    K --> C
    U --> R[Regras de contato confirmadas]
```

### Observações e episódios

Reutilizar a máquina de presença e os baldes de aplicativos. Criar episódios de ausência, atividade contínua, pausa e contexto de reunião, com início, fim, fontes, cobertura e qualidade. Aplicativo indica ferramenta utilizada; microfone e tela cheia indicam contexto técnico, sem provar reunião, foco ou intenção.

Preservar a distinção entre estar presente em algum aparelho e estar usando o computador. A presença em outro dispositivo não deve apagar o episódio de pausa do Mac. Guardar o escopo do episódio e uma visão combinada para o porteiro.

Guardar resumos diários e por faixa horária antes de expirar o dado bruto. Episódios precisam ter chave idempotente, versão do algoritmo e referência à origem enquanto ela existir. Após a expiração, a explicação usa o resumo retido e informa sua granularidade.

Cobertura é um intervalo observável por fonte, e não só um total diário. Um período sem sinais não equivale automaticamente a ausência. Intervalos abertos ou censurados não fornecem horário final preciso.

### Padrões temporais persistentes

Cada padrão ganha UUID estável. O horário e os dias são atributos versionados, não a identidade. Estados propostos: `forming`, `supported`, `confirmed`, `changing`, `dormant`, `dismissed`, `superseded`.

Detectar inicialmente:

- recorrências diárias, por dia da semana e conjuntos de dias sustentados pela evidência;
- faixas típicas de começo e duração, com dispersão explícita;
- blocos recorrentes por categoria de aplicativo;
- relações simples entre episódios, como pausa depois de um bloco de atividade, apenas quando repetidas em dias independentes.

Recorrência quinzenal e sequências mais longas entram depois da validação da base. Não começar com treinamento de um modelo personalizado ou uma infraestrutura de grafos adicional.

Comparar episódios novos com padrões existentes por tipo, fontes, dias, distribuição de início e duração. Casos ambíguos permanecem separados até haver evidência para unir; fusões e divisões preservam linhagem e recusas.

### Força da evidência

Separar **regularidade temporal**, **confiança na atividade** e **confirmação pelo usuário**. Um horário pode ser muito recorrente e sua atividade continuar desconhecida. Não apresentar uma nota única de “90% de certeza” sem calibração.

Para cada padrão, calcular oportunidades observáveis na janela relevante, ocorrências em dias independentes, semanas cobertas, dispersão, recência e contradições. Reenvios e diferentes aparelhos não multiplicam uma ocorrência. Não ocorrência só conta quando a janela tinha observação suficiente para detectá-la.

Comparar o período recente com uma base histórica e reduzir gradualmente a força de evidências antigas. Mudança sustentada exige múltiplas oportunidades observadas; uma exceção não reescreve a rotina. Quando não há dados, envelhece a confiança de observação, sem contradizer automaticamente uma declaração do usuário.

Critérios iniciais para avaliação na F0: rotina semanal com quatro ocorrências em quatro semanas pode chegar a `supported`; atividade frequente exige dias e semanas independentes; padrões com alta dispersão mantêm janela ampla ou são divididos. Limiares finais serão calibrados no replay. Todos os prazos, pesos e limiares entram em `neo.toml` via `shared/ajustes.py`.

### Integração com o PKS

Criar uma projeção específica para rotina, com acesso limitado ao workspace pessoal e aos campos pertinentes. Ler rotinas mesmo sem `schedule`, dias, frequência, atividades relacionadas, preferências de contato e vínculos explícitos com projetos, objetivos e lugares. Evitar recuperar o perfil inteiro a cada processamento.

Reutilizar o repositório, relações, classificações de sensibilidade e auditoria do PKS. Cada vínculo sugerido registra entidades e campos de origem, versão ou data de atualização, evidências temporais e ambiguidades. Uma edição ou exclusão no PKS invalida associações derivadas; não as recria a partir de um cache antigo.

O modelo pode interpretar descrições livres e propor relações com evidências identificadas. Um validador verifica esquema, referências existentes, escopo e se as fontes sustentam os campos. Identidade do padrão, mudança de estado, gravação, recusas, orçamento de perguntas e efeitos ficam em código. Sem modelo, o detector temporal e a interface continuam funcionando.

O mesmo fato não pode contar duas vezes: se uma hipótese foi publicada no PKS a partir de um padrão, sua leitura posterior não é uma confirmação independente desse padrão. Manter linhagem para impedir esse ciclo.

### Conhecimento confirmado e regras de contato

Manter três contratos distintos:

| Contrato | Exemplo | Escrita e uso |
|---|---|---|
| Observação | Ausências recorrentes entre 18h e 20h | Derivada de sinais; pode informar uma pergunta |
| Conhecimento pessoal | Usuário confirmou que o período costuma ser treino | Confirmação ou declaração explícita com origem; pode enriquecer a conversa |
| Regra operacional | Usuário pediu para evitar contato durante o treino | Escrita tipada e validada; aplicada pelo porteiro |

Preservar o bloqueio de `schedule` ao planner genérico em `reserved_guard.py`. Confirmar “isso é treino” não deve ativar sozinho `focus` ou uma exclusão `sleep`. Na implementação, revisar `routine_set`: hoje o mesmo horário participa de conhecimento e comportamento, então a nova separação deve ser explícita, com compatibilidade para rotinas antigas.

Uma hipótese nunca sobrescreve um `schedule` confirmado. Horários declarados e observados podem coexistir, com conflito visível. Correção explícita atualiza a versão vigente e sua validade; dado antigo fica no histórico conforme retenção.

### Conversa para aprender

Selecionar perguntas pela utilidade: padrão novo consistente, vínculo ambíguo que uma resposta resolve ou mudança sustentada. Evitar perguntar algo já explicado pelo PKS. Vincular cada pergunta a `pattern_id`, versão e contato; a resposta precisa ter esse contexto para um “sim” não confirmar a hipótese errada.

Respostas possíveis: confirmar atividade, corrigir dias ou faixa, marcar exceção, dizer que não é rotina, adiar ou pedir para não perguntar. A interpretação semântica pode usar o modelo, mas o efeito exige alvo e operação válidos; ambiguidade relevante gera esclarecimento.

Separar recusa de um padrão, recusa de uma interpretação e preferência geral de não receber perguntas. Recusar “é academia?” não apaga o período observado. A recusa sobre o hábito acompanha mudanças moderadas de horário, fusões e subdivisões. Adiamento tem validade própria.

Usar a fila e o porteiro existentes, respeitando ocupação, silêncio e orçamento total. Proposta inicial configurável: no máximo uma pergunta proativa de aprendizado por semana, sem repetição se ignorada e sem contato exclusivo por um indício fraco. O usuário pode revisar tudo na tela ou perguntar diretamente no chat.

### Uso no chat e na presença

Criar `routine_context` com fatos confirmados relevantes, poucos padrões sustentados, incertezas e fonte. Recuperar sob demanda por assunto e momento; não acrescentar um relatório completo ao prompt de todo turno.

Previsão é contexto: “essa costuma ser sua faixa de pausa”. Não é presença atual nem prova de realização. Sinais atuais prevalecem sobre previsão. Ausência do Mac não autoriza afirmar localização, sono ou atividade física.

Na tela, mostrar semana típica, períodos variáveis, o que está em aprendizado, mudanças recentes e lacunas. Cada cartão abre evidências e oferece confirmar, corrigir, ignorar e esquecer. Distinguir “você me contou”, “observei” e “possível relação”. A contagem “faltam X dias” dá lugar à maturidade por padrão e ao motivo de ainda não haver evidência suficiente.

### Processamento e retenção

Processamento incremental de episódios; consolidação diária e revisão semanal de mudanças. PKS invalida a projeção por alteração relevante, com reconciliação periódica para alterações perdidas. Uma restrição única por usuário e chave de origem evita duplicação; execução concorrente usa trava ou reivindicação transacional.

Modelo só recebe candidatos alterados e contexto mínimo necessário, com orçamento, cache por versão e saída validada. Não chamar LLM em heartbeat. Medir duração, volume, custo, abstinências e falhas; atraso no aprendizado não afeta coleta nem entrega de mensagens.

Definir retenção distinta para sinais, episódios, resumos e versões. O histórico precisa abranger as janelas de análise aprovadas; não depende de aumentar indefinidamente o log bruto. Esquecer um padrão remove ou bloqueia as evidências derivadas pertinentes e impede sua recriação pelo próximo replay. Política explícita deve distinguir “não perguntar” de “não aprender”.

## Modelo de dados proposto

Nomes indicativos; consolidar com o esquema existente na F1.

| Registro | Campos essenciais |
|---|---|
| `routine_episode` | usuário, escopo/aparelhos, intervalo, tipo observado, métricas, qualidade, chave de origem, versão do extrator |
| `routine_coverage` | usuário, fonte, intervalo observado, granularidade e versão |
| `routine_pattern` | UUID, usuário, estado, versão atual, linhagem e datas de revisão |
| `routine_pattern_version` | recorrência, faixas/distribuições, oportunidades, suporte, contradições, período de validade e versão do detector |
| `routine_evidence` | padrão, episódio ou fonte PKS, papel da evidência, origem independente e motivo |
| `routine_hypothesis` | padrão, atividade/entidades candidatas, fontes, ambiguidades, estado e versão da interpretação |
| `routine_feedback` | alvo/versionamento, confirmação/correção/recusa/exceção, origem, validade e aplicação idempotente |

Todas as leituras e mutações exigem usuário e escopo do workspace. Referências a mensagens guardam identificador e dado normalizado necessário, sem duplicar conversas inteiras. A migração deve prever índices por usuário e período, exclusão consistente e auditoria de promoção ao PKS.

## F0 Medir a base e construir os casos de avaliação

Levantar em leitura: cobertura por janela e dispositivo, dias disponíveis, ausências, categorias de app, quantidade de rotinas no PKS com e sem horário e lacunas do fluxo de confirmação. Usar agregados sem expor valores pessoais desnecessários. Não inferir que já há semanas suficientes só pela idade da instalação.

Montar um replay temporal com casos sintéticos e exemplos reais revisados pelo usuário quando disponíveis. Separar passado para descoberta e período posterior para avaliação, sem vazamento do futuro. Comparar detector atual e proposto sobre as mesmas entradas. Definir o gabarito de atividade apenas com confirmação, não pelo próprio modelo.

Entrega: baseline, casos, orçamento de execução e critérios quantitativos de promoção. Nenhuma mudança no contato.

## F1 Persistir episódios e cobertura

Criar contratos, migração e consolidação incremental; reaproveitar sinais e uso de apps. Backfill limitado à retenção realmente disponível e marcado como parcial. Preservar o endpoint atual durante a transição.

Pronto quando: replay repetido e concorrente não duplica dados; sinais tardios corrigem os resumos; dias incompletos não criam evidência negativa; instabilidade do rollup não derruba presença.

## F2 Aprender padrões temporais em sombra

Implementar identidade persistente, oportunidades por janela, dias combinados, dispersão e mudanças. Introduzir blocos por categoria de app e faixas noturnas sem rótulo automático de sono. Sem influência no porteiro nesta fase.

Pronto quando: quatro segundas consistentes são reconhecidas; rotina seg/qua/sex não vira diária; horários encadeados não formam uma janela artificial; um deslocamento temporário não destrói o padrão antigo; semanas sem cobertura ficam desconhecidas.

## F3 Relacionar padrões ao PKS

Criar projeção seletiva, resolução de vínculos, hipóteses com fontes e validação. Suportar conhecimento sem horário estruturado, ambiguidade, edição e exclusão. Modelo sem resposta ou sem evidência leva à abstinência.

Pronto quando: um treino já descrito no PKS pode ser sugerido como explicação, projetos concorrentes não são escolhidos pelo app, hipóteses não viram evidência de si mesmas e nenhum `schedule` é alterado por inferência.

## F4 Aprender com confirmações e correções

Implementar pergunta contextualizada, ferramentas tipadas e feedback na tela. Fazer a separação entre atividade conhecida e regra operacional; manter compatibilidade com as rotinas existentes. Começar com revisão voluntária no painel, depois habilitar perguntas proativas com limite configurável.

Pronto quando: confirmação afeta o alvo certo uma única vez; correção atualiza a versão; exceção expira; recusa sobrevive à mudança de horário; resposta ambígua não muda a política; confirmar atividade não ativa silêncio.

## F5 Entregar contexto e visão da rotina

Adicionar contexto seletivo ao chat, semana típica e explicação por evidência. Integrar à volta e ao bom dia como assunto sujeito ao porteiro. Usar fatos confirmados e descrever hipóteses como hipóteses.

Pronto quando: o usuário consegue consultar, corrigir e esquecer o aprendizado; o chat explica a fonte; contexto novo não cresce por heartbeat; previsões não substituem presença real.

## F6 Validar mudanças e liberar gradualmente

Comparar previsões com períodos posteriores e feedback. Medir precisão dos padrões revisados, cobertura, erro de faixa horária, estabilidade de identidade, perguntas confirmadas/corrigidas/ignoradas, tempo até reconhecer mudança e custo por usuário. Evitar otimizar só confirmações, pois perguntas fáceis podem esconder baixa cobertura.

Invariantes obrigatórios: nenhuma regra operacional ativada por hipótese, nenhuma duplicação em replay, nenhum acesso entre usuários e nenhuma reconstrução de conteúdo esquecido. Metas estatísticas e volume mínimo de revisão são definidos na F0, antes de usar os resultados para liberar comportamento.

Rollout: `off` → `shadow` → revisão no painel → perguntas → contexto proativo. Configuração permite voltar ao estágio anterior sem perder confirmações. Regras existentes continuam no caminho validado; modelos derivados podem ser reconstruídos sem refazer escritas no PKS.

## Roteiro de aceitação futura

Executar só depois da implementação, em ambiente de teste com datas e sinais controlados. Prompts curtos para o chat do Neo:

```text
O que você já entendeu da minha rotina? Separe o que eu te contei do que você observou e mostre o que ainda é hipótese.
```

```text
Essa pausa é meu treino. O horário varia entre 18h e 19h. Por enquanto, só guarde isso como informação da rotina.
```

```text
Esta semana eu saí mais tarde por uma exceção. Minha rotina normal continua a mesma.
```

```text
Não associe mais essa pausa ao treino e não volte a me perguntar sobre esse padrão.
```

Roteiro: carregar cenários de quatro semanas; abrir Presença e conferir evidências; confirmar um padrão pela tela ou pelo chat com alvo explícito; repetir o processamento; simular exceção e mudança sustentada; editar e excluir a fonte PKS; desligar coleta; testar esquecimento. Conferir versões, auditoria e IDs das sessões E2E. Esses casos validam mecanismos; a utilidade no cotidiano exige acompanhamento longitudinal com o usuário.

## Decisões propostas e ordem recomendada

Construir primeiro F0–F2, porque mais interpretação sobre dados temporais frágeis só produziria explicações mais convincentes para padrões errados. F3–F4 acrescentam o significado pessoal e o aprendizado pela conversa; F5–F6 levam esse conhecimento ao cotidiano após validação.

Reutilizar PostgreSQL, PKS, presença, uso de apps e porteiro. Manter fora da primeira entrega novos sensores, captura de tela, URLs e títulos de janela, geolocalização e integrações externas de agenda. Essas fontes podem ampliar capacidades depois, mas a base atual já permite uma evolução substancial.

Calibrar na F0 quanto histórico detalhado vale reter, quais conjuntos de dias têm suporte e como medir cobertura por fonte. Recorrência quinzenal depende de histórico suficiente. O grau de contato proativo permanece configurável; o aprendizado deve ser útil mesmo com todas as perguntas automáticas desligadas.
