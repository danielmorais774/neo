---
name: analise-csv
description: >
  Tabela CSV/TSV/XLSX: perfil (colunas, janela e fuso das datas) e soma, contagem
  ou média por período ou categoria, lendo o arquivo inteiro. Use para 'quanto por
  hora/dia/mês'.
instead: 'ler o começo do arquivo não soma; o script lê tudo.'
keywords: [csv, tsv, xlsx, planilha, dataframe]
kind: scripted
register: oficina
enabled: true
version: 2
---

# Tabela: perfil e contas

## Quando usar
- Uma tabela (CSV, TSV ou planilha .xlsx) no seu /workspace, num anexo dele ou numa
  URL, e ele quer entender o que tem nela ou uma conta sobre ela: total, por hora,
  por dia, por mês, por modelo, por categoria, média, maior, menor.
- Anexo de tabela: o `file_stage` já devolve o PERFIL (é o passo 1 pronto).

## Como fazer
1. **Perfil** (se o `file_stage` ainda não trouxe):

```bash
python3 /skills/analise-csv/scripts/tabela.py perfil <arquivo-ou-url> --fuso America/Fortaleza
```

   Mostra cada coluna (tipo, preenchimento, mín/máx/soma ou valores mais comuns), o
   fuso da coluna de data com a prova e a janela no horário dele.

2. **A conta** — uma chamada, o arquivo inteiro, memória constante:

```bash
python3 /skills/analise-csv/scripts/tabela.py agrupar <arquivo> \
  --por <coluna_de_data>:hora --soma <coluna> --fuso America/Fortaleza
```

   - `--por COLUNA_DE_DATA:periodo` com `hora`, `dia`, `semana`, `mes`, `ano`: o grupo
     é o instante com a data ("27/11/2026 22h"). `hora_do_dia` e `dia_da_semana`
     SOMAM todos os dias na mesma hora: use só quando o pedido for esse.
   - `--por COLUNA` agrupa por categoria (os maiores primeiro). Repita `--por` para
     combinar numa tabela só (`--por created_at:dia --por model`).
   - `--tambem-por COLUNA[:periodo]` dá OUTRA tabela na mesma leitura, com o mesmo filtro
     e as mesmas medidas. Repita para várias quebras: por hora, por provedor, por app
     numa chamada. Não volte ao pandas para ter mais de uma quebra.
   - `--soma`, `--media`, `--min`, `--max` (repita para várias colunas); o número de
     linhas de cada grupo sai sempre.
   - `--filtro COL=VALOR`, `COL!=VALOR`, `COL~TRECHO`.
   - `--fuso-origem UTC|-03:00|local` só quando o arquivo não provar o fuso (o perfil diz).
   - `--json` para usar o resultado em outro script; `--aba` para outra aba da planilha.

3. **Responda** com o que a saída diz, sem reescrever a conta:
   - os grupos COM a data, na ordem do tempo;
   - a janela dos dados ("de 27/11 22:20 até 28/11 06:01"). Fora dela o arquivo não
     tem dado: não diga que o resto do dia foi zero;
   - o fuso usado e de onde ele veio. Sem prova no arquivo, diga qual você assumiu.

## Regras
- Não agrupe pela hora do relógio (`dt.hour`) para responder "por hora": isso soma
  dias diferentes. O `agrupar` já faz certo.
- Não leia as linhas da tabela no contexto (`file_read` em fatias) para fazer conta.
- Não rode pandas lendo o arquivo inteiro a cada pergunta: o sandbox tem 1 GB.
  Para outra conta, rode outro `agrupar`; para um recorte ("só da minimax"), `--filtro`.
- Erro de coluna: a mensagem lista as colunas que existem. Use o nome exato.
- Se a tabela estiver na MÁQUINA DELE (não no /workspace, num anexo ou numa URL),
  traga com `request_user_file(stage=true)` antes.
