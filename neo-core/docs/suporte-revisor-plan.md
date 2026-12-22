# G7 + G8: o revisor do PR e o laço revisor → coder

Parte do [demo-suporte-ponta-a-ponta.md](demo-suporte-ponta-a-ponta.md) (§4.1, §4.3, §4.4, tabela do §8).
Estado: **F0 a F4 verificadas, F5 no ar** (21/11/2026; falta o ensaio de ajuste com defeito real); F6 (revisor Claude Code/Codex) é futuro.

## 1. A decisão

O revisor é uma **peça trocável**. Hoje o único que existe é um **subagente do próprio Neo**
(servidor, sem Mac). Quando houver um revisor especializado configurável (Claude Code no
papel `revisor`, Codex/GPT), ele entra na frente, e o do Neo vira **reserva** (fallback).

Quem escolhe é o código, por uma lista no `neo.toml`:

```toml
[suporte.revisao]
# Em ordem: o primeiro disponível revisa; se ele falhar (fora do ar, cota, prazo), o próximo.
revisores = ["neo"]            # futuro: ["claude_code", "codex", "neo"]
```

Nada no prompt decide quem revisa nem quantas voltas houve
([[feedback-decisao-em-codigo-nao-no-llm]]).

## 2. O desenho: conferência em código + julgamento trocável

Metade do NORMAS.md é verificável sem modelo. Essa metade é a **conferência**: roda SEMPRE,
igual para qualquer revisor, e um revisor externo não pode passar por cima dela. O
**revisor** (o do Neo hoje) só julga o que precisa de leitura.

| Item | Quem confere | Como |
|---|---|---|
| C4 teste novo falha na main e passa no PR | **código** | sandbox (§4) |
| C5 `npm test` + `npm run build` | **código** | workflow runs do commit (`/actions/runs?head_sha=`; CI do repo) |
| C7 Conventional Commits em português | **código** | regex nos commits do PR (`^fix(\(.+\))?: `) |
| C8 `Closes #N` com o N da issue do chamado | **código** | regex no corpo do PR |
| S3 sem dependência nova | **código** | `package.json`/`package-lock.json` fora da lista de arquivos |
| S4 sem `.github/`, `vercel.json`, scripts | **código** | lista de arquivos do PR |
| S5 sem dado de cliente | **código** | `conferir_sem_dado_de_cliente` (já existe, G5) no diff, título, corpo e commits |
| S1, S2 segredo, `eval`, `dangerouslySetInnerHTML` | **código** (pré-filtro) + revisor | regex nas linhas adicionadas; o revisor confirma |
| C1, C2, C3, C6, S6, P1, P2 | **revisor** | lê issue + diff + REGRAS.md + NORMAS.md |

**O veredito é do código:** aprova só se TODA a conferência passou E o revisor aprovou.
Conferência reprovada vira "ajustes" com o item, mesmo que o revisor tenha aprovado.
Um terceiro resultado, **`inconclusivo`**, cobre o que é falha do NOSSO lado (C4 `nao_medido`, CI
`pendente`, diff cortado, nenhum revisor): nunca se manda o coder "ajustar" por isso.

### 2.1 Contrato do revisor (o que torna ele trocável)

```python
class Revisor(Protocol):
    nome: str                                   # "neo", "claude_code", "codex"
    async def disponivel(self) -> tuple[bool, str]
    async def revisar(self, pedido: PedidoDeRevisao) -> Parecer

@dataclass
class PedidoDeRevisao:
    pr_numero: int; head_sha: str
    issue_titulo: str; issue_corpo: str         # o texto que o Daniel aprovou (da ficha)
    regras_md: str; normas_md: str
    diff: str                                   # cortado no teto, com aviso
    arquivos: list[str]
    conferencia: Conferencia                    # o que o código já mediu (o revisor vê)
    volta: int                                  # 0 = primeira revisão

@dataclass
class Parecer:
    veredito: Literal["aprovado", "ajustes"]
    itens: list[Item]                           # {codigo:"C6", arquivo, linha, problema}
    resumo: str
    revisor: str
```

- `RevisorNeo` (agora): uma chamada ao modelo, JSON validado por pydantic (mesmo molde da
  triagem, `core/suporte/llm.py`), slot próprio `revisao` no painel. Padrão: um modelo
  **diferente** do coder (Sonnet), para não ser o mesmo olho.
