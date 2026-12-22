# Plano A: o navegador do servidor não desiste cedo e entrega o que leu

Status em 28/11/2026: **A0–A5 verificadas; os dois prompts do E2E real passaram em `ligado` na sessão `052d3052-8a9a-4c50-9e4b-0f73e3686d78`, após a extensão autorizada de conclusão e o raciocínio com teto**. Sem commit. Veredito do Daniel: seguir pelo plano A. Implementação: Codex. Fechamento: Claude, a partir do plano original do Codex, da revisão e da réplica do Codex.

O plano B (coleta estruturada, cobertura, retomada persistente) está no fim deste documento. Ele **não** entra integralmente nesta implementação. Após os retestes `503c2716` e `5fe6e586`, o Daniel autorizou incluir o controle de conclusão; essa extensão limitada está na seção 10. Livro de fatos, cobertura por item e retomada persistente continuam para um plano próprio.

## 1. O defeito, medido

Sessão de referência: `e2b1d55d-fcc3-4df5-a5ee-154c4c102d5c` (28/11/2026). Fontes: `/app/logs/session-<id>.md` e `/app/logs/browser_servidor/<job>/trace.md` no `neo-core`, mais `docker logs -t neo-browser-agent` entre 19:45 e 20:06 UTC.

| Job | O que aconteceu (UTC) | Leitura |
|---|---|---|
| `c936fefc` | Clica no painel "Atividades" às 19:47:06.4. O passo 9 começa às 19:47:07.3 e vê "Um momento por favor...". `done(success=false)` às 19:47:11 | Desistiu depois de ~1 s de carregamento, usando 60 s dos 570 s e 9 dos 21 passos. O "0 itens pendentes" do passo 8 também foi lido 2 s depois de entrar na home e depois virou 6 |
| `51f7be75` | 15 min depois, a mesma aba (navegador quente) já mostra o painel carregado. `done(success=true)` no passo 1 com as contagens por projeto | Passou por sorte do relógio, não por mérito |
| `3eabea39` | Clica em "Acessar" às 20:03:50.9. O passo 2 começa às 20:03:51.8, ainda vendo a URL da home. O modelo conclui que o clique falhou e clica no botão "Atividades" do cabeçalho, já na página do projeto. O painel abre carregando, e às 20:04:05 vem `done(success=false)` | Leitura velha depois de navegação de SPA, e depois desistência no carregamento |

**A classe do defeito tem duas metades que se somam:**

1. **Leitura cedo demais.** A página é lida ~1 s depois de uma ação que a muda, antes de a rota ou o conteúdo assentarem.
2. **Encerramento aceito em página que ainda está mudando**, seja `success=false` ("travou") ou `success=true` (o contador "0" provisório lido como "nada pendente").

Não é coisa de um site só. O mesmo acontece em qualquer portal com rota por hash, painel por XHR ou contador provisório: banco, governo, sistema interno, área logada que redireciona. O pior caso é o falso "nada pendente".

**Defeitos vizinhos que entram no A porque são pequenos e estão provados:**

- **JSON inválido.** Desde o restart do container (28/11 19:18 UTC): 6 execuções com `openai/gpt-6-luna`, 24 passos e **9 respostas com JSON inválido**, em duas classes:
  - `trailing characters`: JSON completo seguido de mais texto (6 casos);
  - `expected value at line 1 column 1`: prosa antes do JSON, por exemplo "We need login action…" (3 casos).

  No job `c936fefc` isso comeu 4 dos 21 passos e 4 das 6 falhas seguidas toleradas: o job quase morreu antes de abrir o site. Houve também um `400 Invalid prompt: flagged` (moderação do provedor), que é outra classe.
- **Ampliação na entrega.** O `runner_browser` não declara `entrega`, então o redator parafraseia o resultado. "Próxima atividade encerra em 29/11" virou "todas com prazo em 29/11". O `runner_claude` e o `runner_noticias` já mandam o relatório literal.
- **Coleta perdida.** Em `core/jobs/runner_browser.py:257`, os arquivos que o agente gravou só entram no resumo quando o `final_result` está vazio. Um job que falha depois de coletar e ainda escreve um texto final perde o que coletou.

Falhas no Zion: `fai_20261128_qq5w` (desistência no carregamento), `fai_20261128_xdiw` (JSON inválido), `fai_20261128_fsbu` (prazo ampliado no resumo).

## 2. O que a browser-use 0.13.4 oferece (conferido no container)

Caminhos relativos a `/usr/local/lib/python3.12/site-packages/browser_use/` dentro do `neo-browser-agent`.

