# Oficina por mensagem · Fase 0

20/12/2026 · Régua de interpretação em modo sombra da [proposta técnica](oficina-coordenacao-por-mensagem.md#entrada-gradual-e-aceite).

A bancada envia 34 mensagens fictícias ao mesmo modelo configurado para o Planejador, Gemini 3.1 Flash Lite via OpenRouter. Cada chamada recebe a mensagem tratada, os aliases da sala fictícia e, quando houver, as referências do fio. O Core confere o esquema, resolve os aliases para os IDs da sala, valida os papéis e escolhe o esclarecimento específico. Os tickets e seus estados de resolução são dados do ensaio.

| Categoria | Mensagens | Rodada inicial | Após o ajuste |
| --- | ---: | ---: | ---: |
| Ambiguidade e referências | 6 | 5 | 6 |
| Autorização e escopo | 2 | 2 | 2 |
| Citações, código e texto colado | 5 | 5 | 5 |
| Consultas múltiplas e síntese | 6 | 6 | 6 |
| Destinatário direto ou Coordenador | 3 | 3 | 3 |
| Papéis e política de revisão | 6 | 6 | 6 |
| Repasses | 6 | 6 | 6 |
| **Total** | **34** | **33** | **34** |

Na rodada inicial, o modelo reconheceu que “Corrija um destes, CASO-01 ou CASO-02, e depois revise” pedia correção com revisão, mas devolveu um motivo genérico para perguntar. A validação agora prioriza a referência faltante quando o fluxo já indica correção. Após o ajuste, todos os campos esperados coincidiram nas duas rodadas de 34 mensagens. Cada rodada teve zero perguntas desnecessárias, zero perguntas omitidas e zero liberações de escrita.

A saída em sombra tem `escrita_liberada` fixada em `false`, inclusive para pedidos claros de correção com escopo resolvido. O esquema de extração recusa campos de autorização. O comando chama o modelo sem ferramentas e grava o relatório local. A sala piloto continua desativada. Essa medição cobre o corpus da fase 0. O roteamento da sala e o executor serão exercitados nas fases seguintes.

Para repetir a medição em `neo-core`, com o ambiente Python do projeto e o provedor do Planejador configurado:

```sh
.venv/bin/python scripts/oficina_coordenador/medir.py \
  --env-file ../.env --saida /tmp/neo-oficina-coordenador-f0.json
```

O JSON traz os acertos por campo e categoria, o resultado esperado e o observado por mensagem e os casos divergentes. O comando retorna código diferente de zero se houver divergência ou erro de medição. Use `--caso escolher-ticket` para medir apenas o exemplo ajustado.
