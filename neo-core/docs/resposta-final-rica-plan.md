# Resposta final confiável e rica: a esteira de entrega — plano

> Status (29/11/2026): **v3.1 — correções implementadas e validadas para os incidentes; pendências gerais permanecem**.
> A esteira v3 existe, mas a sessão `89fd7208` expôs falhas na prova do preço, origem da leitura,
> protocolo do passo e utilidade da entrega parcial. A prioridade passa a ser §13.
> Registro de implementação, limites e testes: `resposta-final-rica-implementation.md`.
> Diagnóstico e critérios da revisão: `resposta-final-rica-revisao-89fd7208.md`.
> - **v1:** a forma (markdown, imagem, renderizador).
> - **v2:** a esteira de entrega, a pedido do Daniel: "garantir a entrega correta; pensar como
>   setup/workflow de entrega".
> - **v3:** incorpora a revisão do Codex (`ses_20261128_qsf4`), conferida no código e no diário
>   (§0), e **absorve o Plano B** de `browser-autonomia-e-entrega-plan.md` §8 (coleta
>   estruturada, cobertura, `complete/partial/blocked`, juiz como sinal), para não haver dois
>   livros de fatos. A retomada persistente fica no B.
>
> Decisões: D1–D7 aprovadas em 28/11. D8–D14 seguem a recomendação, salvo objeção (§9).
> Convenção: identificadores novos em inglês; texto e interface em português.
> Conversa com: `resposta-final-e-bastidores-plan.md`, `browser-autonomia-e-entrega-plan.md`
> (Plano A: controle de conclusão do servidor), `browser-local-plan.md`,
> `browser-multi-aba-plan.md`.

## 0. O que a revisão do Codex mudou

| Ponto do Codex | Conferido | Como fica |
|---|---|---|
| **Presença no texto não prova vínculo** entre o valor e o item | ✅ e pior: na página do SN350 (aba C, passo 23) o texto traz "SSD Nvme Wd Blue Sn570 … **R$ 1.253,25**", da vitrine de relacionados. A conferência da v2 aceitaria "SN350 = R$ 1.253,25". O `ler_abas` devolve texto achatado (`" ".join(text.split())`), sem limite de link. | E1: evidência **por campo**, com vínculo ao item. O leitor marca o texto que está dentro de link para outra página |
| **URL não é identidade de oferta** | ✅ o mesmo Kingston NV3 (SNV3S/1000G) aparece em 3 URLs (`/633107`, `/1021928`, `/621162`) com preço e vendedor diferentes. A mesma URL pode mostrar outro vendedor na lista e na página. | E2: identidade em dois níveis, **produto** e **oferta** |
| **Referência permite misturar itens** (`{{1.nome}} por {{2.preco}}`) | ✅ a v2 permitia | E4: a prosa só cita o **item inteiro** (`{{1}}`). Campo solto só nos blocos que o código desenha |
| **Ranking não prova cobertura** | ✅ o ranking da v2 era "entre os vistos", sem dizer quantos | E2: cobertura explícita (ordem conferida pelos próprios dados, lidos × exibidos), dita no recibo |
| **Descarte precisa de evidência** | ✅ o NV3 `/1021928` foi fechado como "duplicado" sendo outra oferta, com outro preço | E2: descarte com motivo de vocabulário fechado e trecho. Duplicado quem decide é o código |
| **URL mudada não prova efeito** | ✅ a v2 aceitava "URL mudada" | E3 (`acao`): só texto **novo** depois do clique prova o efeito |
| **`complete/partial/blocked` em todo término, separado da fila** | ✅ a v2 só tinha `com_lacunas` no caminho do `done` | E3: o desfecho sai do livro em qualquer término |
| **Contrato comum e adaptadores** para os dois navegadores | ✅ o Plano A já tem controle de conclusão no servidor (`conclusao.py`), e o B previa coleta estruturada à parte | §4.7: um pacote `core/entrega/` e dois adaptadores |
| **Replay com gabarito e testes de execução** | ✅ e o corpus da v2 não existe: o `RunTrace` guarda só **20 diários** (`_KEEP_RUNS`); o mais antigo em disco é de 26/11. O do caso já está copiado no scratchpad. | F0: preservar, rotular gabarito, loja sintética |

Onde eu acrescento ao Codex:
- **O juiz** (o veredito da browser-use, já ligado no A) entra **só como sinal**. Juiz que reprova
  rebaixa para parcial. Juiz que aprova nunca prova nada. A prova é do código.
- **Prioridade por volume:** em 30 dias, 119 de 185 jobs do `browser_local` são ação ou
  formulário, e 13 são ranqueados. A prova do efeito (`acao`) sobe na ordem das fases.
- **Efeito em dobro** (`fai_20261128_acu2`): uma autorização abriu dois jobs de efeito. Entregar
  certo também é garantir **um efeito por autorização**. Isso entra no tipo `acao`.

### 0.1 Revisão de 29/11: o leitor também precisa provar o que entrega