| Fato | Onde | Uso no plano |
|---|---|---|
| `agent.run(on_step_start=, on_step_end=)`. O `on_step_start` roda antes de `self.step()` (que lê a página); o `on_step_end` roda **antes** de `self.history.is_done()` | `agent/service.py`, `_execute_step` (~2428–2487) | A1 espera no `on_step_start`; A2 decide o `done` no `on_step_end` |
| `is_done()` lê `history[-1].result[-1].is_done`. O item do histórico guarda os mesmos objetos `ActionResult` de `state.last_result` | `agent/views.py:725`, `agent/service.py:1124,1209` | Mudar esse `ActionResult` faz o laço continuar |
| `long_term_memory` do `ActionResult` entra no histórico do próximo prompt | `agent/message_manager/service.py:332` | É por onde a nota da recusa chega ao modelo |
| `add_new_task()` seguido de outro `run()` continua o mesmo agente, com o histórico | `agent/service.py:989` | Plano B da recusa, se o contrato da mutação falhar |
| `BrowserProfile.minimum_wait_page_load_time` e `wait_for_network_idle_page_load_time` **não são lidos** pelo watchdog do DOM. A "espera de estabilidade" é um `sleep(0.3)` quando há requisição pendente | `browser/watchdogs/dom_watchdog.py:260–290` | Mexer no perfil não resolve; a espera tem de ser nossa |
| A lista de requisições pendentes é calculada e não chega ao prompt. Requisições com mais de 10 s são descartadas como polling | `dom_watchdog.py:91–210` | Só telemetria. Não é critério de prontidão: com polling, "sem pendentes" pode nunca acontecer |
| `ChatOpenAI` já manda `response_format` com `json_schema` e `strict: true` | `llm/openai/chat.py:225–256` | O JSON inválido indica que a rota do OpenRouter não aplicou o schema |
| `fallback_llm` só troca de modelo em 401/402/429/5xx ou saída cortada | `agent/service.py:1975–2015` | Não resolve JSON inválido |
| O juiz (`use_judge=True`, padrão) roda depois do `done` e custa uma chamada. Devolve `verdict`, `failure_reason`, `impossible_task` e `reached_captcha` | `agent/service.py:1585–1650`, `agent/views.py:286` | Hoje o wrapper descarta. No A ele vai para o diário, como sinal complementar |
| `history.usage` traz tokens e custo do run, juiz incluído | `tokens/views.py:95` | Custo real por job no diário |
| CDP pela sessão: `await agent.browser_session.get_or_create_cdp_session(focus=True)`, depois `cdp_session.cdp_client.send.Runtime.evaluate(params=..., session_id=cdp_session.session_id)` | `dom_watchdog.py:104` | Amostra da página nos ganchos |
| Ações que mudam a página: `navigate`, `go_back`, `click`, `input`, `send_keys`, `switch`, `close`, `select_dropdown`, `upload_file`, `search`, `evaluate` | `tools/service.py` | Gatilho da A1 e "idade da página" da A2 |

O container não tem `pytest` e o código do wrapper é montado em `/app` (`docker-compose.yml`: `./docker/neo-browser-agent/app:/app`).

## 3. Regras para quem implementa

- **Decisão em código.** O modelo escolhe a ação e interpreta o conteúdo. O código decide quanto esperar, se um encerramento vale e quando parar. Nada por site, por palavra da página ("carregando", "um momento") ou por nome de projeto.
- **Não atualizar a browser-use** (a 1.0.9 existe). Qualquer dependência do formato interno da lib (o `ActionResult` mutável, a ordem dos ganchos) é coberta pelo script de contrato da A0. Se a lib mudar, o script quebra antes da produção.
- **Constantes no `config/neo.toml`**, seção `[navegador.servidor]`, validadas em `shared/ajustes.py` (`NavegadorDoServidor`). O core manda os valores no corpo do request, como já faz com `saida_max_tokens`. O wrapper não ganha variáveis de ambiente novas. Sem os campos novos, o wrapper se comporta como hoje (modo `off`).
- **Compatibilidade nos dois sentidos.** Campos novos são opcionais. O core aceita payload sem eles (wrapper antigo), e o wrapper aceita corpo sem eles (core antigo). O `TaskRequest` do pydantic ignora campo desconhecido.
- **Preservar** a correção da `ses_20261128_nvwf` (resolução de sessão e rótulo), a trava por perfil, o diário ao vivo e os prints.
- **Privacidade.** As amostras da página (hashes de linhas) ficam só na memória do run. O diário registra contagens e segundos, nunca o texto da página. Nada de conversa em fixture. A página sintética é inventada.
- **Testes.**
  - Módulos puros do wrapper são testados pelo `.venv` do neo-core, carregando o arquivo com `importlib`, como `tests/test_browser_servidor_diario.py` já faz com `diario.py` e `perfil.py`: `cd neo-core && ./.venv/bin/python -m pytest tests/<arquivo> -q`.
  - O que depende da lib real roda como script no container: `docker exec neo-browser-agent python /app/contrato_browser_use.py`.
- **Implantação.**
  - **Core:** salvar no Mac já é deploy (Mutagen + `--reload`).
  - **Wrapper:** `ssh contabo-neo 'docker restart neo-browser-agent'`. Não usar recreate: troca o hostname e trava o perfil (`fai_20261128_p6rd`). O restart derruba o navegador quente; os cookies ficam no perfil.
- **Commit:** só com autorização do Daniel. O repo é público; push só com confirmação.

## 4. Configuração nova

```toml
[navegador.servidor]
# Espera da página e encerramento (docs/browser-autonomia-e-entrega-plan.md).
# off = como antes; medir = espera a página assentar e REGISTRA o que faria com
# o encerramento, sem recusar; ligado = também recusa encerramento em página
# que ainda mudava.
espera_modo = "medir"
# Depois de uma ação que muda a página: teto da espera e quanto tempo a página
# precisa ficar igual para contar como assentada (segundos).
assentar_max_s = 8.0
assentar_estavel_s = 1.5
# Um encerramento só vale sem reobservar se a página já tem esta idade desde a
# última ação que a mudou; antes disso o código observa até completar a idade.
done_idade_min_s = 12.0
# Quantas vezes por job o código pode recusar um encerramento.
done_recusas_max = 2
# Tempo do prazo de parede guardado para o agente concluir e entregar.
reserva_final_s = 30.0
# OpenRouter: rotear só para provedores que aplicam o schema da resposta
# (provider.require_parameters). O padrão sai do A/B da A3.
exigir_saida_estruturada = false
```

Os valores iniciais vêm do que foi medido (o assentamento do Campus levou mais de 1 s; a desistência veio 5 a 7 s depois do clique). A calibragem final sai da fase `medir`. São 7 chaves; não criar outras sem medição que peça.

## 5. Fases

Ordem sugerida: **A4** (independente, só neo-core) → **A0** → **A1** → **A2** → **A3** → **A5**. A telemetria de cada fase nasce junto com ela, não no fim.

### A0: contrato com a lib e página sintética

**Entregas**

