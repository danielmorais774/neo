# Clareza dos avisos de retorno

Ajuste de 28/11/2026 em `core/attention/composer.py`.

- Aplicativo observado: lembrete curto, sem duração de uso e sem pergunta de retomada.
- Uma conversa identificada como `last_driven`: a pergunta cita seu título explicitamente.
- Conversas rodando ou terminadas: informa o estado, sem pergunta genérica para continuar.
- Duas conversas anteriores: não escolhe arbitrariamente uma para retomar.
- Retorno de rotina: mantém sua pergunta específica, sem adicionar outra.

O prompt proíbe inferir pendências, resultados ou preservação do estado a partir do título.
O código limita as perguntas pelos fatos disponíveis e exige que a pergunta de retomada termine
com o texto explícito fornecido pelo código. Se o redator descumprir, usa o template.
Isso não valida semanticamente todas as afirmações livres do redator.

Validação local: testes de atenção, atividade e redação, com modelo simulado e sem rede.
Validação manual após publicar: sair e retornar tendo usado apenas um aplicativo; conferir que
não aparece pergunta de retomada. Repetir tendo uma conversa anterior identificada; a pergunta
deve citar seu título. Não simular fatos na conversa do usuário para provocar o aviso.

Prompt de conferência manual, após o aviso: “Qual conversa você está sugerindo retomar?”
O próprio aviso já deve ter identificado a conversa sem exigir essa pergunta.