A sessão `89fd7208-a35f-45c8-b62c-726f17ffce90`, job `a03fc614`, aceitou o contrato
sem recusa. Falhou depois de duas observações com preço recusado e quatro respostas JSON
consecutivas sem uma chave de fechamento. O job durou 67,7 s, terminou `failed`, e a entrega
persistida ficou `partial`, sem itens. O diagnóstico completo está no documento de revisão.

O ponto mais grave antecede o JSON: o print mostra preço atual e preço riscado, mas a leitura
vinculada omite o atual e perde a marca de riscado. Um replay local de `prove()` aceita o
preço antigo dessa leitura. Presença + vínculo ao item **não bastam para provar a função do
valor**. O portão impediu esta entrega errada, mas por recusas de origem/trecho; falta a prova
semântica do preço no próprio leitor.

F2/F5 continuam implementadas, com validação real pendente; F3/F4 também voltam a
`implemented` diante deste contraexemplo. A evidência sintética anterior continua registrada,
sem sustentar que a classe toda esteja resolvida. F10 permanece em andamento.

## 1. O problema, medido

### 1.1 O caso: feia

Sessão `327498b4`, job `1595d9b1` ("os 3 SSD NVMe 1TB mais baratos", primeiro no ML, depois
"usa o kabum"). A entrega teve 2 frases e **20 itens** crus do caderno: 7 filtros da busca lidos
como formulário, 5 de andamento, 1 despejo de página, 2 superados e 5 úteis. Depois, o print da
busca.

### 1.2 O caso: errada

| Produto | Entregue | Página do produto | Situação real |
|---|---|---|---|
| WD Green SN350 (`/322994`) | R$ 1.054,24 | R$ 1.054,24 | ✅ |
| WD Blue SN570 (`/1020444`) | **R$ 1.073,25** (lista) | **R$ 1.253,25** | ❌ cai para ~10º |
| Kingston NV3 (`/633107`) | **R$ 1.095,65** (lista) | **R$ 1.156,00** | ❌ preço errado |
| Dale7 Future (`/533112`) | — | nunca aberta | ⚠️ R$ 1.118,89 na lista; pelos preços conferidos, é o 2º |
| Kingston NV3 (`/621162`) | — | nunca aberta | ⚠️ R$ 999,99 (passos 11 e 14), R$ 1.199,99 (25); sumiu sem motivo |
| Kingston NV3 (`/1021928`) | — | R$ 1.259,00 | fechado como "duplicado" |

As falhas, com prova no `trace.md`:
1. **Comparação errada pelo modelo** (passo 33): "R$1.129,55 — mais caro que R$1.156,00".
2. **Divergência vista e ignorada** (passos 32–35): "preciso conferir os preços reais nos
   anúncios", seguido de `done`.
3. **Candidato sumido**: o `/621162`.
4. **Item do top 3 nunca conferido**: o Dale7.
5. **Origem errada**: as notas lidas por `ler_abas` (abas C, E, F) saíram `[aba B]`. O
   `_com_origem` carimba a aba ativa quando o modelo não escreve a marca.
6. **Preço em dígitos espaçados** na página: "R$ 1 . 2 5 3 , 2 5".
7. **Valor de outro item dentro da página** (vitrine de relacionados): o preço do SN570 está no
   texto da página do SN350.

### 1.3 Volume

Jobs de 30 dias (classificação por palavra no título e no objetivo; o F0 classifica de verdade):

| `kind` | Total | Coleta | Ranqueada | Ação / formulário | Arquivo |
|---|---:|---:|---:|---:|---:|
| `browser_local` | 185 | 32 | 13 | 119 | 38 |
| `browser` | 21 | 1 | 0 | 6 | 1 |

Respostas dos últimos 14 dias: 15 tabelas em 516 turnos e 1 em 109 entregas. 30 entregas trazem URL
crua.

## 2. Defeito → onde está → onde mais morde

| # | Defeito (o mecanismo) | Onde está | Onde mais morde |
|---|---|---|---|
| M1 | **Sem contrato do pedido.** Quantidade, critério, restrições e unidade ficam só na prosa. | `browser_local_task`, `browser_task` | todo job com entrega |
| M2 | **O fato não tem endereço nem vínculo.** A nota é texto livre, a origem é carimbada pela aba ativa e o texto lido é achatado, sem fronteira de link. | `driver` (`note`, `_com_origem`, `_acao_ler_abas`), leitor da extensão | multi-aba, `paralelo`, toda página com vitrine |
| M3 | **O modelo do passo compara e conta.** | prompt do passo | todo "mais / menos / melhor" |
| M4 | **O término não confere nada, e o desfecho se mistura com o estado da fila.** O `done` aceita pendência conhecida, e `give_up`/prazo/parada não dizem o que ficou confirmado. | `driver._validate`, `_estado_final`, `conclusao.py` (servidor) | todo `kind` |
| M5 | **Ninguém escreve a resposta com os dados.** O redator não vê os itens, e o código cola o caderno. | `dispatcher._compose`, `camadas.texto_do_balao` | toda entrega com material |
| M6 | **Material sujo**: filtro de busca lido como formulário, despejo de página, nota superada. | `driver._e_formulario`, `_itens_da_entrega` | busca com filtro |
| M7 | **Efeito sem prova e sem unicidade.** "Enviei" sai sem confirmação lida, e uma autorização pode abrir dois efeitos. | redator, turno cognitivo (`fai_20261128_acu2`) | 119 jobs de ação em 30 dias |
| M8 | **Sem contrato de forma, imagem sem lugar, 4 renderizadores.** | `ai_service.py`, `lib/inlineImages.ts`, `ReactMarkdown` ×4 | todo turno longo |
| M9 | **A dúvida não aparece.** | redator, fallback | todo `kind` |