- `docker/neo-browser-agent/app/contrato_browser_use.py`: script com `assert`, sem rede externa e sem modelo pago. Ele:
  - sobe um `http.server` em `127.0.0.1` servindo `docker/neo-browser-agent/app/fixtures/portal_sintetico.html`;
  - roda um `Agent` real (Chromium do container) com um modelo **roteirizado**: um `BaseChatModel` (`browser_use.llm.base`) que devolve `ChatInvokeCompletion` (`browser_use.llm.views`) com ações fixas e acha o índice do elemento pelo texto no estado (`[N]<button>…`);
  - prova:
    1. que o `on_step_end` roda antes de `is_done()`;
    2. que pôr `is_done=False` no último `ActionResult` faz o laço continuar, com `long_term_memory` aparecendo no próximo prompt;
    3. que o agente continua com o mesmo histórico e o mesmo `n_steps`.
- `portal_sintetico.html` (uma página, JS puro, nomes inventados):
  - rota por hash: `#!/home` → `#!/projeto/x` trocada 1,2 s depois do clique;
  - um painel que mostra "Carregando…" por 5 s e depois uma lista com dois itens e prazos **diferentes**;
  - um contador que começa em "0 pendentes" e vira "2 pendentes" depois de 4 s;
  - uma linha com relógio que muda a cada segundo;
  - os tempos vêm da query string, para os testes variarem.
- O script **reproduz os dois defeitos com `espera_modo=off`**: lê a rota velha depois do clique, e aceita `done` com o painel carregando e com o "0" provisório.
- Os resultados (o que passou e o que falhou) vão para o trace da implementação. A linha de base de JSON inválido já está medida na seção 1 (9 em 24 passos).

**Aceite:** o script roda verde nos três itens do contrato e reproduz os dois defeitos com `off`. Se a mutação do `ActionResult` não funcionar como descrito, usar o caminho público (`add_new_task(nota)` + `run(max_steps=o mesmo)`) e registrar aqui a troca. Nesse caminho o juiz roda a cada `done`, o que custa uma chamada.

### A1: esperar a página assentar depois de ação que a muda

**Locais:** novo módulo puro `docker/neo-browser-agent/app/assentar.py`; ganchos em `session_manager.py` (`_run_locked`, passados em `agent.run(on_step_start=..., on_step_end=...)`); testes em `neo-core/tests/test_browser_assentar.py`.

**Amostra da página** (no wrapper, por `Runtime.evaluate`, com timeout de 2 s, nunca levanta):

- devolve `{url: location.href, linhas: [hash32 de cada linha não vazia de document.body.innerText]}`;
- teto de 300 mil caracteres e 4 mil linhas;
- falha ou timeout = amostra `None` ("não sei").

**Regra pura em `assentar.py`:**

- **Diferença entre duas amostras:** URL diferente conta como mudança. Senão, é a diferença simétrica dos hashes de linha, sem as linhas voláteis.
- **Linha volátil:** um hash que entra ou sai em 3 pares de amostras seguidos fica marcado como volátil para aquela URL e é ignorado dali em diante, como um relógio ou um "há 2 minutos". Sem lista de palavras.
- **Assentada:** sem mudança durante `assentar_estavel_s`, com amostras a cada `assentar_estavel_s / 3`.
- **Desistir de esperar:** ao chegar a `assentar_max_s`; ou se o tempo restante for menor que `assentar_max_s + reserva_final_s`; ou se `agent.state.stopped` ou `agent.state.paused` estiverem ligados.

**No `on_step_start`:**

- Se o passo anterior teve uma ação da lista da seção 2, esperar assentar.
- Em todo passo, guardar a última amostra como "a leitura que o modelo vai usar", e o instante monotônico da última ação que muda a página ("idade da página"). Isso serve à A2.
- Se dois passos seguidos estourarem o teto na mesma URL, não esperar mais naquela URL neste run e registrar `nao_assenta`.

**No diário, por passo:** `espera_s`, `assentou` (`sim`, `teto` ou `nao_sei`) e quantas linhas mudaram durante a espera.

**Aceite**

- **Testes puros:** página já parada sai em ~`assentar_estavel_s`; rota que troca em 1,2 s espera e sai com a URL nova; página que nunca para sai no teto; o relógio vira volátil e a página assenta; amostra `None` sai sem esperar mais; sem tempo restante, não espera.
- **Contrato:** com `medir` ou `ligado`, o passo seguinte ao clique na página sintética lê `#!/projeto/x`, e o modelo roteirizado não repete o clique.
- **Custo:** em passo cujo passo anterior não mudou a página, nenhuma espera (só uma amostra).

### A2: encerramento só vale em página assentada

**Locais:** `assentar.py` (função pura de decisão), `session_manager.py` (`on_step_end`), testes em `neo-core/tests/test_browser_assentar.py`.

**Função pura** `decidir_encerramento(idade_s, mudou, linhas_novas, modo, recusas, passos_restantes, tempo_restante_s, cfg)`. Devolve `aceitar`, `recusar` ou `teria_recusado`, sempre com um motivo:

- **Página velha:** `idade_s >= done_idade_min_s`, ou nenhuma ação que muda a página neste run → `aceitar`, sem esperar nada.
- **Página nova:** observar até a idade chegar a `done_idade_min_s`, sem passar de `tempo_restante_s - reserva_final_s`, comparando com a "leitura que o modelo usou" da A1.
  - Mudou, `modo=ligado`, `recusas < done_recusas_max`, `passos_restantes >= 2` e tempo suficiente → `recusar`.
  - Mudou e `modo=medir` → `teria_recusado`, com os segundos até a mudança.
  - Não mudou → `aceitar`.
- **Vale para `success=true` e `success=false`.** O "0 provisório" é um `done(true)` errado.
- **Credencial ausente, certificado e CAPTCHA não precisam de exceção:** são telas paradas e caem em "não mudou → aceitar", depois de no máximo `done_idade_min_s`.

