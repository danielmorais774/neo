# Oficina · U3 · Pastas ao vivo

## Bancada no Desktop

A pasta foi vinculada pelo seletor do macOS com Claude como leitor. O bot listou a pasta e leu `contrato.md` no MCP. Após salvar v2 no Mac, **Reler** acrescentou um recibo para a versão atual na atividade do mesmo turno.

| Versão | SHA-256 na atividade |
| --- | --- |
| v1 | `365042c5d50b` |
| v2 | `9c13bbc10ced` |

O Desktop mostrou 6 s de execução do primeiro turno. As duas versões ficaram registradas no turno `3150a89f-325f-47ab-b0d1-ac6b37e1ca0f`.

## Verificações

- A integração do Core exercita dois bots autorizados, a nova versão do arquivo, a revogação individual e a resposta quando o Mac fica offline. Os recibos gravados contêm caminho relativo, hash e horários.
- O host recusa caminhos fora da pasta, symlinks, hard links, `.env` e arquivos acima do teto. O Claude recebe a pasta somente pelas ferramentas do MCP.
