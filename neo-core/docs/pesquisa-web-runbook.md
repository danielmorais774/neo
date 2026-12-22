# Pesquisa na web: runbook

Operação da `web_pesquisa` (GPT Researcher no contêiner `neo-research`). O desenho está em [pesquisa-web-implementacao-plan.md](pesquisa-web-implementacao-plan.md).

## Onde as coisas estão

| O quê | Onde |
| --- | --- |
| Tool e abertura do job | `core/jobs/tools.py` (`web_pesquisa`), `core/jobs/pesquisa_tool.py` |
| Runner (POST/GET/DELETE no serviço, reatamento, entrega) | `core/jobs/runner_pesquisa.py` |
| Conferência da entrega | `core/pesquisa/conferencia.py` (`conferir_entrega`) |
| Retriever e proxy de LLM (rotas `/internal/...`) | `api/routes/pesquisa_interna.py`, `core/pesquisa/retriever.py`, `core/pesquisa/proxy_llm.py` |
| Constantes | `[pesquisa]` no `config/neo.toml` (lidas por `shared/ajustes.py`) |
| Modelos | painel → Modelos → Pesquisa (`pesquisa_rapido`, `pesquisa_redator`, `pesquisa_estrategico`) |
| Serviço | `docker/neo-research/` (imagem `neo-research:gptr-0.17.0`; `servico/` é bind-mount) |
| Diário de cada pesquisa | `/app/logs/pesquisa/<job_id>/` no `neo-core` |
| Régua | `scripts/regua_pesquisa.py`, resultados em `/app/logs/regua_pesquisa/` |

## Diário de uma pesquisa

`/app/logs/pesquisa/<job_id>/`:

- `trace.md`: o que aconteceu, em ordem. A última linha útil é a da conferência ("conferência: N link(s), M fora do diário; números a/b …").
- `fontes.jsonl`: uma linha por fonte entregue ao redator (URL da busca e final, via, `preferida`, `tier`, `sha256`).
- `textos/<sha256>.txt`: o texto que o redator recebeu de cada fonte. É contra ele que os números são conferidos.
- `consultas.jsonl`: cada subconsulta, quantas fontes deu e se a busca falhou. As que deram zero viram "O que não encontrei": "nenhuma fonte aproveitável" quando a busca respondeu, "a busca não respondeu" quando nenhum backend respondeu.
- Em `fontes.jsonl`, cada fonte traz `sobre_o_tema` (citou um nome forte do tema) e `trecho_busca`. As de fora do tema não são lidas: ficam em `fora_do_tema.jsonl` (URL, título, trecho e subconsulta), e o `trace.md` diz quantas foram descartadas e com quais âncoras.
- `falhas.jsonl`, `oficiais.jsonl`, `llm.jsonl`: páginas que não abriram, sites oficiais descobertos e chamadas de LLM (modelo, tokens, tempo).

```sh
docker exec neo-core sh -c 'ls -t /app/logs/pesquisa | head -5'
docker exec neo-core cat /app/logs/pesquisa/<job_id>/trace.md
```

O resultado da conferência fica também na `research_task.quality_json.conferencia` e aparece na aba Pesquisas do painel.

## Problemas comuns

**O contêiner caiu ou não sobe.**
- O runner espera o serviço por até `servico_fora_max_s` (90 s). Depois disso, o job vira `failed` com "o serviço de pesquisa não respondeu".
- Diagnóstico: `docker ps -a --filter name=neo-research` e `docker logs --tail 50 neo-research`. O `/saude` só responde com o processo principal vivo.
- Subir de novo: `docker compose up -d --no-deps neo-research`. As pesquisas em andamento viram `interrompida` no serviço, e o job, `failed` com o motivo. Para refazer, peça a pesquisa de novo.
- O `neo-core` precisa estar na `research-net`: `docker inspect neo-core --format '{{json .NetworkSettings.Networks}}'`. Se não estiver, `docker network connect <rede> neo-core`, sem recriar (o nome da rede sai de `docker network ls | grep research`).

**`.py` salvo no meio de uma pesquisa.** É o caso normal: o reconcile devolve o job para a fila, e o runner faz `GET` antes de `POST`, reata e entrega uma vez. No `trace.md` aparece "reatada (GET antes de POST)".

**Teto de tokens.** Fica em `tokens_curta/completa/profunda` no `neo.toml`, contado no diário. Quando estoura, o proxy responde 429 e o SDK para. A pesquisa termina com o que tinha ou falha com o motivo. Para ver o gasto: `llm.jsonl` ou `stats_json` da `research_task`.

