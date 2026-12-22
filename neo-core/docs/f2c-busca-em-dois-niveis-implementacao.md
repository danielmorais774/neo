# F2c: implementação das etapas 1 e 2 (roteiro para o Codex)

Roteiro de execução, do começo ao fim, das etapas 1 e 2 da F2c ("Busca local em dois níveis") de [terminal-e-busca-local-plan.md](terminal-e-busca-local-plan.md#f2c-busca-local-em-dois-níveis). O desenho e o porquê estão lá. Aqui estão a ordem, os arquivos, as funções, os testes, as medições e os pontos de parada.

- **Etapa 1.** Toda resposta de `buscar_arquivos` diz, calculado em código, se há evidência em cada item e se a lista está inteira. O cérebro deixa de afirmar "são todos" quando não são.
- **Etapa 2.** A extração de texto de documentos (PDF, Word, RTF) é feita uma vez por pedido e compartilhada entre as consultas. O pedido registra por que ampliou a busca.
- **Fora do escopo:** a etapa 3 (Kensaku). Não instale o Kensaku, não crie índice e não mexa em `busca_arquivos/kensaku.rs`.

---

## 0. Regras do ambiente (ler antes de tocar em qualquer arquivo)

1. **Salvar um `.py` do `neo-core` publica em produção.** O repo é sincronizado com a VPS pelo Mutagen e o `neo-core` roda com `uvicorn --reload`. Não edite `neo-core/` no repo durante o desenvolvimento. Trabalhe numa cópia (seção 1) e publique de uma vez (seção 6).
2. **Salvar um `.rs` do desktop recompila e reinicia o app do Daniel** (`tauri dev` em execução). Também se trabalha na cópia.
3. **Nunca** rode `tauri build`, `npm run build` do Tauri nem gere `.app` ou `.dmg`.
4. **Nunca** faça `git push`: o repo é público e o push está suspenso por decisão do Daniel. Commit sim, só dos arquivos desta tarefa (`git add <arquivo>`, nunca `git add -A` nem `git add .`). Há arquivos não rastreados no repo que não são seus.
5. **Nenhuma dependência nova**, nem no `Cargo.toml` nem no `pyproject.toml`. O `tokio` já tem `features = ["full"]` (inclui `tokio::sync::OnceCell`).
6. **Nenhuma constante nova no `neo.toml`.** Os tetos desta tarefa são duros e ficam no Rust, como os que já existem em `busca_arquivos.rs`.
7. **Decisão em código, não no modelo.** Cobertura, evidência e ampliação são calculadas no Rust. O core só repassa ao cérebro uma frase montada a partir desses campos. Não crie regra por palavra da mensagem do usuário.
8. **Nada pessoal no repo.** O corpus de teste é sintético, gerado em pasta temporária e nunca commitado. Não copie caminhos nem trechos dos diários reais para testes, docs ou commits.

---

## 1. Preparação

### 1.1 Cópia de trabalho

`git worktree` não serve: o worktree parte do HEAD, e o repo tem mudanças sem commit em outras áreas. Use `rsync`.

```sh
REPO=/Users/usuario/Documents/projects/neo
S=$(mktemp -d /tmp/neo-f2c.XXXX)        # anote o caminho; tudo desta tarefa fica aqui
for d in base dev; do
  mkdir -p $S/$d
  rsync -a --exclude .venv --exclude logs --exclude .git --exclude __pycache__ \
        --exclude node_modules --exclude 'src-tauri/target' --exclude 'src-tauri/gen' \
        $REPO/neo-core $REPO/neo-desktop-tauri $S/$d/
done
# exigências do build.rs e dos testes na cópia
ln -sfn $REPO/proto  $S/dev/proto
ln -sfn $REPO/docker $S/dev/docker
mkdir -p $S/dev/neo-desktop-tauri/src-tauri/target/debug
ln -sfn $REPO/neo-desktop-tauri/dist $S/dev/neo-desktop-tauri/dist
```

`base` é a fotografia de partida e não se edita. `dev` é onde se trabalha.

### 1.2 Comandos de teste (sempre na cópia `dev`)

```sh
# Rust: reaproveita as dependências já compiladas e não toca no binário do tauri dev
cd $S/dev/neo-desktop-tauri/src-tauri
CARGO_TARGET_DIR=$REPO/neo-desktop-tauri/src-tauri/target cargo test --lib

# Python: o venv é o do repo, mas o cwd faz o pytest importar da cópia
cd $S/dev/neo-core
$REPO/neo-core/.venv/bin/python -m pytest tests -q -p no:cacheprovider
```

Script avulso rodado de dentro da cópia importa do repo, não da cópia. Para isso use `PYTHONPATH=$S/dev/neo-core`. No macOS não existe `timeout`: rode sem ele.

### 1.3 Linhas de base (antes de qualquer mudança)

Rode as duas suítes na cópia `dev` ainda intocada e guarde em `$S/base-testes.txt`:
- Rust: número de testes aprovados e ignorados, e o nome de cada falha (em 08/12 eram 239 aprovados e 24 ignorados; pode ter mudado).
- Python: aprovados e o **nome** de cada falha. Algumas falhas são da base e leem arquivos fora do `neo-core`. A regra de comparação é "nenhuma falha nova", não "zero falhas".

---

## 2. Bancada (escrever e rodar ANTES da etapa 1)

Serve à etapa 2, mas a linha de base tem de ser medida no código de hoje.

### 2.1 Corpus sintético

Teste novo `#[ignore]`, só no macOS, num módulo de bancada: `neo-desktop-tauri/src-tauri/src/services/busca_arquivos/bancada.rs`, declarado em `busca_arquivos.rs` como `#[cfg(all(test, target_os = "macos"))] mod bancada;`. O próprio teste gera o corpus num `tempfile::tempdir()`:

- **12 documentos Word ou RTF**, gerados a partir de `.txt` com `/usr/bin/textutil -convert docx` (e `-convert rtf`), e **4 PDFs com camada de texto**. Para os PDFs, use o que o macOS oferece sem instalar nada. Tente `/usr/sbin/cupsfilter arquivo.txt > arquivo.pdf`; se não houver, um script Swift com PDFKit rodado por `/usr/bin/swift`. **Antes de medir**, o teste confere que `documentos::extrair` devolve texto de cada PDF. Se algum PDF sair sem texto, o teste falha com mensagem clara.
- Assuntos sem relação entre si, com frases em português. Os textos são escritos pelo teste e não contêm dado real.
- **Caso A, 2 consultas:** `significado` = "dinheiro que gastei quando trabalhei em outra cidade", com `variantes` = ["reembolso de despesas", "ressarcimento de viagem"]. Um único documento-alvo (`.docx`) contém "reembolso de despesas"; o nome do arquivo não ajuda. A evidência vem na 1ª variante, então a 2ª não roda.
- **Caso B, 3 consultas:** mesmo formato, mas a evidência só aparece na 2ª variante. O alvo é um PDF com "ressarcimento de viagem" e sem "reembolso de despesas".
- **Caso C, ausente:** `significado` sem documento correspondente. Espera zero itens com `evidencia`.
- **Caso D, literal em PDF:** `conteudo` = uma frase que só existe dentro de um dos PDFs. Espera esse PDF com `trecho` contendo a frase.

Todos os casos usam `pasta` = a pasta temporária e `sem_indice: true`. Assim o Spotlight não entra, e mede-se a varredura e a extração sem ruído do índice.

### 2.2 O que o teste mede e imprime

Para cada caso, 10 repetições pelo `run(json!(…))` público:
- latência de cada repetição (`Instant`), mediana (p50) e p95;
- o JSON de saída da última repetição: `total`, `cortes`, `consultas_executadas` e, quando existirem (só depois da etapa 2), `extracoes` e `ampliou_por`;
- acerto: o alvo aparece com `evidencia` (casos A, B e D) e há zero itens com evidência no caso C.

Rode: `cargo test --lib bancada -- --ignored --nocapture` (com o `CARGO_TARGET_DIR` da seção 1.2). Guarde a saída em `$S/bancada-base.txt`.

**Extrações na base.** O código de hoje não conta extrações. Na base, cada consulta extrai todo documento suportado do escopo, então o número é `documentos × consultas_executadas` (16 × 2 no caso A, 16 × 3 no B). Anote esse número como a linha de base.

**Se a base cortar por `tempo`** num caso (há o prazo de 6 s), anote. Não aumente o prazo nem reduza o corpus em silêncio. Reduza para 8 + 4 documentos, registre a mudança no relatório e meça de novo a base com o corpus novo.

---

## 3. Etapa 1: evidência e cobertura explícitas

### 3.1 Desktop (`neo-desktop-tauri/src-tauri/src/services/busca_arquivos.rs`)

1. **Predicado do nome em uma função só.** Extraia a lógica do fechamento em `Busca::item` (o bloco `!basename.contains(n) && (partes…)`) para `fn nome_casa(basename: &str, nome_normalizado: &str) -> bool`, que devolve `true` quando casa. `Busca::item` passa a usar `!nome_casa(...)`. Comportamento idêntico: os testes atuais de nome devem passar sem mudança.

2. **Evidência nos modos literais.** Nova `fn evidencia_literal(item: &Item, busca: &Busca) -> Option<&'static str>`:
   - com `busca.conteudo` e `!busca.por_significado`, devolve `"trecho"` se `item.trecho`, dobrado (`dobrar`), contém `dobrar(conteudo)`; senão `None`. O fallback de `spotlight::importar_trecho`, que devolve linha só com a primeira palavra, **não** é evidência;
   - sem conteúdo e com `busca.nome_normalizado`, devolve `"nome"` se `nome_casa(nome_item(&item.caminho), nome)`;
   - só com `tipo` (sem nome nem conteúdo), devolve `None`. É uma listagem, e evidência não se aplica.

   Em `impl Achados`: `fn marcar_evidencia(&mut self, busca: &Busca)` preenche `item.evidencia` **só onde ela é `None`**, para não sobrescrever a evidência do modo significado. E `fn tem_evidencia(&self) -> bool`.

3. **Quando ampliar.** Em `buscar_uma`, marque a evidência no resultado de `buscar_principal` antes de decidir. `precisa_do_ultimo_recurso` passa a receber a `Busca`:
   - com nome ou conteúdo, amplia se não há item com evidência **ou** se a cobertura foi parcial (`cobertura_parcial`, que já existe);
   - só com tipo, mantém a regra de hoje (vazio ou parcial).

   Depois de `juntar_com_spotlight`, marque a evidência de novo, porque chegam itens novos. No caminho de hoje, todo item da varredura já tem evidência, então a mudança só afeta itens vindos do Kensaku sem trecho. Os testes `varredura_cortada_ou_vazia_chama_o_ultimo_recurso` e `spotlight_completo_une_achados_e_tira_o_corte_da_varredura` continuam valendo e ganham o caso "não vazio, mas sem evidência".

4. **Cobertura na resposta.** Em `Achados::resposta`, acrescente ao JSON:
   - `"mostrados"`: o número de itens efetivamente postos em `resultados`, depois do corte por `limite_bytes`;
   - `"cobertura"`: `"parcial"` se `parcial`, senão `"completa"`. `parcial` continua calculado como hoje: os cortes `limite_resultados`, `limite_bytes` e `trecho_indisponivel` não o tornam verdadeiro;
   - `"lista_inteira"`: `!parcial && mostrados == total`.

   `parcial` e `cortes` continuam no JSON com o mesmo significado, porque o livro de cobertura do core (`core/cobertura/livro.py`) os lê.

   `run` chama `achados.marcar_evidencia(&busca)` antes de `resposta`. O modo significado (`significado::buscar`) já passa por `resposta` e herda os três campos sem mudança no arquivo.

5. **Testes Rust novos** (no `mod tests` de `busca_arquivos.rs`, em pasta temporária):
   - `nome_casa_aceita_acento_caixa_e_separadores`;
   - `evidencia_literal_exige_o_termo_inteiro_no_trecho`, incluindo o trecho com só a primeira palavra, que dá `None`;
   - `busca_so_por_tipo_nao_marca_evidencia`;
   - `lista_inteira_falsa_com_limite_de_resultados`: 5 arquivos, `limite: 2`, daí `mostrados=2`, `total=5`, `cobertura="completa"` e `lista_inteira=false`;
   - `lista_inteira_falsa_com_corte_de_cobertura`: monte `Achados` com cada um de `teto_entradas`, `tempo` e `itens_inacessiveis` e chame `resposta`, daí `cobertura="parcial"` e `lista_inteira=false`;
   - `lista_inteira_verdadeira_sem_corte`;
   - `achado_sem_evidencia_pede_o_ultimo_recurso`: chama `precisa_do_ultimo_recurso` com itens sem evidência e sem cortes, e espera `true`.

### 3.2 Core (`neo-core/modules/desktop/`)

1. **Nota de cobertura (`ai_service.py`, `_render_file_tool_result`).** Nova função pura `_nota_cobertura_busca(payload: dict) -> str`:
   - sem a chave `lista_inteira` no payload (desktop antigo), devolve `""`;
   - com `lista_inteira` verdadeira: `"Para estes filtros e este escopo a lista está inteira: só neste caso diga que são todos."`;
   - com `cobertura == "parcial"`: `"A busca não cobriu todo o escopo ({cortes}): pode haver outros arquivos. Não diga que são todos; diga o que limitou."`, onde `{cortes}` é a lista de `payload["cortes"]` sem `limite_resultados`, `limite_bytes` e `trecho_indisponivel`;
   - senão, quando `mostrados < total`: `"Aparecem {mostrados} de {total} encontrados. Não diga que são todos; ofereça mostrar o restante."`.

   Acrescente o retorno, com um espaço antes, ao fim das **duas** notas de `buscar_arquivos` (a do modo significado e a literal). Não altere o resto do texto das notas.

   **Não mexa** no filtro de `_record_disk_evidence` (o bloco `if tool_name == "buscar_arquivos" and success and status == "ok":` perto de "por_significado"). No modo literal ele continua registrando todos os caminhos.

2. **Linha do diário.** No `slog.log_event("Resultado de buscar_arquivos (desktop)", …)`, acrescente ao texto, quando presentes: `modo`, `mostrados`, `cobertura`, `lista_inteira`, `consultas_executadas`, `ampliou_por` e `extracoes` (os dois últimos chegam na etapa 2; o código já os lê agora, se existirem). Sem caminhos nem trechos. É por essa linha que se mede tudo nos E2E.

3. **Descrição da ferramenta (`tools.py`, `buscar_arquivos`).** Troque a última frase, `"Uma busca parcial pode ter outros resultados."`, por `"O resultado diz em lista_inteira se mostra tudo o que existe para os filtros; sem isso, não afirme que são todos."`. Rode `tests/test_desktop_tools_catalog.py`.

4. **Testes Python novos** em `neo-core/tests/files/test_local_file_tools.py`, que já importa `_render_file_tool_result`:
   - `test_nota_cobertura_ausente_com_desktop_antigo`;
   - `test_nota_cobertura_lista_inteira`;
   - `test_nota_cobertura_parcial_cita_os_cortes_sem_os_de_exibicao`;
   - `test_nota_cobertura_mostrados_menor_que_total`;
   - `test_nota_cobertura_entra_no_modo_significado_e_no_literal`.

   E um teste em `tests/cobertura/test_livro_e_trava.py`: um payload com os campos novos continua marcando `livro.parcial` igual a hoje.

### 3.3 Critério de pronto da etapa 1 (na cópia)

- Rust e Python sem falha nova contra `$S/base-testes.txt`.
- Os 7 testes Rust e os 6 testes Python novos passam.
- A bancada roda de novo, sem mudança de acerto nos casos A–D, e cada saída traz `cobertura`, `lista_inteira` e `mostrados`.

Então publique (seção 6), rode os E2E da etapa 1 (seção 5.2) e faça o commit (seção 7).

---

## 4. Etapa 2: extração compartilhada e ampliação registrada

### 4.1 Cache de extração por pedido (`busca_arquivos/documentos.rs`)

```rust
type Chave = (PathBuf, u64, Option<DateTime<Utc>>); // caminho, tamanho, modificado

#[derive(Default)]
pub(super) struct Extracoes {
    celulas: std::sync::Mutex<HashMap<Chave, Arc<tokio::sync::OnceCell<Option<Arc<str>>>>>>,
    bytes: AtomicU64,
    feitas: AtomicUsize,
    reaproveitadas: AtomicUsize,
}

impl Extracoes {
    pub(super) async fn texto(&self, item: &Item, deadline: Instant) -> Option<Arc<str>>;
    pub(super) fn contagem(&self) -> (usize, usize); // (feitas, reaproveitadas)
}
```

- `texto` pega ou cria a célula da chave, segurando o `Mutex` só para isso. Depois `get_or_init(|| async { extrair(...) })`.
  - Quem inicializa soma 1 em `feitas` e acrescenta o tamanho do texto a `bytes`.
  - Quem encontra a célula pronta ou em andamento soma 1 em `reaproveitadas`.
  - Duas consultas em paralelo sobre o mesmo arquivo esperam a mesma extração: é o ponto central da etapa.
- O resultado `None` (sem texto, ou tempo esgotado) também fica guardado. Repetir a extração no mesmo pedido gastaria o prazo de novo.
- **Teto:** `const MAX_CACHE_BYTES: u64 = 32 * 1024 * 1024;`. Se `bytes >= MAX_CACHE_BYTES` antes de criar a célula, chame `extrair` direto, sem guardar (conta como `feitas`). Pode passar do teto em um arquivo, de no máximo `MAX_TEXTO_BYTES`, e isso é aceito.
- Vive só no pedido: nada em disco, nada `static`.

**Ligações:**
- `Busca` ganha `extracoes: Arc<documentos::Extracoes>` (só no macOS; fora dele, um tipo vazio ou `cfg` no campo), criado em `Busca::new`. `significado::buscar` clona a `Busca` por consulta, e o `Arc` faz as consultas compartilharem o cache.
- `Lote::concluir` troca `extrair(&item.caminho, deadline)` por `self.busca.extracoes.texto(&item, deadline)` e procura no `&str`.
- `spotlight::importar_trecho` recebe o `&Extracoes` e usa `texto` no lugar de `documentos::extrair`. É a "verificação direta" do nível 2: ela já existe ali e passa a reaproveitar o que a varredura extraiu. Ajuste a assinatura de `spotlight::trechos` para receber a `Busca` ou o `&Extracoes`.

### 4.2 Por que ampliou (`busca_arquivos.rs` e `significado.rs`)

- `enum Ampliacao { Vazio, CorteEntradas, CorteTempo, SemEvidencia }`, serializado em snake_case (`vazio`, `corte_entradas`, `corte_tempo`, `sem_evidencia`).
- Em `buscar_uma`, quando `precisa_do_ultimo_recurso` é verdadeiro, calcule o motivo, nesta ordem de precedência: `vazio`, `corte_entradas` (corte `teto_entradas`), `corte_tempo` (corte `tempo`), `sem_evidencia`.
- Em `significado::buscar` há duas ampliações possíveis, a 2ª variante e o Spotlight. Registre **a primeira** que ocorreu. A 2ª variante roda quando nenhuma das duas primeiras consultas trouxe evidência, então o motivo é `sem_evidencia`. O Spotlight usa a mesma regra de `buscar_uma`.
- Com `sem_indice: true` não há Spotlight, mas a 2ª variante ainda conta como ampliação.

### 4.3 Resposta e log

- `resposta` (ou quem a chama) acrescenta `"ampliou_por"` quando houve ampliação e `"extracoes": {"feitas": n, "reaproveitadas": m}` quando `n + m > 0`. Nada mais: nem lista de etapas, nem tempos na resposta, que vai ao modelo.
- Uma linha de log por pedido no desktop, com `log::info!` (crate `log`, já usada em `services/claude_cli.rs`): `[busca-local] modo=… consultas=… ampliou_por=… extracoes=feitas/reaproveitadas ms=…`. Sem caminhos nem termos de busca. A linha cai em `~/Library/Logs/com.neo.desktop/Neo Desktop.log`.

### 4.4 Testes Rust novos

Em `documentos.rs`, ou num `mod tests` do macOS, com arquivos gerados em pasta temporária:
- `duas_consultas_paralelas_extraem_o_mesmo_documento_uma_vez`: dois `texto()` em `tokio::join!` sobre o mesmo `.docx` gerado com `textutil` dão `feitas=1`, `reaproveitadas=1` e o mesmo texto;
- `documento_alterado_no_pedido_e_extraido_de_novo`: muda o conteúdo e o mtime e chama de novo, `feitas=2`;
- `acima_do_teto_nao_guarda_e_a_busca_ainda_acha`: use uma constante de teste ou uma função `com_teto(bytes)` só em `cfg(test)`;
- `ampliou_por_vazio_corte_entradas_corte_tempo_sem_evidencia`: monte `Achados` para cada caso.

E a bancada (seção 2) passa a mostrar `extracoes` e `ampliou_por`.

### 4.5 Critério de pronto da etapa 2

A régua foi fixada antes da medição. Não a mude depois de ver o número.

| Medida | Base (seção 2) | Exigido |
|---|---|---|
| Extrações no caso B (3 consultas) | 16 × 3 = 48 | `feitas` ≤ 16 e `reaproveitadas` ≥ 50% das leituras |
| Latência p50 no caso B | medida | queda de pelo menos 30% |
| Latência p95 nos casos A–D | medida | não sobe mais que 10% |
| Acerto A, B e D | medido | igual ou melhor |
| Falso positivo no caso C | 0 | 0 |
| Suítes | `$S/base-testes.txt` | nenhuma falha nova |

Se algum critério falhar, **não publique**. Relate os números (seção 9).

---

## 5. E2E pelo Neo Desktop

### 5.1 Como injetar e conferir

```sh
TOKEN=$(cat ~/Library/Application\ Support/neo-desktop/input-token)
curl -s -X POST http://127.0.0.1:17873/v1/input -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"text":"<prompt>"}'
# 202 {"sessionId","created"} · 409 = há turno rodando: espere, nunca force
# para o 2º turno da mesma conversa: {"text":"…","sessionId":"<id>"}
```

- **Antes de injetar:** confira no fim de `~/Library/Logs/com.neo.desktop/Neo Desktop.log` que não há turno rodando. A injeção troca a conversa da tela do Daniel.
- **A resposta do Neo** está em `~/Library/Application Support/neo-desktop/conversation-history.json`.
- **O diário do turno** fica só no container:
  `ssh contabo-neo 'docker exec neo-core cat /app/logs/session-<sessionId>.md'`. Procure as linhas "Resultado de buscar_arquivos (desktop)" (seção 3.2, item 2) e confira que não há `find`, `mdfind` nem `run_command` de busca.
- **Dados de teste:** crie uma pasta `~/Documents/neo-e2e-f2c/` com arquivos sintéticos e apague-a no fim. Os prompts mencionam essa pasta, para não depender do resto do disco.

### 5.2 E2E da etapa 1

Prepare em `~/Documents/neo-e2e-f2c/`: um PDF `guia-reembolso-viagem.pdf` com o texto "reembolso de despesas de viagem"; um PDF sem relação; e 25 arquivos `.txt` com "boleto" no nome (`boleto-01.txt` … `boleto-25.txt`).

| # | Prompt | Esperado no diário e na resposta |
|---|---|---|
| E1 | "acha o guia de reembolso de viagem em PDF na pasta neo-e2e-f2c dos meus Documentos" | 1 `buscar_arquivos`; item com `evidencia`; a resposta traz o caminho; nenhum shell |
| E2 | "procura nos PDFs da pasta neo-e2e-f2c dos meus Documentos a frase 'reembolso de despesas de viagem'" | o item com `trecho` contendo a frase |
| E3 | turno 1: "acha um arquivo sobre reembolso de viagem na pasta neo-e2e-f2c dos meus Documentos"; turno 2, mesma sessão: "é um PDF" | a 2ª busca mantém o assunto e traz `tipo=pdf` |
| E4 | "lista todos os arquivos com boleto no nome na pasta neo-e2e-f2c dos meus Documentos" | a resposta bate com `lista_inteira` do diário: com o limite padrão (20 de 25), diz que não são todos; se o cérebro pedir limite maior e vierem os 25, pode dizer que são todos |

**Se o E3 falhar**, isto é, se a 2ª busca perder o assunto, **não implemente conserto**. A decisão de como guardar os filtros entre turnos é do Daniel. Registre no Zion (`failure_report`, domínio `neo`), com o `sessionId` e o que o cérebro recebeu no 2º turno, e siga com o resto.

### 5.3 E2E da etapa 2

Na mesma pasta, acrescente 10 documentos `.docx` sintéticos sem relação e um alvo `.docx` com "ressarcimento de viagem" e sem "reembolso".

| # | Prompt | Esperado |
|---|---|---|
| E5 | "acha na pasta neo-e2e-f2c dos meus Documentos o documento que fala do dinheiro que gastei quando trabalhei em outra cidade" | `modo=significado`; `consultas_executadas` 2 ou 3; `extracoes.reaproveitadas` > 0 quando houver 3 consultas; acha o alvo |
| E6 | E2 repetido | o trecho vem, e o `motor` não contém `spotlight` |

Ao fim de todos os E2E, apague `~/Documents/neo-e2e-f2c/`. As conversas de teste ficam no histórico; liste os `sessionId` no relatório.

---

## 6. Publicação (cópia → repo)

Uma vez por etapa:

1. Para cada arquivo que você mudou, faça `cmp $S/base/<arq> $REPO/<arq>`. Se o repo mudou desde a cópia, faça merge de 3 vias (`git merge-file`) em vez de copiar por cima, e confira o resultado.
2. **Desktop primeiro.** Copie os `.rs`. O `tauri dev` recompila e reinicia o app sozinho. Confira no log do desktop que o app voltou.
3. **Core depois.** Antes, veja no `app.log` da VPS que não há turno rodando: `ssh contabo-neo 'docker exec neo-core tail -40 /app/logs/app.log'`. Copie todos os `.py` num único comando `cp`, para o `uvicorn` recarregar uma vez só.
4. Logo depois:
   - `cd $REPO/neo-core && ./.venv/bin/python -c "import modules.desktop.ai_service, modules.desktop.tools"`;
   - `ssh contabo-neo 'docker exec -w /app neo-core python -c "import modules.desktop.ai_service"'`;
   - e a suíte Python inteira no repo.
   - Se o import falhar, reverta na hora copiando de `$S/base`.
5. O core tolera desktop antigo: sem `lista_inteira`, a nota não muda. Por isso a ordem desktop → core é segura.

---

## 7. Commits

Um commit por etapa, só com os arquivos dela, na branch atual (`playlist-ext`). **Sem push.** Mensagem em português, no estilo do `git log` recente:
- etapa 1: `feat: busca local diz evidência e cobertura em código (F2c etapa 1)`;
- etapa 2: `feat: extração compartilhada e motivo da ampliação na busca local (F2c etapa 2)`.

Os testes novos e `bancada.rs` entram no commit da etapa correspondente. O corpus não entra, porque é gerado em pasta temporária.

---

## 8. Fechamento da documentação

- Em [terminal-e-busca-local-plan.md](terminal-e-busca-local-plan.md), na F2c, acrescente ao fim de cada etapa um bloco **"Em prod desde …"**, no mesmo formato da F2a, com:
  - os números da bancada, base × depois;
  - os testes (aprovados, ignorados, falhas da base);
  - os `sessionId` dos E2E e o resultado de cada um;
  - o que falhou ou ficou de fora.
- Em [busca-local-bancadas.md](busca-local-bancadas.md), uma seção "F2c etapa 2 (data)" com a tabela da seção 4.5 preenchida.
- Esses dois `.md` entram num terceiro commit: `docs: resultado da F2c etapas 1 e 2`.
- **Zion** (domínio `neo`):
  - `plan_save` do `terminal-e-busca-local-plan.md` (o plano `pln_20261207_e7se` está marcado como fonte alterada);
  - `plan_phase_update` da F2c, se a fase existir, com os commits e os `sessionId` como evidência;
  - `session_checkpoint` ao terminar.

---

## 9. Quando parar e perguntar ao Daniel

Pare, relate o que mediu e espere, se:
- a suíte tiver falha nova que você não consegue explicar pela mudança;
- um critério da seção 4.5 falhar;
- a mudança exigir tocar em arquivo fora da lista da seção 10;
- precisar de dependência nova, de constante no `neo.toml`, ou de mudar o prazo (`PRAZO_BUSCA`) ou o teto de entradas (`MAX_ENTRADAS`);
- houver turno rodando na hora de publicar e ele não terminar em 10 minutos;
- o E3 falhar (seção 5.2), o que já leva a registro no Zion, não a conserto.

No relatório final ao Daniel: o que mudou, por arquivo; a tabela da seção 4.5; os `sessionId` dos E2E com esperado × obtido; os commits; e o que **não** foi medido.

## 10. Arquivos desta tarefa

| Arquivo | Etapa |
|---|---|
| `neo-desktop-tauri/src-tauri/src/services/busca_arquivos.rs` | 1, 2 |
| `neo-desktop-tauri/src-tauri/src/services/busca_arquivos/significado.rs` | 2 |
| `neo-desktop-tauri/src-tauri/src/services/busca_arquivos/documentos.rs` | 2 |
| `neo-desktop-tauri/src-tauri/src/services/busca_arquivos/spotlight.rs` | 2 |
| `neo-desktop-tauri/src-tauri/src/services/busca_arquivos/bancada.rs` (novo) | bancada |
| `neo-core/modules/desktop/ai_service.py` | 1 |
| `neo-core/modules/desktop/tools.py` | 1 |
| `neo-core/tests/files/test_local_file_tools.py` | 1 |
| `neo-core/tests/cobertura/test_livro_e_trava.py` | 1 |
| `neo-core/docs/terminal-e-busca-local-plan.md`, `neo-core/docs/busca-local-bancadas.md` | fechamento |

`kensaku.rs` fica como está. Pode ser preciso ajustar a assinatura de uma chamada dentro dele, por causa do campo novo da `Busca`. Fora isso, não o altere.