**Recusa no `on_step_end`:** no último `ActionResult`, gravar:

- `is_done=False`, `success=None`, `error=None`, `attachments=None`, `extracted_content=None`;
- `long_term_memory` com a nota escrita pelo código, sem texto da página: "O encerramento não foi aceito: a página mudou {s} s depois da leitura que você usou ({n} linhas novas{; o endereço mudou}). Leia a página de novo antes de concluir. Se ela continuar igual, pode encerrar."

**Diário:**

- em todo `done`: `idade_s`, a decisão, o motivo e `mudou_apos_s`;
- quando há recusa: o número dela.

No fim do job: o veredito do juiz (`verdict`, `failure_reason` cortado em 300 caracteres, `impossible_task`, `reached_captcha`) e o `history.usage`.

**Juiz no A original:** só registro, porque pode errar e não comprova nomes nem prazos. A extensão autorizada na seção 10 passa a usar a reprovação como sinal complementar para uma retomada limitada de consulta. Isso não equivale a comprovar fatos ou cobertura.

**Aceite**

- **Testes puros:** a matriz da função (página velha, nova e mudou, nova e parada, `medir`, recusas esgotadas, sem passos, sem tempo).
- **Contrato, com `ligado`:**
  - `done(false)` logo depois de abrir o painel sintético é recusado; o próximo prompt traz a nota; o modelo roteirizado lê a lista e encerra com os dois itens e os dois prazos diferentes;
  - `done(true, "0 pendentes")` 1 s depois de chegar à home é recusado e, na releitura, aparece "2 pendentes";
  - um painel que nunca carrega termina aceito, com motivo, sem laço, em no máximo `done_recusas_max` recusas.
- **Contrato, com `medir`:** o mesmo roteiro termina como hoje, mas o diário mostra `teria_recusado` com `mudou_apos_s` ≈ 5.
- **Prazo de parede:** nenhuma espera consome a `reserva_final_s`.

### A3: formato da resposta do modelo

**Locais:** `docker/neo-browser-agent/app/app.py` (`_make_llm`, dentro do `_create` que já envolve `chat.completions.create`), testes puros para a classificação.

1. **Classificar sem mudar nada.** Depois de cada resposta, tentar `json.loads(content)`. Se falhar, classificar com `json.JSONDecoder().raw_decode`:
   - `texto_antes`: não começa com `{`;
   - `texto_depois`: o objeto fecha e sobra texto, separando o caso em que a sobra é uma cópia idêntica do objeto;
   - `cortado`: `finish_reason == "length"`;
   - `outro`.

   Registrar a classe, `finish_reason`, o provedor efetivo (`provider` da resposta do OpenRouter, se vier), o tamanho, os 80 primeiros e os 80 últimos caracteres. A resposta segue intacta para a lib.

   Registrar também, como classe própria, o `400` de moderação (`modelo_recusou_prompt`). No diário, o total por job: chamadas, falhas por classe e provedor.
2. **A/B de rota, barato.**
   - Capturar o request de um passo que falhou na página sintética. Ele não tem dado pessoal: a tarefa usa placeholders `<secret>`.
   - Reenviar direto ao OpenRouter, 8 vezes por braço, pedindo `"usage": {"include": true}`, com o mesmo modelo do papel `browser_agent` do painel:
     - braço A: como hoje;
     - braço B: `provider.require_parameters = true`;
     - braço C, se a classe `texto_antes` persistir no B: raciocínio com teto em vez de desligado.
   - **Antes de rodar, conferir `GET https://openrouter.ai/api/v1/key`** (`limit_remaining`). A chave do navegador é a da produção, e a folga já esteve em US$ 0,15. Se não couber, parar e pedir ao Daniel.
   - Apagar o request capturado depois do A/B.
3. **Decidir com o número.**
   - Se o braço B zerar ou reduzir bem o JSON inválido, `exigir_saida_estruturada = true` vira o padrão, aplicado no `extra_body` do `_create`, mesclando com um `provider` que já exista.
   - Se o OpenRouter responder que nenhum provedor atende (404 "no endpoints…"), o wrapper encerra o job na hora, com a classe `modelo_incompativel` e a mensagem "o modelo escolhido para o navegador não garante a resposta em JSON; troque no painel". Não gastar 6 chamadas até a lib desistir.
4. **Só se o JSON inválido continuar alto depois do passo 3:** parse tolerante restrito, ou seja, aceitar o primeiro objeto apenas se a sobra for espaço em branco ou uma cópia idêntica dele. Qualquer outra sobra continua sendo erro. Nada de regex.

**Aceite:** testes puros das classes; os números do A/B anotados nesta seção (braço, chamadas, inválidos, custo); o padrão da chave escolhido pelo número; nenhuma ação executada a partir de JSON inválido.

### A4: entrega literal e coleta preservada (neo-core)

**Locais:** `core/jobs/runner_browser.py`; os testes existentes de runner, diário, prints e dispatcher.

- **Declarar `extra_metadata["entrega"]`** no mesmo contrato do `runner_claude` (`core/jobs/runner_claude.py:440–455`) e de `core/jobs/camadas.py`:
  - `relatorio` = `final_result` íntegro, sem o corte de 1500 caracteres do `_summary` (vale o teto que a camada já aplica);
  - `conclusao` escrita pelo código, uma frase ("O navegador terminou a consulta." ou "O navegador parou sem concluir.");
  - `fatos` = os avisos de credencial que já existem;
  - `bastidores` = "sessão parada em <URL>" e o caminho do diário, que saem do texto visível e vão para a nota do cérebro.
  - O "dá para continuar de lá" vai para os bastidores. Com isso o redator não reescreve valores, nomes nem datas.
