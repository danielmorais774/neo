# Oficina · U1 · Repositórios na conversa

## Bancada no Desktop

Dois repositórios descartáveis foram vinculados à sala de teste. O compositor mostrou os SHAs, enviou a seleção ao Mac e a atividade registrou as duas bases. O Claude leu `app/README.md` e `biblioteca/README.md` e retornou os marcadores esperados. O guard recusou a leitura do terceiro checkout fora da seleção. O perfil Claude restrito também desativa Bash e PowerShell no painel.

| Repositórios | Arquivos exportados | Bytes de conteúdo | Do envio à entrega |
| --- | ---: | ---: | ---: |
| app | 1 | 19 | 7,140 s |
| app e biblioteca | 2 | 38 | 9,945 s |

A bancada mediu entregas em dois turnos com pedidos diferentes. O tempo inclui a fila e o ACP.

- Dois repositórios: Zion `ses_20261219_r9xr`, turno `be0f2cff-867f-4b29-8785-96288b736790`.
- Um repositório: Zion `ses_20261219_prk2`, turno `2541d5f1-c070-435a-a910-95418cc522e7`.
- O primeiro envio recebeu erro ACP na bancada com `HOME` isolado. A repetição usou o ambiente de execução local para o adaptador, mantendo a conta, o banco e o checkout do aplicativo na bancada.
- O apoio a múltiplos repositórios fica indisponível para Codex enquanto seu perfil de painel não aplicar uma fronteira de leitura por seleção.

## Verificação automatizada

O teste HTTP cobre dois SHAs fixados, ordem indiferente dos IDs e nova sessão quando a composição muda. O host exporta os commits sob os aliases, ignora mudanças fora do commit e omite `.env.example`. A compatibilidade com o envio legado foi exercitada no Postgres descartável.