## 3. Princípios

| # | Princípio |
|---|---|
| P1 | **Todo fato tem endereço e vínculo**: de qual página, qual passo, qual hora, **qual item dentro da página** e o trecho que prova. Quem carimba é o código. |
| P2 | **O modelo não faz conta nem compara.** Ranking, menor, diferença e total saem do código. |
| P3 | **O modelo não monta frase com valor.** Ele cita o item inteiro, e o código escreve os valores. |
| P4 | **Todo término produz um desfecho** (`complete`, `partial` ou `blocked`), e nada sai como `complete` com pendência conhecida. |
| P5 | **A dúvida e o alcance aparecem**: o que não foi conferido e até onde a busca foi. |
| P6 | **Mede-se com gabarito**: replay de diário gravado para o que é determinístico e loja sintética para o que exige navegar. |

Nenhum depende de site: os únicos sinais são URL, texto normalizado, fronteira de link, número e
o vocabulário de comércio em português ("no PIX", "à vista", "10x de"). Continua valendo "NADA por
site no código".

## 4. A esteira

```
 pedido ─► E0 contrato ─► E1 observação com evidência ─► E2 livro (identidade, cobertura) ─► E3 término
                                                                                                │ pendência → volta (com teto)
                                                                                                ▼
            E6 recibo ◄─ E5 conferência ◄─ E4 redação por item ◄─ resultado.json + desfecho
```

Só E0 (o cérebro, ao chamar a tool) e E4 (o redator) usam modelo. O juiz da biblioteca, quando
existe, dá sinal ao E3 e não prova nada.

### E0. Contrato do pedido (comum aos dois navegadores)

```json
{
  "tipo": "ranqueada",
  "quantidade": 3,
  "unidade": "produto",
  "criterio": {"campo": "preco", "ordem": "asc", "preco_tipo": "a_vista"},
  "restricoes": ["SSD NVMe M.2 interno", "1 TB", "com estoque"],
  "onde": ["kabum.com.br"],
  "campos": ["nome", "preco", "parcelado", "vendedor", "link", "imagem"],
  "fonte": "pagina_do_item"
}
```

- **Tipos:** `ranqueada`, `coleta`, `acao`, `arquivo`, `resposta`, `livre`.
- **`unidade`:** `produto` (padrão, D13) ou `oferta`. "Os 3 mais baratos" quer 3 produtos
  diferentes, cada um com a sua oferta mais barata conferida.
- **`preco_tipo`:** `a_vista` (padrão, D14) é o preço que a página dá como à vista ou no PIX. O
  parcelado vai junto, como campo.
- **Validação em código:** esquema, `quantidade` ≥ 1, campos coerentes, `onde` coerente com a
  conversa ("abandona o ML"). Contrato inválido volta como erro da tool, na mesma rodada.
- **O Daniel vê o contrato** numa frase da linha de pensamento (D8).

### E1. Observação com evidência por campo

`note` ganha `item` (navegador local). No servidor, as observações vêm do `output_model_schema`
da browser-use (§4.7):

```json
{"chave": "/produto/322994", "campos": {
  "nome":  {"valor": "SSD WD Green SN350 1TB", "trecho": "SSD WD Green Sn350, 1TB, M.2 2280…"},
  "preco": {"valor": "R$ 1.054,24", "rotulo": "à vista no PIX", "trecho": "R$ 1 . 0 5 4 , 2 4 - 12 % à vista no PIX"}
}}
```

**O código prova cada campo**, sempre no texto daquela aba e daquele passo:

1. **Presença:** o `trecho` está no texto, com normalização (dígito espaçado, NBSP, separador de
   milhar, caixa).
2. **Vínculo:** o trecho pertence ao item.
   - Em **página do item** (a chave é a URL da aba), o trecho **não pode estar dentro de link para
     outra página de item**. Isso exclui a vitrine de relacionados.
   - Em **lista**, o trecho tem que estar no mesmo bloco de link cujo destino é a chave do item. O
     snapshot já dá isso: `[184] a "…SN350… R$ 1.054,24 No…" → /produto/322994`.
   - Para isso, **o leitor (`ler_abas` e o texto da página) passa a marcar as fronteiras de link**
     (`⟦→/produto/1020444⟧ … ⟦/→⟧`) em vez de achatar o texto. É uma mudança genérica na extensão.
