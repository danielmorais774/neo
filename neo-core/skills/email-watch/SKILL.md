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
