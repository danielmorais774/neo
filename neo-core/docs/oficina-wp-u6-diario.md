# Oficina U6 — Edição coordenada

## Desktop nativo em bancada

O Neo Desktop de desenvolvimento foi ligado a um Core e Postgres de teste, no Mac. A proposta foi enviada pela sala da Oficina no modo **Claude com revisão do Codex**. No cartão, a aprovação fixou dois repositórios em **Edição** e um em **Leitura**. A tarefa exigia gravar o mesmo contrato em `app` e `biblioteca`. A suíte cadastrada comparou os dois arquivos copiados dos commits entregues e conferiu o marcador da referência em leitura.

| Recurso | Base aprovada | Commit entregue | Merge local |
| --- | --- | --- | --- |
| app (Edição) | `fcec48cecd34` | `19bc9ebe4a9f` | `3a2251cfbe11` |
| biblioteca (Edição) | `2d241ad5ef0e` | `36df2ed912be` | `c2cca6cce8d2` |
| fora (Leitura) | `cadd99eeec24` | — | — |

O cartão registrou 24 s de execução. O Claude escreveu o contrato nos dois worktrees, sessão Zion `ses_20261219_vdm7`. O host registrou a saída 0 da suíte para o par de commits e a referência fixada. O Codex aprovou a composição na sessão `ses_20261219_r9yv`. A referência permaneceu no mesmo SHA e sem o arquivo de contrato.

A primeira confirmação no Desktop integrou `app`. Uma alteração local deliberada bloqueou `biblioteca` e o cartão mostrou **Integração parcial**, com o primeiro SHA de merge. Após retirar o arquivo de teste, **Retentar integração** listou apenas `biblioteca`. O Desktop mostrou **Integração concluída** e os dois recibos. A consulta ao Core confirmou o estado `merged` e os mesmos SHAs, e o Git confirmou os pais dos dois merges. Tarefa da bancada `0f113b68-fa1e-4e69-857a-da407c99f43a`.

## Regressões automatizadas

- Host Rust no Mac: 28 testes. O caso da U6 força falha no segundo worktree, recupera um commit a partir do recibo preparado, corrige apenas o segundo repositório, testa e revisa a composição e repete a integração sem novo merge.
- Core: 100 testes aprovados e 42 pulados pela configuração da bancada. O cenário HTTP no Postgres verifica que avançar só a base secundária exige nova aprovação, que a confirmação cobre os dois SHAs e que recibos parciais e finais persistem.
- TypeScript da interface e build de desenvolvimento do Desktop aprovados. Nenhuma migração nova.