**Chave do provedor sem saldo.** O proxy devolve 502 com a mensagem do provedor, que aparece no motivo da falha. Troque o modelo no painel ou ponha saldo. A régua gasta LLM de verdade.

**Busca sem backend no meio da pesquisa.** As buscas de uma pesquisa passam por uma fila (`buscas_em_paralelo`), e a que não teve backend nenhum tenta de novo (`buscas_retentativas`). Se falhar de vez, a lacuna e a entrega dizem isso. Muitas assim seguidas: cota do Google CSE no SearXNG e o ddgs fora (veja `docker logs neo-core | grep "backend 'ddgs' falhou"`).

**Fonte sem relação com o tema na aba.** Não deveria acontecer quando o tema tem nome forte. Confira as âncoras na linha "fora do tema" do `trace.md`: âncora errada (palavra comum tratada como nome) é defeito de `ancoras_do_tema`. Fonte boa descartada aparece em `fora_do_tema.jsonl`.

**Fontes do assunto e de referência sem o usuário pedir.** Com `preferencia_padrao = true`, pesquisa geral sem exigência descobre o site oficial dos nomes do tema (1 busca por nome, até `preferencia_nomes_max`) e faz 1 busca `site:` por subconsulta. As fontes do assunto e de referência (tier 1 e 2) passam na frente e aparecem como "referência" na aba. Para desligar, `preferencia_padrao = false`.

**Subconsulta lenta.** Cada subconsulta tem `subconsulta_prazo_s` (80 s, abaixo dos 90 s do plugin). No `trace.md` aparece "prazo de 80 s da subconsulta; N leitura(s) abandonada(s)" e, na ponta da linha da subconsulta, quantos segundos ela levou.

**Relatório entregue como "Parcial".** É a conferência: faltou `min_fontes` ou o corpo saiu com menos de `conferencia_corpo_min_palavras` (80). O motivo está nos fatos da entrega e em `quality_json.conferencia`.

**"Tirei N link(s)…" na entrega.** O redator citou URL que não estava entre as páginas lidas. O link saiu e o rótulo ficou. Os endereços removidos estão em `quality_json.conferencia.links.removidos`. Se a URL era boa e saiu, é defeito da canonização (`url_canonica`): faça um teste com ela.

**Desligar a pesquisa.** `[pesquisa] internos = false` no `neo.toml` fecha as rotas internas. A `web_pesquisa` sai da paleta (`pesquisa_disponivel()`), e o cérebro passa a responder com `web_search`.

## Trocar a versão do GPT Researcher

1. Ler o changelog entre a versão atual e a nova. Conferir o que a F3 confirmou no código da 0.17.0 (§10 do plano): retriever com `requires_scraping = False`, `custom_prompt`, `OPENAI_BASE_URL` respeitado, `TOTAL_WORDS` como mínimo.
2. Trocar a versão no `Dockerfile` e o nome da imagem no compose (`neo-research:gptr-<versão>`). Depois, `docker compose build neo-research`. O build confere o entry point do retriever `neo`.
3. Atualizar o `requirements.lock` a partir do `pip freeze` que o build grava em `/opt/neo-research.freeze`.
4. `docker compose up -d --no-deps neo-research` (sem pesquisa rodando: a que estiver no meio vira `interrompida`) e rodar a régua curta:

   ```sh
   docker exec -w /app neo-core python scripts/regua_pesquisa.py gptr --rodadas 3 --profundidade curta
   docker exec -w /app neo-core python scripts/regua_pesquisa.py resumo
   ```

5. Comparar com a última rodada registrada em [pesquisa-web-regua.md](pesquisa-web-regua.md). O critério é o aceite da F5: 100% dos links no diário, ≥ 90% dos números conferidos, ≥ 3 de 4 pedidos com todos os critérios e curta com mediana ≤ 90 s.
6. Piorou: voltar a tag da imagem no compose e `up -d` de novo. A imagem anterior continua no Docker.

## Voltar atrás

A F5 removeu o motor antigo (Deep Research v2: `core/research/`, a tool `deep_research`, os papéis `research_*` e a escolha de motor por conta). Para voltar, faça `git revert` do commit da F5 e salve. O `--reload` publica.

As preferências `research_volume`/`research_writer` continuam gravadas no banco e voltam a valer com o revert. As pesquisas antigas seguem legíveis na aba Pesquisas, porque a tabela `research_task` é a mesma.
