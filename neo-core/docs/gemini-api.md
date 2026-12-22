# Gemini direto no Neo

No painel, abra **Configurações → Providers → Gemini**, expanda o card,
cole a chave em **Chave de API** e clique em **Gravar**. O provider precisa
estar ligado. Escolha um modelo e use **Testar** para uma chamada mínima real.
A chave é cifrada com `NEO_CRED_KEY`; a API devolve apenas origem e sufixo.
Salvar a chave remonta o router e relê o catálogo, sem reiniciar.

O chat do desktop e do painel recebe a mesma lista de
`GET /api/v1/desktop/model-catalog`. Só aparecem providers ativos com chave e
modelos marcados **no seletor**. Para mudar o modelo de uma função interna,
use **Configurações → Modelos**; escolher no chat não muda todos os slots.

## Catálogo conferido em 29/11/2026

- `gemini-3.8-flash`: padrão do provider direto.
- `gemini-3.5-flash-lite` e `gemini-3.1-flash-lite`: opções econômicas.
- `gemini-4-hydrogen`: uso geral e ferramentas.
- `gemini-4-neon`, `gemini-4-argon`, `gemini-4-carbon`: API paga.

Todos aceitam imagem. A disponibilidade e a cota dependem do projeto Google;
a assinatura Google AI Pro tem benefícios separados da cota da API.

Fontes: [modelos](https://ai.google.dev/gemini-api/docs/models),
[aposentadorias](https://ai.google.dev/gemini-api/docs/deprecations),
[compatibilidade OpenAI](https://ai.google.dev/gemini-api/docs/openai),
[preços](https://ai.google.dev/gemini-api/docs/pricing).

A semente só preenche bancos vazios. A migração `gm2d3e4f5a6b` atualiza bancos
existentes: adiciona os modelos ausentes, tira do seletor os IDs antigos e troca
o padrão de fábrica `gemini-2.0-flash` por `gemini-3.8-flash`. Preserva chaves,
estado do provider e modelos personalizados. IDs antigos permanecem no mapa
para identificar configurações salvas; endpoints aposentados podem recusá-los.
Após migrar com o core já em execução, o catálogo em memória precisa ser relido
(salvar a chave ou um ajuste em Providers faz isso) ou o core precisa recarregar.

Validação local, sem chamadas pagas:

```sh
cd neo-core
.venv/bin/python -m pytest tests/test_gemini_catalog_upgrade.py tests/test_llm_catalog.py tests/test_llm_router_default_model.py -q
```

Teste manual após cadastrar a chave: selecione Gemini no chat e peça
“Responda somente: ok”. Em seguida, peça uma tarefa curta que use uma ferramenta
para validar o ciclo completo com a chave e a cota reais do projeto.