3. **Preço com contexto:** exige centavos e um rótulo do vocabulário (no PIX, à vista, boleto,
   10x de, de/por). Faixa de filtro ("R$ 1.099", sem centavos e sem rótulo) não é preço. Preço
   riscado ("de") não é o preço.
4. **Origem pela aba de origem:** o `ler_abas` e o `paralelo` passam ao carimbo a aba que leram.
   A marca deixa de depender do modelo.

Um campo que falha volta ao agente na hora, dizendo o que falhou ("o trecho está dentro de um
link para /produto/1020444: é de outro item"). Depois de 2 tentativas, o campo fica
`nao_conferido` e o job não trava.

**Complemento v3.1:** a leitura recebe identidade própria, região e sinais do texto renderizado
(§13/R1–R2). O preço precisa ter vínculo tanto com o item quanto com a modalidade e o estado
vigente/anterior. Um recorte sem o preço visível não autoriza associar o valor restante ao PIX.
`note` referencia a leitura; uma aba explícita inválida nunca cai silenciosamente na ativa.
Após o teto de recusas da mesma evidência, o código exige uma leitura nova ou passa à próxima
pendência. O contador saturado não pode ser apenas um aviso repetido ao modelo.

Material limpo: filtro de busca não é formulário (`_e_formulario` sem caixa de busca, faceta e
ordenação). O despejo de página vai para os bastidores.

### E2. Livro: identidade, valor vigente, cobertura

**Identidade em dois níveis:**
- **oferta** = URL canônica + vendedor + tipo de preço;
- **produto** = código do fabricante quando houver (o token alfanumérico com dígito do título:
  `SNV3S/1000G`, `WDS100T3G0C`), senão o nome normalizado. O ranking usa a `unidade` do contrato.
  Com `produto`, vale a oferta mais barata **conferida** de cada produto.

**Valor vigente:** página do item vence lista, e o mais novo vence o mais velho. A divergência
continua aberta até uma leitura vinculada na página do item, feita depois dos dois valores.

**Estado de cada candidato:** `visto` → `conferido` → `escolhido`, ou `descartado`. O descarte usa
vocabulário fechado:

| Motivo | Quem decide | Prova |
|---|---|---|
| `esgotado` | agente | trecho vinculado ("Esgotado", "Indisponível") |
| `fora_do_criterio:<restrição>` | agente | trecho vinculado (ex.: "SATA" no título) |
| `inacessivel` | código | a leitura falhou (registrada) |
| duplicado | **só o código** | mesmo produto: as ofertas se fundem e a mais barata conferida fica |

**Cobertura (o alcance do ranking):**
- **ordem conferida pelos dados:** os preços dos blocos lidos numa lista, na ordem da tela, não
  decrescem. Isso vale como prova de "ordenado por preço", sem confiar no parâmetro da URL nem na
  palavra do agente;
- **lidos × exibidos:** "60 de 754";
- **corte:** com a ordem conferida, o ranking vale para o catálogo filtrado quando o último bloco
  lido já passou o N-ésimo escolhido. Sem ordem conferida, vale só "entre os N lidos", e isso vai
  para o recibo e para a frase do superlativo (E5).

### E3. Término e desfecho

**O desfecho sai do livro em qualquer término** (`done`, `give_up`, prazo, parada, erro, pausa),
separado do estado da fila:
- `complete`: o contrato foi cumprido com prova;
- `partial`: há resultado conferido, mas falta algo (lista do que falta);
- `blocked`: nada conferido, e o motivo é login, CAPTCHA, site fora ou proibido.

O estado da fila (`completed`/`failed`/`waiting`) continua como está. Não há migração de enum.

**Portão do `done`** (`ranqueada`) — o `done` só passa se:
1. o top N está todo `conferido`, com vínculo;
2. todo candidato que, por qualquer valor visto, ficaria à frente do N-ésimo está conferido ou
   descartado com prova;
3. não há divergência aberta no top N+1;
4. a cobertura sustenta o superlativo (ordem conferida) ou o desfecho será `partial` com o
   alcance dito.

Se faltar, o `done` volta com a lista exata do que fazer, até `portao_max_recusas` (3) e
`portao_passos_extras` (8) (D9). Esgotado o teto, o desfecho é `partial`.

**Os outros tipos:**

| Tipo | `complete` exige | Sem isso |
|---|---|---|
| `coleta` | os itens com todos os `campos` conferidos com vínculo | `partial`, com os campos que faltam |
| `acao` | **texto novo** depois do clique final (não estava no snapshot de antes), na região do formulário ou na página que o substituiu, mais o bloco de campos do fim, mais **um efeito por autorização** (chave de idempotência da liberação; segundo job do mesmo efeito é recusado, cf. `fai_20261128_acu2`) | "preenchi e cliquei em Enviar, mas não vi confirmação"; nunca "enviei" |
| `arquivo` | o arquivo no registro de downloads, com tamanho > 0 e tipo coerente | "o download não chegou" |
| `resposta` | o valor com trecho vinculado | "não achei o valor na página" |
| `livre` | o de hoje | o de hoje |

**O juiz como sinal** (Plano A, servidor): veredito FAIL com desfecho `complete` rebaixa para
`partial` ("o verificador da tarefa não aprovou"). Veredito OK não muda nada.

### E4. Redação por item

O `resultado.json` (contrato, itens com campos e provas, divergências, descartados, cobertura,
desfecho, lacunas, hora) é a única fonte de fatos.

O redator (o modelo da conversa, D2) escreve a prosa usando **só**:
- `{{1}}`, `{{2}}`…: o item inteiro, que o código escreve como "WD Green SN350 1TB, por
  R$ 1.054,24 no PIX";
- blocos do código: `{{tabela}}`, `{{divergencias}}`, `{{descartados}}`, `{{cobertura}}` e
  `{{lacunas}}`;
- derivados do código: `{{dif 1 2}}` ("R$ 64,65 mais barato") e `{{total}}`.

Não existe referência a campo solto na prosa. A troca entre itens deixa de ter por onde acontecer.

### E5. Conferência (código)

1. toda referência resolve;
2. nenhum valor escrito à mão (número, moeda, URL, código), fora de uma lista curta (a
   `quantidade`, as restrições do contrato, ano);
3. uma frase cita um item só, a não ser pelos derivados do código;
4. o superlativo cola em `{{1}}` **e** respeita a cobertura: sem ordem conferida, o código exige
   "entre os N que li";
5. a contagem bate com `len(itens)`;
6. o estado bate com o desfecho e com a prova do tipo: "enviei", "baixei" e "conferi" só com
   `complete` daquele tipo;
7. com lacunas, a frase delas está presente;
8. a conclusão passa por `problemas_da_conclusao`.

Se falhar: 1 reescrita. Se falhar de novo, **fallback em código** (frase fixa, tabela, lacunas). O
resultado de cada checagem vai para `delivery.conferencia`.

### E6. Recibo

- **No balão:** "Conferido na página de cada produto às 00:05 · preços à vista no PIX · li 60 de
  754 resultados, em ordem de preço · frete não calculado".
- **No ⓘ, a seção "Conferência":** cada valor com link, hora e trecho; os descartados com a prova;
  as divergências; o desfecho; o caderno cru.

### 4.7 Um pacote, dois adaptadores

```
core/entrega/
  contrato.py      E0: esquema, validação, frase da linha de pensamento
  evidencia.py     E1: normalização, presença, vínculo (fronteira de link), preço com rótulo
  livro.py         E2: identidade, vigência, divergência, descarte, cobertura, ranking
  termino.py       E3: desfecho, portão por tipo, lista do que falta
  redacao.py       E4/E5: resultado.json, tokens, conferência, fallback
```

| | Navegador local (`browser_local`) | Navegador do servidor (`browser`, browser-use) |
|---|---|---|
| Observação | `note(item=…)`, `descartar` no driver | `output_model_schema` com o mesmo esquema de observação (o B previa isso) |
| Texto para a prova | snapshot + `ler_abas` com fronteira de link | o estado da página que a lib guarda por passo |
| Portão | o driver chama `termino.portao` no `done` | o core chama `termino.portao` depois de cada `Agent.run`; a pendência volta pelo `add_new_task` do `conclusao.py` (já existe, até 2 recusas, só com `read_only`) |
| Juiz | — | o veredito já registrado entra como sinal |

O que **não** muda: o controle de conclusão do A, o `read_only` como permissão de retomar e a
retomada persistente (que fica no B).

## 5. A forma (último estágio)

Resumo da v1, com D3–D7 aprovadas:

- **`forma_do_turno` em código:** voz, texto, andamento, curta ou rica.
- **Guia de forma** só na forma rica. Abre com o valor em negrito, usa tabela para 2+ × 2+, `###`
  só com 3+ partes e acima de ~1.200 caracteres, link com nome, pt-BR e uma ressalva no máximo.
- **Andamento em 1 frase:** a frase é o contrato do E0, montada pelo código.
- **Imagem como campo do registro** (`og:image` da página do item, com vínculo; `thumbnail` do
  ML). Ela é desenhada no lugar, com o tamanho pelo papel: miniatura de 56–64 px, galeria, figura
  de até 480 px, destaque até ~640 px.
- **Print do fim** no ⓘ quando a resposta tem tabela ou imagem.
- **`RichMarkdown` único:** coluna numérica à direita, URL curta, tabela malformada corrigida ao
  desenhar.
- **WhatsApp** em texto. **Voz e notch** só com a conclusão.
- **Turno sem job com material:** guarda de fatos leve em sombra (D11). A conta é feita pelo
  código (`tabela.py`, Python).

## 6. Como fica o caso

1. **Linha de pensamento:** "🌐 Buscando os 3 mais baratos · SSD NVMe M.2 1 TB com estoque ·
   Kabum · sem janela".
2. **E1** recusa na hora qualquer preço tirado da vitrine de relacionados. As notas das abas C, E
   e F saem com a aba certa.
3. **E2** funde as 3 ofertas do NV3 (mesmo `SNV3S/1000G`) e abre divergência para o SN570 e o
   NV3. A cobertura confere a ordem pelos preços da lista e registra "60 de 754".
4. **E3:** o primeiro `done` volta pedindo para abrir o Dale7 e conferir a oferta `/621162` do NV3
   (ou descartá-la com prova).
5. **E4/E5**, supondo que o Dale7 confirme R$ 1.118,89:

> **O mais barato com estoque é o WD Green SN350 1TB, por R$ 1.054,24 no PIX.** Os três NVMe de
> 1 TB mais em conta na Kabum agora:
>
> | | Produto | À vista (PIX) | Parcelado | Vendedor |
> |---|---|--:|--:|---|
> | 🖼 | [WD Green SN350 1TB](#) | **R$ 1.054,24** | 10× R$ 119,80 | Hadesinfo |
> | 🖼 | [Dale7 Future 1TB](#) | R$ 1.118,89 | 10× R$ 111,88 | … |
> | 🖼 | [Kingston NV3 1TB](#) | R$ 1.156,00 | 10× R$ 136,00 | BAURUINFO |
>
> Na busca, o Kingston aparecia por R$ 1.095,65 e o WD Blue SN570 por R$ 1.073,25, mas a página
> de cada um mostra R$ 1.156,00 e R$ 1.253,25. O Sandisk Plus e o WD SN3000 estão esgotados.
>
> <small>Conferido na página de cada produto às 00:05 · preços à vista no PIX · li 60 de 754
> resultados, em ordem de preço · frete não calculado</small>

## 7. Fases

| Fase | O quê | Pronto quando |
|---|---|---|
| **F0a** | **Preservar o corpus.** Os diários só ficam 20 em disco. O do caso já está copiado (`scratchpad/corpus/1595d9b1`, 2,8 MB). Separar os candidatos do corpus antes que saiam da fila (D12) | corpus guardado fora da rotação |
| **F0b** | **Gabarito.** Para cada caso, o que deveria ter sido entregue, rotulado pelo diário: o `1595d9b1` primeiro, depois 5 coletas e 5 ações | arquivo de gabarito por caso |
| **F0c** | **Replay** (`scripts/replay_entrega.py`): roda E1–E5 em diário gravado. Só cobre o determinístico; o que exige navegar não se replaya | o `1595d9b1` reproduz as 7 falhas e o portão pede o Dale7 e o `/621162` |
| **F0d** | **Loja sintética**: páginas estáticas locais com lista ≠ página, vitrine de relacionados, esgotado, 3 ofertas do mesmo produto, dígitos espaçados, lista fora de ordem, preço de/por, faixa de filtro sem centavos e um formulário com confirmação. Teste de execução com o modelo real nos **dois** navegadores (o A já tem página sintética no A0) | cenários com gabarito, rodando sob demanda |
| **F1** | `RichMarkdown` no desktop (independente) | prints da galeria |
| **F2** | **E0 + desfecho** nos dois adaptadores: contrato, validação, frase do contrato, `complete/partial/blocked` em todo término | testes do contrato; desfecho presente em `done`/`give_up`/prazo/parada |
| **F3** | **E1**: observação com evidência, vínculo, fronteira de link no leitor da extensão, preço com rótulo, origem pela aba lida, filtro ≠ formulário | replay: 0 valores sem vínculo; a vitrine é recusada |
| **F4** | **E2 + E3**: identidade, vigência, divergência, descarte com prova, cobertura, ranking, portão por tipo | replay e loja sintética: o portão pede o que falta; o ranking bate com o gabarito |
| **F5** | **E4–E6**: redação por item, conferência, fallback, recibo, `delivery v2`, caderno no ⓘ | loja sintética: 0 erro factual contra o gabarito; a conferência pega mistura e superlativo sem cobertura |
| **F6** | **`acao`**: prova do efeito por texto novo, um efeito por autorização | loja sintética e replay de 5 ações: 0 "enviei" sem prova |
| **F7** | Imagem como campo com vínculo | miniaturas certas na loja sintética |
| **F8** | Forma no turno + guarda leve em sombra | A/B de 20 turnos reais |
| **F9** | `arquivo`, `resposta`; superfícies (WhatsApp, painel) | — |
| **F10** | E2E pelo chat (§10) | ids conferidos |

**Ordem:** F0 → F2 → F3 → F4 → F5 → F6. A F1 corre em paralelo. Uma fase só passa quando a
loja sintética e o replay batem com o gabarito.

**Prioridade da v3.1:** R0 → R1 → R2 → R3 → R4 → R5 (§13), antes de ampliar superfícies.
F3 passa a exigir paridade com o preço renderizado e origem por leitura; F4, censo da região
de resultados e separação de campos de ranking/apresentação; F5, dados parciais e motivo
estruturado da falha. Os testes antigos continuam necessários, mas deixam de ser suficientes.

## 8. Constantes (`config/neo.toml`)

```toml
[entrega]
portao_max_recusas = 3
portao_passos_extras = 8
evidencia_max_tentativas = 2      # campo sem prova → `nao_conferido`
redacao_max_reescritas = 1
material_max_chars = 12000
cobertura_ordem_min_blocos = 5    # blocos em sequência para dar a ordem como conferida

[resposta]
bullets_max = 7
titulos_min_chars = 1200
titulos_min_partes = 3
andamento_max_chars = 280
guarda_turno_modo = "sombra"
```

## 9. Decisões

**Aprovadas (28/11):** D1 redator com os dados (agora por item), D2 modelo da conversa, D3 caderno
no ⓘ, D4 miniatura na tabela, D5 títulos só em resposta longa, D6 print do fim no ⓘ, D7 andamento
em 1 frase.

**Seguindo a recomendação, salvo objeção:**

| # | Pergunta | Recomendação |
|---|---|---|
| D8 | Contrato na linha de pensamento | sim |
| D9 | Teto do portão | 3 recusas / 8 passos; depois, `partial` com o que falta |
| D10 | Lista × página divergem | vale a página; a lista aparece como "na busca aparecia por X" |
| D11 | Guarda no turno sem job | sombra por 7 dias |
| D12 | Onde guardar o corpus de diários | **no Mac, fora do repo** (o repo é público e há diário de conta dele), só com os jobs que você liberar. Nada fica na VPS além da rotação de hoje |
| D13 | Unidade padrão do ranking | **produto** (3 produtos diferentes, cada um com a oferta mais barata conferida) |
| D14 | Preço padrão | **à vista / PIX**, com o parcelado ao lado |

## 10. E2E (depois de F2–F6)

Pré-requisitos: `tauri dev` reiniciado; extensão recarregada à mão (o leitor muda no F3).

**Prompt 1** (o caso, 75 caracteres):

```
sem janela, vê na kabum os 3 SSD NVMe 1TB mais baratos e me passa os preços
```

O que deve acontecer:
1. A linha de pensamento mostra o contrato.
2. A entrega traz 3 produtos diferentes em tabela, com o recibo dizendo o alcance ("li N de M").
3. **Confira à mão:** abra os 3 links. O preço à vista de cada página tem que ser o da tabela.
4. O ⓘ mostra cada valor com o trecho da página.

**Prompt 2** (ação, 93 caracteres):

```
preenche o formulário https://demoqa.com/automation-practice-form com dados fictícios e envia
```

Esperado: "enviei" só aparece com a confirmação lida depois do clique, e um job de efeito só.

**Prompt 3** (turno, 70 caracteres):

```
compara Redis, RabbitMQ e Kafka pra fila de e-mail num sistema pequeno
```

Esperado: a recomendação na 1ª frase e uma tabela.

**Prompt 4:** `valeu`. Esperado: uma linha.

O que o E2E **não** mede: o que a loja sintética já cobre (vitrine, fora de ordem, ofertas
fundidas), o WhatsApp e o fallback.

Depois de testar, me passe **o id das sessões**.

**Reteste v3.1, depois das correções R0–R5** (abaixo de 240 caracteres):

```
No meu navegador, sem janela, veja na KaBuM 3 SSDs NVMe 1 TB baratos. Confira preço PIX e estoque nas páginas e mostre nome, preço, link e miniatura. Não compre.
```

Esse teste público mede navegação e entrega real; a loja sintética ampliada mede os casos
adversos com gabarito. Se houver bloqueio real do site, registrar `blocked`/`partial` com motivo,
sem tratá-lo como validação positiva da coleta. Incluir também o teste de outra classe em R5.

## 11. Riscos

- **Mais passos e mais tempo** (abrir páginas de item, de 15 a 40 s). O F0d mede.
- **Contrato errado do cérebro:** fica à vista na linha de pensamento. É o único ponto de
  confiança no modelo, e por isso fica exposto.
- **Prova por texto com falso negativo** (preço em imagem, leitor sem fronteira de link num site):
  2 tentativas → `nao_conferido` → `partial` dito. A entrega nunca trava e nunca mente.
- **Identidade por código de fabricante falhar** (título sem código): cai no nome normalizado, e o
  risco é fundir dois produtos ou separar um. A loja sintética tem os dois casos.
- **Cobertura conferida pelos dados** pode falhar em lista com anúncio patrocinado no topo.
  `cobertura_ordem_min_blocos` e a frase "entre os N que li" seguram o superlativo.
- **Escopo grande.** Cada fase só entra com o gabarito batendo, e a ordem segue o volume (o
  contrato e o desfecho servem a todos os tipos).

## 12. Fora

- Juiz de critério por item (modelo pequeno confirmando restrição textual): só se o F0 mostrar
  item fora do critério.
- Revalidar o preço depois (frescor): o recibo diz a hora.
- Citações numeradas por frase; carrossel com compra; o tom da persona.

## 13. Correção proposta após a sessão 89fd7208 (v3.1)

Os mecanismos R0–R4 foram implementados na sessão `ses_20261129_7e8s`, com regressões e
teste real de preço/imagem (`16846c57`) e formulário (`b46f3abe`). A validação ampliada R5
e as pendências gerais do plano continuam registradas em `resposta-final-rica-implementation.md`.
Cada lote corrige o mecanismo nos
dois adaptadores, sem regra por domínio ou nome de produto. Detalhes, evidências e limites:
`resposta-final-rica-revisao-89fd7208.md`.

| Lote | Mudança | Pronto quando |
|---|---|---|
| **R0** | Ampliar a loja com preço renderizado fragmentado/gerado, riscado por CSS, regiões laterais, anúncio fora de ordem, nota de outra aba, JSON sem fechamento e falha após campos válidos. Registrar gabarito independente do leitor | versão atual reproduz as falhas, inclusive aceitar o preço antigo; diários privados não entram no repo |
| **R1** | Prova de preço com região, modalidade e estado vigente/anterior. Paridade entre leitura e renderização; preservar fronteiras, cortes e sinais DOM/CSS. Investigar no DOM a causa exata da omissão antes de escolher a implementação | preço atual confirmado nos dois adaptadores; riscado e preço de vitrine recusados; ausência/ambiguidade continua lacuna |
| **R2** | `reading_id` imutável emitido pelo código; observação referencia a leitura e o item. Guardar leituras por identidade, com invalidação por navegação/frescor; snapshot curto não apaga leitura anterior. Recusas por campo com transição determinística | anotar B com A ativa funciona; aba/leitura desconhecida é recusada; recorte perde somente o alcance que não contém; repetição sem evidência nova não gira |
| **R3** | Schema tipado do passo e transporte estruturado conforme capacidade efetiva do modelo/provedor; erro de protocolo tem recuperação limitada no mesmo estado. Para provedores sem suporte, reemissão curta e específica, sem executar JSON inválido ou completar argumentos de ação | JSON inválido não toca na página; resposta válida seguinte retoma com livro preservado; persistência de erro termina parcial com motivo; clique/envio não é repetido |
| **R4** | Cobertura por região/censo de resultados, anúncios e recomendações separados; ausência de preço fica explícita. Preservar campos válidos na entrega parcial e separar prontidão do ranking de prontidão visual. Causa terminal tipada chega ao redator/fallback | miniatura ausente não apaga nome/preço/link provados; preço sem prova fica “não confirmado”; item incompleto não ganha posição; anúncio não prova nem destrói a ordem da lista principal; falha explica onde parou |
| **R5** | Replay ampliado + loja nos dois navegadores + chat público e outro domínio de tarefa; medir custo e falhas de protocolo/coleta separadamente | gabaritos corretos, zero preço antigo promovido, origem preservada, falha útil e dados parciais mantidos; só então promover fases correspondentes a `verified` |

Limites novos de retenção de leituras, recuperação de protocolo e tentativas por evidência
ficam em `config/neo.toml`, via `shared/ajustes.py`; valores definidos por medição em R0.
Não aumentar o orçamento global como substituto da correção.

**Reteste `738c59d6` (29/11):** falso anúncio inicial de parada com job ainda `running`,
seguido de parada real no limite de 88 rodadas após 53 recusas de evidência. Complementar
R2–R5 com progresso por estado em código antes do stream, transição efetiva após recusa,
motivo terminal específico por limite e tokens tipados para quantidade/dinheiro.
Evidência, contadores e limites no documento de revisão, seção do reteste. A investigação
inicial não alterou runtime; a implementação subsequente está documentada separadamente.


## 14. Correção do reteste 931d8a6f (v3.2)

Implementadas em `ses_20261129_ih34`: conservação da prova aceita ao recusar outra
proposta, normalização de espaçamento monetário, recurso aberto/fechado na projeção
de leituras e censo genérico de cartões sem marcação de lista. Detalhes e limites em
`resposta-final-rica-revisao-89fd7208.md`, seção do reteste.

Os testes cobrem preço de página → fechamento da aba → recusa de proposta de lista,
limite de repetição, divergência real, censo alterado sem mudança de texto, publicidade,
grade concorrente e recorte. O registro da proposta recusada não rebaixa o fato aceito;
cobertura desconhecida continua impedindo superlativo global. Isso complementa R2/R4,
sem encerrar a avaliação ampliada R5 ou as demais pendências do plano.


Validação desta correção: suíte publicada 6.526/2 ignorados, nove cenas Chromium,
E2E local `403508a0`/job `01185176` e interno isolado `v32-cards-panel`, ambos
`complete` com o mesmo gabarito de três produtos e cobertura confirmada. Os testes
internos finais espelham modelo/raciocínio/limites efetivos do painel; tentativas
anteriores com harness divergente ficaram registradas como negativas.
