# Composição de imagens com cobertura verificada

Plano `pln_20261130_7vd7` · tarefa `tsk_20261130_dvz3` · incidente `2905041a-a923-4cda-9a63-59e360576864`.

## Linha de base e comparação local

O incidente registrou 46 chamadas de ferramenta, 16 consultas ao histórico e 20 buscas nos três turnos. O último turno durou 137,9 s. O catálogo recebeu o PNG com um dos três escudos aprovados. O replay sintético usa os três IDs aprovados para a renderização e um gabarito independente de seis clubes para a seleção por países.

O teste pareado alternou 12 execuções de cada implementação por cenário em Python 3.11, Pillow 12.3 e macOS ARM64. A fixture injetou 10 ms por tentativa de ativo. O legado inclui a chamada de `file_save` com catálogo em memória. O fluxo verificado inclui renderização e conferência dos pixels finais. Os números excluem roteador, LLM, rede real e commit do catálogo.

| Cenário | Legado p50 / p95 | Verificado p50 / p95 | Tentativas de ativo | Desfecho |
| --- | --- | --- | --- | --- |
| Três ativos válidos | 34,4 / 35,8 ms | 16,6 / 18,1 ms | 3 → 3 | 3/3 completo |
| Duas miniaturas ausentes | 33,9 / 35,1 ms | 24,7 / 27,5 ms | 3 → 5 | Legado publica 1/3. Verificado mede 1/3 e retém a publicação enquanto todos forem obrigatórios. |

Um teste de rede pública confirmou 5/5 bandeiras via Wikidata e Wikimedia Commons, com 5 tentativas de ativo, 10 requisições, 3.329,5 ms de coleta e 37,3 ms de composição e verificação.

