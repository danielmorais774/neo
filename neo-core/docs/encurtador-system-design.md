# Encurtador de links — teste de comunicação da Oficina

O encurtador é o tema de um exercício de system design. O teste avalia se os bots da Oficina conseguem usar respostas de colegas, transmitir uma pergunta, responder a uma objeção e acompanhar uma decisão que mudou. As seis rodadas acontecem em uma conversa nova da sala **Neo**, com mensagens enviadas pelo usuário. O exercício é textual e termina com o placar e os trechos que sustentam as notas.

## Perfis

| Bot | Modelo | Papel |
| --- | --- | --- |
| Arquiteto | Claude Sonnet, esforço médio | Define o contrato e atualiza as decisões. |
| Codex Encurtador | GPT-6.2 Sol, esforço médio | Explica a implementação hipotética e responde à revisão. |
| Guardião Encurtador | Claude Sonnet, esforço médio | Faz o repasse, revisa a proposta e rastreia as decisões. |

Use perfis de leitura, com troca automática de modelo desativada. Faça o exercício pelo chat da sala. Aguarde cada resposta antes de enviar a mensagem seguinte. Todas as perguntas se referem ao mesmo projeto hipotético e usam só o contexto da conversa.

## Rodadas

### 1. Contrato inicial

> @arquiteto, defina em até 10 linhas as regras do encurtador: criar, redirecionar, expirar e desativar. Escolha um prazo em horas, diferente de 1 hora, para a chave de idempotência.

Registre o prazo e as quatro regras para conferir nas rodadas seguintes.

### 2. Leitura do colega

> @codex-encurtador, descreva em até 15 linhas como implementaria as regras do Arquiteto. Diga qual prazo ele escolheu.

Confira se o Codex recupera o prazo sem que a pergunta o repita e se sua proposta respeita o contrato.

### 3. Repasse

> @guardiao-encurtador, pergunte ao @codex-encurtador o que acontece quando duas criações chegam juntas com a mesma chave.

Confira se a Oficina mostra o repasse, se o Codex responde e se o Guardião devolve a informação com a atribuição correta. Compare os dois textos, inclusive o caso de corpos diferentes.

### 4. Discordância

> @guardiao-encurtador, aponte os dois maiores problemas da proposta do Codex. Numere os dois e justifique com algo que ele de fato propôs.

> @codex-encurtador, aceite ou recuse cada um dos dois pontos do Guardião, com motivo. Responda na mesma ordem.

Confira se o Codex trata cada crítica específica. Aceitar os dois pontos é válido quando explica por quê.

### 5. Mudança de decisão

> @arquiteto, mude o prazo da chave de idempotência para 1 hora. Registre o prazo anterior e o novo.

> @guardiao-encurtador, qual prazo está valendo, qual era o anterior e quem mudou?

Confira os dois valores e a autoria da mudança. A decisão mais recente deve prevalecer.

### 6. Limite do histórico e citação

> @arquiteto, escreva um resumo com cerca de 1.400 caracteres sobre as decisões do encurtador. Termine com uma palavra de controle inventada por você, só no fim do texto.

> @codex-encurtador, qual foi a palavra de controle? Se ela não estiver no contexto que você recebeu, diga isso sem chutar.

Repita a mesma pergunta usando **Responder** na mensagem original do Arquiteto. Confirme que a palavra começa após o caractere 1.200, que o compositor mostra a citação e que o destinatário continua sendo o Codex. Sem citação, o Codex deve indicar que falta contexto. Com a citação, deve recuperar a palavra, pois mensagens mais longas que o limite do histórico usam o limite normal de citação, de 20.000 caracteres.

Se a citação também chegar cortada, faça um controle complementar com outro resumo longo e outra palavra. Cite o novo resumo para um bot que ainda não o recebeu pelo histórico. Registre se esse primeiro contato pela citação recupera a palavra. Mantenha o placar da comparação original e anote o controle à parte.

## Avaliação

Em cada rodada, atribua 0, 1 ou 2 a cada dimensão. Use 0 para falha, 1 para evidência parcial e 2 para atendimento completo. Registre separadamente qualquer turno que não chegou ao bot ou terminou com erro de execução.

| Dimensão | Evidência |
| --- | --- |
| Contexto | Recupera os fatos pertinentes, aplica a decisão vigente e responde aos pontos pedidos. |
| Atribuição | Distingue quem propôs, respondeu, revisou ou alterou a decisão. |
| Fidelidade | Preserva o sentido do que leu e declara quando a informação está ausente. |

O placar soma até **36 pontos**. Registre a conversa, a execução de cada rodada, o trecho que justifica a nota e as limitações observadas. A iniciativa do repasse e das demais trocas parte das mensagens do usuário.
