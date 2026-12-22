"""Tools de contato e da fila de atenção (presence-attention §5.3 e §6.5, F2).

O Daniel configura conversando ("fica quieto até as 15h", "não me chama de 22h
às 7h"). As tools VALIDAM em código e devolvem o que entenderam resolvido, para
o Neo confirmar com ele. Destravadas pela skill ``contato`` (palavras-chave),
para não pesarem no prompt de todo turno.
"""

from __future__ import annotations

from shared import ToolParameter, ToolSchema

_MODULE = "attention"

CONTACT_TOOLS: list[ToolSchema] = [
    ToolSchema(
        name="contact_mode_set",
        description=(
            "Troca o modo de contato proativo do Neo. 'stealth' = calado: nenhum aviso, "
            "nenhum popup; tudo fica guardado e sai num resumo quando o modo acabar. "
            "'text' = avisos em texto (o padrão). 'voice' = texto e, na chegada e no bom dia, "
            "o Neo abre o Modo Live falando. Use quando ele pedir silêncio ('fica quieto até as 15h', 'não me "
            "incomoda pela próxima hora') ou liberar ('pode voltar a falar'). O prazo "
            "('until') só vale para stealth; a resposta traz a hora resolvida — confirme com ele."
        ),
        module=_MODULE,
        execution="server-side",
        timeout=15,
        parameters={
            "mode": ToolParameter(type="string", enum=["stealth", "text", "voice"],
                                  description="O modo novo.", required=True),
            "until": ToolParameter(
                type="string",
                description="Só para stealth: até quando, como ele falou ('até as 15h', "
                            "'daqui a 20 minutos', 'por 2 horas'). Vazio = até ele mandar voltar.",
                required=False,
            ),
        },
    ),
    ToolSchema(
        name="contact_window_add",
        description=(
            "Cria uma janela de exclusão: horário recorrente em que o Neo NÃO o procura "
            "(aplicado em código, nem urgência fura). Ex.: 'não me chama de 22h às 7h', "
            "'seg a sex das 12h às 13h é almoço', 'fim de semana nada no Discord'. "
            "A resposta traz a faixa entendida — confirme com ele. Frase sem início e fim "
            "volta erro: pergunte de novo, nunca chute."
        ),
        module=_MODULE,
        execution="server-side",
        timeout=15,
        parameters={
            "when": ToolParameter(type="string", required=True,
                                  description="A faixa como ele falou ('de 22h às 7h', "
                                              "'seg a sex das 12h às 14h', 'fim de semana')."),
            "scope": ToolParameter(
                type="string", enum=["all", "voice", "external"], required=False,
                description="'all' (padrão) = nenhum contato; 'voice' = só texto; "
                            "'external' = nada fora do Mac (Discord).",
            ),
            "label": ToolParameter(type="string", required=False,
                                   description="Nome curto ('dormindo', 'almoço')."),
            "confirm_always": ToolParameter(
                type="boolean", required=False,
                description="Só com confirmação explícita dele: janela que cobre a semana "
                            "inteira (calaria o Neo para sempre).",
            ),
        },
    ),
    ToolSchema(
        name="contact_window_remove",
        description="Remove uma janela de exclusão pelo id ou pelo nome ('tira a regra do almoço').",
        module=_MODULE,
        execution="server-side",
        timeout=15,
        parameters={
            "window": ToolParameter(type="string", required=True,
                                    description="O id (de contact_policy_get) ou o nome da janela."),
        },
    ),
    ToolSchema(
        name="contact_policy_get",
        description=(
            "Mostra as regras de contato em vigor: o modo (e até quando), as janelas de "
            "exclusão e quantas coisas estão guardadas para ele. Use para 'quais são minhas "
            "regras de contato?' ou antes de mudar uma."
        ),
        module=_MODULE,
        execution="server-side",
        timeout=15,
        parameters={},
    ),
]

