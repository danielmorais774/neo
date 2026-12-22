---
name: email-watch
description: Regras do vigia de e-mail. Leia para explicar quais caixas são vigiadas e o que acontece com cada mensagem.
keywords: [vigia, email-watch, regra de e-mail]
kind: tool_backed
discovery: keyword
tools: [email_watch_rule_add, email_watch_rule_remove]
enabled: true
version: 1
---

# Vigia de e-mail

Cada seção `[watch][endereço]` configura uma caixa do cofre. Cada linha iniciada por `- ` na seção é uma regra. A mais específica vence. Entre regras igualmente específicas, vale a primeira.

Quando o dono pedir uma mudança pela conversa, use `email_watch_rule_add` ou `email_watch_rule_remove`. Mostre a caixa e a linha no card e aguarde a confirmação.

## [watch][conta5@example.com]
- Avisa sobre emails mais importantes como de propostas ou retornos de vagas de trabalho.
- Avise na ilha da notch sobre pagamentos realizados, boletos emitidos, falhas de pagamento e cobranças que precisam de atualização ou ação. Não classifique esses avisos financeiros como spam apenas por serem automáticos.
- Avise na ilha da notch sobre atualizações do repositório larpcity/larp no GitHub, incluindo releases e pré-releases.
- ignore email que parece spam
- vamos ignorar essas curtidas de minicurrículo
- ignorar premium@academia-mail.com

## [watch][conta6@example.com]
- E-mail de cliente sobre o site ou um pedido: abre um chamado de suporte.
- Aviso automático do Google ou da OpenAI, newsletter, propaganda e boas-vindas de cadastro: ignora.