- **Coleta preservada:** quando o estado terminal não é `completed`, anexar o `coletado_em_texto(...)` **mesmo com `final_result`**, sem repetir o que o `final_result` já contém. Em `completed`, continua como hoje.
- Ler os campos novos do payload (`espera`, `encerramentos`, `juiz`, `uso`, `formato`) se vierem, e entregá-los ao `DiarioDoServidor`. Ausentes = diário como hoje.

**Aceite**

- Teste: job `completed` → `entrega.relatorio == final_result`, e a mensagem final não troca "próxima atividade" por "todas".
- Teste: job `failed` com `final_result` e `arquivos` → o coletado aparece uma vez.
- Payload antigo sem os campos novos → mesmo resultado de hoje.
- As suítes `test_browser_runner_diagnosis`, `test_browser_servidor_diario`, `test_browser_screenshots`, `test_browser_sessao_resolvida`, `test_browser_runner_session_lock`, `test_credencial_pelo_rotulo_aproximado`, `test_modelo_e_raciocinio_do_navegador` e as de `camadas`/dispatcher passam.

### A5: implantação, E2E e virada para `ligado`

1. A4 no core, depois as chaves novas no `neo.toml` com `espera_modo = "medir"`, depois `docker restart neo-browser-agent`. O cabeçalho do diário (`diario.cabecalho(... limites=...)` no `runner_browser`) passa a mostrar `espera_modo` e os tetos. Conferir ali que os valores chegaram.
2. `docker exec neo-browser-agent python /app/contrato_browser_use.py` verde.
3. **E2E 1, em `medir`, conversa nova** (prompt abaixo). Conferir no diário: a espera depois de cada clique, quantos `teria_recusado` houve e com que `mudou_apos_s`, as falhas de formato e o uso. Esse é o número que falta para calibrar `done_idade_min_s`.
4. Virar `espera_modo = "ligado"` e repetir o E2E em conversa nova.
5. Registrar a sessão E2E no Zion (`plan_phase_update` com o id) antes de marcar como verificado.

**Rollback:** `espera_modo = "off"`, `conclusao_modo = "off"` e `exigir_saida_estruturada = false`, valendo para as próximas tarefas sem reiniciar. O raciocínio do papel `browser_agent` pode voltar a `desligado` no painel. A4 não tem chave: é conserto. Se der problema, reverter o arquivo.

**Prompts de teste** (menos de 240 caracteres):

```text
Entra no sistema pelo seu navegador interno, com o login do cofre, e me lista as tarefas pendentes por projeto, com o prazo. Só leitura.
```

Depois da entrega, na mesma conversa (exercita a navegação de SPA do job `3eabea39`):

```text
Abre cada projeto com pendência e me lista o nome e o prazo de cada tarefa. Só leitura.
```

**Roteiro:** conversa nova; mandar o primeiro prompt; **não** responder "tenta de novo"; esperar a entrega; mandar o segundo; passar o id da sessão. **Rodar antes de 29/11 às 23:59:** depois do prazo, as pendências mudam e o caso se perde.

**Aceite final**, conferido no diário e não só no chat:

- nenhum clique repetido por leitura velha (o passo seguinte ao clique que troca a rota já vê a URL nova);
- nenhum `done` aceito com idade menor que `done_idade_min_s` sem o registro da observação;
- em `ligado`, se houve recusa, os passos seguintes continuaram no mesmo job;
- JSON inválido abaixo da linha de base (9 em 24), ou explicado pela classe;
- o cartão no chat traz o texto do navegador literal;
- uso e custo do job registrados.

O segundo prompt pode não trazer todos os nomes, porque o A não controla cobertura. Ele passa se trouxer os nomes dos projetos visitados, ou se parar com motivo preciso, e reprova se encerrar com "o painel ficou carregando".

## 6. Custo esperado

- **Implementação:** estimativa do Codex, de baixa confiança: 6 a 12 h de trabalho ativo.
- **Em execução:**
  - A espera não gasta tokens: até `assentar_max_s` por passo que mudou a página, tipicamente ~`assentar_estavel_s`.
  - A observação do encerramento só acontece quando o `done` vem logo depois de uma ação, e dura até `done_idade_min_s`.
  - Cada recusa custa uma chamada a mais, no máximo `done_recusas_max`.
  - O juiz já custa uma chamada por job hoje.

  O custo real sai do `uso` no diário. A comparação certa é custo por tarefa concluída com dados confirmados, incluindo as tentativas que hoje o Daniel pede à mão.

## 7. Onde mais a classe morde (só registrar, não mexer no A)

- O navegador local (`core/browser_local`, Edge do Mac) tem laço próprio, com esperas próprias. Na A0, conferir pelos diários de `browser_local` se existe o mesmo padrão (encerramento ou clique repetido logo depois de troca de rota) e anotar aqui. Corrigir lá é outro plano.
- Qualquer resposta "nada pendente" ou "lista vazia" vinda do navegador é o caso mais perigoso. No A ela fica coberta pela A2, porque `done(true)` em página nova também é observado.

## 8. Plano B, próximo (não implementar agora)

Fica para um plano próprio, decidido com os números do A. Segundo o Codex, ele continua útil mesmo com o Campus resolvido, porque cobre o que um E2E bem-sucedido não exercita.

| Tema | O que seria | Ponto de encaixe deixado pelo A |
|---|---|---|
| Coleta estruturada | `done` com `output_model_schema` da lib: registros com grupo, nome, prazo literal e nível `item` ou `resumo` | A4 já entrega por camadas; os registros entrariam como `itens` |
| Cobertura | Grupos descobertos × visitados; contagem do resumo × itens confirmados; divergência explícita | `decidir_encerramento` ganharia o motivo `cobertura_insuficiente` |
| Conclusão validada | `outcome = complete/partial/blocked` no resultado, sem migrar o enum da fila | Payload com campos opcionais já existe depois do A |
| Retomada persistente | Checkpoint compacto depois de progresso; retomar depois de restart sem repetir efeito | Fora do A: hoje a continuação usa o navegador quente e o `carry_over` |
| Cancelamento durante espera e modelo | Botão de parar interrompendo espera e chamada | A1 e A2 já respeitam `stopped`/`paused` e o prazo |
| Juiz como sinal | Se o agente diz sucesso e o juiz diz FAIL, o job vira parcial | A2 já registra o veredito |