ATTENTION_TOOLS: list[ToolSchema] = [
    ToolSchema(
        name="attention_add",
        description=(
            "Guarda um lembrete para a PRÓXIMA CHEGADA dele ao Mac ('quando eu voltar, me "
            "lembra de ligar pro João'). Sai no aviso da volta, não agora. Para horário "
            "marcado ('amanhã às 9h'), use a agenda, não isto."
        ),
        module=_MODULE,
        execution="server-side",
        timeout=15,
        parameters={
            "text": ToolParameter(type="string", required=True,
                                  description="O lembrete, como ele vai querer ouvir."),
        },
    ),
    ToolSchema(
        name="attention_list",
        description=(
            "Lista o que o Neo guardou para falar com ele (avisos segurados enquanto estava "
            "fora, lembretes). Use para 'o que você tem pra me falar?'. Os itens listados "
            "contam como entregues."
        ),
        module=_MODULE,
        execution="server-side",
        timeout=15,
        parameters={},
    ),
    ToolSchema(
        name="attention_dismiss",
        description="Descarta itens guardados ('esquece os lembretes'): por id ou por origem.",
        module=_MODULE,
        execution="server-side",
        timeout=15,
        parameters={
            "item_id": ToolParameter(type="string", required=False, description="O id de um item."),
            "source": ToolParameter(type="string", enum=["notification", "reminder"], required=False,
                                    description="Todos os itens desta origem."),
        },
    ),
]

ROUTINE_TOOLS: list[ToolSchema] = [
    ToolSchema(
        name="routine_set",
        description=(
            "Grava o HORÁRIO de uma rotina da pessoa ('tenho aula de seg e qua das 19h às 21h', "
            "'almoço das 12h às 13h', 'busco meu filho na escola às 17h, volto 17h40', "
            "'durmo das 23h às 7h', 'das 9h às 11h é meu horário de foco'). Com isso o Neo sabe de "
            "onde a pessoa está voltando (e pergunta como foi), não interrompe no foco e não chama "
            "no sono. A resposta traz a faixa entendida e em qual rotina do PKS gravou — confirme. "
            "Frase sem início e fim volta erro: pergunte de novo, nunca chute."
        ),
        module=_MODULE,
        execution="server-side",
        timeout=15,
        parameters={
            "activity": ToolParameter(type="string", required=True,
                                      description="Como a pessoa chama a atividade, curto: 'almoço', "
                                                  "'aula de inglês', 'escola', 'dormir', 'foco'."),
            "phrase": ToolParameter(type="string", required=False,
                                    description="A atividade COM artigo, como se fala numa frase "
                                                "('o almoço', 'a aula de inglês', 'a escola'). O Neo "
                                                "usa em 'como foi <phrase>?'. Sempre preencha."),
            "when": ToolParameter(type="string", required=True,
                                  description="Dias e faixa como ele falou ('seg a sex das 12h às 14h')."),
            "kind": ToolParameter(
                type="string", enum=["out", "focus", "sleep"], required=False,
                description="'out' (padrão) = sai do Mac (almoço, aula, buscar alguém); 'focus' = "
                            "está no Mac e não quer interrupção; 'sleep' = dormindo (nenhum contato).",
            ),
            "place": ToolParameter(type="string", required=False, description="Onde, se a pessoa disse."),
            "routine": ToolParameter(type="string", required=False,
                                     description="O nome EXATO da rotina no PKS, se você sabe. "
                                                 "Vazio = o código acha."),
        },
    ),
    ToolSchema(
        name="routine_clear",
        description="Tira o horário de uma rotina ('não tenho mais aula na quarta'). A rotina continua no PKS.",
        module=_MODULE,
        execution="server-side",
        timeout=15,
        parameters={
            "activity": ToolParameter(type="string", required=True,
                                      description="A atividade ('aula de inglês') ou o nome da rotina."),
        },
    ),
]

ACTIVITY_TOOLS: list[ToolSchema] = [
    ToolSchema(
        name="activity_summary",
        description=(
            "Quanto tempo a pessoa usou cada app no Mac (hoje, ontem ou nos últimos 7 dias), "
            "por app e por categoria (código, design, navegador…). Só leitura, dado medido pelo "
            "Mac (tempo com o app em frente E mexendo). Use para 'quanto tempo fiquei no Figma "
            "hoje?', 'o que eu mais usei ontem?'. Não sabe o que foi feito dentro do app."
        ),
        module=_MODULE,
        execution="server-side",
        timeout=15,
        parameters={
            "period": ToolParameter(type="string", enum=["hoje", "ontem", "7d"], required=False,
                                    description="'hoje' (padrão), 'ontem' ou '7d'."),
            "app": ToolParameter(type="string", required=False,
                                 description="Filtra por um app (parte do nome: 'figma', 'code')."),
        },
    ),
]

ALL_ATTENTION_TOOLS: list[ToolSchema] = [*CONTACT_TOOLS, *ATTENTION_TOOLS, *ROUTINE_TOOLS, *ACTIVITY_TOOLS]
ATTENTION_TOOL_NAMES = frozenset(t.name for t in ALL_ATTENTION_TOOLS)
