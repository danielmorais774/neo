# Oficina · U4 · Permissões efetivas

## Bancada no Desktop

Com acesso total habilitado para o Claude da bancada, o botão **Leitura** abriu a confirmação de revogação. Após confirmar, **Leitura** ficou ativo e o acesso total ficou desligado. O turno seguinte abriu uma sessão restrita e respondeu em `ses_20261219_hy2s`. A ferramenta Write estava indisponível e o arquivo de teste fora do escopo permaneceu ausente.

O Core retornou Leitura para os dois repositórios e a pasta ao vivo disponíveis na sala. As opções de perfil são **Leitura** e **Dev local**, com edição disponível no executor Claude. O Codex recebe a revisão como papel da tarefa.

## Verificações

- A integração rejeita a troca de perfil com o acesso total ativo e confirma que o perfil atualizado abre uma nova sessão.
- O teste do host mantém uma atribuição ativa durante a revogação e confirma o sinal de parada antes do retorno.
