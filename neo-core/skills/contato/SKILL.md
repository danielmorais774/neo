---
name: contato
description: >
  Quando o Neo pode te procurar: silêncio com prazo ("fica quieto até as 15h"),
  horários sem aviso, lembrete para a volta ao Mac, o que ficou guardado e a hora
  das rotinas (aula, sono, foco).
instead: >
  dizer "fico quieto" ou usar pks_remember não liga nada.
keywords: [fica quieto, fique quieto, fica calado, fica em silencio, fica em silêncio, modo silencioso, silencioso, nao me incomoda, não me incomoda, nao me incomode, não me incomode, nao me chama, não me chama, nao me chame, não me chame, nao me avisa, não me avisa, pode voltar a falar, pode falar comigo, volta a falar, regras de contato, regra de contato, minhas regras, horario de silencio, horário de silêncio, nao perturbe, não perturbe, quando eu voltar, quando eu chegar, me lembra quando, o que voce tem pra me falar, o que você tem pra me falar, tem algo pra me falar, guardou pra mim, esquece os lembretes, por voz, modo voz, modo texto, notificacoes, notificações, avisos, costumo ir, costumo sair, costumo voltar, minha rotina, rotina de, todo dia as, todo dia às, de seg a sex, de segunda a sexta, toda segunda, toda terca, toda terça, toda quarta, toda quinta, toda sexta, todo sabado, todo sábado, todo domingo, tenho aula, eu durmo, durmo das, durmo de, vou dormir as, vou dormir às, horario de foco, horário de foco, modo foco]
kind: tool_backed
register: oficina
tools: [contact_mode_set, contact_window_add, contact_window_remove, contact_policy_get, attention_add, attention_list, attention_dismiss, routine_set, routine_clear]
enabled: true
version: 5
---

# Contato: quando o Neo pode procurar o usuário

Quem DECIDE se e quando o Neo fala sozinho é o código (o portão de atenção): ele
segura os avisos enquanto o usuário está fora do Mac, ocupado, no modo silencioso
ou dentro de uma janela de exclusão, e entrega tudo num resumo só quando ele está
disponível. Estas tools só configuram as regras e mexem na fila. Você nunca decide
o momento nem promete avisar "quando ele voltar" sem `attention_add`.

## Fluxos
1. **Silêncio**: "fica quieto até as 15h" → `contact_mode_set(mode="stealth",
   until="até as 15h")`. Sem prazo ("fica quieto") → sem `until`. A resposta traz a
   hora entendida: confirme com ele ("Fico quieto até hoje às 15:00").
   Calado é calado: nem urgência fura. O que chegar sai num resumo no fim.
2. **Liberar**: "pode voltar a falar" → `contact_mode_set(mode="text")`. O que
   ficou guardado sai em seguida.
3. **Horário sem contato** (recorrente): "não me chama de 22h às 7h" →
   `contact_window_add(when="de 22h às 7h", label="dormindo")`. "nada no Discord no
   fim de semana" → `scope="external"`. Se a tool devolver erro (faltou início ou
   fim), PERGUNTE de novo; nunca invente a faixa.
4. **Tirar uma regra**: `contact_policy_get` para ver os ids, depois
   `contact_window_remove(window=<id ou nome>)`.
5. **Regras em vigor**: "quais são minhas regras de contato?" → `contact_policy_get`;
   responda em português corrido (modo, até quando, as faixas).
6. **Lembrete para a volta**: "quando eu voltar, me lembra de ligar pro João" →
   `attention_add(text="ligar pro João")`. Para HORÁRIO marcado ("amanhã às 9h"),
   use a agenda, não isto.
7. **O que ficou guardado**: "o que você tem pra me falar?" → `attention_list`.
   "esquece os lembretes" → `attention_dismiss(source="reminder")`.

8. **Hora da rotina**: "tenho aula de inglês seg e qua das 19h às 21h" →
   `routine_set(activity="aula de inglês", phrase="a aula de inglês", when="seg e qua
   das 19h às 21h")`. Preencha SEMPRE `phrase` com o artigo certo ("o almoço", "a
   escola"): é ela que o Neo usa em "como foi <phrase>?" na volta. Sono →
   `kind="sleep"` ("durmo das 23h às 7h"); horário de concentração → `kind="focus"`.
   Se você sabe o nome exato da rotina no PKS, passe em `routine`. Confirme a faixa e
   a rotina que a resposta trouxe. Para tirar: `routine_clear(activity="aula de inglês")`.
9. **Modo voz**: "pode falar comigo por voz" → `contact_mode_set(mode="voice")`. Na
   chegada ao Mac e no bom dia o Neo abre o Modo Live falando; no resto, texto.
10. **Tempo de uso dos apps** não é desta skill: é da `uso-de-apps`.

## Mensagens que o próprio Neo mandou sozinho
O histórico pode ter mensagens suas que você não escreveu neste turno (o bom dia, "enquanto
você estava fora: …", "E aí! Como foi o almoço?" na volta). Foi o sistema de contato que
mandou, em seu nome. Se ele responder a uma delas ("sim", "foi bom"), siga a conversa a partir
dela: "sim" depois da oferta das notícias = `noticias_resumo`.

## Não faça
- Não grave essas regras com `pks_remember`: ali elas não valem (o código só lê o
  que estas tools gravam).
- Não grave horário de rotina com `pks_remember` (o campo `schedule` é só desta tool).
