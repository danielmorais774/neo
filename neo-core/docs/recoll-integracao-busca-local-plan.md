# Integração do Recoll na busca local do Neo

Meta de 10/12/2026 para o Neo Desktop no macOS. Usar Recoll e Kensaku como motores de busca de conteúdo nas pastas indexadas. A entrega do meio-dia exige uma consulta pelo Desktop real que mostre os dois motores trabalhando em paralelo e um resultado com evidência fornecida pelo Recoll.

## Estado em 10/12, 11:35

A, B e C executadas; a entrega do meio-dia foi cumprida. Sem commit.

- **A.** Recoll 1.45.0 em `/Applications` (sha256 do DMG conferido com o publicado). O `pdftotext` do bundle é só x86_64 e falha sem Rosetta; o `recollhelperpath` aponta para o poppler do Homebrew, que o filtro acha antes do bundle. O índice tem 7128 documentos, 0 erros de PDF; os 392 erros restantes são imagens e áudio sem helper. Consulta em ~20 ms. O LaunchAgent `com.neo.recollindex` rodou com exit 0 e indexou um arquivo-sonda de Downloads, então o acesso às pastas sob o launchd está liberado. `~/.neo/kensaku/env.sh` passou a exportar as duas raízes; o original ficou em `env.sh.bak-20261210`.
- **Tokenização (A3).** O Recoll indexa `2.537,42` como um termo só: a frase `"2 537 42"` não acha nada. Na consulta, `.` e `,` ficam quando estão entre dois dígitos (`recoll::termos`); todo o resto que não é letra ou dígito vira espaço, e tudo vai em minúsculas, para que `OR` não vire operador.
- **B.** `busca_arquivos/recoll.rs` (novo); orquestração em `buscar_com_indices` (`busca_arquivos.rs`). Os índices devolvem candidatos sem trecho, e a etapa principal decide:
  - reaproveita o trecho de outro índice;
  - ou confere o arquivo (B2, ligada por padrão; `NEO_BUSCA_VERIFICACAO=0` desliga), até 4 caminhos por pedido;
  - ou descarta com o corte `candidatos_pendentes`.

  A B2 roda assim que os índices respondem, em paralelo com a varredura. Cada item traz `origem` (motor do trecho aceito), e o resultado traz `tentativas` (motor, início, duração, desfecho), que vão para o diário do Core. Teto ou falha de um índice não deixam o resultado parcial quando outro índice cobriu o escopo sem corte. Testes: 31 da busca (8 rodadas seguidas verdes) e 255 do crate. Ver a versão sequencial falhar no teste de simultaneidade confirmou que o teste prova o paralelismo.
- **C2 (sessões no diário do Core).**

| Caso | Sessão | Desfecho |
|---|---|---|
| Ambos ativos, valor em PDF de Downloads | `80818618` | ok. Kensaku e Recoll começaram em 3 e 5 ms. Os 4 PDFs vêm com trecho `origem: recoll`. O `teto_kensaku` deixou o resultado parcial; corrigido depois. |
| Kensaku indisponível, B2 desligada | `b2cee523` | ok. `motor: recoll`, Kensaku `indisponivel` só na tentativa dele, sem corte e `parcial: false`. |
| Sem índice | `49b1f54c` | ok. "Busca nova no disco" virou `sem_indice=true`; só a varredura rodou. |
| Sem pasta (raízes indexadas + resto) | `349c00ce` | ok. Achados das duas raízes; cortes `tempo` e `teto_kensaku` preservados. A B2 começou em 131 ms, durante a varredura. |

- **Reversão (C3).** Para tirar o Recoll das consultas, reinicie o Desktop sem `source ~/.neo/recoll/env.sh`. Para desligar só a B2, use `NEO_BUSCA_VERIFICACAO=0`. Para parar a reindexação: `launchctl bootout gui/$(id -u)/com.neo.recollindex`.
- **Como subir o Desktop:** `cd neo-desktop-tauri && source ~/.neo/kensaku/env.sh && source ~/.neo/recoll/env.sh && npm run start`. Log em `~/.neo/desktop-dev.log`.