Fora de escopo nos dois planos: automação específica por site, troca automática para o navegador do Daniel, atualização da biblioteca como efeito colateral, envio ou submissão não autorizados.

## 9. Registro da implementação em 28 de novembro

### Verificação local e contrato real

- 140 testes locais aprovados nas suítes previstas, incluindo `test_browser_assentar`, `test_browser_formato_rota` e `test_browser_entrega_literal`. Relatório longo preservado, parcial com texto final e deduplicação entre arquivos comprovados.
- `contrato_browser_use.py` aprovado no container com Chromium real, modelo roteirizado e perfil temporário: histórico compartilhado, contador de passos crescente, nota da recusa no próximo prompt, rota antiga em `off`, rota nova com espera, painel em `medir`/`ligado` e zero provisório recusado. Nenhuma chamada paga nesses contratos.
- Contrato adicional `--case painel_infinito` aprovado: termina em três passos, sem recusa nem laço quando só o relógio muda. O relógio deixa de impedir o assentamento.
- Ajuste necessário na definição de volatilidade: um relógio gera um hash novo a cada troca, portanto o mesmo hash não reaparece em três pares. O comparador acompanha três trocas na mesma posição de linha, sem contar observações idênticas como troca, e mantém os hashes dessa posição como voláteis. Mudança de URL reinicia o aprendizado; alteração do número de linhas reinicia as posições. Essa aproximação permanece limitada à espera, sem validar conteúdo ou cobertura.
- Três diários recentes de `browser_local` foram inspecionados (`44a5b98e`, `97c873f1`, `16d07009`). Não há timestamp por passo suficiente para medir a mesma corrida; sem conclusão sobre incidência e sem alteração nesse navegador.

### A3 e custo medido

Modelo do painel durante o teste: `openai/gpt-6-luna`, raciocínio desligado. Request capturado apenas em memória a partir de um passo do agente sobre o portal inventado, sem credencial. O SDK já enviava `json_schema`. Saldo inicial da chave: US$ 1,152573774; teto conservador para 24 chamadas: US$ 0,2007048, com reserva de US$ 0,25. O request não foi persistido.

| Braço | Chamadas | Resultado | Custo reportado |
|---|---:|---|---:|
| A, rota atual | 8 | 8 JSON válidos; 66.112 tokens de entrada e 1.555 de saída | US$ 0,002390795 |
| B, `require_parameters=true` | 1 | HTTP 404, interrompido | sem custo reportado |
| B, confirmação isolada | 1 | HTTP 404: `No endpoints found that can handle the requested parameters` | sem custo reportado |
| C | 0 | Não executado: B incompatível, sem caso de `texto_antes` no B | — |

**Decisão:** manter `exigir_saida_estruturada=false`. Não trocar modelo, não aceitar JSON reparado e não ativar uma rota comprovadamente incompatível. O erro de formato continua aberto; oito respostas válidas no A não demonstram sua eliminação.

O teste do endpoint real com o mesmo modelo confirmou essa limitação: três `texto_depois` em oito chamadas. A execução se recuperou, concluiu em sete passos e entregou os dois itens com prazos distintos. O JSON inválido segue intacto para a biblioteca, sem execução de fragmentos.

### Teste do endpoint e ativação

O teste sintético HTTP em perfil temporário `contrato-smoke-f1466e7c` retornou `ok=true`, `success=true`, os dois itens e os dois prazos, além de esperas, encerramento, juiz, uso e formato. O juiz aprovou; apenas registrado. O modo `medir` anotou `teria_recusado` e não alterou o término. O perfil temporário foi removido no fim, sem tocar `user-default`.

- Uso reportado pelo provedor, incluindo as respostas inválidas: **77.611 tokens de entrada, 1.977 de saída e US$ 0,004996085 em oito chamadas**.
- A estimativa da biblioteca contou cinco chamadas, com 53.204 tokens e US$ 0,00278004. Não usar essa estimativa como cobrança real: ela omite as respostas que falharam na validação. `formato.uso_reportado` conserva os números do provedor; `uso.custo_fonte` identifica a estimativa da biblioteca.
- Core confirmado com `espera_modo=medir`. Wrapper reiniciado sem recriar container e com perfil padrão ocioso. Perfis e cookies preservados. Alterações sincronizadas sem commit; no Zion, não usar status `deployed` com um commit que não contém o código.
- **Pendente A5:** os dois prompts da seção 5, no chat real do Neo, em `medir`; analisar diário, calibrar se necessário e só depois virar `ligado` e repetir em conversa nova. O teste sintético não comprova integração com Campus/cofre nem o cartão no desktop real. Não marcar A5 verificada antes desses ids de sessão.

### E2E em medir e correções após os testes do usuário

Sessões analisadas: `66c0355f-1a5c-4b36-9ca6-8bce09825814` e `43d808f7-ea2b-4733-bb14-9c9b39c74d8a`. As duas começaram com o mesmo pedido explícito de navegador interno.