- `RevisorClaudeCode` (futuro): job `claude_code` com `papel="revisor"`, sem Edit/Write, o
  prompt do §4.4, relatório `{veredito, itens}`. O `Parecer` sai do relatório.
- `RevisorCodex` (futuro): o mesmo contrato.

O revisor do Neo **não** vê o e-mail do cliente (§4.2), só a issue aprovada. O diff é texto
do robô, não de terceiro: não contamina o turno, mas o prompt o trata como dado.

## 3. Onde roda: job `revisao`

Um job `kind="revisao"` por volta (sobrevive a reinício como o `chamado`), enfileirado por
**código** quando o coder termina com PR:

```
coder termina com pr_url ─► ciclo.registrar_resultado_do_coder
   └─ estado pr_aberto ─► cria job `revisao` ─► revisor_iniciou ─► REVISANDO
job `revisao`:
   1. GitHub (token de leitura): PR, arquivos, diff, commits, workflow runs do head, tarball main/head
   2. conferência em código (§2) + sandbox (§4)
   3. revisores na ordem do neo.toml → Parecer
   4. veredito em código
   5. publica a review no GitHub (§5)
   6. estado: aprovado ─► AGUARDANDO_MERGE (até existir G9) · ajustes ─► G8
```

Espera pelo CI: se os workflow runs ainda estão `in_progress`, o job espera em código
(`[suporte.revisao] espera_ci_s`, teto), sem LLM. CI vermelho = C5 reprovado, sem nem
chamar o revisor.

## 4. C4 no sandbox (a prova, sem modelo)

O sandbox (`neo-workbench`) já tem node/npm e internet pelo proxy. O token **nunca** entra
nele: quem baixa é o neo-core.

1. neo-core pede o tarball ao GitHub com o token e fica só com o redirect assinado e temporário (`codeload.github.com`, repo privado); o SANDBOX baixa dessa URL. O token nunca entra nele.
2. Copia para `/workspace/revisao/<pr>-<sha8>/{main,pr}` e roda `npm ci` em cada um.
3. Testes novos = arquivos de teste adicionados/alterados no PR (`*.test.ts`).
4. Copia esses arquivos para a árvore da `main` e roda `npx vitest run <arquivos>` → tem de
   **falhar**. Na árvore do PR → tem de **passar**. Mais `npm test` completo no PR (P2).
5. Resultado vira `Conferencia.c4 = {falhou_na_main, passou_no_pr, saida_cortada}`.
6. Apaga a pasta no fim (a faxina já cobre `/workspace`, mas a revisão limpa a sua).

Sem teste novo no PR → C4 reprovado (é correção de bug: o C4 exige).

## 5. A review no GitHub

**Correção de 21/11/2026 (medida no F0):** o PR #4 foi aberto pela conta `danielmorais774`, a
mesma do token de escrita, e o GitHub não deixa o autor aprovar nem pedir mudanças no próprio
PR. A premissa "o PR é do robô" não vale hoje (o coder abre o PR com o `gh` do Daniel).

- **Agora (`evento_review = "comment"`):** `POST /pulls/{n}/reviews` com `event=COMMENT`. O
  veredito (aprovado/ajustes) e o checklist do §4.4 vão no corpo; o veredito que move o ciclo
  do chamado continua sendo o do código. O PR não ganha o selo verde.
- **Com conta de robô (`evento_review = "approve"`):** `APPROVE` / `REQUEST_CHANGES`. Troca de
  uma linha no `neo.toml`, quando o coder abrir o PR com outra conta.
- O corpo é montado em **código** a partir do `Parecer` + `Conferencia`, e **não repete dado de
  cliente** (o S5 só diz qual dado e onde).
- O token de escrita é do Daniel, **Pull requests: write** só no `forno-azul-demo`
  (`[suporte.revisao] github_credencial_review = "github-forno-azul-review"`, medido: posta
  review; o de leitura é recusado com 403). O de leitura continua só leitura.

Sem o token de escrita: a review vira **comentário no chat** (o Daniel lê) e o chamado segue;
nada é postado.

## 6. G8: o laço revisor → coder