## Ordem de consulta

| Pedido | Comportamento |
|---|---|
| Conteúdo ou significado em pasta coberta pelos dois índices | Disparar Recoll e Kensaku juntos. Reunir os resultados válidos por caminho e preservar o melhor trecho e a origem da evidência. |
| Pedido sem pasta ou com cobertura parcial | Consultar cada índice nas raízes abrangidas e varrer em paralelo o escopo descoberto. Preservar os cortes de cada área que ficou pendente. |
| Um índice indisponível | Aproveitar o outro e registrar qual falhou. Se faltar evidência ou cobertura, recorrer à varredura e, se necessário, ao Spotlight no tempo restante. |
| Busca só por nome ou fora das raízes | Manter o fluxo atual. |
| `sem_indice=true` | Executar só a varredura. |

O prazo total continua em 6 s. As consultas aos índices consomem a etapa principal. O último 1,4 s continua reservado ao Spotlight quando aplicável. B2 é opcional e pode confirmar um candidato já localizado enquanto o outro índice trabalha. O Desktop deve conseguir entregar um resultado com trecho do Recoll mesmo com B2 desligada.

## Trilha A. Instalação e índice (10:50–11:20)

Executada no Mac, em paralelo com a trilha B.

**A1. Binário.** Baixar o DMG 1.45.0 em [recoll.org/pages/recoll-macos.html](https://recoll.org/pages/recoll-macos.html) e copiar `recoll.app` para `/Applications`. O DMG não é assinado, então no Apple Silicon:

```sh
xattr -rd com.apple.quarantine /Applications/recoll.app
codesign -s - -f --deep /Applications/recoll.app
brew install poppler   # pdftotext, usado pelo handler de PDF
```

Conferir se existe `Contents/MacOS/recollq`. Se não existir, a CLI é `recoll -t`. Os binários chamados direto precisam de `RECOLL_DATADIR=/Applications/recoll.app/Contents/Resources`. Rodar `recollindex -l` e confirmar que `portuguese` está na lista.

**A2. Configuração dedicada em `~/.neo/recoll/`.**

```ini
# ~/.neo/recoll/recoll.conf
topdirs = ~/Documents/analise ~/Downloads
indexstemminglanguages = portuguese english
recollhelperpath = /opt/homebrew/bin:/usr/bin
nonumbers = 0
followLinks = 0
```

`maxtermlength` fica no padrão (40). A chave de acesso de 44 dígitos não entra no índice, e com isso some o falso positivo por dígitos dentro da chave. Uma busca pela própria chave cai na varredura.

```sh
# ~/.neo/recoll/env.sh — carregar junto com ~/.neo/kensaku/env.sh antes do `tauri dev`
export NEO_RECOLL_CLI="/Applications/recoll.app/Contents/MacOS/recollq"   # ou .../recoll
export NEO_RECOLL_DATADIR="/Applications/recoll.app/Contents/Resources"
export NEO_RECOLL_CONFIG_DIR="$HOME/.neo/recoll"
export NEO_RECOLL_PASTAS="$HOME/Documents/analise:$HOME/Downloads"
```

Corrigir também `~/.neo/kensaku/env.sh`: ele exporta só `Documents/analise`, mas o índice do Kensaku tem as duas raízes. Com o arquivo como está, um reinício do Desktop desliga o Kensaku em silêncio, porque `indice_nas_raizes` exige igualdade.

**A3. Primeiro índice e validação na mão.** Somando as duas raízes: cerca de 1,2 mil arquivos, 147 PDFs e 2,8 GB.

```sh
RECOLL_DATADIR=… recollindex -c ~/.neo/recoll
RECOLL_DATADIR=… recollq -c ~/.neo/recoll -F '' -N -n 0-3 'nota fiscal'      # nomes reais dos campos
RECOLL_DATADIR=… recollq -c ~/.neo/recoll -F 'url ipath fmtime fbytes abstract' -n 0-20 '<consulta de teste>'
```

Conferir:
- os nomes dos campos de `-F` e as linhas de cabeçalho da saída;
- que a consulta do caso devolve o PDF certo;
- como o valor com separador de milhar é tokenizado: buscar `"3 250 40"` (frase) e o valor escrito do jeito do documento;
- a latência da consulta, com meta de 300 ms ou menos;
- a contagem de documentos por raiz (`-P`, ou uma consulta ampla com `-E`).

**A4. Atualização do índice.** O macOS não tem monitor em tempo real documentado, então o índice é atualizado por agendamento: um LaunchAgent `~/Library/LaunchAgents/com.neo.recollindex.plist` com `StartInterval` de 600 s, que roda `recollindex -c ~/.neo/recoll` com `RECOLL_DATADIR` e `PATH=/opt/homebrew/bin:/usr/bin:/bin`. Arquivos mais novos que o último ciclo continuam cobertos pela varredura.

Depois do primeiro ciclo, rodar a contagem por raiz de novo. Se `Downloads` ou `Documents` zerar, o macOS negou acesso ao `recollindex` sob o launchd. Nesse caso, o Daniel libera o binário em Ajustes do Sistema › Privacidade › Acesso Total ao Disco.

## Trilha B. Código no Desktop (10:50–11:30)

Trabalhar em cópia no scratchpad: o `tauri dev` recompila a cada vez que se salva no repo. `cargo test` roda na cópia, e a cópia vai para o repo só em C1.

**B1. `busca_arquivos/recoll.rs`**, no molde do `kensaku.rs`.
- `Local::para_escopo(&Escopo)`:
  - lê `NEO_RECOLL_CLI`, `NEO_RECOLL_DATADIR`, `NEO_RECOLL_CONFIG_DIR` e `NEO_RECOLL_PASTAS` (absolutos e canonizados);
  - confere que `topdirs` do `recoll.conf` (com `~` expandido) é igual às raízes configuradas;
  - reaproveita `escopos_indexados` para descobrir as pastas e `cobre_escopo`.
- A consulta usa a linguagem do Recoll, com E implícito entre os termos:
  - termos de `significado::consulta_literal(conteudo)`, que só deixa letras e dígitos, o que impede injeção na linguagem de consulta;
  - no modo literal, os termos vão como frase entre aspas; no modo significado, como termos soltos;
  - o escopo vai em `dir:"<pasta>"`, uma chamada por pasta como no Kensaku; uma pasta com `"` é recusada.
  - Nome, tipo e data são reaplicados no disco por `busca.item(path, false)`, como no Kensaku.
- `Command`:
  - `-c <config> -n 0-<limite> -F 'url ipath fmtime fbytes abstract' <consulta>`, com `-t` antes dessas opções quando o executável for `recoll`. Usar `env_clear()` mais `RECOLL_DATADIR` e `HOME`;
  - `kill_on_drop`, saída limitada a 512 KiB e prazo de `min(deadline, agora + 1,4 s)`.
- Leitura da saída:
  - o Recoll 1.45.0 escreve um espaço depois de cada campo. Remover exatamente o delimitador final e dividir em espaços preservando campos vazios;
  - só vale a linha com exatamente 5 campos que decodificam em base64 e cuja `url` começa com `file://`;
  - linhas de cabeçalho e linhas inválidas são ignoradas;
  - `ipath` não vazio (anexo ou item dentro de arquivo compactado) é descartado nesta versão.
- O caminho é revalidado: precisa estar dentro de `pasta` antes e depois de `busca.item`. Se `fbytes` e `fmtime` batem com o disco, o trecho vem de `documentos::procurar(abstract, …)`; se não batem, o abstract é ignorado.
- O resultado distingue três casos: indisponível (`None` mais o corte `indice_recoll_indisponivel`), consulta sem resultados (`Some` vazio) e `teto_recoll`.

**B2. Verificação auxiliar de candidato sem trecho (opcional).** Os índices descobrem os caminhos. Quando um deles devolver um candidato sem trecho aproveitável, o Desktop pode usar `documentos::extrair` e `procurar` naquele arquivo, enquanto as demais consultas prosseguem. Reaproveitar o trecho válido do outro índice quando disponível. Limitar a quatro caminhos únicos por pedido somando motores, raízes e variantes. Registrar extração malsucedida e candidatos pendentes por teto ou prazo. O problema `fai_20261210_zxad` tem teste próprio.

**B3. Orquestração no Desktop.**

- Na etapa principal de `busca_arquivos.rs`, iniciar os adaptadores elegíveis com o mesmo prazo absoluto, antes de aguardar qualquer resposta. Retirar o retorno antecipado do Kensaku nesse caminho. Um erro, resultado vazio ou timeout de um adaptador preserva os resultados válidos do outro.
- Para consultas por significado, usar essa mesma etapa por variante. Manter a decisão de último recurso depois de reunir a evidência das variantes, respeitando o prazo único do pedido.
- Deduplicar por caminho canônico. Guardar o trecho confirmado e sua origem mesmo quando o resultado sem trecho chegar primeiro. Registrar no diário início, duração e desfecho de cada motor consultado e a origem do trecho aceito. Isso permite demonstrar a simultaneidade e a contribuição do Recoll.
- Se faltar evidência, aplicar o complemento em disco dentro do prazo principal. Preservar no resultado os cortes de tempo, teto ou cobertura quando houver raízes ou candidatos pendentes. Spotlight segue como último recurso.

**B4. Testes** (`cargo test` na cópia):
- leitura da saída: cabeçalho, base64, campo vazio, `ipath`, `url` sem `file://`, caminho com acento;
- `topdirs` diferente das raízes, que desliga o Recoll;
- binário ausente;
- timeout, com um script `sleep` no lugar da CLI;
- candidato fora do escopo;
- duas CLIs de teste sinalizam início antes de qualquer uma receber a liberação para responder. Repetir com um motor lento ou indisponível e conferir o resultado do outro;
- mesmo caminho nos dois índices, apenas um trecho válido, em ambas as ordens de chegada;
- filtros combinados de nome, conteúdo e tipo e escopo parcialmente coberto;
- resultado do Recoll com B2 desligada e respeito ao limite de quatro verificações quando ligada;
- `sem_indice`, que não chama nenhum índice;
- um teste `#[ignore]` contra o índice real com `NEO_RECOLL_*`.

## Trilha C. Ligar e validar (11:30–12:00)

**C1.** Conferir e aplicar o diff testado no Desktop, incluindo o fluxo por significado e o registro das tentativas. Carregar as configurações dos dois índices e reiniciar o `tauri dev`.

**C2. Aceite pelo `/v1/input` do Desktop.** Guardar a identificação das sessões e conferir os eventos no diário do Core.

| Caso | Evidência esperada |
|---|---|
| Ambos ativos, conteúdo conhecido em PDF de Downloads, B2 desligada | O início de cada consulta precede o fim da outra. O PDF aparece uma vez e o diário identifica um trecho válido vindo do Recoll. |
| Mesmo PDF com Kensaku indisponível e B2 desligada | O Recoll fornece o caminho e o trecho. O diário registra separadamente a falha do Kensaku. |
| Pedido explícito sem índice | Só a varredura executa. |
| Pedido abrangendo uma raiz indexada e outra descoberta | O resultado inclui achados de ambas ou registra a parte que ficou pendente. |

**C3. Reversão.** Para retirar o Recoll das consultas, remover sua configuração do launcher e reiniciar o Desktop. Reverter a mudança de B2 separadamente se ela causar regressão. Para interromper a atualização do índice, descarregar o LaunchAgent.

## Pontos de corte

- **Recoll indisponível no arm64 ou paralelismo sem teste verde.** Registrar a integração como pendente e corrigir o bloqueio. A entrega continua condicionada ao aceite do Recoll no Desktop.
- **B2 atrasada.** Prosseguir com os dois índices e validar o trecho nativo do Recoll.
- **LaunchAgent sem acesso às pastas.** Usar o índice manual de A3 para o aceite e registrar a atualização automática como pendente.

## Depois do meio-dia (mesmo dia)

1. **Pistas preservadas.** Hoje o significado se perde em dois lugares: `_preparar_busca_por_significado` (`neo-core/modules/desktop/ai_service.py`) e `significado::consultas` (`significado.rs`). Os dois descartam o `significado` quando há `conteudo`. A correção muda o contrato do `Pedido` para aceitar os dois, sob uma nova capacidade anunciada pelo Desktop.
2. **Valor tipado.** Campo `valor` em `buscar_arquivos`. O cérebro preenche; o código gera as grafias (`3250,40`, `3.250,40`, `R$ 3.250,40`) e confere o valor como número inteiro, não como pedaço de outro número. Valor sem centavos é conferido só na verificação local, com um padrão de centavos.
3. **Evidência por pista.** Campo aditivo `evidencias: [{pista, trecho}]`, porque valor e tomador ficam em blocos diferentes da NFS-e. O `trecho` atual continua para clientes antigos.
4. **Retomada.** A guarda de busca repetida do Core devolve as pistas ainda não usadas em vez de deixar o turno terminar, e o passo `busca_no_disco` guarda as pistas já tentadas.
5. **Diário.** Ampliar o registro de B3 com contagens de candidatos e verificações por tentativa (`fai_20261210_79zv`).
6. **Saúde do índice.** O adaptador lê a idade do índice e a contagem por raiz e marca `indice_recoll_desatualizado` quando o último ciclo passar de 30 min.

Falhas relacionadas no Zion: `fai_20261210_zxad` (validar com B2), `fai_20261210_wcka` e `fai_20261210_hkby` (fecham com os itens 1–4).

### Implementação da fase D

- **D1.** O Desktop anuncia `buscar_arquivos_pistas`. A busca aceita texto literal, significado e valor no mesmo pedido. A consulta do índice usa as pistas de assunto para descobrir candidatos e a conferência aplica o texto literal e o valor ao mesmo documento. Clientes anteriores continuam usando o contrato que anunciam.
- **D2.** Valores com centavos explícitos exigem igualdade de centavos. Valores sem centavos no pedido, como `2537`, exigem uma quantia decimal com a mesma parte inteira e são confirmados no arquivo local. A preparação retira das variantes uma quantia que já consta em `valor` e trata siglas fiscais eletrônicas com e sem hífen como grafias do mesmo termo.
- **D3.** Os resultados combinados incluem `evidencias` por pista e preservam `trecho` e `origem`. Um trecho pode confirmar o valor e outro, em um bloco separado, confirmar o tomador.
- **D4.** O Desktop devolve `pistas_tentadas` e reparte prazo e orçamento de conferência entre as variantes. O Core registra as pistas no passo `busca_no_disco` e, ao receber uma busca repetida, consulta as que ficaram pendentes no mesmo escopo. Pedidos explícitos de localização no Mac começam pela busca do turno antes de usar achados de conversas anteriores.
- **D5.** O diário do Core registra por tentativa o motor, início, duração, desfecho, candidatos, verificações, trechos e cortes. O evento também discrimina a origem dos trechos entregues.
- **D6.** O Recoll informa a idade de `idxstatus.txt`, a contagem total e a contagem por raiz. O limite padrão de 30 minutos é configurável em `[busca_arquivos].idade_indice_max_segundos`. Acima dele, a tentativa registra `indice_recoll_desatualizado` e o índice deixa de contar como cobertura integral.

### Aceite da fase D em 10/12/2026

Em uma medição, Recoll e Kensaku iniciaram em 4 e 3 ms, respectivamente. O Recoll descobriu os candidatos e a extração local confirmou os trechos. O diário tem as contagens por tentativa e a saúde do índice. O teste de saúde também cobre o marcador de índice vencido.

O Desktop passou em 258 testes, com 25 ignorados. O recorte do Core passou em 84 testes e teve uma falha de resposta vazia reproduzida com o laço cognitivo do `HEAD` anterior à fase. As alterações seguem sem commit.