- **66c0355f:** o agente do SERVER_TOOL escolheu `browser_local_task` depois de consultar o cofre. O gate conservou a ferramenta por existir device; a criação do job `2c85f8a9` escolheu janela porque outro chat havia trabalhado no mesmo host. A continuação selecionou local novamente, e o classificador transformou essa seleção em sinal de pedido do usuário: o aviso injetado mandou `visible=true`, embora a fala atual só pedisse detalhes. O segundo job foi `2285a699`. Ambos falharam em laços de navegação/aba já aberta. Esse laço no driver local não foi alterado; foi registrado como defeito fora do fluxo interno.
- **43d808f7:** o job `83e2c8cf` usou `user-default`, credencial do cofre e `medir` corretamente. Orçamento pedido: 40, limitado pelo wrapper a 21. Terminou por decisão do modelo no sexto passo, não por limite, em aproximadamente 52 s. Três das sete chamadas falharam por `texto_antes`; o login foi alcançado, mas a lista de atividades não foi aberta.
- O encerramento tinha idade de **8,484 s**; a observação registrou mudança em **8,494 s**, com `teria_recusado`. O juiz reprovou porque a consulta de atividades/prazos não foi feita. O modo `medir` detectou e, por definição, não impediu esse término. Mantido `done_idade_min_s=12`; não há motivo medido para aumentá-lo neste caso.
- Uso reportado do job interno: **78.015 tokens de entrada, 1.839 de saída e US$ 0,00497766**. As falhas de JSON permanecem abertas; não anunciar correção do formato.

**Correção de destino, necessária para validar A5:**

1. `core/browser_local/gate.py` distingue pedido de navegador do servidor de headless no computador do usuário. Reconhece o alvo explícito da fala, com tratamento de negação; não decide por nome de site.
2. `core/jobs/executor.py` dá prioridade a esse destino sobre a escolha da ferramenta pelo modelo, device disponível, tarefa local anterior e janela de outro chat. A continuação herda o pedido explícito da conversa; novo pedido explícito de local continua sendo respeitado. Ao reescrever local para servidor, leva apenas o rótulo do login por domínio quando único; contas ambíguas não são escolhidas automaticamente.
3. O roteador não liga o sinal de navegador do usuário contra pedido explícito de servidor. O aviso `visible=true` só entra quando a fala atual realmente pede o navegador do usuário; escolha de ferramenta e continuação ambígua não são autorização de janela.
4. `config/neo.toml`: **`espera_modo=ligado`**, carregado sem restart do wrapper. A validação na VPS confirmou gate `browser_local_task` → `browser_task`, configuração `ligado` e core saudável (HTTP 200), sem criar job.

**Verificação:** 1.250 testes passaram, incluindo toda a suíte `tests/browser_local`, roteamento explícito, reescrita com cofre único/ambíguo, respeito à escolha local, aviso no cognitivo e as suítes do plano A. Nenhum commit ou push. Falha de destino registrada em `fai_20261128_fsqp`.

**Pendente agora:** repetir os dois prompts da seção 5 em conversa nova, com `ligado`. Conferir que somente o navegador interno atuou, que eventuais recusas continuaram no mesmo job e que a entrega corresponde ao material coletado. A5 segue em andamento até essa sessão; os testes anteriores não comprovam o fluxo corrigido em produção.

## 10. Retestes em ligado e controle de conclusão autorizado

### O que os dois novos testes demonstraram

| Sessão e job | Resultado comprovado |
|---|---|
| `503c2716`, job `d9b2f47b` | Servidor, `user-default`, `ligado`. Cinco respostas `texto_depois` em sete chamadas; nenhuma ação de navegação. Termina no passo 6 em nova aba. Não houve última ação de navegação, portanto a regra de idade não recusa o término. Custo reportado US$ 0,003111275 |
| `5fe6e586`, job `97bda9f4` | Servidor, `user-default`, `ligado`. Dois `texto_antes` em seis chamadas; entra na área autenticada, mas o clique para abrir atividades sai inválido. Encerra no passo 5 sem ler a lista. Idade 14,688 s: aceito por `pagina_antiga`. Custo reportado US$ 0,004792975 |

Destino e configuração ficaram corretos nas duas sessões; nenhuma usou o navegador local. Ambas falharam. O segundo caso comprova que estabilidade da página não implica cumprimento do pedido. Aumentar arbitrariamente a janela de 12 s não resolve essa classe.

### A3 com visão e política iguais às do wrapper

A comparação anterior sem imagens não reproduzia consistentemente o erro real. `ab_formato.py --reasoning-comparison --with-vision` captura agora um request multimodal do agente sobre a página inventada, incluindo a política do wrapper, e compara a mesma entrada na rota atual. Além do JSON, valida o schema dinâmico do `AgentOutput`. Nenhum request de produção ou segredo é copiado.

Saldo antes: US$ 1,097274918; limite conservador para 24 chamadas: US$ 0,2804904, mais reserva de US$ 0,25. Foram executadas 16 chamadas, não 24. Nenhum braço ativou `require_parameters` (já comprovadamente incompatível).

| Raciocínio | Respostas válidas | Erros | Entrada | Saída | Custo reportado |
|---|---:|---|---:|---:|---:|
| Desligado | 3/8 | 5 `texto_depois` | 88.448 | 3.277 | US$ 0,00284737 |
| Teto de 2.000 tokens | 8/8 | nenhum | 88.448 | 1.886 | US$ 0,003100735 |

Aplicado pelo store do painel ao papel `browser_agent`: raciocínio `desligado` → `teto`, mantendo `openrouter/openai/gpt-6-luna`. A gravação conferiu que o modelo e a opção anterior ainda eram os testados antes de alterar. `raciocinio_max_tokens=2000` e saída 8192 já estavam no `neo.toml`. Sem parser tolerante, fallback de modelo ou extração de fragmentos de JSON.

O custo subiu cerca de 8,9% nesta amostra; cache e raciocínio variam, portanto esse percentual não é previsão para todas as tarefas. O resultado de 8/8 é mitigação medida, não prova de eliminação definitiva do erro.

### Controle de conclusão independente da idade da página

O Daniel autorizou acrescentar este controle após o diagnóstico desses retestes. Implementado em `docker/neo-browser-agent/app/conclusao.py`, depois de cada `Agent.run`, reaproveitando a avaliação que a biblioteca já faz no término:

1. Avaliação reprovou, sem `impossible_task` ou `reached_captcha`, e há permissão de consulta, passos e tempo: devolver a pendência ao mesmo agente via `add_new_task`, com o histórico e a coleta preservados.
2. Permissão de retomar vem somente de pedido explícito de leitura na fala atual do usuário, armazenado como `spec.read_only`; argumento do modelo ou continuação automática não a concede. A tarefa retomada recebe escopo imutável de leitura. Tarefas sem essa permissão não são reexecutadas automaticamente.
3. Até duas recusas de conclusão, dentro do teto original de passos e do prazo global. Na 0.13.4, `max_steps` é absoluto: passar novamente o teto original conserva o orçamento porque `state.n_steps` continua crescendo. Nenhum run novo ganha mais 570 s.
4. `stopped`, `paused`, CAPTCHA, impossibilidade informada, reserva final, limite de recusas ou falta de passos encerram a recuperação. Nunca resetar um Stop por chamar `add_new_task`.
5. Em modo `ligado`, relato reprovado ou sem avaliação não pode ser promovido a sucesso. Preservar relatório e coleta, com estado de falha e identificação de relato não validado quando necessário. Em `medir`, só registrar a decisão; em `off`, conservar o comportamento anterior.

O diário recebe `conclusao`, com passo, decisão, motivo, recusas e tempo restante, além do veredito e uso já existentes. Esse controle usa o juiz como sinal de pendência e pode ter falsos positivos ou negativos. **Não implementa o livro de fatos nem prova independentemente cada valor ou a cobertura de todas as projetos**; essa parte do B continua pendente.

Configuração adicional validada em `NavegadorDoServidor` e transmitida pelo core, com defaults `off` no wrapper para compatibilidade:

```toml
conclusao_modo = "ligado"
conclusao_recusas_max = 2
```

### Verificação da extensão

- Suíte ampla final com **1.273 testes aprovados**, incluindo o caso que prova que uma continuação automática não concede `read_only`. Testes focados finais também aprovados.
- `contrato_conclusao.py` usa Chromium real e modelo/juiz roteirizados, sem API paga. Desistência e falso sucesso retornam ao mesmo histórico e completam os dois itens no passo 5. Falha persistente encerra no passo 6 após duas recusas; não recomeça contador ou prazo.
- Smoke do endpoint real, com o modelo atual, visão, raciocínio com teto, espera/conclusão ligadas e perfil temporário: sucesso, dois nomes com prazos distintos, avaliação aprovou. Sete chamadas, **nenhum JSON inválido**, 80.019 tokens de entrada, 1.970 de saída e US$ 0,006224125 reportados. O perfil temporário foi removido ao fim, sem tocar `user-default`.
- Código do core sincronizado e wrapper reiniciado somente após confirmar que não havia tarefa ativa, sem recreate ou limpeza de cookies. Sem commit/push.

**Pendência resolvida pelo E2E da seção 11:** os dois ids anteriores desta seção não validavam a extensão; a sessão abaixo exercitou os dois prompts após as mudanças.

## 11. E2E real aprovado após a extensão

Sessão `052d3052-8a9a-4c50-9e4b-0f73e3686d78`, em 28/11/2026. Conferidos o log da sessão, os dois diários e, por consulta somente leitura ao banco do VPS, o destino, estado, entrega literal e notificação dos jobs.

| Medida | Primeiro pedido | Continuação |
|---|---:|---:|
| Job | `8bfea312-42eb-426d-a789-3178f5d66c76` | `8027e417-f25a-4411-a88b-e1a0e67699a7` |
| Destino / estado | `browser` / `completed` | `browser` / `completed` |
| Tempo entre início e término | 163,13 s | 63,41 s |
| Passos registrados no diário | 16 | 6 |
| Chamadas ao modelo, incluindo avaliação | 16 | 7 |
| JSON inválido observado | 0 | 0 |
| Tokens de entrada / saída | 248.580 / 6.203 | 106.878 / 4.209 |
| Custo reportado pelo provedor | US$ 0,019884625 | US$ 0,009748455 |

Total do navegador: **365.870 tokens, US$ 0,02963308 e 226,54 s de execução somada**. Não inclui classificação, orquestração ou outros papéis do Neo. A estimativa da biblioteca é menor; usar `formato.uso_reportado.custo_usd` para estes custos.

- Os cabeçalhos confirmam modelo preservado, raciocínio `teto (2000)`, espera e conclusão `ligado`, até duas recusas, e `read_only=True`. Os únicos dois jobs da sessão têm `kind=browser`; a continuação reutilizou o perfil autenticado `user-default`.
- O primeiro job chegou à área autenticada, esperou o carregamento, abriu as cinco projetos e entregou seis pendências com prazos. O segundo percorreu as cinco páginas novamente e detalhou os nomes disponíveis. Não encerrou com relato de painel carregando.
- A observação de encerramento aceitou o primeiro `done` com idade 11,651 s após verificar ausência de mudança; no segundo, a página já tinha 20,785 s. O juiz aprovou ambos. **Não houve recusa nem retomada de conclusão neste E2E**; o caminho de recuperação continua sustentado pelos contratos sintéticos da seção 10.
- Os dois registros têm `entrega.literal=true`, relatório íntegro, bastidores separados e `notified_at` preenchido. As mensagens persistidas no chat contêm os relatórios entregues.
- Limitação visível: um título de atividade permaneceu truncado na interface e foi identificado assim no relatório. Este resultado verifica o aceite do A neste fluxo; não prova cobertura universal, títulos completos ou ausência futura de JSON inválido. O livro de fatos e a validação determinística do B continuam fora desta implementação.

**A5 verificada com este id de sessão.** Nenhum código, configuração, container ou credencial foi alterado nesta revisão; somente este registro e o Zion. Sem commit/push.