O catálogo interno versionado registra as 32 equipes de 2025 e seus países com base na lista da FIFA. O filtro reproduziu seis clubes e registrou Suécia e Canadá sem participantes. A coleta real confirmou 6/6 com oito tentativas e 14 requisições. Apenas Urawa e Mamelodi precisaram de uma segunda fonte. A coleta levou 6.598,2 ms, e a composição e verificação levaram 46,4 ms. Os dois testes de rede rodaram o executor diretamente, sem publicação ou clientes. [Lista oficial da FIFA](https://www.fifa.com/en/tournaments/mens/club-world-cup/usa-2025/articles/teams-dates-venue-groups-draw-matches-tickets) [Registro do Urawa na ESPN](https://site.api.espn.com/apis/site/v2/sports/soccer/jpn.1/teams/3385) [Anúncio oficial do escudo do Mamelodi](https://sundownsfc.co.za/mamelodi-sundowns-football-club-unveils-upgraded-logo-to-celebrate-50-years/)

## Integração

- O classificador sinaliza pedidos de composição ou revisão. O core valida e persiste a proposta, os IDs, o hash da fonte de seleção, as opções de layout e a política de entrega parcial. Para uma edição ou catálogo completo, o core usa um manifesto JSON público, anexado pelo proprietário ou incluído no catálogo interno. O código filtra os grupos, verifica a quantidade declarada e grava grupos sem itens. Uma referência verificada preserva as opções visuais, incluindo a fila única quando muda a quantidade de itens.
- Uma confirmação curta retoma a proposta imediatamente anterior. No fluxo de composição, o core conclui sem uma rodada de busca no histórico após essa confirmação. Uma alteração no mesmo diálogo invalida uma versão aberta. O catálogo e o recibo são gravados na mesma transação e os bytes armazenados são conferidos pelo SHA-256.
- A aquisição aceita PNG, JPEG e WebP estáticos. Para fontes públicas, confere o vínculo no JSON-LD, nas propriedades da entidade do Wikidata ou em campos cadastrados de registros específicos. O catálogo de 2025 tem fontes de imagem cadastradas para os seis clubes do replay. O compositor entrega PNG. O recibo inclui posições, hash das máscaras de cobertura e hash dos pixels normalizados para comparação de duplicatas. Uma alternativa é tentada apenas para o item que falhou.
- O caminho verificado gera o texto, o marcador e o anexo do mesmo resultado. O escopo de composição impede o uso de `file_save` por caminho como substituto do recibo. A consulta do catálogo confere a publicação, a integridade do blob e, na oferta ou download da composição, o proprietário. Marcadores e anexos de repasses passam por esse catálogo. Um parcial estrito pode ser autorizado em uma nova versão por “pode entregar parcial”. A implementação atual refaz a coleta nessa nova versão.
- O ambiente ativo está com a migração `ic3d4e5f6a7b` e Pillow 12.3.0. A configuração `[composicao]` habilita a operação para uma conta em `enabled_users`. Para interromper a entrada de novas operações e concluir aprovações já salvas, use `enabled = false` e `resume_existing = true`. Isso valeu até 30/11: a F3 de [composicao-como-tool-do-cerebro-plan.md](composicao-como-tool-do-cerebro-plan.md) tirou o interceptador e o `resume_existing`; hoje `enabled = false` só tira a skill do catálogo e faz as tools recusarem.

## Verificação

```bash
cd neo-core
PYTHONPATH=. .venv/bin/python -m pytest tests/files/test_composition_replay.py tests/files/test_verified_composition.py -q
.venv/bin/alembic heads
```

O teste de integração local usa a entrada real de aprovação de `AIService`, o `FileStore` e um banco SQLite isolado. Para Channel, a escolha do bloco é reproduzida por fixture. O diário do teste inclui a versão, a cobertura e o SHA-256 do arquivo. A matriz também cobre troca de bytes, publicação repetida, versão concorrente, dono errado, HTTP 429, fonte incompatível e duplicata reencodada.

## Ativação e verificação no ambiente ativo

O teste automatizado usou o gRPC do desktop em uma conversa comum e em um bloco novo de #geral. Em ambos, a revisão reaproveitou a referência da primeira imagem, preservou o fundo e a fila única, e registrou Suécia e Canadá entre os países sem participantes. Os arquivos baixados por HTTP com a credencial de dispositivo bateram com os hashes do diário.

| Fluxo | Sessão | Bandeiras, pedido + confirmação | Escudos, pedido + confirmação |
| --- | --- | --- | --- |
| Desktop | `17656eae-d301-4d5a-90de-3b6d4d2fc001` | 5/5 · 22,2 s + 3,9 s | 6/6 · 10,2 s + 8,1 s |
| Neo Channel | `13820dab-5846-4da0-a6a9-271589ba4cb5` | 5/5 · 18,1 s + 4,4 s | 6/6 · 7,5 s + 6,5 s |

O diário registrou zero buscas web na preparação dessas propostas. A aquisição das bandeiras fez 10 requisições HTTP e a dos escudos fez 14 em cada fluxo. Só Urawa e Mamelodi precisaram recorrer à segunda fonte.

Na sessão `7d2c4e35-ae24-49fe-850f-fc5523fa56c6`, o desktop recebeu um manifesto sintético com três variantes e duas fotos. O resultado indicou 2/3, nomeou a variante ausente e não anexou o PNG. A frase “pode entregar parcial” autorizou uma nova versão com o mesmo 2/3 e um PNG baixável.

## Prompts para conferir na interface

Abra uma conversa nova ou um bloco novo de #geral. Envie o primeiro prompt, responda “pode” à proposta e aguarde o PNG. Envie o segundo na mesma conversa ou bloco e responda “pode” à proposta de seis clubes.

```text
Monte uma imagem sem título com bandeiras do Japão, Brasil, Suécia, Canadá e África do Sul, lado a lado. Todos os cinco itens são obrigatórios.
```

```text
Agora faça uma nova imagem no mesmo estilo, sem título, com os escudos de todos os clubes desses países no Mundial de Clubes da FIFA de 2025. Todos os escudos são obrigatórios. Mantenha uma única fila.
```

Confira os seis escudos na prévia e no PNG baixado. O texto da proposta deve indicar que Suécia e Canadá ficaram sem participantes. A bateria de gRPC confirma o transporte e o download. A conferência visual na interface, a comparação pareada de turnos completos e o modo sombra continuam em aberto. A amostra real acima não mede as metas de 50% menos chamadas e 40% menos tempo mediano.

## Revisão com troca de itens após esclarecimento

O replay de `b5b9087b-4e82-40c5-93da-0f03851cecf8` havia voltado ao elenco de clubes após um pedido de seleções nacionais. O esclarecimento agora guarda o ID do pedido e vincula as respostas subsequentes à mesma referência visual. O catálogo interno de uma edição exige menção da edição no pedido em curso. Quando a proposta não consegue resolver os novos itens, o fluxo pede esclarecimento. Uma aprovação como “pode sim” continua exigindo uma proposta exibida e pendente.

No teste via gRPC após a correção, a sessão sintética `17656eae-d301-4d5a-90de-3b6d4d2fc001` reutilizou a geometria da imagem de clubes e propôs exatamente as cinco seleções nacionais masculinas. “Pode sim” aprovou a proposta. A coleta recusou os cinco registros por divergência de identidade e o Postgres registrou `blocked` com `file_id` nulo.

```text
Use só o layout da imagem anterior. Troque os clubes pela seleção nacional masculina de futebol de Japão, Brasil, Suécia, Canadá e África do Sul. Quero uma fila, sem título. Mostre a lista dos cinco emblemas para aprovação.
```
