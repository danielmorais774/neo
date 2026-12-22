# 9router no Neo

## Como funciona

O 9router é um gateway: recebe chamadas numa API compatível com OpenAI e
encaminha para as conexões configuradas no seu dashboard. As conexões podem
usar chaves de API ou OAuth, conforme o serviço. Combos permitem escolher uma
sequência de modelos para fallback. A disponibilidade depende das contas,
cotas e modelos conectados; instalar o gateway não fornece acesso aos modelos.

Fluxo: chat do Neo → LLMRouter → OpenAICompatibleProvider → 9router → serviço conectado.

O Neo já oferece o adaptador `openai_compatible`, incluindo respostas em
streaming e chamadas de ferramentas. Não é necessária uma classe própria para
o 9router. A compatibilidade efetiva de tools, visão e raciocínio precisa ser
verificada com o modelo escolhido e com a tradução feita pelo gateway.

## Cadastro pelo neo-panel

1. Iniciar o 9router e conectar pelo menos um serviço no seu dashboard.
2. Em **Configurações → Providers → + 9router**, informar a Base URL acessível
   pelo **neo-core**, incluindo `/v1`. O atalho preenche nome e rótulo
   `9router` e tipo `Compatível com OpenAI`; **Criar** persiste o provider.
3. No card criado, gravar a chave gerada pelo dashboard do 9router. Essa é a
   chave do gateway; as credenciais dos serviços conectados ficam no 9router.
4. Cadastrar os IDs completos dos modelos expostos pela instância, preservando
   os prefixos, ou o nome exato de um combo. Consultar `GET /v1/models` com a
   chave do gateway para obter o catálogo da instância; o painel do Neo não
   importa essa lista automaticamente. Não copiar modelos de exemplos antigos.
5. Marcar os modelos desejados **no seletor**, definir o modelo padrão e usar o
   teste de conexão do card.
6. Selecionar provider e modelo numa conversa nova. Para alterar o cérebro ou
   outros papéis, usar a aba **Modelos**, conforme as capacidades necessárias.

A API usada é `POST /api/v1/llm/providers`, com
`{"name":"9router","label":"9router","adapter":"openai_compatible","base_url":"<URL acessível ao core>/v1"}`.
Chave: `PUT /api/v1/llm/providers/9router/key`; modelos:
`POST /api/v1/llm/providers/9router/models`. O fluxo existente salva no
Postgres, cifra a chave com `NEO_CRED_KEY` e recarrega o router após gravações.

## Endereço de rede

| Localização | Base URL vista pelo core |
| --- | --- |
| Core e gateway no mesmo host, fora de containers | `http://127.0.0.1:20128/v1` |
| Ambos na mesma rede Docker, gateway chamado `9router` | `http://9router:20128/v1` |
| Core no Docker Desktop e gateway no Mac | `http://host.docker.internal:20128/v1` |
| Core na VPS e gateway no Mac ou outro host | Endereço privado/VPN alcançável pela VPS, porta `20128`, caminho `/v1` |

Os endereços são exemplos condicionais, não um cadastro já aplicado. O gateway
deve escutar na interface usada pelo core. `localhost` num container aponta
para o próprio container; na VPS, aponta para a VPS. Um túnel que permite abrir
o painel no Mac não estabelece automaticamente o caminho inverso VPS → Mac.

## Validação e estado

Nesta investigação, as portas locais `8000` (core) e `20128` (9router) não
responderam; o daemon Docker local também não estava disponível. Não foi
possível gravar no catálogo real nem executar uma inferência pelo gateway.
O atalho é preparação do formulário: não instala o 9router nem cria um
provider sem que o formulário seja enviado.

Depois do teste de conexão, selecionar o modelo no chat e enviar:

```text
Responda apenas: conexão 9router funcionando.
```

Esperado: resposta pelo modelo selecionado sem erro de autenticação ou rede.
Este teste cobre texto e entrega no chat; ferramentas e visão exigem testes
separados. Guardar o ID da sessão para conferir o provider/modelo no diário.

## Referências consultadas

- [Repositório e instalação](https://github.com/decolua/9router)
- [API de modelos da implementação](https://github.com/decolua/9router/blob/master/src/app/api/v1/models/route.js)
- [Guia de conexão e combos](https://github.com/decolua/9router/blob/master/gitbook/content/en/getting-started/quick-start.md)

As listas de modelos e cotas nos guias variam e podem divergir entre documentos;
para cadastrar modelos, prevalece o catálogo da instância configurada.