```
REVISANDO ──ajustes──► AJUSTANDO (volta+1)  ─► claude_reply no job do coder (mesma sessão)
                         texto POR CÓDIGO: "[Mensagem do Neo…] O revisor pediu ajustes no PR #P:
                         - C6 src/x.ts:12 — …  Corrija na MESMA branch, rode npm test/build, push.
                         Não abra outro PR."
coder termina ─► coder_ajustou ─► REVISANDO ─► novo job `revisao` no head_sha novo
voltas > max_voltas_revisao (2) ─► AGUARDANDO_DANIEL: pergunta no chat com os itens
   "ajusta mesmo assim" → daniel_mandou_ajustar · "deixa" → daniel_encerrou
```

O que muda no código existente:
- `ciclo.registrar_resultado_do_coder`: hoje só conhece `codando → pr_aberto`. Passa a mapear
  o fim do coder em `AJUSTANDO` para `coder_ajustou` (e falha do coder no ajuste →
  `AGUARDANDO_DANIEL`), e a **criar o job `revisao`** depois de `pr_aberto`/`coder_ajustou`.
- O `claude_reply` do ajuste é chamado pelo código (não pelo cérebro), com o prefixo
  `_MARCA_DO_NEO` que já existe, e o perfil fixo do coder (nada é liberado).
- Revisão de um `head_sha` já revisado não roda de novo (idempotência por `pr:sha`).

## 7. Mudanças na máquina de estados

| De | Evento | Para | Obs |
|---|---|---|---|
| `revisando` | `revisor_aprovou` + `sem_preview` | `aguardando_merge` | **provisório** até o G9 (passa por `verificando_preview`); com o G9, `preview_ok` |
| `revisando` | `revisao_inconclusiva` | `aguardando_daniel` | C4 não medido, CI sem terminar, diff cortado ou nenhum revisor opinou: falha NOSSA, o coder não é acionado |
| `revisando` | `revisor_falhou` | `aguardando_daniel` | todos os revisores falharam (fora do ar, JSON ruim) |
| `ajustando` | `coder_falhou` | `aguardando_daniel` | novo |
| `revisando`/`ajustando` | `merge_visto` | `resolvido` | o Daniel mergeou antes do fim: o G10 fecha, e o e-mail diz "sem revisão concluída" |

O vigia do merge (G10) passa a olhar também `revisando`, `ajustando` e `aguardando_daniel`.

## 8. Fases

| Fase | O quê | Verifica |
|---|---|---|
| **F0** ✅ 21/11 | Tokens: leitura com Contents + Pull requests + Actions read (o CI sai de `/actions/runs`: fine-grained não tem Checks); escrita com `Pull requests: write` | sondagem de cada endpoint com o token do cofre |
| **F1** ✅ 21/11 | `core/suporte/github.py` (cliente de leitura: PR, arquivos, diff, commits, checks, tarball; só o repo configurado) + `conferencia.py` (C5, C7, C8, S3, S4, S5, pré-filtro S1/S2) | testes com respostas gravadas do PR #4 |
| **F2** ✅ 21/11 | C4 no sandbox (`revisao_sandbox.py`) | PR #4 real: falha na main, passa no PR |
| **F3** ✅ 21/11 | Contrato `Revisor` + `RevisorNeo` + escolha/fallback por lista + slot `revisao` | testes com modelo falso; 1 chamada real no PR #4 |
| **F4** ✅ código 21/11 (falta ensaio com PR novo) | Job `revisao` + estados + review no GitHub + aviso no chat | ensaio: PR novo revisado e aprovado como Daniel |
| **F5** ✅ código 21/11 (falta ensaio com defeito real) | G8: ajustes → `claude_reply` → nova revisão; teto → pergunta | teste com revisor falso que pede ajuste 1×; ensaio opcional (não plantar defeito) |
| **F6** (futuro) | `RevisorClaudeCode` / `RevisorCodex` na frente, Neo como reserva | trocar a lista no neo.toml |

Constantes novas em `[suporte.revisao]` (neo.toml): `revisores`, `github_credencial_review`,
`espera_ci_s`, `teto_diff_chars`, `sandbox_timeout_s`, `modelo` (vazio = slot do painel).

## 9. O que fica de fora (de propósito)

- Narração ao vivo (G4): o job `revisao` grava `progress_note` por etapa; a narração no chat
  vem com o G4.
- Preview/produção no navegador (G9).
- O revisor do Neo não roda comando livre: o sandbox roda **só** os comandos fixos do §4, em
  código. Nenhum `neo_bash` dirigido por modelo na revisão.
