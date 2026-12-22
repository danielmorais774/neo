"""Ajustes do Neo: os números de comportamento que cada instalação adapta.

Duas casas de configuração, cada uma com o seu papel:

- ``.env`` (``shared/config.py``): segredos, endereços e liga/desliga de
  feature. Muda com ``docker compose up -d``.
- ``config/neo.toml`` (este módulo): constantes de comportamento — tetos,
  limiares, fatores. É o arquivo que alguém edita para adaptar o Neo à própria
  realidade: modelo que raciocina mais, conta com menos crédito, máquina mais
  lenta. Segredo NUNCA vem para cá: este arquivo é para ser lido e copiado.

Os padrões e a validação moram aqui, tipados. O arquivo só precisa ter o que
muda: ele é MESCLADO por cima dos padrões, então tirar uma linha volta ao
padrão em vez de quebrar.

Editar vale na próxima chamada, sem reiniciar: o arquivo é relido quando o
mtime muda (um ``stat`` por consulta). E editar nunca derruba o core: arquivo
inválido — TOML quebrado, chave com erro de digitação, valor fora da faixa —
mantém a última versão boa e avisa no log com o prefixo ``[ajustes]``.

Regra da casa: constante de comportamento nova (teto, limiar, fator, prazo)
nasce aqui, com o padrão no modelo e a linha documentada no ``neo.toml``. O
teste ``tests/test_ajustes.py`` falha se o arquivo não listar alguma.
"""

from __future__ import annotations

import logging
import time
import os
import tomllib
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

logger = logging.getLogger(__name__)

#: No container o neo-core é montado em ``/app``, então o arquivo é
#: ``/app/config/neo.toml``. A variável ``NEO_AJUSTES`` aponta para outro.
ARQUIVO_PADRAO = Path(__file__).resolve().parents[1] / "config" / "neo.toml"


class _Secao(BaseModel):
    # Chave desconhecida é erro de digitação até prova em contrário: aceitar
    # calado faria o ajuste "não pegar" sem ninguém saber por quê.
    model_config = ConfigDict(extra="forbid", frozen=True)


class AprendizadoDoTeto(_Secao):
    """Como o teto adaptativo aprende (vale para todo uso dele).

    É o cálculo do timeout do TCP (RFC 6298) aplicado a tokens de raciocínio:
    ``teto = média + desvios × desvio + reserva da resposta``.
    """

    peso_media: float = Field(0.125, gt=0, le=1)
    peso_desvio: float = Field(0.25, gt=0, le=1)
    desvios: float = Field(4.0, ge=0)
    fator_corte: float = Field(1.5, ge=1)
    fator_escada: float = Field(2.0, gt=1)


class TetoDeUso(_Secao):
    """Os limites de UM uso do teto adaptativo, em tokens."""

    reserva_resposta: int = Field(ge=1)
    piso: int = Field(ge=1)
    maximo: int = Field(ge=1)

    @model_validator(mode="after")
    def _ordem(self) -> TetoDeUso:
        if not self.reserva_resposta < self.piso <= self.maximo:
            raise ValueError(
                "precisa valer reserva_resposta < piso <= maximo "
                f"(veio {self.reserva_resposta} < {self.piso} <= {self.maximo})"
            )
        return self


class ConversaNoNavegador(_Secao):
    """A tarefa no navegador conversa com o Daniel ENQUANTO roda: recebe
    mensagens (do painel da aba e do chat), avisa e pergunta sem morrer
    (docs/browser-conversa-plan.md)."""

    #: Quanto a tarefa espera, viva e com a aba presa, a resposta de uma
    #: pergunta. Passou disso, ela para como antes: a aba fica aberta e o
    #: próximo pedido continua dali.
    espera_min: float = Field(10.0, gt=0, le=120)
    #: Esperando, de quanto em quanto tempo olha o painel da aba.
    espera_intervalo_s: float = Field(2.0, ge=0.2, le=30)
    #: Avisos no chat por tarefa, e o mínimo de passos entre dois seguidos.
    avisos_max: int = Field(6, ge=0, le=50)
    avisos_intervalo_passos: int = Field(3, ge=0, le=50)
    #: Passos que cada mensagem do Daniel devolve ao orçamento (instrução nova é
    #: trabalho novo), e o teto absoluto de passos de uma tarefa.
    passos_por_mensagem: int = Field(15, ge=0, le=200)
    passos_teto: int = Field(150, ge=10, le=1000)
    #: Maior mensagem aceita, em caracteres (painel ou chat).
    mensagem_max: int = Field(1500, ge=50, le=20000)
    #: Enquanto ele escreve no painel o agente não mexe na página (roubaria o
    #: foco do campo). Teto dessa espera por ação, em segundos.
    digitando_espera_max_s: float = Field(90.0, ge=5, le=600)
    #: Na conferência antes do Salvar/Enviar, cada valor aparece inteiro até este
    #: tamanho; maior, sai começo e fim com o total de caracteres.
    conferencia_valor_max: int = Field(1500, ge=200, le=8000)
    #: Maior pergunta que o painel da aba mostra, em caracteres (a conferência de
    #: um formulário inteiro é a mais longa).
    pergunta_painel_max: int = Field(4000, ge=600, le=20000)


class JulgamentoNoNavegador(_Secao):
    """Quem julga uma GRADE DE AVALIAÇÃO no navegador (`julgar`, docs/browser-conversa-plan.md
    §4.6). O modelo do passo é barato e marcava "Conforme" em tudo; o juiz é outro."""

    #: O MODELO do juiz não mora aqui: é o slot "Navegador local — juiz da grade"
    #: da aba Modelos do neo-panel (`browser_local_judge`).
    #: Tokens que o juiz pode gastar raciocinando, por chamada (0 = sem raciocínio).
    raciocinio_max: int = Field(4000, ge=0, le=32000)
    #: Teto da resposta (o JSON com os vereditos), em tokens.
    resposta_max: int = Field(4000, ge=500, le=16000)
    #: Quanto do texto da página julgada entra, em caracteres.
    pagina_max: int = Field(12000, ge=1000, le=60000)
    #: Quanto do texto de cada OUTRA aba entra como evidência, em caracteres.
    evidencia_por_aba: int = Field(4000, ge=0, le=20000)
    #: Teto do tempo de uma chamada ao juiz, em segundos.
    timeout_s: float = Field(150.0, ge=10, le=600)


class JanelaDoNavegador(_Secao):
    """Com janela ou sem janela (headless): quem decide é o CÓDIGO, pelo que a
    conversa já fez (`_modo_da_sessao` em core/jobs/executor.py), não o modelo."""

    #: Quantas mensagens dele, desta conversa, são lidas para achar o último
    #: "no meu navegador" ou "sem janela". A conversa do desktop não acaba
    #: sozinha, então isto é o alcance da memória da escolha.
    mensagens_lidas: int = Field(300, ge=10, le=5000)
    #: Quantas tarefas recentes dele (de todas as conversas) são lidas.
    tarefas_lidas: int = Field(60, ge=10, le=500)
    #: Por quanto tempo (h) a última tarefa num SITE diz onde está o trabalho
    #: nele, mesmo vindo de OUTRA conversa: aba com janela → a próxima no mesmo
    #: site também; sem janela e parou no login → a próxima vai com janela.
    site_vale_por_horas: float = Field(12.0, gt=0, le=168)


class TarefaNoNavegador(_Secao):
    """O que a tarefa leva para o agente do navegador e o que ele pode enviar a um
    site (core/browser_local/pedido.py)."""

    #: As palavras do Daniel que o agente lê em todo passo, em caracteres. Mensagem
    #: maior perde o MEIO (começo e fim ficam).
    falas_max: int = Field(4000, ge=500, le=20000)
    #: Material de referência que o cérebro manda junto (o `context`: o texto de
    #: um currículo, os dados de um pedido), em caracteres.
    contexto_max: int = Field(8000, ge=500, le=40000)
    #: Maior arquivo do disco dele que a ação `upload` envia a um site, em MB.
    arquivo_max_mb: float = Field(25.0, gt=0, le=500)
    #: Maior arquivo do CATÁLOGO do Neo (gerado no sandbox, anexado no chat) que o
    #: `upload` envia, em MB. O conteúdo vai pelo canal do desktop em base64 (+33%)
    #: e o quadro do websocket do desktop aceita até 16 MiB.
    catalogo_max_mb: float = Field(10.0, gt=0, le=11)


class VisaoNoNavegador(_Secao):
    """Prints de CONFIRMAÇÃO no navegador local: o código tira print nos momentos
    em que errar custa (campo editado, envio, modal, navegação, upload). Plano em
    docs/browser-visao-confirmacao-plan.md. Nesta fase os prints só vão para o
    diário; a análise pela visão vem depois."""

    #: O caminho que o Daniel escolhe: com prints de confirmação (mais seguro e
    #: mais lento — cada print custa ~2 s hoje) ou só pela DOM, como sempre foi.
    confirmacao_visual: bool = False
    #: Teto de prints de confirmação por tarefa (o `look` e o print do fim não contam).
    prints_max: int = Field(60, ge=0, le=500)
    #: No print recortado de um campo, quanto da área ABAIXO dele entra (é onde o
    #: site escreve "campo obrigatório"), em px de CSS.
    recorte_margem_px: int = Field(120, ge=0, le=600)
    #: Análises pela visão por tarefa (o print continua até `prints_max`).
    analises_max: int = Field(40, ge=0, le=300)
    #: Análises rodando em paralelo enquanto o agente segue.
    paralelas_max: int = Field(2, ge=1, le=8)
    #: Largura máxima do print de tela inteira, em px: medido em 17/11, a 1276 px a
    #: visão lê o formulário igual e a imagem tem 1/3 dos bytes.
    largura_max_px: int = Field(1280, ge=480, le=4000)
    #: Teto do raciocínio do modelo de visão por conferência (o glm-5.3-flash não
    #: deixa desligar).
    teto_raciocinio: int = Field(200, ge=0, le=4000)


class NavegadorDoServidor(_Secao):
    """O agente do navegador do SERVIDOR (container neo-browser-agent)."""

    #: Teto de saída de cada chamada ao modelo (raciocínio + a ação em JSON).
    #: O padrão da lib era 4096 e o GLM 5.3 gastava tudo pensando: o JSON saía
    #: cortado em 7 de 21 passos (sessão 04a88f81).
    saida_max_tokens: int = Field(8192, ge=1024, le=32_000)
    #: Teto do raciocínio dentro disso. 0 = sem teto (o modelo decide).
    raciocinio_max_tokens: int = Field(2000, ge=0, le=16_000)
    #: De quanto em quanto tempo o diário ao vivo busca os passos novos.
    diario_intervalo_s: float = Field(4.0, ge=1, le=60)
    #: Quantos diários ficam no disco (os mais novos).
    diarios_mantidos: int = Field(20, ge=1, le=500)
    #: Quanto do que o agente gravou (sem chegar ao `done`) vai ao resumo.
    coletado_max_chars: int = Field(3000, ge=200, le=20_000)
    #: Quantas tarefas de navegador recentes do usuário contam para saber se um
    #: nome de sessão já existe ou se é o id de uma delas (sessão 5f497ad4).
    sessoes_lidas: int = Field(100, ge=5, le=1000)
    espera_modo: Literal["off", "medir", "ligado"] = "off"
    assentar_max_s: float = Field(8.0, ge=0.1, le=60)
    assentar_estavel_s: float = Field(1.5, ge=0.1, le=10)
    done_idade_min_s: float = Field(12.0, ge=0, le=60)
    done_recusas_max: int = Field(2, ge=0, le=5)
    reserva_final_s: float = Field(30.0, ge=5, le=120)
    exigir_saida_estruturada: bool = False
    conclusao_modo: Literal["off", "medir", "ligado"] = "off"
    conclusao_recusas_max: int = Field(2, ge=0, le=5)

    @model_validator(mode="after")
    def _espera_consistente(self):
        if self.assentar_estavel_s > self.assentar_max_s:
            raise ValueError("assentar_estavel_s não pode superar assentar_max_s")
        return self


class Navegador(_Secao):
    servidor: NavegadorDoServidor = NavegadorDoServidor()
    decisao: TetoDeUso = TetoDeUso(reserva_resposta=600, piso=2000, maximo=6000)
    conversa: ConversaNoNavegador = ConversaNoNavegador()
    julgamento: JulgamentoNoNavegador = JulgamentoNoNavegador()
    janela: JanelaDoNavegador = JanelaDoNavegador()
    tarefa: TarefaNoNavegador = TarefaNoNavegador()
    visao: VisaoNoNavegador = VisaoNoNavegador()


class Trabalho(_Secao):
    """O Neo no ambiente de trabalho do Daniel: as sessões do Claude Code dele
    no Mac (docs/ambiente-de-trabalho-plan.md §9 e §11)."""

    #: A lista (`claude_sessoes`): as abertas sempre; as fechadas cuja conversa
    #: mexeu nas últimas horas, até o máximo.
    sessoes_recentes_horas: float = Field(24.0, gt=0, le=720)
    sessoes_max: int = Field(15, ge=1, le=50)
    #: Cortes da ficha de cada sessão, em caracteres, e quantos entram.
    ficha_objetivo: int = Field(160, ge=20, le=2000)
    ficha_pedido: int = Field(120, ge=20, le=2000)
    ficha_pedidos: int = Field(3, ge=1, le=20)
    ficha_resposta: int = Field(200, ge=20, le=4000)
    ficha_arquivos: int = Field(5, ge=0, le=50)
    #: Quanto o Neo espera o Mac entregar o pedido (o mensageiro leva ~10 s).
    envio_timeout_s: int = Field(120, ge=20, le=600)
    #: Depois de entregar: de quanto em quanto tempo olha a sessão, até quando
    #: acompanha, quanto da resposta vai ao chat e quanto aguenta o Mac fora.
    retorno_intervalo_s: float = Field(5.0, ge=1, le=120)
    retorno_timeout_min: int = Field(30, ge=1, le=1440)
    retorno_resposta_max: int = Field(6000, ge=200, le=50000)
    fora_do_ar_min: int = Field(10, ge=1, le=1440)
    #: `agente_resposta`: até quantos caracteres da última resposta final de uma
    #: conversa do Claude Code ou do Codex vão ao cérebro. Medido em 08/12: p99
    #: de 6,5 mil no Claude e 2 mil no Codex, máximo de 21 mil
    #: (docs/progresso-na-retomada-plan.md, F3).
    resposta_final_max: int = Field(12000, ge=500, le=50000)


class Cerebro(_Secao):
    """O laço do cérebro: a conversa e as rodadas de tool de cada turno."""

    #: Temperatura do primeiro round (a resposta direta, a conversa).
    temperatura: float = Field(0.9, ge=0, le=2)
    #: Temperatura dos rounds DEPOIS que uma tool rodou no turno: é onde o modelo
    #: escreve código, comando e argumento de tool, e variação ali é erro, não
    #: estilo. Na session-20cb02b6 as 52 rodadas foram a 0.9.
    temperatura_com_ferramentas: float = Field(0.3, ge=0, le=2)
    #: Rodadas SEGUIDAS em que o modelo só repete chamada já feita no turno antes
    #: de a próxima rodada ir sem tools, com o aviso de responder com o que tem.
    #: Na session-3229310a foram 12 rodadas assim (3, 1 e 8 seguidas). Vale também
    #: para o ``AgentExecutor`` (SERVER_TOOL, skills), que é o mesmo cérebro.
    repeticoes_seguidas_max: int = Field(3, ge=1, le=50)
    #: Quantas vezes por turno o laço troca de fonte em vez de encerrar por
    #: repetição: a busca esgotada abre uma rodada só com as tools da mesma
    #: família (``ToolSchema.fonte``) ainda não tentadas. 0 = encerra como antes.
    #: fai_20261207_mfnz: cinco `conversation_recall` e fim, com o Zion na mesa.
    trocas_de_fonte_max: int = Field(2, ge=0, le=10)
    #: Quanto do resultado anterior volta no aviso de chamada repetida (a chamada
    #: em si leva a metade disto).
    repeticao_trecho_max: int = Field(800, ge=100, le=20000)
    #: Chamadas de leitura do MESMO lote rodando juntas (busca rápida, F2). 1 =
    #: em fila, como antes. Na session-b8a91f73 cada leitura custou uma rodada.
    paralelo_max: int = Field(4, ge=1, le=16)
    #: Quem pode rodar em paralelo. Tool com classe de atuação em
    #: ``core/authority/risk.py`` fica em fila mesmo listada aqui.
    paralelo_tools: list[str] = Field(
        default_factory=lambda: [
            "web_search", "web_fetch", "get_weather", "search_pks",
            "conversation_recall", "get_user_location", "neo_dado_oficial",
            "wm_read", "output_query", "zion_search",
        ]
    )
    #: Busca sem fonte nova (busca rápida, F5): a busca cujos SITES já apareceram
    #: no turno nesta fração ou mais, e que traz menos de ``repeticao_novos_min``
    #: sites novos, conta como rodada sem ganho. O resultado ainda chega ao
    #: modelo. No P7 da régua (10/12) 10 buscas do bitcoin voltaram com o mesmo
    #: punhado de sites, cada uma numa versão de idioma diferente da página.
    repeticao_sobreposicao: float = Field(0.6, ge=0, le=1)
    repeticao_novos_min: int = Field(2, ge=1, le=20)
    #: Rodadas com leitura da web (busca ou página) num pedido que é pergunta
    #: (``speech_act=question``, sem arquivo pedido, sem conjunto) antes de a
    #: próxima rodada ir sem tools, pedindo a resposta com o que foi lido. Conta
    #: rodada, não chamada: buscas do mesmo lote rodam juntas e valem uma.
    #: 0 = sem teto. Na régua de 10/12, P7 e P11 bateram as 12 rodadas (~45 s).
    pergunta_rodadas_web_max: int = Field(4, ge=0, le=50)
    #: Parada por suficiência (busca rápida F4): depois da rodada que trouxe leitura
    #: nova num pedido que é pergunta, um juiz pequeno diz se as fontes lidas já
    #: respondem e cita o trecho; o código confere o trecho na fonte. ``sombra``
    #: só anota no diário onde pararia (o juiz roda junto da rodada seguinte, sem
    #: atrasar o turno); ``ligado`` tira as tools da rodada seguinte.
    suficiencia: Literal["desligado", "sombra", "ligado"] = "sombra"
    #: Provedor e modelo do juiz. Vazios = os do classificador de intenção.
    suficiencia_provedor: str = ""
    suficiencia_modelo: str = ""
    #: Prazo do juiz. Estourou = o turno segue como se ele não existisse.
    suficiencia_prazo_ms: int = Field(2500, ge=100, le=30000)
    #: Texto das fontes que vai ao juiz (a rodada mais recente tem a vez) e o
    #: corte por fonte (o começo e os parágrafos com os termos da pergunta).
    suficiencia_evidencia_chars: int = Field(8000, ge=500, le=100000)
    suficiencia_fonte_chars: int = Field(2500, ge=200, le=50000)
    #: Trecho citado mais curto do que isto não confere nada.
    suficiencia_trecho_min_chars: int = Field(6, ge=1, le=200)
    #: Janela de "recente" na conferência das datas: a parte da pergunta pelo último
    #: jogo não se responde com evidência mais velha que isto, e a pela próxima
    #: reunião não se responde com data que já passou. Na régua de 10/12 o juiz
    #: aceitou um top 10 de julho para "o último fim de semana".
    suficiencia_recente_dias: int = Field(14, ge=1, le=365)
    suficiencia_saida_tokens: int = Field(800, ge=100, le=8000)
    #: Imagens do sandbox (`[[IMAGE:/workspace/…]]`) que a resposta mostra SEM ter
    #: publicado: quantas o servidor publica sozinho por resposta, para o chat
    #: conseguir desenhar. 0 = desligado (volta o cartão de erro). Na
    #: session-6e483f5d o recorte da notinha não apareceu por isso.
    imagens_publicadas_max: int = Field(6, ge=0, le=50)
    #: Turno que bate o teto de rodadas SEM ter entregado arquivo nem aberto job
    #: segue sozinho num passo de continuação, em vez de acabar oferecendo o
    #: trabalho ("me dá um 'vai' e eu gero"). Uma vez por pedido. Na
    #: session-3b19d27a a nota já estava lida e o Daniel precisou mandar "gera ai".
    continuar_no_teto: bool = True
    #: Comando recusado no card: por quantos turnos do usuário a continuação
    #: AUTOMÁTICA (`[[HANDOFF:continuar]]`, teto, verificador de promessa, `then`
    #: de job) fica travada, a contar da recusa. Aprovar um comando depois dela
    #: solta a trava. Um comando que ele mesmo pede passa pelo card, como sempre.
    #: 0 = sem trava. Na session-72e2a568 a pergunta "parece que entrou em loop"
    #: virou continuação e voltou a pedir o comando recusado (fai_20261207_sgj5).
    recusa_trava_turnos: int = Field(1, ge=0, le=10)
    #: Depois de um comando recusado no card, por quantos turnos do usuário o
    #: atalho do classificador NÃO despacha `run_command`: o turno vai ao cérebro,
    #: que vê a recusa no histórico e só devolve o card se ele pediu. Aprovar um
    #: comando solta. 0 = desligado. Na session-3040abb6 (08/12) "pode tentar de
    #: novo" virou `df -h`, o exemplo do prompt do classificador, e não o sqlite3
    #: negado (F2 de docs/progresso-na-retomada-plan.md).
    recusa_atalho_turnos: int = Field(3, ge=0, le=10)
    #: Quantas vezes o turno olha (`job_status`/`job_logs`) uma tarefa que ainda
    #: está rodando antes de ser mandado encerrar: o resultado chega sozinho. Na
    #: session-7df0763a o turno ficou 158 s consultando e dormindo.
    leituras_de_tarefa_viva: int = Field(2, ge=1, le=20)
    #: Planilha (.xlsx) publicada com `file_save` passa pela conferência de contas
    #: (`core/files/contas.py`): tabela de itens com quantidade × unitário e o
    #: TOTAL contra o valor pago. Se não fecha, o aviso vai colado ao resultado.
    conferir_planilhas: bool = True
    #: Retomada depois de uma ida ao Mac: quantas tools do SERVIDOR (Zion, PKS,
    #: sandbox…) que já rodaram no turno voltam no transcript, e quanto da saída
    #: de cada uma. Sem isso a retomada esquecia o que o servidor já tinha lido e
    #: chamava de novo (session-6166abaa: `zion_overview` 6 vezes). 0 = desligado.
    retomada_servidor_passos: int = Field(8, ge=0, le=50)
    retomada_servidor_chars: int = Field(4000, ge=200, le=40_000)
    #: Registro do turno ANTERIOR que o próximo turno recebe (a nota de sistema
    #: depois da resposta, ``session_manager._render_tool_trace_note``). Ela
    #: guarda TODOS os passos do turno, inclusive as idas ao Mac e o que o
    #: servidor leu antes delas. Antes, uma resposta que terminava depois do
    #: Mac era salva sem o registro (fai_20261210_q4kn, diário 299bb824).
    #: ``nota_turno_passos``: quantos passos, os mais recentes; os anteriores
    #: viram uma linha com a contagem. ``nota_turno_chars``: teto da nota.
    #: ``nota_passo_mac_chars``: quanto da saída de cada passo do Mac.
    nota_turno_passos: int = Field(8, ge=1, le=50)
    nota_turno_chars: int = Field(1600, ge=400, le=20_000)
    nota_passo_mac_chars: int = Field(500, ge=100, le=4000)
    #: Seguimento da rota de comando do classificador (`_check_followup_needed`):
    #: quanto da saída de cada passo anterior da cadeia vai ao verificador e à
    #: resposta final. O último passo segue com o teto de sempre (400 linhas/24k).
    seguimento_passo_chars: int = Field(4000, ge=200, le=24_000)
    #: Tools que leem estado vivo (job, aparelho, clima): a chamada idêntica de antes
    #: de uma ida ao Mac pode dar outra resposta na volta, então ela roda de novo. As
    #: demais leituras do pedido valem na retomada até um passo invalidá-las
    #: (docs/progresso-na-retomada-plan.md, F1).
    retomada_releitura_livre: tuple[str, ...] = (
        "job_status", "job_list", "job_logs", "claude_sessoes", "chamado_listar",
        "agente_sessoes", "agente_resposta", "browser_screenshot", "list_connected_devices", "get_user_location", "get_weather",
    )
    #: O resultado da gravação no Mac (`saved`, `conflict`) entra no transcript do turno
    #: (`pend.steps`). Sem isso a retomada não sabia que o arquivo já tinha sido
    #: entregue: o teto de escritas não contava e o modelo buscava ou regravava (F1 do
    #: plano arquivos-do-pedido; A/B da F0: 0 de 6 concluem sem o passo, 6 de 6 com ele).
    #: false volta ao comportamento anterior.
    passos_da_entrega: bool = True
    #: Antes de despachar `save_generated_file`, o servidor confere o que este turno já
    #: gravou: se o mesmo conteúdo (mesmo `file_id` ou mesmo sha256 do catálogo) já está
    #: no mesmo caminho do Mac, não despacha e devolve ao cérebro o fato. Só vale DENTRO
    #: do turno: um pedido novo do usuário ("salva de novo") nunca é barrado por entrega
    #: antiga, porque o arquivo pode ter sido apagado fora do Neo. Na sessão 6d398b86 os
    #: 5 `file_id`s das 8 gravações tinham o mesmo sha256. false = sem a guarda.
    guarda_por_sha: bool = True
    #: Freio depois da entrega: quantas tentativas de gravar no Mac SEM arquivo novo
    #: (repetida, já entregue ou em conflito) o turno aceita depois da última entrega
    #: nova. Passou disso, o código encerra o turno, em vez de deixar o modelo girar até o
    #: teto de rodadas. Um arquivo de conteúdo diferente zera a conta: "põe os 6 PDFs"
    #: segue. Na sessão 6d398b86 foram 7 tentativas depois da primeira gravação.
    #: 0 = sem freio.
    rodadas_sem_entrega_nova: int = Field(2, ge=0, le=20)
    #: Quando o freio encerra, uma última chamada do modelo, SEM ferramentas e só com os
    #: recibos, escreve a resposta (o texto fixo do código fica de reserva se ela falhar,
    #: vier vazia ou contradisser o recibo). Só roda quando o freio dispara: nenhum outro
    #: fluxo passa por ela. false = sempre o texto fixo.
    ultima_rodada_da_entrega: bool = True
    ultima_rodada_prazo_s: int = Field(20, ge=3, le=120)
    ultima_rodada_tokens: int = Field(800, ge=100, le=4000)
    #: `file_save` de bytes idênticos a um arquivo do catálogo desta conversa (mesmo dono,
    #: mesmo nome, mesmo sha256) devolve o `file_id` que já existia, em vez de criar uma
    #: linha nova que o código tomaria por "versão atual". Na sessão 6d398b86 cinco
    #: `file_id`s tinham os mesmos bytes, e cada um parecia uma entrega diferente.
    #: false = uma linha nova por `file_save`, como antes.
    file_save_reaproveita_igual: bool = True
    #: O pedido cita uma pasta do usuário pelo nome ("área de trabalho", "Downloads",
    #: "pasta Documentos") e o destino de `save_generated_file`/`write_file` ficou fora
    #: dela: o código não grava. Pelo classificador, o pedido vai ao cérebro; no cérebro,
    #: volta a ele o fato e o destino sugerido (`desktop/<subpasta>`). Se o cérebro
    #: insistir no mesmo destino, grava. E2E da F1 (06/12, fai_20261206_s4ui): "pasta X da
    #: minha área de trabalho" virou `/Users/<eu>/X`. false = sem a guarda.
    destino_na_pasta_citada: bool = True
    #: A resposta final de um turno com arquivos gravados no Mac precisa citar cada um
    #: (pelo nome). O que faltar o código acrescenta numa linha, com a pasta. E2E da F1
    #: (06/12): dois anexos gravados e a resposta citou só o último. false = sem a linha.
    resposta_cita_as_entregas: bool = True
    #: Tetos das idas à máquina do usuário num mesmo pedido (antes constantes no código).
    #: Explorar e produzir contam separado; o total é a rede de segurança.
    atuacao_max_idas: int = Field(16, ge=1, le=100)
    atuacao_max_gravacoes: int = Field(8, ge=1, le=100)
    atuacao_max_leituras: int = Field(12, ge=1, le=100)
    #: Nota "O que você já fez neste turno" da auto-continuação: teto de cada valor
    #: (comando, saída, caminho) e da nota inteira, em caracteres. Na sessão filha
    #: 1949fccc (28/11) a nota tinha 35 mil e foi repetida em 25 rodadas.
    nota_de_trabalho_valor_max: int = Field(200, ge=50, le=5000)
    nota_de_trabalho_max: int = Field(6000, ge=500, le=60_000)


class Agente(_Secao):
    """O laço de ferramentas do ``AgentExecutor`` (SERVER_TOOL, skills, pipelines).

    A repetição (chamada idêntica não roda de novo, N rodadas só repetindo fecham
    sem tools) usa os números do ``[cerebro]``: é o mesmo cérebro.
    """

    #: O que fazer quando o detector acusa laço. ``continuar``: o aviso entra na
    #: conversa do turno, com tudo o que já foi apurado, e a 2ª vez (ou o teto de
    #: chamadas) fecha numa rodada sem tools. ``recomecar``: o comportamento até
    #: 28/11 (recomeça do zero com o aviso), só para voltar atrás. Na
    #: session-ff2477c3 o recomeço deu três rodadas do agente no mesmo turno, sem
    #: memória, e o job de navegador pedido duas vezes
    #: (docs/alcance-e-memoria-do-agente-plan.md, C1).
    recuperacao_de_laco: Literal["continuar", "recomecar"] = "continuar"


class Roteador(_Secao):
    """O classificador de intenção, que roda antes de todo turno."""

    #: Teto de raciocínio para o modelo do classificador quando ele NÃO deixa
    #: desligar o raciocínio (GLM-5.3-flash, MiniMax m3.1-flash). Sem teto, o
    #: raciocínio comia os 2048 tokens da resposta e o turno ia a 44 s só de
    #: classificação (session-a20f4722). 0 = sem teto.
    teto_raciocinio: int = Field(300, ge=0, le=8000)


class OpenRouter(_Secao):
    """O gateway OpenRouter."""

    #: Modelos que recusam ``reasoning.enabled=false`` ("Reasoning is mandatory").
    #: O provider aprende na primeira recusa, mas só na memória do processo:
    #: cada reload pagava um 400. Listados aqui, nem tentam desligar.
    raciocinio_obrigatorio: tuple[str, ...] = (
        "z-ai/glm-5.3-flash",
        "minimax/minimax-m3.1-flash",
    )
    #: Provedores que o roteamento do OpenRouter NUNCA usa (``provider.ignore``),
    #: pelo slug da tag dele (``open-inference/fp4`` → ``open-inference``). Não
    #: fixa provedor: o gateway segue escolhendo entre os outros. Chamada com pin
    #: explícito (``modelo@slug``) não recebe o filtro, quem fixou já escolheu.
    #: O OpenInference levou 20–40 s por rodada do cérebro nas sessions b3ccdf21 e
    #: 10988735 (p99 de 26 s no próprio OpenRouter, contra 1–2 s dos outros).
    provedores_ignorados: tuple[str, ...] = ("open-inference",)


class ViasDeAcesso(_Secao):
    """A escada de vias até uma matéria (``modules/web_search/vias.py``, docs/noticias-plan.md §7)."""

    #: Ordem de tentativa depois da via que a memória lembra para o host.
    ordem: tuple[str, ...] = ("direto", "jina", "wayback", "archive")
    #: Vias que nunca são tentadas sozinhas (só por override manual da fonte).
    #: Da VPS em 21/11: Wayback devolve 429 a toda chamada e archive.ph não responde.
    desligadas: tuple[str, ...] = ("wayback", "archive")
    #: Abaixo disto o texto nem conta como leitura: a via falhou.
    min_palavras_falha: int = Field(80, ge=0, le=5000)
    #: Abaixo disto é lead, não matéria: parcial.
    min_palavras_artigo: int = Field(150, ge=0, le=5000)
    #: Extraído abaixo desta fração do ``wordCount`` declarado pela página: parcial.
    razao_declarada: float = Field(0.8, gt=0, le=1)
    #: Onde procurar a frase de paywall: só no fim do texto (o menu tem "Assine").
    cauda_chars: int = Field(800, ge=100, le=10000)
    #: Falhas seguidas na via lembrada antes de subir a escada inteira de novo.
    reaprender_apos_falhas: int = Field(2, ge=1, le=20)
    #: De quantos em quantos dias o acesso direto (o mais barato) é tentado primeiro
    #: num host que aprendeu outra via. Site muda de paywall.
    retestar_direto_dias: int = Field(14, ge=1, le=365)
    #: Prazo de uma leitura pelo r.jina.ai, em segundos.
    jina_timeout_s: float = Field(30.0, ge=5, le=120)


class RenderDePagina(_Secao):
    """A página depois do JavaScript (``modules/web_search/render.py``).

    docs/leitura-de-pagina-render-plan.md. O Chromium do ``neo-browser-agent`` abre a
    página, deixa o JS rodar e devolve o DOM; o neo-core extrai o texto visível. Sem
    LLM. No PortWatch (26/11) a leitura direta trazia 1.829 caracteres de títulos e
    nenhum número; renderizada, 29 mil com o líder e o ranking, em 3,5 s.
    """

    #: Desligado: a via ``render`` responde erro e a escada não sobe para ela.
    ligado: bool = True
    #: Tempo virtual que o JavaScript tem para rodar (ms).
    espera_ms: int = Field(8000, ge=500, le=30000)
    #: Prazo do render inteiro, em segundos.
    timeout_s: float = Field(30.0, ge=5, le=90)
    #: Renders ao mesmo tempo, pedidos por este neo-core. O Chromium é dividido com o browser-use.
    max_simultaneos: int = Field(2, ge=1, le=6)
    #: Teto do DOM que volta do serviço (bytes).
    max_html_bytes: int = Field(3_000_000, ge=100_000, le=10_000_000)
    #: Idioma que a página recebe (Accept-Language), o mesmo do acesso direto.
    idioma: str = "pt-BR,pt,en"
    #: Página direta sem texto (``js_required``) → tenta o render antes de devolver o erro.
    sem_texto_sobe: bool = True
    #: Página direta que parece casca (``sinal_de_casca``) → tenta o render.
    casca_sobe: bool = True
    #: Sinal de casca, medido em 54 páginas reais (26/11): a página inteira tem no máximo
    #: tantos caracteres visíveis (as notícias têm 5 a 18 mil; a casca do PortWatch, 2.200)…
    casca_max_texto: int = Field(3000, ge=200, le=50000)
    #: … pelo menos tantos elementos com ``id`` e nada dentro (o PortWatch tinha 30)…
    casca_min_vazios: int = Field(12, ge=1, le=500)
    #: … e a página carrega script próprio (``<script src>`` ou ``type=module``).
    casca_exige_script: bool = True


class Web(_Secao):
    """Leitura de páginas da web (``web_fetch``)."""

    vias: ViasDeAcesso = ViasDeAcesso()
    render: RenderDePagina = RenderDePagina()

    #: Quantos links da página o ``web_fetch`` devolve junto com o texto. O texto
    #: extraído não traz endereço nenhum: sem a lista, o cérebro raspava o HTML
    #: no sandbox com ``curl`` + ``grep`` para achar a próxima página
    #: (session-a20f4722, 3 rodadas). 0 = não devolve links.
    links_max: int = Field(40, ge=0, le=200)
    #: Quantos caracteres de TABELA da página o ``web_fetch`` devolve, somando as
    #: tabelas, depois dos links. O trafilatura descarta tabela com muito link
    #: (as listas da Wikipédia) e o cérebro raspava o wikitext com regex: 24 das
    #: 29 rodadas da session-607c5313. 0 = não devolve tabelas.
    tabelas_max: int = Field(4000, ge=0, le=50000)
    #: Idioma que o ``web_search`` pede ao SearXNG. ``all`` deixa a própria
    #: consulta puxar o idioma: em português continua vindo UOL/G1/gov.br, e em
    #: inglês volta o que existe. ``pt-BR`` filtrava páginas em português e a busca
    #: "Windows XP error sound wav" voltava ZERO (session-34d7f528, 14/11).
    idioma_busca: str = Field("all", min_length=2, max_length=10)
    #: Segundos que um backend de busca (SearXNG, ddgs) vai para o fim da fila
    #: numa categoria depois de falhar nela. Continua sendo tentado por último
    #: quando os outros falham: degradado é "não pague o timeout primeiro", não
    #: "proibido". 0 = nunca reordena.
    busca_degradado_s: int = Field(300, ge=0, le=3600)
    #: Ordem dos backends na categoria ``news`` (as outras seguem
    #: ``WEB_SEARCH_BACKENDS`` do .env). ``bing_noticias`` é o RSS do Bing News:
    #: em 01/12, da VPS, deu 6/6 com 12 itens datados, contra 1/4 do SearXNG e
    #: 8/10 ralos do ddgs. Nome desconhecido é ignorado.
    ordem_noticias: tuple[str, ...] = ("bing_noticias", "searxng", "ddgs")
    #: Ordem dos backends nas categorias de mídia (F9). O SearXNG responde as três
    #: da VPS (images 156, videos 98, music 35 resultados em 01/12); o ``ddgs`` é
    #: o fallback de imagens e vídeos e não tem música. Nome desconhecido é ignorado.
    #: Motores que o ``ddgs`` (fallback) usa na busca geral e nas notícias. Sem o
    #: Yahoo: do IP da VPS ele devolve pornografia para "IPCA 2025 tabela oficial
    #: IBGE" (E2E 50a4ec3b, 01/12), e o modo ``auto`` caía nele.
    ddgs_motores: tuple[str, ...] = ("bing", "yandex", "duckduckgo", "brave", "google", "mojeek", "wikipedia")
    ddgs_motores_noticias: tuple[str, ...] = ("bing", "duckduckgo")
    #: Resultado sem nenhum termo da consulta sai da lista (geral e ciência; notícia
    #: de "hoje" não repete as palavras da busca). Tudo fora: tenta o próximo backend.
    filtro_pertinencia: bool = True
    #: Busca rápida F3 (docs/busca-rapida-paralela-e-suficiencia-plan.md): variações
    #: de consulta numa chamada só do ``web_search`` (``consultas``), rodando juntas e
    #: fundidas por URL. Na session-b8a91f73 foram 4 buscas quase iguais em 4 rodadas.
    busca_consultas_max: int = Field(3, ge=1, le=5)
    #: Páginas que o ``web_search`` já lê (as primeiras da lista) em ``general`` e
    #: ``news``. Nas outras categorias o padrão é 0. 0 = não lê.
    busca_le_paginas: int = Field(2, ge=0, le=3)
    #: Texto por página lida, em caracteres. O resultado inteiro ainda fica abaixo
    #: de ``[tool_output] inline_max_chars``: acima disso ele vira prévia guardada.
    busca_leitura_chars: int = Field(2500, ge=300, le=8000)
    #: Prazo das leituras depois que a busca respondeu. A página que não chegou
    #: volta marcada e continua lendo: o ``web_fetch`` nela espera essa leitura.
    #: 4 s: o ``web_fetch`` medido em 57 leituras (10/12) teve p50 1,3 s e p90 4,1 s.
    busca_leitura_prazo_s: float = Field(4.0, ge=1.0, le=25.0)
    ordem_imagens: tuple[str, ...] = ("searxng", "ddgs")
    ordem_videos: tuple[str, ...] = ("searxng", "ddgs")
    ordem_musica: tuple[str, ...] = ("searxng",)
    #: Quantos resultados de mídia por busca têm o formato conferido (``Range`` de
    #: poucos bytes: Content-Type e magic bytes). 0 = não confere nada: tudo sai
    #: "não conferido".
    formato_confere_max: int = Field(6, ge=0, le=20)
    #: Resultados de mídia pedidos ao motor antes de conferir e cortar no que o
    #: cérebro pediu. O SearXNG põe o arquivo (wikicommons.audio) no fim da lista.
    midia_coleta: int = Field(20, ge=5, le=50)
    #: Conferências de formato por host em cada busca. O ``upload.wikimedia.org``
    #: dá 429 ao IP da VPS quando recebe uma rajada.
    formato_por_host: int = Field(2, ge=1, le=20)
    #: Segundos de cada conferência de formato.
    formato_prazo_s: float = Field(6.0, ge=1.0, le=30.0)
    #: Bytes lidos do começo do arquivo para os magic bytes.
    formato_bytes: int = Field(512, ge=64, le=8192)
    #: Quando o trafilatura extrai pouco (ou bem menos do que a página declara),
    #: o ``web_fetch`` lê o corpo do JSON da própria página (``articleBody`` do
    #: JSON-LD, ``__NEXT_DATA__``). JOTA, 21/11: 38 → 1.129 palavras.
    extrator_estruturado: bool = True
    #: Corpo estruturado menor que isto é lead/resumo, não matéria: fica de fora.
    estruturado_min_palavras: int = Field(150, ge=20, le=5000)
    #: O Python do sandbox sai com o mesmo perfil de UA do ``web_fetch`` (identificado
    #: no Wikimedia, navegador no resto) em vez do ``python-requests/2.x``, que o
    #: Wikimedia recusa com 403. Caso 89ff536d (02/12): a bandeira deu 403 e o Neo
    #: desenhou um brasão inventado. ``skills/_sandbox/sitecustomize.py``.
    sandbox_ua: bool = True
    #: Palavras da consulta que pedem TEXTO de música (letra, cifra): com ``music`` ou
    #: ``videos`` a busca devolvia só vídeo do YouTube (caso 61fe8479); vira ``general``.
    texto_musical: tuple[str, ...] = ("letra", "letras", "lyrics", "cifra", "cifras", "tablatura", "chords", "acordes")
    #: Onde o sandbox enxerga a pasta do ``sitecustomize.py`` (o ``neo-core/skills``
    #: do repo é montado em ``/skills``, só leitura).
    sandbox_pythonpath: str = "/skills/_sandbox"


class Faxina(_Secao):
    """A limpeza automática do ``/workspace`` do sandbox (``core/workbench/faxina.py``).

    Nada mais apaga o que o Neo baixa ou gera no sandbox: o teste do Sintel
    (session-34788907) deixou 1,6 GB ali com a VPS a 94% de disco.
    """

    #: Liga a limpeza periódica.
    ligada: bool = True
    #: De quanto em quanto tempo passa.
    intervalo_horas: float = Field(6.0, ge=0.25, le=168)
    #: Arquivo a partir deste tamanho é "grande" (download, vídeo, zip)...
    grande_mb: int = Field(20, ge=1, le=100_000)
    #: ...e sai quando fica este tempo sem ser modificado.
    grande_horas: float = Field(24.0, ge=1, le=8760)
    #: Anexos do Daniel copiados para ``/workspace/files`` saem depois deste
    #: tempo, de qualquer tamanho: é conteúdo pessoal. 0 = regra desligada. Em
    #: 14/11, 19 dos 31 arquivos ali NÃO tinham original disponível no catálogo
    #: (10 expirados, 9 nunca catalogados): ligar é decisão do Daniel.
    anexos_horas: float = Field(0.0, ge=0, le=8760)
    #: Saídas grandes guardadas em ``/workspace/.outputs`` (docs/saida-grande-plan.md)
    #: saem depois deste tempo. 0 = regra desligada.
    outputs_horas: float = Field(24.0, ge=0, le=8760)


class ComandoNoComputador(_Secao):
    """O ``run_command`` no computador do usuário (o shell do desktop).

    Até a session-1bbdd7c5 todo comando tinha 120 s de vida: o ``zip`` de 5,6 GB
    morreu no meio. Agora o comando que passa do orçamento ainda trabalhando vira
    tarefa em segundo plano no desktop (``services/local_jobs.rs``), e o Neo a
    acompanha (``core/jobs/runner_comando_local.py``).
    """

    #: Segundos em primeiro plano antes de um comando ainda rodando virar tarefa.
    #: 0 desliga: o comando morre no prazo de 120 s, como antes.
    segundo_plano_apos_s: int = Field(90, ge=0, le=1800)
    #: Teto total de uma tarefa, em minutos, contado do início do comando. O
    #: desktop não passa de 6 h.
    teto_min: int = Field(120, ge=1, le=360)
    #: Intervalo da conferência da tarefa no computador: começa no mínimo e dobra
    #: até o máximo enquanto ela roda.
    conferir_min_s: float = Field(5.0, ge=1, le=120)
    conferir_max_s: float = Field(30.0, ge=1, le=600)
    #: Minutos que o computador pode ficar sem responder no meio da tarefa antes de
    #: o Neo desistir de acompanhar.
    fora_do_ar_min: int = Field(10, ge=1, le=1440)


class Grpc(_Secao):
    """O servidor gRPC que conversa com o desktop."""

    #: Maior mensagem que o servidor aceita e manda, em MB. É lido na subida do
    #: servidor (mudar exige reiniciar o neo-core). O padrão do gRPC é 4 MB, e na
    #: session-1bbdd7c5 uma saída de 4.194.528 bytes derrubou o turno inteiro. O
    #: desktop já corta cada resultado em 1 MB: isto é a rede de segurança.
    mensagem_max_mb: int = Field(16, ge=4, le=128)


class CotaGratuitaGroq(_Secao):
    """Os limites do plano gratuito do Groq para o Whisper (docs/transcricao-groq.md).

    Com "só a cota gratuita" ligado no painel, o Neo para ANTES de passar destes
    números, mesmo que a conta aceite mais. Os de hora e de pedidos por dia
    vieram dos cabeçalhos da conta do Daniel em 15/11/2026; o de dia e o de
    pedidos por minuto, da documentação do Groq.
    """

    audio_s_por_hora: int = Field(7200, ge=0, le=1_000_000)
    audio_s_por_dia: int = Field(28800, ge=0, le=10_000_000)
    pedidos_por_minuto: int = Field(20, ge=0, le=10_000)
    pedidos_por_dia: int = Field(2000, ge=0, le=1_000_000)
    #: Maior arquivo que um pedido aceita no plano gratuito, em MB.
    arquivo_max_mb: int = Field(25, ge=1, le=100)
    #: Segundos de áudio que ficam sem usar em cada balde, para não encostar no
    #: limite por causa de arredondamento entre a conta do Neo e a do Groq.
    folga_s: int = Field(30, ge=0, le=3600)


class Transcricao(_Secao):
    """A tool ``neo_transcrever``: o sandbox tira o áudio e o Groq transcreve."""

    #: Duração máxima de cada pedaço mandado ao Groq, em segundos. Também cai
    #: sozinho se o pedaço passaria do tamanho máximo de arquivo da cota.
    parte_max_s: int = Field(1200, ge=60, le=7200)
    #: Bitrate do opus em kbps. 32 kbps a 16 kHz mono dá ~4 KB/s.
    bitrate_kbps: int = Field(32, ge=12, le=128)
    #: Vídeo mais longo que isto é recusado antes de gastar cota, em segundos.
    duracao_max_s: int = Field(7200, ge=60, le=86_400)
    #: Quanto a tool espera a cota encher no meio do trabalho, em segundos. Acima
    #: disso ela para e diz quando dá para continuar.
    espera_max_s: int = Field(60, ge=0, le=600)
    #: Idioma padrão do áudio (código ISO-639-1). "auto" deixa o Whisper detectar.
    idioma_padrao: str = Field("pt", min_length=2, max_length=8)
    #: Prazo de cada pedido ao Groq, em segundos.
    pedido_timeout_s: float = Field(120.0, ge=10, le=600)
    #: Prazo do ffprobe e do ffmpeg no sandbox, em segundos.
    extracao_timeout_s: int = Field(600, ge=30, le=1800)
    #: Quanto da transcrição volta para o cérebro, em caracteres. O texto
    #: inteiro fica no arquivo, e a tool diz quando cortou.
    previa_max: int = Field(6000, ge=500, le=50_000)
    #: Abaixo disto (fração do áudio com som), a tool recusa antes de gastar cota:
    #: é gravação de tela sem fala, e o Whisper inventaria frases. Medido em
    #: 16/11: vídeos com fala dão 100%, gravação de tela com ruído de fundo, 0%.
    som_min_fracao: float = Field(0.05, ge=0, le=1)
    #: O que conta como silêncio no ``silencedetect`` (dB) e por quanto tempo (s).
    silencio_db: float = Field(-40.0, ge=-90, le=0)
    silencio_min_s: float = Field(1.0, ge=0.1, le=30)
    #: Trecho que o Whisper marca como não-fala é descartado: a regra padrão da
    #: implementação de referência dele (no_speech_prob acima de 0,6 E
    #: avg_logprob abaixo de −1). Corta a alucinação em música e silêncio.
    sem_fala_prob: float = Field(0.6, ge=0, le=1)
    sem_fala_logprob: float = Field(-1.0, ge=-20, le=0)
    cota: CotaGratuitaGroq = CotaGratuitaGroq()


class Video(_Secao):
    """A tool ``neo_video_candidatos``: escolher o vídeo do YouTube antes de baixar."""

    #: Quantos resultados da busca do YouTube entram na comparação.
    candidatos: int = Field(8, ge=2, le=20)
    #: Prazo da busca no sandbox, em segundos (a busca leva ~2 s).
    busca_timeout_s: int = Field(45, ge=5, le=300)
    #: Fração dos termos do pedido que precisa aparecer no título ou no canal
    #: para o vídeo concorrer.
    cobertura_min: float = Field(0.5, ge=0, le=1)
    #: Vantagem de nota que o 1º precisa ter sobre o 2º para ser escolhido só
    #: pelos dados. Abaixo disso, a tool compara os quadros.
    margem: float = Field(0.15, ge=0, le=1)
    #: Quantos candidatos empatados vão para a comparação de quadros (1 imagem
    #: por candidato, com 4 quadros).
    comparar_max: int = Field(4, ge=2, le=4)
    #: Meme: até isto, duração nota cheia; até `medio_max_s`, meia; acima, zero.
    curto_max_s: int = Field(90, ge=5, le=3600)
    medio_max_s: int = Field(240, ge=10, le=7200)
    #: Pesos da nota. Penalidade é subtraída quando o título/canal tem um termo
    #: de cópia (lista abaixo) que o pedido não tem.
    peso_titulo: float = Field(0.45, ge=0, le=1)
    peso_frase: float = Field(0.10, ge=0, le=1)
    peso_views: float = Field(0.30, ge=0, le=1)
    peso_duracao: float = Field(0.15, ge=0, le=1)
    peso_penalidade: float = Field(0.50, ge=0, le=2)
    #: Termos de cópia/derivado. Comparados sem acento e por palavra inteira.
    penalidades: list[str] = Field(
        default_factory=lambda: [
            "reação", "reagindo", "react", "reaction", "zoeira", "zueira", "dark",
            "remix", "paródia", "compilação", "compilation", "mashup", "edit",
            "editado", "explicando", "entrevista", "reportagem", "documentário",
            "nova versão", "como está", "anos depois", "anos após", "por onde anda",
            "ouça", "podcast", "dublado", "karaokê", "cover", "lyric", "lyrics",
            "slowed", "reverb", "sped up", "8d",
        ]
    )
    #: Prazo para baixar as miniaturas e montar as grades no sandbox, em segundos.
    quadros_timeout_s: int = Field(60, ge=10, le=300)
    #: Quanto tempo um vídeo escolhido pela tool pode ser baixado sem nova
    #: comparação, em segundos ("baixa de novo" horas depois).
    escolha_validade_s: int = Field(21600, ge=60, le=604_800)


class Jobs(_Secao):
    """Jobs em segundo plano (``core/jobs``)."""

    #: Job com ``then`` que FALHA (``failed``/``timeout``) também enfileira uma
    #: continuação: o turno tenta outra rota ou fecha dizendo o que faltou. Sem
    #: isto, a tarefa morria calada no aviso de falha (E2E 57c8cd12, 01/12).
    continuacao_na_falha: bool = True
    #: Continuações por falha por conversa nesta janela, em segundos. Passada a
    #: conta, a falha da rota nova só avisa: não encadeia outra. Eram 1; o Daniel
    #: passou para 2 em 02/12.
    continuacoes_falha_max: int = Field(2, ge=1, le=5)
    continuacao_falha_janela_s: int = Field(1800, ge=60, le=86400)
    #: Continuação de um job cuja entrega JÁ falou no chat (navegador, Claude
    #: Code, lote) só vira balão se fez trabalho: gerou arquivo ou usou uma tool
    #: fora de ``continuacao_tools_sem_trabalho``. Sem trabalho, ela só repetia a
    #: entrega (9 de 9 desde 29/11, fai_20261203_aj4n) e fica gravada calada.
    #: ``false`` = toda continuação fala, como antes. Desligada em 03/12: a entrega
    #: nem sempre respondia ao pedido (a91eb8a5), e a continuação calada era a boa.
    continuacao_calada_sem_trabalho: bool = False
    #: "Salva num .txt o que aparece na tela": o código grava o texto que o navegador
    #: leu e o entrega na mensagem do job (core/jobs/texto_em_arquivo.py).
    texto_em_arquivo: bool = True
    #: Tools que não contam como trabalho: ler o que o job já trouxe e o caderno.
    continuacao_tools_sem_trabalho: list[str] = Field(
        default_factory=lambda: [
            "wm_read", "wm_write", "job_status", "job_list", "neo_list_files",
            "neo_read_file", "file_list", "file_olhar", "skill_read",
        ]
    )


class Audio(_Secao):
    """A tool ``neo_audio_obter``: um áudio como arquivo, escolhido sem perguntar."""

    #: Fontes, na ordem: as que respondem ao IP da VPS (medido em 01/12).
    fontes: list[str] = Field(default_factory=lambda: ["commons", "archive", "soundcloud"])
    #: Resultados por fonte e por consulta.
    por_fonte: int = Field(6, ge=1, le=20)
    #: Consultas por pedido (a consulta + as alternativas).
    consultas_max: int = Field(3, ge=1, le=5)
    #: Prazo de cada fonte e da busca inteira no sandbox, em segundos.
    fonte_timeout_s: int = Field(15, ge=3, le=60)
    busca_timeout_s: int = Field(60, ge=10, le=300)
    #: Prazo de baixar + converter UMA gravação, em segundos.
    baixar_timeout_s: int = Field(200, ge=20, le=900)
    #: Quantas gravações elegíveis tentar baixar até uma dar certo.
    tentativas: int = Field(3, ge=1, le=6)
    #: Fração dos termos do pedido que precisa estar no título/autor/álbum.
    cobertura_min: float = Field(0.6, ge=0, le=1)
    #: Duração aceita (quando a fonte informa), em segundos.
    duracao_min_s: int = Field(5, ge=0, le=3600)
    duracao_max_s: int = Field(1800, ge=10, le=86400)
    #: Tamanho máximo do arquivo de origem, em MB.
    max_mb: int = Field(80, ge=1, le=1000)
    #: Pasta do sandbox (relativa ao /workspace) onde o arquivo fica.
    pasta: str = Field("audio", min_length=1, max_length=80)
    #: Pesos da nota: termos do pedido, fonte e popularidade dentro da fonte.
    peso_cobertura: float = Field(0.6, ge=0, le=1)
    peso_popularidade: float = Field(0.15, ge=0, le=1)
    peso_fonte: dict[str, float] = Field(
        default_factory=lambda: {"commons": 0.25, "archive": 0.2, "soundcloud": 0.1}
    )
    #: Fidelidade do título: fração das palavras do título que são a obra pedida
    #: (ou um descritor de gravação). "Tapones De Punta - Himno Nacional Argentino"
    #: é o crédito de outra banda; ganhava do instrumental só pelos downloads (E2E
    #: 3f90129b, 01/12).
    peso_fidelidade: float = Field(0.1, ge=0, le=1)
    #: Palavras de gravação que não são crédito de artista.
    descritores: list[str] = Field(
        default_factory=lambda: (
            "instrumental vocal version versao abreviado abridged short completo complete full "
            "coral choir coro band banda orchestra orquesta orquestra philharmonic filarmonica "
            "military militar navy army marine official oficial audio recording gravacao grabacion "
            "anthem hino himno hymne hymn national nacional nationale"
        ).split()
    )
    #: Gravação histórica (ano antes de `ano_historico` no título, sem ano no
    #: pedido): cilindro de 1905 perde para a gravação moderna.
    peso_historica: float = Field(0.1, ge=0, le=1)
    ano_historico: int = Field(1960, ge=1800, le=2100)
    #: Todo arquivo sai com esta taxa e canais: juntar dois deles não mistura 48 kHz
    #: com 44,1 kHz (o trecho do Brasil saiu fora do tom no E2E 3f90129b).
    taxa_hz: int = Field(44100, ge=8000, le=192000)
    canais: int = Field(2, ge=1, le=2)
    #: Derivados: título com um destes (e o pedido sem) não concorre.
    penalidades: list[str] = Field(
        default_factory=lambda: [
            "remix", "cover", "karaoke", "karaokê", "slowed", "reverb", "sped up", "nightcore",
            "8d", "funk", "paródia", "parodia", "mashup", "bass boosted", "instrumental cover",
            "ringtone", "toque", "demo", "trap", "piano tutorial",
        ]
    )


class Crew(_Secao):
    """Oficina, a interface de orquestração sobre o Zion."""
    enabled: bool = False
    owner_username: str = ""
    worktree_root: str = "~/Neo/crew"
    room_skip_domains: list[str] = ["global"]
    max_running_per_account: int = Field(1, ge=1)
    active_per_room: int = Field(2, ge=1)
    review_max_loops: int = Field(2, ge=0)
    request_timeout_min: float = Field(30, gt=0, le=1440)
    quota_sample_ttl_min: int = Field(15, ge=1)
    quota_hold_pct: int = Field(85, ge=0, le=100)
    mac_offline_wait_h: int = Field(12, ge=1)
    poll_interval_s: float = Field(2.0, gt=0)
    event_text_max_chars: int = Field(2000, ge=1)
    panel_summary_timeout_s: float = Field(30, gt=0, le=120)
    panel_capabilities_timeout_s: float = Field(20, gt=0, le=120)
    bot_skill_limit: int = Field(8, ge=1, le=8)
    bot_skill_max_bytes: int = Field(65536, ge=1024, le=65536)
    bot_skill_catalog_page_size: int = Field(8, ge=1, le=20)
    bot_skill_timeout_s: float = Field(12, gt=0, le=15)
    bot_skill_home_queries: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=lambda: ["design", "documentation", "data analysis"], min_length=1, max_length=3,
    )
    bot_skill_home_cache_s: int = Field(600, ge=60)
    panel_summary_max_tokens: int = Field(800, ge=1)
    chat_history_turns: int = Field(6, ge=1)
    chat_history_chars: int = Field(1200, ge=1)
    chat_quote_max_chars: int = Field(20000, ge=1)
    chat_quote_seen_chars: int = Field(300, ge=1)
    chat_packet_max_bytes: int = Field(80000, ge=4000, le=80000)
    chat_parallel_per_account: int = Field(2, ge=1)
    chat_cleanup_retry_s: float = Field(30, gt=0)
    bot_reserve_policy: Literal["off", "ask", "automatic"] = "off"
    bot_reserve_limit: int = Field(4, ge=0, le=12)
    # Tamanho do AGENT.md do bot (instruções enviadas no início de cada turno).
    bot_instructions_max_chars: int = Field(12000, ge=500, le=32000)
    bot_memory_limit: int = Field(12, ge=0, le=48)
    bot_source_limit: int = Field(8, ge=0, le=32)
    bot_source_catalog_limit: int = Field(100, ge=1, le=500)
    bot_source_slice_bytes: int = Field(1200, ge=1, le=12000)
    bot_source_slice_lines: int = Field(30, ge=1, le=200)
    bot_table_sample_rows: int = Field(5, ge=1, le=100)
    bot_avatar_max_bytes: int = Field(4194304, ge=1, le=16777216)
    bot_avatar_max_side: int = Field(4096, ge=128, le=8192)
    bot_avatar_render_side: int = Field(128, ge=32, le=256)
    bot_zion_match_limit: int = Field(3, ge=1, le=10)
    parity_metrics_enabled: bool = False
    claude_task_pilot_enabled: bool = False
    claude_task_pilot_domains: list[str] = []
    delegation_enabled: bool = False
    auto_assign_max_per_root: int = Field(8, ge=1)
    max_depth: int = Field(1, ge=1)



class CrewWorkspace(_Secao):
    """Limites de recursos vinculados e de consultas ao host da Oficina."""

    room_resource_limit: int = Field(16, ge=1, le=64)
    chat_repo_limit: int = Field(4, ge=1, le=16)
    live_file_max_bytes: int = Field(32_768, ge=1024, le=262_144)
    live_page_size: int = Field(40, ge=1, le=100)
    live_directory_max_entries: int = Field(4000, ge=100, le=10_000)
    live_read_limit: int = Field(30, ge=1, le=100)
    host_timeout_s: float = Field(15, gt=0, le=60)


class CrewMigrationTarget(_Secao):
    name: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    path: str = Field(pattern=r"^migrations/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+\.sql$", max_length=180)
    dsn_env: str = Field(pattern=r"^[A-Z][A-Z0-9_]+$")


class CrewStage(_Secao):
    """Etapa de planejamento da Oficina (docs/oficina-etapa-de-planejamento-plan.md §6)."""
    # Papéis que a sala pede por padrão numa etapa.
    papeis_obrigatorios: list[str] = ["guardiao", "proponente_a", "proponente_b", "idempotencia",
                                      "concorrencia", "desempenho", "relator"]
    # Voltas entre a consolidação (E4) e a conferência (E5) antes de bloquear a etapa.
    max_voltas: int = Field(3, ge=1, le=10)
    prazo_passo_min: int = Field(20, ge=1, le=240)
    # Tetos por item. Material obrigatório nunca é cortado em silêncio: acima disso, a escrita é recusada.
    proposta_max_chars: int = Field(12000, ge=1000, le=40000)
    replica_max_chars: int = Field(6000, ge=500, le=40000)
    achado_max_chars: int = Field(2000, ge=200, le=8000)
    achados_max_por_auditor: int = Field(12, ge=1, le=50)
    # Bytes do prompt reservados para a carta e os achados abertos.
    prompt_reserva_obrigatoria_bytes: int = Field(40000, ge=4000, le=80000)
    # Teto do pedido que vai ao Mac por papel. O Mac recusa acima de 80.000 bytes e soma o próprio preâmbulo.
    prompt_max_bytes: int = Field(76000, ge=8000, le=79000)
    # Folga do teto da resposta sobre o teto do item, para o JSON e a formatação. Acima disso, a resposta é recusada.
    resposta_folga_chars: int = Field(3000, ge=0, le=20000)
    # Papéis que leem a memória do Zion no domínio da sala. Os demais rodam com a memória desligada.
    papeis_com_zion: list[str] = ["arqueologo"]
    planner_provider: str = "openrouter"
    planner_model: str = "google/gemini-3.1-flash-lite"
    planner_timeout_s: int = Field(45, ge=5, le=180)
    planner_max_tokens: int = Field(6000, ge=900, le=16000)
    planner_graph_attempts: int = Field(2, ge=1, le=4)
    # Tentativas de cada nó do grafo antes de pedir decisão ao dono (P4). Recusa de formato volta com o motivo.
    planner_node_attempts: int = Field(3, ge=1, le=6)
    # Tentativas da gravação do plano (repositório e Zion) antes de marcar a falha.
    planner_record_attempts: int = Field(3, ge=1, le=10)
    planner_record_timeout_s: float = Field(60, gt=0, le=180)
    planner_build_max_writes: int = Field(6, ge=1, le=24)
    # Domínio/repositório → arquivo e banco PostgreSQL descartável habilitados pelo operador do Core.
    migration_targets: dict[str, CrewMigrationTarget] = Field(default_factory=dict)
    # Pasta do repositório da sala onde a gravação pedida pelo dono escreve o plano (.md).
    plano_pasta: str = Field("docs/oficina-planos", pattern=r"^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$", max_length=120)
    # P6: validade do acordo. Vencido, nada novo é despachado até o dono renovar; vencer nunca concede autorização.
    acordo_validade_h: int = Field(72, ge=1, le=720)
    # Prazo de uma pendência da raiz (conta, pausa). Vencido, o ramo fecha como incompleto.
    pendencia_prazo_h: int = Field(24, ge=1, le=336)
    # Recuo da nova verificação de uma conta pendente: dobra a cada tentativa até o teto. Mudança no Cofre ou
    # "pronto" do dono verificam na hora.
    pendencia_reverificar_s: int = Field(60, ge=5, le=3600)
    pendencia_reverificar_max_s: int = Field(1800, ge=30, le=86400)
    # Por quanto tempo um acesso conferido vale sem nova verificação, se a credencial não mudou.
    acesso_validade_s: int = Field(600, ge=30, le=86400)
    # Validade de cada autorização derivada (despacho ou gravação). Nunca passa da validade do acordo.
    autorizacao_prazo_min: int = Field(120, ge=5, le=1440)

class Zion(_Secao):
    """A consulta do Neo ao Zion, a memória de trabalho do Daniel.

    Ver docs/zion-integracao-plan.md §7. O neo-core fala com o ``neo-zion`` (só
    leitura, rede ``zion-net``); as tools são ``zion_overview``, ``zion_search``
    e ``zion_get``.
    """

    #: Liga as três tools. Desligada, elas somem do cérebro e do roteador, e o
    #: executor recusa. Vale no turno seguinte, sem reiniciar.
    consulta_habilitada: bool = False
    #: Endpoint MCP do Zion só leitura, pelo nome do container na ``zion-net``.
    url: str = "http://neo-zion:7077/mcp"
    #: Prazo de cada pedido HTTP ao Zion, em segundos.
    timeout_s: float = Field(8.0, gt=0, le=60)
    #: Teto de caracteres do resultado que volta ao cérebro. O próprio Zion já
    #: resume (~1900 caracteres medidos na F0); isto é a rede de segurança.
    max_chars: int = Field(6000, ge=500, le=50_000)
    #: Quantos registros uma ``zion_search`` traz.
    limite_busca: int = Field(8, ge=1, le=30)


class SuporteRevisao(_Secao):
    """G7: a revisão do PR (docs/suporte-revisor-plan.md).

    A conferência de metade do NORMAS.md roda em código, igual para qualquer
    revisor; o revisor (hoje um subagente do Neo) só julga o que precisa de leitura.
    """

    #: Quem revisa, em ordem: o primeiro disponível; se falhar, o próximo.
    revisores: list[str] = ["neo"]
    #: Rótulo da credencial `token` com Pull requests: write, só no repositório do
    #: cenário. Vazio = a review não é postada no GitHub (vira aviso no chat).
    github_credencial_review: str = ""
    #: O evento da review no GitHub. O GitHub não deixa a conta que abriu o PR
    #: aprová-lo nem pedir mudanças nele: `comment` serve enquanto o coder abrir o PR
    #: com a conta do Daniel; com uma conta de robô, `approve` (REQUEST_CHANGES nos ajustes).
    evento_review: str = Field("comment", pattern="^(comment|approve)$")
    #: Quanto esperar o CI (workflow) terminar antes de dar o C5 como pendente, em segundos.
    espera_ci_s: int = Field(300, ge=0, le=3600)
    #: Teto de caracteres do diff entregue ao revisor (a conferência vê o diff inteiro).
    teto_diff_chars: int = Field(60_000, ge=1000, le=500_000)
    #: C4: o que conta como arquivo de teste (sufixo do nome).
    sufixos_de_teste: list[str] = [".test.ts", ".test.tsx", ".test.js", ".spec.ts", ".spec.tsx", ".spec.js"]
    #: C4: onde a revisão monta as duas árvores (main e PR) dentro do sandbox. É apagada no fim.
    pasta_de_trabalho: str = "/workspace/revisao"
    #: C4: prazo de CADA comando do sandbox (npm ci, vitest), em segundos.
    sandbox_timeout_s: int = Field(300, ge=30, le=1800)
    #: S3: arquivos cuja mudança conta como dependência nova.
    arquivos_de_dependencia: list[str] = ["package.json", "package-lock.json"]
    #: S4: prefixos/nomes que o PR não pode tocar (deploy, CI, scripts).
    arquivos_proibidos: list[str] = [".github/", "vercel.json", "scripts/", "package.json"]


class EmailWatch(_Secao):
    """Vigia configurado pela skill de regras de e-mail."""

    enabled: bool = False
    mode: Literal["shadow", "on"] = "shadow"
    skill: str = "email-watch"
    owner_username: str = ""
    interval_s: int = Field(30, ge=1, le=3600)
    window_min: int = Field(1440, ge=1, le=60 * 24 * 14)
    read_scope: Literal["all", "unread"] = "all"
    max_per_sweep: int = Field(10, ge=1, le=50)
    decision_timeout_s: float = Field(30, gt=0, le=600)
    #: Quantas vezes o modelo tenta decidir um e-mail antes de o aviso genérico virar a decisão final.
    #: 1 grava a primeira falha. Falha = modelo indisponível, prazo estourado ou decisão inválida.
    decision_attempts: int = Field(4, ge=1, le=20)
    #: Intervalo mínimo entre as tentativas do mesmo e-mail, em segundos.
    decision_retry_s: int = Field(120, ge=0, le=3600)
    openrouter_max_price_per_million: float | None = Field(None, gt=0)
    openrouter_reasoning_tokens: int = Field(0, ge=0)
    fallback_action: Literal["notify"] = "notify"
    snippet_chars: int = Field(500, ge=0, le=4000)
    max_tasks_per_day: int = Field(10, ge=0)
    island_summary_chars: int = Field(230, ge=80, le=320)
    island_min_hold_s: float = Field(15, ge=1, le=120)


class Suporte(_Secao):
    """O chamado de suporte que chega por e-mail (docs/demo-suporte-ponta-a-ponta.md).

    G1: o vigia da caixa. Um laço em código, sem LLM, que olha a caixa de
    suporte e abre um job ``chamado`` por e-mail novo. O corpo do e-mail NÃO
    entra no job: quem lê é a triagem (G2), e só então.
    """

    #: Liga o vigia. Desligado, nada é lido nem criado. Vale na próxima varredura,
    #: sem reiniciar. Só ligar com a triagem (G2) de pé: sem runner o job falha.
    habilitado: bool = False
    #: Rótulo da credencial ``email`` no cofre. Vazio = a única caixa cadastrada.
    credencial: str = ""
    #: De quanto em quanto tempo olhar a caixa, em segundos.
    intervalo_s: int = Field(30, ge=10, le=3600)
    #: Janela de leitura, em minutos. Um e-mail mais velho que isso nunca vira
    #: chamado (evita abrir 200 de uma vez ao ligar o vigia numa caixa velha).
    janela_min: int = Field(1440, ge=1, le=60 * 24 * 14)
    #: Teto de chamados abertos por varredura.
    max_por_ciclo: int = Field(5, ge=1, le=25)
    #: Pasta do repositório do cenário no Mac (o clone onde o coder trabalha).
    repo_pasta: str = ""
    #: Remoto do repositório, só para mostrar ao Daniel (``github.com/dono/repo``).
    repo_remoto: str = ""
    #: Branch de onde a triagem lê as regras de negócio.
    repo_branch: str = "main"
    #: Arquivo das regras no repositório (a fonte única; sem cópia no Neo).
    regras_arquivo: str = "REGRAS.md"
    #: De onde a triagem lê as regras: "zion" (o espelho no Zion, com o Mac de reserva;
    #: não depende do desktop aberto), "mac" (o arquivo em `repo_pasta`, pelo desktop) ou
    #: "github" (o raw público; só repositório público). Os dois primeiros servem a
    #: repositório PRIVADO.
    regras_fonte: str = Field("zion", pattern="^(zion|mac|github)$")
    #: Id do registro do Zion com o espelho do REGRAS.md.
    regras_zion_id: str = ""
    #: A cópia do repositório onde o CODER trabalha, no Mac. Separada da pasta do
    #: Daniel (`repo_pasta`): o coder troca de branch e escreve ali.
    coder_pasta: str = ""
    #: Modelo do coder (sonnet, opus ou haiku).
    coder_modelo: str = "sonnet"
    #: Quantas voltas revisor → coder valem antes de o chamado perguntar ao Daniel.
    max_voltas_revisao: int = Field(2, ge=0, le=10)
    #: Prazo da triagem (a chamada ao modelo), em segundos.
    triagem_timeout_s: int = Field(120, ge=10, le=600)
    #: G10: rótulo da credencial `token` (só leitura de PRs) no cofre. Vazio = o vigia do
    #: merge fica parado e o fechamento depende da frase do Daniel.
    github_credencial: str = ""
    #: G10: de quanto em quanto tempo olhar o PR de cada chamado aberto, em segundos.
    merge_intervalo_s: int = Field(30, ge=10, le=3600)
    #: O aviso de fechamento (G11) vai para `caixa+<alias>@dominio`, o mesmo inbox.
    equipe_alias: str = Field("equipe", pattern=r"^[A-Za-z0-9._-]{1,30}$")
    #: G7: a revisão do PR.
    revisao: SuporteRevisao = SuporteRevisao()


class NoticiasTts(_Secao):
    """O áudio do resumo de notícias (``core/noticias/audio.py``, docs/noticias-plan.md §10)."""

    #: Quem fala: "gemini" (TTS de verdade em `/audio/speech`, só lê o texto —
    #: medido 22/11, §15.2) ou "gpt-audio" (modelo de chat com áudio, conferido
    #: pela transcrição).
    provedor: str = Field("gemini", pattern="^(gemini|gpt-audio)$")
    modelo_gemini: str = Field("google/gemini-3.8-flash-lite-tts", min_length=3, max_length=120)
    voz_gemini: str = Field("Kore", min_length=2, max_length=30)
    #: Modelo de chat com saída de áudio no OpenRouter (provedor "gpt-audio").
    #: Medido 21/11: leu o texto palavra por palavra, US$ 0,0009 por 14 s.
    modelo: str = Field("openai/gpt-audio-mini", min_length=3, max_length=120)
    voz: str = Field("alloy", min_length=2, max_length=30)
    #: Teto da EDIÇÃO inteira, medido no áudio gerado. Pedido do Daniel: mais de
    #: 5 minutos cansa. O que não cabe fica só no texto.
    audio_max_s: float = Field(300.0, ge=30, le=1800)
    #: Silêncio entre um tópico e outro, em segundos.
    pausa_s: float = Field(0.6, ge=0, le=3)
    #: Semelhança mínima entre o texto pedido e a transcrição do que foi falado.
    fidelidade_min: float = Field(0.92, ge=0.5, le=1)
    #: Quantos trechos sintetizados ao mesmo tempo.
    paralelo: int = Field(1, ge=1, le=10)
    retry_max: int = Field(2, ge=0, le=5)
    retry_espera_inicial_s: float = Field(2.0, gt=0, le=60)
    retry_espera_max_s: float = Field(30.0, gt=0, le=120)
    mp3_kbps: int = Field(64, ge=24, le=192)
    #: Prazo de cada trecho, em segundos.
    timeout_s: float = Field(120.0, ge=10, le=600)


class Noticias(_Secao):
    """O resumo de notícias (docs/noticias-plan.md)."""

    #: Manchetes por fonte, depois do corte de data.
    manchetes_por_fonte: int = Field(8, ge=1, le=50)
    #: Só entra do Hacker News quem tem pelo menos estes pontos.
    hn_pontos_min: int = Field(100, ge=0, le=5000)
    #: Fontes lidas ao mesmo tempo.
    paralelo_fontes: int = Field(4, ge=1, le=16)
    #: Matérias lidas por inteiro em cada categoria (as outras entram só pela manchete).
    corpos_por_categoria: int = Field(6, ge=0, le=30)
    #: Corte de cada matéria antes de ir para o resumo, em palavras.
    palavras_por_corpo: int = Field(1200, ge=100, le=5000)
    #: Tópicos no resumo de cada categoria.
    topicos_por_categoria: int = Field(6, ge=1, le=15)
    #: Tamanho máximo do trecho falado de cada tópico, em palavras.
    falado_max_palavras_topico: int = Field(90, ge=20, le=300)
    #: Resumo guardado mais novo que isto é entregue sem gerar outro, em horas.
    idade_max_horas: int = Field(20, ge=1, le=168)
    #: Um resumo já colado nesta conversa há menos que isto (minutos) não é colado
    #: de novo (session-89e3ac17: o mesmo texto 2x no mesmo minuto). 0 desliga.
    reentrega_min: int = Field(60, ge=0, le=1440)
    #: "me conta o resumo de novo" / "fala pra mim" numa conversa nova só ativam a
    #: skill de notícias se houve entrega nas últimas N horas (session-ccb47f10).
    contexto_horas: float = Field(6.0, ge=0, le=48)
    #: Prazo do job inteiro, em segundos.
    job_timeout_s: int = Field(900, ge=60, le=3600)
    #: Teto de tokens da resposta do resumo de uma categoria.
    llm_max_tokens: int = Field(3000, ge=500, le=16000)
    tts: NoticiasTts = NoticiasTts()


class CatalogoDeModelos(_Secao):
    """O catálogo de modelos do painel (aba Providers / Modelos)."""

    #: Conferir a marca "visão" com a lista do OpenRouter ao abrir o painel.
    sincronizar_visao: bool = True
    #: De quanto em quanto tempo a lista do OpenRouter é relida (horas).
    sincronizar_a_cada_h: float = Field(6.0, gt=0, le=168)
    #: Provedores do catálogo que só repassam ao modelo a 1ª mensagem de sistema
    #: (o 9router converte para o formato Responses e descarta as outras). Para
    #: eles, as mensagens de sistema da abertura viram uma só, e as do meio da
    #: conversa vão como mensagem de usuário marcada como nota do sistema.
    #: Falha fai_20261205_8p2s (rota cx/).
    provedores_um_sistema: list[str] = Field(default_factory=lambda: ["9router"])


class Liberacao(_Secao):
    """O cartão de liberação depois que você aprova (docs/release-request-plan.md).

    Falha fai_20261121_rmr5: uma liberação de 03/10, aprovada e nunca usada, cobriu
    um e-mail sem relação em 21/11, porque aprovada valia para sempre.
    """

    #: Por quantas horas uma liberação APROVADA ainda pode ser usada. Passou disso
    #: sem uso, ela vence (status `expirada`) e não cobre mais nada.
    validade_apos_aprovar_h: int = Field(24, ge=1, le=720)
    #: F2 (docs/arquivos-do-pedido-e-liberacoes-plan.md). O card sai pela classe
    #: `liberacao` do portão (fura janela, silêncio e ausência) e leva `session_id`.
    #: Desligado, volta a `awaits_owner`, retido pelas guardas como antes.
    card_fura_silencio: bool = True
    #: Pedido pendente com o mesmo campo, a mesma conversa e o mesmo alvo técnico
    #: (domínio, e-mail, número, ou "chat") é UM pedido, qualquer que seja a redação
    #: da finalidade e do destino. Desligado, volta à comparação por texto exato.
    dedup_por_alvo: bool = True
    #: Pedido igual ao pendente: o card sai de novo, no máximo uma vez por este
    #: intervalo (segundos). 0 desliga o reenvio.
    reenvio_min_s: int = Field(30, ge=0, le=3600)
    #: Depois de abrir um pedido de liberação o turno PARA: a rodada seguinte vai sem
    #: tools, só para explicar o que ficou pendente. Desligado, o modelo decide.
    para_o_turno: bool = True


class Musica(_Secao):
    """A playlist que a extensão toca sozinha (docs/musica-playlist-ext-plan.md)."""

    #: Buscas no YouTube (100 unidades de cota cada) para achar as músicas da playlist
    #: que estão sem link, por pedido. O link achado fica gravado na música.
    playlist_buscas_max: int = Field(25, ge=0, le=200)
    #: Teto de faixas mandadas à extensão de uma vez (ela guarda até 200).
    playlist_itens_max: int = Field(200, ge=1, le=200)
    #: País (ISO de 2 letras) onde o vídeo precisa tocar. Link de vídeo bloqueado aqui
    #: conta como morto e vai para a busca.
    regiao: str = Field("BR", min_length=2, max_length=2)


class Email(_Secao):
    """As caixas de e-mail do cofre e a busca nelas (``core/mailbox/``).

    O ``email_inbox`` só vê a INBOX dos últimos 14 dias, 25 por vez. O
    ``email_buscar`` procura no servidor, na caixa inteira, com a senha do cofre.
    """

    #: Rótulo da caixa que é DO NEO (cadastros, "chegou algum email?"). É a usada
    #: quando a tool vem sem ``credential`` e a única que o prompt chama de "seu
    #: email"; as outras do cofre aparecem como caixas que ele só LÊ quando o
    #: pedido é sobre elas. Vazio = a regra de antes (a única caixa, ou pergunta).
    caixa_do_neo: str = ""
    #: Mensagens por página do ``email_buscar`` quando o modelo não diz.
    busca_por_pagina: int = Field(20, ge=1, le=100)
    #: Teto de mensagens por página (o que o modelo pedir acima disto é cortado).
    busca_por_pagina_max: int = Field(50, ge=1, le=100)
    #: Consulta original e alternativas executadas na mesma caixa.
    busca_consultas_max: int = Field(5, ge=1, le=8)
    #: Tempo desde a primeira consulta durante o qual novas alternativas podem iniciar.
    busca_expansao_tempo_s: float = Field(25.0, ge=0, le=60)
    #: Até quantos achados a busca data um a um para montar o período (primeiro e
    #: último) e a contagem por mês/ano. Acima disso só o período sai, pelas pontas.
    busca_resumo_max: int = Field(20000, ge=0, le=100000)
    #: Mensagem maior que isto (bytes) sai na lista sem prévia do texto: baixar um
    #: anexo de 20 MB para mostrar 300 caracteres foi o que estourava o prazo.
    busca_previa_bytes_max: int = Field(262144, ge=0, le=10_000_000)
    #: Teto de bytes baixados para as prévias de UMA página, somadas.
    busca_previa_total_bytes: int = Field(4_000_000, ge=0, le=50_000_000)
    #: Caracteres da prévia de cada mensagem na lista da busca.
    busca_previa_chars: int = Field(300, ge=0, le=2000)


class WakeWord(_Secao):
    """Política inicial do detector local Axios. Calibrar no piloto."""

    threshold: float = Field(0.5, ge=0.01, le=1.0)
    cooldown_ms: int = Field(3000, ge=250, le=60000)


class Presence(_Secao):
    """Os sensores de presença do Mac (docs/presence-attention-plan.md §3, F0).

    O core é a fonte: a resposta de cada ``POST /api/v1/presence/signal`` leva
    estes números, e o desktop repassa ao ``NeoNotchHost`` (amostragem) e aplica
    no ``presence.rs`` (debounce e buffer). Até a primeira resposta, o desktop usa
    os mesmos padrões daqui.

    Na F0 o limiar de ociosidade é BAIXO de propósito: o que se quer medir é a
    distribuição das pausas, para a F1 escolher com número o que separa "lendo"
    de "saiu".
    """

    #: De quanto em quanto tempo o notch olha a ociosidade e o contexto (mic, tela
    #: cheia) com o Daniel ativo.
    sample_s: float = Field(30.0, ge=5, le=600)
    #: Já ocioso, olha neste passo menor para pegar a volta com precisão.
    idle_sample_s: float = Field(2.0, ge=0.5, le=60)
    #: Sem mexer em nada por este tempo vira um sinal ``idle``; a volta vira
    #: ``resumed`` com a duração da pausa inteira.
    idle_emit_s: float = Field(60.0, ge=10, le=3600)
    #: Sem nenhum outro sinal, manda um ``heartbeat`` neste intervalo. É o que
    #: separa "ativo e quieto" de "app fechado" (sem sinal nenhum).
    heartbeat_s: float = Field(600.0, ge=60, le=3600)
    #: Sinal idêntico (mesmo evento e mesmo contexto) dentro deste prazo é
    #: descartado no desktop.
    debounce_s: float = Field(2.0, ge=0, le=60)
    #: Sinais guardados no desktop enquanto o core não responde (o mais velho sai
    #: primeiro). Também é o teto de sinais aceitos por pedido.
    buffer_max: int = Field(50, ge=1, le=500)
    #: Sinal que chega com mais que isto de atraso (reenvio do buffer) é gravado
    #: com ``late=true``: registra, mas não vale como chegada.
    stale_signal_min: float = Field(10.0, ge=1, le=1440)
    #: Dias que o log ``presence_signal`` guarda.
    retention_days: int = Field(14, ge=1, le=365)

    # ── Estado (F1, ``core/presence/state.py``). PROVISÓRIOS até o relatório da F0
    # (``scripts/presence_report.py``): calibrar com as pausas reais.
    #: Pausa sem input (e sem estar ocupado) que já conta como "saiu".
    away_idle_s: float = Field(300.0, ge=60, le=7200)
    #: Ausência mínima para a volta ser uma chegada (gatilho ``arrival``).
    arrival_min: float = Field(15.0, ge=1, le=720)
    #: Estava presente e os sinais pararam por mais que isto: ``unknown``.
    #: Precisa ser maior que o ``heartbeat_s``.
    signal_valid_min: float = Field(30.0, ge=11, le=1440)
    #: Hora (no fuso do ``SCHEDULER_TIMEZONE``) em que o dia começa para o
    #: ``first_of_day``: a primeira chegada depois dela é o "bom dia".
    day_starts_h: int = Field(5, ge=0, le=23)
    #: Apps de reunião: em frente, ele está ocupado (bundle id).
    meeting_apps: list[str] = Field(default_factory=lambda: [
        "us.zoom.xos", "com.microsoft.teams2", "com.microsoft.teams",
        "com.cisco.webexmeetingsapp", "com.apple.FaceTime",
    ])
    #: Quem abre o microfone sem ser reunião. O ``corespeechd`` ("E aí, Siri")
    #: liga e desliga sozinho (medido em 24/11).
    mic_ignore: list[str] = Field(default_factory=lambda: ["com.apple.CoreSpeech"])


class AttentionIsland(_Secao):
    """A saudação curta na ilha da notch (docs/presence-attention-plan.md §22)."""

    #: Contato sem item guardado no texto, em modo texto e curto vai para a ilha
    #: (cresce, mostra o texto, fecha sozinha) em vez do popup.
    enabled: bool = True
    #: Acima disto não cabe em três linhas: vai para o popup.
    max_chars: int = Field(160, ge=40, le=400)
    #: Tempo na tela = base + ms por caractere, entre o mínimo e o máximo.
    hold_base_s: float = Field(2.0, ge=0, le=20)
    hold_ms_per_char: float = Field(60.0, ge=0, le=500)
    hold_min_s: float = Field(4.0, ge=1, le=60)
    hold_max_s: float = Field(9.0, ge=1, le=120)
    #: Live ou ilha expandida abertos: a saudação espera até isto; depois, popup.
    busy_wait_s: float = Field(60.0, ge=0, le=600)


class Attention(_Secao):
    """O portão e a fila de atenção (docs/presence-attention-plan.md §5–§6, F2)."""

    #: De quanto em quanto tempo o laço da fila olha o que venceu: fim do modo
    #: silencioso, fim de janela de exclusão, item expirado, entrega pendente.
    tick_s: float = Field(60.0, ge=10, le=600)
    #: Itens com detalhe num contato; o resto vira "e mais N coisas".
    items_per_contact: int = Field(3, ge=1, le=10)
    #: Item segurado que passou deste tempo sem ser entregue expira.
    item_ttl_h: float = Field(48.0, ge=1, le=720)
    #: Classes de notificação que furam janela de exclusão ``all`` (vazia: nada fura).
    window_bypass_classes: list[str] = Field(default_factory=list)
    #: Modo quando ele nunca configurou nada (``text`` ou ``voice``; §13.1).
    default_mode: str = Field("text", pattern="^(text|voice)$")
    #: Urgência (0–100) de cada classe de notificação (§5.2) e do lembrete.
    urgency_awaits_owner: int = Field(85, ge=0, le=100)
    urgency_message: int = Field(60, ge=0, le=100)
    urgency_result_ok: int = Field(45, ge=0, le=100)
    urgency_result_fail: int = Field(60, ge=0, le=100)
    urgency_reminder: int = Field(90, ge=0, le=100)
    #: O que ele está ESPERANDO não é interrupção: notificação de uma conversa em que
    #: ele escreveu há menos disto (minutos) passa o portão mesmo com ele ocupado
    #: (rotina de foco, mic, tela cheia). Ausente continua segurando. 0 = desliga.
    #: Medido 26/11: a rotina "lazer" (foco) segurou o resultado do job que ele
    #: tinha acabado de pedir, com ele respondendo a pergunta pelo painel da aba.
    awaited_min: float = Field(15.0, ge=0, le=240)

    # ── Porteiro e redator (F3, ``core/attention/gatekeeper.py`` e ``composer.py``, §18).
    #: Nota mínima (urgência × peso) de algum item para abrir contato na volta, no fim
    #: de um turno ou no fim do silêncio. 40 e não 50: resultado de tarefa ok (45)
    #: precisa continuar abrindo contato na volta, como na F2.
    arrival_threshold: float = Field(40.0, ge=0, le=100)
    #: Daqui para cima fura o intervalo e o teto por hora, e sai (mudo) mesmo com
    #: ele ocupado. O teto do dia ninguém fura.
    urgent_threshold: float = Field(95.0, ge=0, le=100)
    #: Minutos mínimos entre dois contatos (fora o bom dia).
    min_gap_min: float = Field(30.0, ge=0, le=1440)
    #: Contatos por hora e por dia (fora o bom dia).
    max_per_hour: int = Field(2, ge=1, le=60)
    max_per_day: int = Field(8, ge=1, le=200)
    #: Gatilhos em que o modo ``voice`` pode abrir o Live falando. Fora deles, o
    #: contato sai em texto (o Neo não puxa papo em voz alta no meio do trabalho).
    voice_triggers: list[str] = Field(default_factory=lambda: ["first_of_day", "arrival", "long_return"])
    #: O bom dia segurado (janela, silêncio, ocupado) ainda sai até estes minutos
    #: depois da chegada; passou disso, vira contato comum.
    greeting_max_delay_min: float = Field(120.0, ge=0, le=1440)
    #: O bom dia cita a rotina do dia inteiro ("Hoje: o almoço das 12h…") e as horas
    #: de uso de ontem. Desligados em 27/11: às 8h, almoço, treino, jantar e lazer
    #: eram ruído (ele pediu). A rotina segue na volta dela ("como foi?").
    greeting_routine: bool = False
    greeting_yesterday: bool = False
    #: Turno do Neo em andamento conta como "ocupado" por no máximo isto (stream
    #: que não fechou não segura a fila para sempre).
    turn_busy_max_min: float = Field(10.0, ge=1, le=120)
    #: Quem escreve o contato: "llm" (slot attention_composer, com o template de
    #: reserva) ou "template" (nunca chama modelo).
    composer: str = Field("llm", pattern="^(llm|template)$")
    #: Prazo da chamada do redator; passou, sai o template.
    composer_timeout_s: float = Field(6.0, ge=1, le=60)
    #: Texto do redator maior que isto é descartado (sai o template).
    composer_max_chars: int = Field(600, ge=100, le=4000)
    #: Botão "Depois" no contato: os itens voltam para a fila por estes minutos.
    later_min: float = Field(60.0, ge=5, le=1440)
    #: Textos do redator com qualquer destes trechos (sem caixa) são recusados: sai
    #: o template. São as marcas de mensagem robótica (§20.4).
    composer_banned: list[str] = Field(default_factory=lambda: [
        "bem-vind", "bem vind", "chegou uma notificação", "recebi uma notificação",
        "você tem uma notificação", "nova notificação", "enquanto você estava fora:", "•",
        # Oferta que não está nos fatos ("quer que eu te lembre…"), medido 26/11.
        "quer que eu",
    ])
    #: Quantos dos últimos contatos o redator recebe para não repetir o começo (0 = nenhum).
    composer_recent: int = Field(3, ge=0, le=10)

    # ── Volta longa (§20.3, V1). Pedido do Daniel em 25/11: 40 min "por enquanto".
    #: Fora pelo menos isto: a volta cumprimenta (se houver assunto).
    long_return_min: float = Field(40.0, ge=5, le=1440)
    #: Segurada (ocupado na volta), a saudação ainda sai até estes minutos depois.
    long_return_max_delay_min: float = Field(20.0, ge=0, le=240)
    #: Fora pelo menos isto: abertura calorosa ("warm") em vez de curta ("light").
    long_return_warm_min: float = Field(180.0, ge=5, le=1440)
    #: Retomada do trabalho (§20.5, V3): quantas sessões de agente o contato cita (0 = não pergunta ao Mac).
    work_max: int = Field(2, ge=0, le=5)
    #: Prazo para o Mac responder o ``trabalho.retomada``; passou, o contato sai sem ele.
    work_timeout_s: float = Field(5.0, ge=1, le=30)

    # ── Rotina (F3b, ``core/presence/routine.py``, §7.2).
    #: Urgência do "como foi?" na volta de uma rotina.
    urgency_routine: int = Field(40, ge=0, le=100)
    #: A volta conta como "voltou da rotina" se cair até estes minutos do fim dela.
    routine_slack_min: float = Field(45.0, ge=0, le=240)
    #: ... e se a ausência cobriu pelo menos esta fração da janela da rotina.
    routine_min_cover: float = Field(0.5, ge=0.1, le=1.0)
    island: AttentionIsland = AttentionIsland()


#: Catálogo padrão do uso de apps (§20.8): o MESMO do ``[activity]`` do neo.toml.
_ACTIVITY_CATEGORIES: dict[str, list[str]] = {   'design': [   'com.figma.Desktop',
                  'com.adobe.*',
                  'com.bohemiancoding.sketch3',
                  'com.seriflabs.*',
                  'com.pixelmatorteam.*',
                  'com.canva.CanvaDesktop',
                  'com.lukilabs.lukiapp',
                  'com.framer.electron'],
    'code': [   'com.microsoft.VSCode',
                'com.microsoft.VSCodeInsiders',
                'com.google.antigravity',
                'com.todesktop.230313mzl4w4u92',
                'com.jetbrains.*',
                'com.apple.dt.Xcode',
                'dev.zed.Zed',
                'com.sublimetext.4',
                'co.zeit.hyper',
                'com.googlecode.iterm2',
                'com.apple.Terminal',
                'dev.warp.Warp-Stable',
                'com.github.GitHubClient',
                'com.postmanlabs.mac'],
    'office': [   'com.microsoft.Word',
                  'com.microsoft.Excel',
                  'com.microsoft.Powerpoint',
                  'com.apple.iWork.*',
                  'notion.id',
                  'md.obsidian',
                  'com.literatureandlatte.scrivener3'],
    'video': [   'com.apple.FinalCut',
                 'com.blackmagic-design.DaVinciResolve*',
                 'com.apple.iMovieApp',
                 'com.obsproject.obs-studio'],
    'audio': ['com.apple.logic10', 'com.ableton.live', 'com.apple.GarageBand10'],
    '3d': ['org.blenderfoundation.blender', 'com.maxon.cinema4d', 'com.autodesk.*'],
    'data': ['com.tableau.*', 'com.microsoft.PowerBI', 'org.jupyter.*'],
    'browser': [   'com.brave.Browser',
                   'com.google.Chrome',
                   'com.microsoft.edgemac',
                   'com.apple.Safari',
                   'org.mozilla.firefox',
                   'company.thebrowser.Browser',
                   'com.operasoftware.Opera'],
    'chat': [   'net.whatsapp.WhatsApp',
                'com.tinyspeck.slackmacgap',
                'com.hnc.Discord',
                'ru.keepcoder.Telegram',
                'com.apple.MobileSMS',
                'com.microsoft.Outlook',
                'com.apple.mail'],
    'meeting': [   'us.zoom.xos',
                   'com.microsoft.teams2',
                   'com.microsoft.teams',
                   'com.cisco.webexmeetingsapp',
                   'com.apple.FaceTime'],
    'ignore': [   'com.apple.loginwindow',
                  'neo-desktop',
                  'NeoNotificationHost',
                  'NeoNotchHost',
                  'com.apple.finder',
                  'com.apple.systempreferences',
                  'com.apple.SystemSettings',
                  'com.apple.ScreenSaver.Engine',
                  'com.apple.dock',
                  'com.apple.Spotlight']}
_ACTIVITY_LABELS: dict[str, str] = {   'design': 'design',
    'code': 'código',
    'office': 'documentos e planilhas',
    'video': 'edição de vídeo',
    'audio': 'áudio e música',
    '3d': '3D',
    'data': 'dados',
    'browser': 'navegador',
    'chat': 'conversas',
    'meeting': 'reuniões',
    'other': 'outros apps'}
_ACTIVITY_NAMES: dict[str, str] = {   'com.microsoft.VSCode': 'VS Code',
    'com.microsoft.VSCodeInsiders': 'VS Code',
    'com.google.antigravity': 'Antigravity',
    'co.zeit.hyper': 'Hyper',
    'com.todesktop.230313mzl4w4u92': 'Cursor',
    'com.figma.Desktop': 'Figma'}


class Activity(_Secao):
    """Uso de apps no Mac (docs/presence-attention-plan.md §20.8, V2).

    O Mac soma os segundos de uso por app e manda a cada ``usage_flush_s``; o core
    guarda em ``app_usage_bucket`` e tira daí o lembrete da volta longa ("1h10 no
    Figma antes de sair") e a linha de ontem do bom dia. Só bundle id, nome do app
    e segundos — nunca título de janela nem URL.
    """

    #: Desligado: o Mac não acumula (``usage_flush_s`` vai 0) e o contato não usa.
    enabled: bool = True
    #: Sem input há mais que isto, o tempo para de contar (ler sem mexer conta até aqui).
    usage_idle_s: float = Field(120.0, ge=10, le=1800)
    #: De quanto em quanto tempo o Mac manda a soma (e sempre numa saída).
    usage_flush_s: float = Field(300.0, ge=30, le=3600)
    #: Dias que os baldes ficam guardados.
    retention_days: int = Field(35, ge=1, le=365)
    #: Buraco sem uso que encerra o bloco antes da saída.
    block_gap_min: float = Field(15.0, ge=1, le=240)
    #: Até quantas horas antes da saída o bloco é procurado.
    block_lookback_h: float = Field(6.0, ge=1, le=24)
    #: Bloco menor que isto (minutos de uso) não vira assunto da volta.
    block_min_min: float = Field(20.0, ge=1, le=600)
    #: App entra no resumo com esta fração do bloco...
    block_share: float = Field(0.25, ge=0.05, le=1.0)
    #: ... ou com pelo menos estes minutos.
    app_min_min: float = Field(10.0, ge=1, le=600)
    #: Categoria de ontem com menos que isto não entra no bom dia.
    yesterday_min_min: float = Field(30.0, ge=1, le=600)
    #: Categorias que não dizem o que a pessoa fazia (não viram lembrete).
    neutral_categories: list[str] = Field(default_factory=lambda: ["browser", "chat", "meeting"])
    # Rotina observada (§20.7, V4): rollup das saídas + detector, em sombra na tela Presença.
    #: Saída menor que isto (minutos) não entra no rollup.
    absence_min_min: float = Field(20.0, ge=5, le=240)
    #: Volta mais curta que isto entre duas saídas junta as duas (desbloqueou 2 min e saiu de novo).
    absence_merge_gap_min: float = Field(5.0, ge=0, le=60)
    #: Dias que as saídas ficam guardadas (o presence_signal só guarda 14).
    absence_retention_days: int = Field(120, ge=14, le=730)
    #: Saídas que começam a até N minutos uma da outra são o mesmo padrão.
    cluster_min: float = Field(30.0, ge=5, le=180)
    #: Padrão vira candidato com pelo menos N dias...
    min_occurrences: int = Field(6, ge=2, le=60)
    #: ... e presente nesta fração dos dias observados da classe.
    min_ratio: float = Field(0.6, ge=0.1, le=1.0)
    #: Semanas olhadas para trás.
    lookback_weeks: int = Field(4, ge=1, le=16)
    #: Dia com menos minutos de estado conhecido que isto não conta (o Mac ficou desligado).
    day_min_known_min: float = Field(120.0, ge=0, le=1440)
    #: A pergunta ("é alguma rotina?") só com pelo menos N dias observados.
    ask_after_days: int = Field(21, ge=1, le=120)
    #: ``{categoria: [bundle id, ou prefixo terminado em *]}``. ``ignore`` não conta como uso.
    categories: dict[str, list[str]] = Field(default_factory=lambda: {k: list(v) for k, v in _ACTIVITY_CATEGORIES.items()})
    #: Como cada categoria aparece numa frase ("5h de código").
    category_labels: dict[str, str] = Field(default_factory=lambda: dict(_ACTIVITY_LABELS))
    #: Nome de exibição por bundle id, quando o do Mac não serve (o VS Code se chama "Code").
    app_names: dict[str, str] = Field(default_factory=lambda: dict(_ACTIVITY_NAMES))


class Scheduler(_Secao):
    """Agenda: a memória das tarefas (docs/agenda-conversa-por-tarefa-plan.md §4.8, F2)."""

    #: Quantos resultados anteriores entram no bloco de memória do turno.
    memory_recent_results: int = Field(3, ge=0, le=10)
    #: Corte de cada resultado anterior no bloco.
    memory_result_max_chars: int = Field(600, ge=100, le=4000)
    #: Teto do `[[STATE]]` guardado (corta no fim).
    state_max_chars: int = Field(4000, ge=500, le=20000)
    #: Tarefa pausada ou concluída continua no grupo "Encerradas" do desktop por N dias.
    finished_visible_days: int = Field(7, ge=0, le=90)


class Channels(_Secao):
    """Canais: as sessões que nascem do Neo, agrupadas em blocos (docs/canais-plan.md)."""

    #: O contato da atenção (bom dia, "enquanto você estava fora", "como foi o
    #: treino?") vai para o bloco do #geral da chave dele, em vez da conversa
    #: desktop mais recente. Desligado até o desktop mostrar os canais (C3): sem a
    #: vista, ele não veria nem responderia o contato.
    attention_blocks: bool = False

    # ── Roteador (C2, ``core/channels/router.py``, §5).
    #: Pergunta do Neo num bloco vale como "em aberto" por estes minutos (R2, D1).
    open_question_min: float = Field(10.0, ge=1, le=240)
    #: Ele falou num bloco há até isto: mensagem curta continua lá (R5).
    focus_min: float = Field(3.0, ge=0.5, le=60)
    #: "Curta" = até estas palavras de conteúdo (ou começa com sim/não/foi…).
    short_max_tokens: int = Field(3, ge=1, le=20)
    #: R4 (parecença por embedding): desligada até medir o acerto (D2).
    similarity_enabled: bool = False
    similarity_min: float = Field(0.34, ge=0, le=1)
    #: Bloco parado há mais que isto conta como encerrado (como o relógio do Live).
    block_idle_min: float = Field(30.0, ge=1, le=1440)
    #: Bloco encerrado há mais que isto só reabre por R1 (você escolheu) ou R3 (citou).
    reopen_max_days: float = Field(2.0, ge=0.1, le=60)
    #: R3 lê o corpo do bloco (as mensagens dele e do Neo), não só o título e as
    #: palavras do assunto. ``False`` volta ao casamento só por ``keywords``.
    body_match: bool = True
    #: Soma dos pesos (IDF no histórico: ln(conversas / conversas com a palavra)) das
    #: palavras de assunto que um bloco precisa ter para a R3 mandar para ele.
    subject_min: float = Field(3.3, ge=0.5, le=12)
    #: Palavra com peso menor que isto não entra na soma (comum demais: "ficou", "novo").
    subject_term_min: float = Field(1.5, ge=0, le=12)
    #: Pelo menos uma palavra da soma precisa pesar isto (só palavra fraca não diz o assunto).
    subject_anchor_min: float = Field(2.5, ge=0, le=12)

    # ── Juiz de contexto (R4, ``core/channels/judge.py``, docs/canais-contexto-plan.md).
    #: ``off``; ``shadow`` (o modelo vota e o voto fica gravado, mas não decide); ``on``
    #: (quando o código não tem certeza, o modelo decide pela regra de aceite: R4).
    judge_mode: Literal["off", "shadow", "on"] = "off"
    #: Prazo da chamada no texto e no Live; estourou, vale a rota do código.
    judge_timeout_s: float = Field(2.5, ge=0.3, le=20)
    judge_timeout_voice_s: float = Field(1.5, ge=0.3, le=20)
    #: Orçamento da conferência de vínculo (alguns modelos consomem tokens antes do JSON).
    judge_confirm_max_tokens: int = Field(256, ge=32, le=1024)
    #: Prazo da sombra (J2): largo, para medir a latência inteira; o prazo de verdade se
    #: aplica depois, na medida. Também é quanto o voto espera a mensagem dele ser salva.
    judge_shadow_timeout_s: float = Field(10.0, ge=1, le=60)
    #: Teto de blocos na chamada (letras A–P).
    judge_max_blocks: int = Field(6, ge=1, le=16)
    #: Os N blocos mais recentes do canal vão sempre.
    judge_recent_keep: int = Field(3, ge=0, le=16)
    #: Bloco recente com fala há até N min: certeza média do modelo vale para ele.
    judge_recent_min: float = Field(30.0, ge=1, le=1440)
    #: Bloco em que o Neo perguntou por último, sem resposta, há até N min: conta como
    #: recente e vai na chamada (a resposta tardia ao "como foi a academia?", 27/11).
    judge_question_recent_min: float = Field(240.0, ge=1, le=1440)
    #: Certeza média do modelo também vale quando o código só abriria um bloco novo (R6).
    judge_media_when_new: bool = True
    #: R2 fraca (a mensagem só é curta, sem sim/não, fora do bloco em foco) chama o
    #: modelo; ``False`` volta a R2 a decidir sozinha.
    judge_r2_weak: bool = True
    #: R5 fraca (curta, no bloco em foco, mas com palavra de assunto que ele não tem)
    #: chama o modelo; ``False`` volta a R5 a decidir sozinha.
    judge_r5_weak: bool = True
    #: Na ponte da R3, certeza média vale para outro bloco que também passou na R3.
    judge_r3_bridge_media: bool = False
    #: Recorte de cada bloco: as N mensagens mais recentes, cada uma até N caracteres,
    #: até o bloco somar N caracteres.
    judge_msgs_per_block: int = Field(6, ge=1, le=30)
    judge_msg_chars: int = Field(280, ge=40, le=4000)
    judge_block_chars: int = Field(1200, ge=200, le=20000)
    #: R3 "dividida" quando o 2º bloco soma pelo menos isto vezes o 1º.
    judge_r3_margin: float = Field(0.8, ge=0, le=1)
    #: O veredito da prévia vale para o turno por N segundos.
    judge_cache_s: float = Field(120.0, ge=0, le=3600)

    # ── Sugestões (os chips do compositor, §9).
    suggest_enabled: bool = False
    suggest_count: int = Field(3, ge=1, le=6)
    #: Os N blocos mais recentes do canal entram na chamada.
    suggest_blocks: int = Field(3, ge=1, le=10)
    suggest_max_chars: int = Field(60, ge=20, le=200)
    suggest_timeout_s: float = Field(4.0, ge=0.5, le=30)
    #: Sugestão que COMEÇA com um destes (sem acento, sem caixa) é recusada: ordem
    #: irreversível no imperativo e a voz do Neo. "o que posso apagar?" passa.
    suggest_banned: list[str] = Field(default_factory=lambda: [
        "apaga", "apague", "exclui", "exclua", "deleta", "envia", "envie", "paga", "pague",
        "compra", "compre", "transfere", "transfira", "quer que eu", "deseja que eu",
    ])


class ToolOutput(_Secao):
    """Saída grande de tool: guardar inteira, mostrar a forma (docs/saida-grande-plan.md)."""

    #: Teto do que o sandbox guarda de uma saída do ``neo_bash`` (acima disto, fica o
    #: começo, marcado como "mais de N bytes").
    capture_max_mb: float = Field(20.0, ge=1, le=200)
    #: Tamanho da prévia que vai no lugar da saída (forma do JSON, começo + fim do texto).
    preview_max_bytes: int = Field(8000, ge=1000, le=60000)
    #: Resposta logo depois de uma saída cortada, sem consultá-la → mais uma passada.
    truncation_guard: bool = True
    poda: bool = False
    poda_teto_tokens: int = Field(12000, ge=1)
    poda_rodadas_inteiras: int = Field(2, ge=2)
    servidor: bool = False
    contas: list[UUID] = Field(default_factory=list)
    servidor_limpeza_s: int = Field(900, ge=60, le=3600)
    inline_max_chars: int = Field(12000, ge=1000, le=60000)
    servidor_max_bytes: int = Field(2 * 1024 * 1024, ge=60000, le=20 * 1024 * 1024)
    servidor_retencao_h: int = Field(24, ge=1, le=168)
    #: ``output_query`` com grep numa saída guardada no servidor: até quantos trechos
    #: (um por ocorrência, com o número da linha) e o tamanho de cada um. Linha maior
    #: que isto vira uma janela em volta de cada ocorrência (fai_20261211_z3sj).
    grep_max_trechos: int = Field(20, ge=1, le=200)
    grep_trecho_chars: int = Field(300, ge=60, le=1000)
    #: Documento grande (markdown) que volta como SUMÁRIO em vez do corpo: quantos
    #: títulos o sumário lista (o corpo dos planos do Zion, ``shared/secoes_markdown.py``).
    sumario_max_titulos: int = Field(60, ge=5, le=400)

    def habilitada(self, dono: UUID | None) -> bool:
        return dono is not None and dono in self.contas


class IndiceDeContexto(_Secao):
    """Índice de conversas e limites de leitura e gravação."""

    modo: Literal["desligado", "sombra", "ligado"] = "desligado"
    provedor: Literal["openrouter"] = "openrouter"
    modelo: str = "cohere/embed-5-fast"
    dimensoes: int = Field(512, ge=1, le=16000)
    trecho_chars: int = Field(500, ge=40)
    sobreposicao_chars: int = Field(250, ge=0)
    trecho_tokens: int = Field(256, ge=16)
    max_trechos: int = Field(30, ge=1)
    user_min_chars: int = Field(60, ge=1)
    assistant_min_chars: int = Field(40, ge=1)
    lote_mensagens: int = Field(32, ge=1, le=200)
    lote_trechos: int = Field(32, ge=1, le=96)
    pausa_lote_s: float = Field(0.5, ge=0)
    intervalo_s: float = Field(15.0, gt=0)
    timeout_s: float = Field(15.0, gt=0)
    fuso_preenchimento: str = "America/Fortaleza"
    inicio_preenchimento: int = Field(100, ge=0, le=2359)
    fim_preenchimento: int = Field(530, ge=0, le=2359)
    #: Contas (id do usuário) cujo texto pode ir ao provedor, na gravação e na busca. Vazia:
    #: nenhuma. A fila guarda as mensagens de todas as contas, mas só estas são enviadas.
    contas: list[UUID] = Field(default_factory=list)
    #: Vão em toda chamada como `provider.only` e `provider.max_price`. A tarifa também
    #: calcula a reserva conferida contra o teto antes de cada chamada.
    provedores_openrouter: list[str] = Field(default_factory=lambda: ["cohere"], min_length=1)
    tarifa_max_usd_por_milhao: float = Field(0.08, gt=0)
    #: Tetos do dia (no fuso acima), cada um com a sua origem em `memoria_indice_gasto`: o
    #: trabalho de fundo não gasta o teto da busca do turno, e os arquivos não gastam o das
    #: conversas (fai_20261207_v9x5). `teto_usd_dia` é o da gravação das conversas (mensagens
    #: novas e leituras, origem `diario`); `teto_busca_usd_dia`, o do vetor da pergunta
    #: (origem `busca`); o dos arquivos fica em `arquivo_teto_usd_dia`. O preenchimento não usa
    #: nenhum deles: ele recebe o teto da execução (--teto-usd).
    teto_usd_dia: float = Field(0.02, ge=0)
    teto_busca_usd_dia: float = Field(0.01, ge=0)
    #: Mensagem que o provedor recusa espera espera_base_s, dobrando até espera_max_s, e para
    #: de ser enviada depois de tentativas_max. Falha do provedor usa a mesma espera no laço.
    tentativas_max: int = Field(5, ge=1, le=50)
    espera_base_s: float = Field(60.0, gt=0)
    espera_max_s: float = Field(3600.0, gt=0)
    #: Registra leituras de arquivo e conclusões confirmadas na conversa que as produziu.
    leituras: bool = False
    #: A indexação de conteúdo de arquivos é ativada separadamente das leituras.
    arquivos: bool = False
    arquivo_max_mb: int = Field(20, ge=1, le=500)
    arquivo_max_chars: int = Field(60_000, ge=1, le=1_000_000)
    #: Teto do dia da indexação de arquivos (origem `arquivos`). Arquivo cuja reserva sozinha
    #: passa dele fica de fora (`teto_por_arquivo`).
    arquivo_teto_usd_dia: float = Field(0.05, ge=0)
    #: Prazo da extração do texto de um arquivo. Vencido, ele fica de fora (`extracao:prazo`) e
    #: a fila segue para o próximo (fai_20261207_rier).
    arquivo_extracao_prazo_s: float = Field(120.0, gt=0)
    leitura_resumo_chars: int = Field(160, ge=40, le=500)
    busca_sombra_dono: str = ""
    busca_sombra_limite: int = Field(5, ge=1, le=30)
    busca_sombra_rrf_k: int = Field(60, ge=1, le=200)
    busca_sombra_n3: bool = False
    busca_sombra_variantes: int = Field(2, ge=0, le=8)
    rotulo_max_tokens: int = Field(600, ge=64, le=4096)
    rotulo_temperatura: float = Field(0.0, ge=0, le=1)
    #: Prazo da chamada do rótulo inteira. Vencido, o rótulo fica vazio e o diário diz "prazo".
    rotulo_prazo_s: float = Field(5.0, gt=0, le=60)
    busca_prompt_orcamento_tokens: int = Field(1200, ge=1, le=16000)
    busca_prompt_limite_n1: int = Field(8, ge=1, le=50)
    busca_prompt_limite_n2: int = Field(12, ge=1, le=50)
    busca_prompt_limite_n3: int = Field(20, ge=1, le=50)
    busca_prompt_por_conversa: int = Field(3, ge=1, le=50)
    busca_prompt_candidatos: int = Field(40, ge=1, le=200)
    busca_prompt_prazo_s: float = Field(4.0, gt=0, le=60)
    recall_distancia_maxima: float = Field(0.78, ge=0, le=2)
    #: Páginas de continuação do `conversation_recall` (cursor, ou o `before` da
    #: próxima página) que um turno pode abrir. Passado isso, a chamada não busca e
    #: o modelo pergunta se o usuário quer ver mais. Falha fai_20261205_jzy6.
    recall_paginas_por_turno: int = Field(2, ge=1, le=20)
    #: Depois do teto, o turno seguinte reabre a busca com "pode continuar", "sim",
    #: "mostra mais". Mensagem mais longa que isto não conta como esse pedido.
    recall_seguir_max_palavras: int = Field(8, ge=1, le=40)
    recall_consulta_mensagens: int = Field(160, ge=10, le=500)
    recall_consulta_trecho_chars: int = Field(1800, ge=200, le=12000)
    recall_acompanhamento_dias: int = Field(30, ge=1, le=365)
    recall_acompanhamento_itens: int = Field(12, ge=1, le=100)
    recall_acompanhamento_cabecalhos_max: int = Field(200, ge=1, le=1000)
    recall_acompanhamento_prazo_s: float = Field(5.0, gt=0, le=30)
    rotulo_por_partes: bool = False

    def _leitura_autorizada(self, user_id: UUID) -> bool:
        return self.busca_sombra_dono == str(user_id) and user_id in self.contas

    def leitura_sombra_autorizada(self, user_id: UUID) -> bool:
        return self.modo == "sombra" and self._leitura_autorizada(user_id)

    def leitura_ativa_autorizada(self, user_id: UUID) -> bool:
        return self.modo == "ligado" and self._leitura_autorizada(user_id)

    @model_validator(mode="after")
    def _validar_janelas(self) -> IndiceDeContexto:
        if self.sobreposicao_chars >= self.trecho_chars:
            raise ValueError("sobreposição deve ser menor que o trecho")
        if self.espera_base_s > self.espera_max_s:
            raise ValueError("espera_base_s deve ser menor ou igual a espera_max_s")
        inicio, fim = self.inicio_preenchimento, self.fim_preenchimento
        if inicio >= fim or inicio % 100 >= 60 or fim % 100 >= 60:
            raise ValueError("janela de preenchimento deve ter horários válidos e crescentes")
        try:
            ZoneInfo(self.fuso_preenchimento)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("fuso do índice inválido") from exc
        return self


class Preferencias(_Secao):
    por_item: bool = False
    contas: list[UUID] = Field(default_factory=list)
    chaves_gerais: list[str] = Field(default_factory=list)
    chaves_ignoradas: list[str] = Field(default_factory=list)
    assuntos: dict[str, list[str]] = Field(default_factory=dict)

    def habilitada(self, user_id: UUID | None) -> bool:
        return self.por_item and user_id in self.contas


class ConsolidadorDeEvidencias(_Secao):
    modo: Literal["desligado", "sombra", "ligado"] = "desligado"
    contas: list[UUID] = Field(default_factory=list)
    orcamento_tokens: int = Field(3000, ge=1, le=16000)

    def habilitado(self, user_id: UUID | None) -> bool:
        return self.modo != "desligado" and user_id in self.contas


class CompactacaoDeEvidencias(_Secao):
    """Mede a pressão sobre o orçamento do consolidador antes da compactação."""

    modo: Literal["desligado", "medir", "sombra", "ligado"] = "desligado"
    disparo_tokens: int = Field(3000, ge=2, le=16000)
    alvo_tokens: int = Field(1500, ge=1, le=16000)
    prazo_s: float = Field(2.0, gt=0, le=30)
    max_saida_tokens: int = Field(256, ge=16, le=2048)
    max_entrada_tokens: int = Field(6000, ge=2, le=24000)
    provedor: str = ""
    modelo: str = ""
    # Na OpenRouter, a chamada vai só a estes provedores e recusa preço acima do
    # teto (USD por milhão de tokens), como a do índice. Sem isso o gateway
    # escolhe sozinho, inclusive a faixa "priority", mais cara.
    provedores_openrouter: list[str] = Field(
        default_factory=lambda: ["google-ai-studio", "google-vertex"], min_length=1,
    )
    preco_max_entrada_usd_por_milhao: float = Field(0.30, gt=0)
    preco_max_saida_usd_por_milhao: float = Field(1.60, gt=0)

    @model_validator(mode="after")
    def _validar_orcamentos(self) -> CompactacaoDeEvidencias:
        if self.alvo_tokens >= self.disparo_tokens:
            raise ValueError("alvo da compactação deve ser menor que o disparo")
        if bool(self.provedor.strip()) != bool(self.modelo.strip()):
            raise ValueError("provedor e modelo da compactação devem ser definidos juntos")
        if self.modo in {"sombra", "ligado"} and not self.modelo.strip():
            raise ValueError("compactação em execução exige um modelo")
        if self.max_entrada_tokens < self.disparo_tokens:
            raise ValueError("teto de entrada da compactação deve cobrir o disparo")
        return self


class Skills(_Secao):
    """Ativação das skills (docs/material-do-turno-e-tabelas-plan.md §3)."""

    #: Mensagens SEGUINTES em que um anexo ou texto colado continua sendo o alvo da
    #: conversa: nelas, palavra-chave de skill que lê dado dele (financas,
    #: clientes, pks…) não carrega a skill sozinha nem obriga tool.
    material_turnos: int = Field(3, ge=0, le=20)
    #: Grupo de skills (``group:`` no SKILL.md) com até este número de membros sai
    #: no catálogo uma linha por skill; acima, uma linha só com os nomes. 0 ou 1 =
    #: sempre colapsa.
    grupo_expandido_ate: int = Field(6, ge=0, le=50)


class Tabela(_Secao):
    """Perfil de tabela no sandbox (``skills/analise-csv/scripts/tabela.py``, §4)."""

    #: Ao materializar CSV/TSV/XLSX no sandbox (file_stage), roda o perfil e manda junto.
    perfil_ao_materializar: bool = True
    #: Tempo do perfil. Acima disto ele sai PARCIAL (o agrupar lê o arquivo todo).
    perfil_tempo_max_s: float = Field(20.0, ge=1, le=120)
    #: Tamanho do perfil que vai para o contexto (corta colunas do meio, nunca o fuso).
    perfil_max_chars: int = Field(4000, ge=800, le=20000)


class Notifications(_Secao):
    """Entrega ao aparelho com confirmação (``core/notifications/device_notif_broadcaster.py``)."""

    #: Notificação que o aparelho não confirmou volta quando ele reconecta, se tiver
    #: até isto. Mais velha que isso, perdeu o momento: não volta.
    replay_window_s: float = Field(600.0, ge=30, le=7200)
    #: Teto da lista de espera por aparelho (as mais velhas saem primeiro).
    replay_max: int = Field(50, ge=5, le=500)
    #: Ao reconectar, o aparelho também recebe do BANCO o que nunca foi entregue
    #: (``delivered_at`` vazio, não segurado pelo portão) e tem até isto. A lista em
    #: memória some no reload do core e nunca existiu para o aparelho que estava fechado
    #: (fai_20261209_x32h). 0 desliga.
    replay_db_window_s: float = Field(21600.0, ge=0, le=172800)


class Delivery(_Secao):
    """A entrega de um job em camadas (docs/resposta-final-e-bastidores-plan.md).

    Conclusão (balão, voz, notch), resultado (cartão abaixo da conclusão) e
    bastidores (ⓘ do balão e nota de sistema para o cérebro).
    """

    #: Teto da conclusão que o redator escreve. Acima disto (ou com id, URL ou
    #: caminho dentro) o código pede UMA reescrita; falhando de novo, vale o fallback.
    conclusion_max_chars: int = Field(320, ge=80, le=1400)
    #: Pedir a reescrita da conclusão que saiu fora da regra (false = só registra no log).
    conclusion_retry: bool = True
    #: Na consulta concluída (sem formulário), o redator LÊ os itens para responder ao
    #: pedido. Sem eles, "me diz o que aparece na tela" virou "foi verificada e está no
    #: ar" (job a91eb8a5). Os itens seguem íntegros no cartão. false = redator às cegas.
    conclusion_reads_items: bool = True
    #: Teto da conclusão nesse modo. O redator mira `conclusion_max_chars`; a guarda só
    #: recusa acima deste (com 320, 6 de 6 respostas boas do a91eb8a5 eram jogadas fora).
    conclusion_answer_max_chars: int = Field(500, ge=80, le=1400)
    #: Quanto dos itens o redator lê (caracteres).
    conclusion_items_max_chars: int = Field(6000, ge=500, le=40000)
    #: Prints no balão. Os outros vão para os bastidores (ⓘ).
    bubble_images_max: int = Field(1, ge=0, le=6)
    #: O cartão de resultado vem ABERTO a partir deste número de itens (abaixo, fechado
    #: com a primeira linha à mostra).
    result_open_min_items: int = Field(2, ge=1, le=50)
    #: Itens à mostra no cartão aberto (o resto abre com "ver todos").
    result_preview_items: int = Field(3, ge=1, le=50)
    #: Entregas de job cujos bastidores vão como nota de sistema no histórico do
    #: cérebro (as N mais recentes da janela). Cobre o uuid da retomada, que saiu
    #: do texto do balão.
    backstage_note_last_n: int = Field(6, ge=0, le=50)
    #: Teto da nota de bastidores de UMA entrega (caracteres).
    backstage_note_max_chars: int = Field(1500, ge=200, le=8000)


_KIT_DOCUMENT = (
    "web_search", "web_fetch", "deep_read",
    "neo_bash", "neo_bash_background", "neo_write_file", "neo_read_file", "neo_list_files", "output_query",
    "file_save", "file_read", "file_list", "file_info", "file_olhar", "file_stage",
    "wm_write", "wm_read", "search_pks", "job_status",
)


class Delegation(_Secao):
    """Sessão filha: o Neo delega o trabalho pesado a uma sessão dele mesmo.

    docs/bots-sessao-filha-plan.md. O bloco do canal (o pai) só delega e repassa; o
    trabalho roda numa sessão `neo-bot-step` com kit fechado de tools e prompt de
    trabalho, e volta como entrega em camadas.
    """

    #: `off` não faz nada; `shadow` decide e escreve o briefing no diário sem delegar;
    #: `on` delega. O ícone "à parte" do compositor força a delegação fora do `off`.
    mode: Literal["off", "shadow", "on"] = "off"
    #: Teto do turno da filha (segundos), somando cobrança e espera dos jobs dela.
    step_timeout_s: int = Field(900, ge=60, le=7200)
    #: Falas do pai (só texto) que o planejador do briefing lê.
    parent_context_messages: int = Field(6, ge=0, le=40)
    #: Teto desse contexto (caracteres).
    parent_context_max_chars: int = Field(4000, ge=500, le=40000)
    #: Mensagens mais antigas do pai achadas pelas palavras do pedido (busca no texto).
    parent_search_messages: int = Field(3, ge=0, le=20)
    #: Prazo do planejador do briefing (segundos).
    brief_timeout_s: float = Field(20.0, ge=2, le=120)
    #: Teto de cada fonte citada que vai íntegra à filha (caracteres).
    brief_ref_max_chars: int = Field(3000, ge=200, le=20000)
    #: Teto do texto repassado ao pai (o cartão de resultado).
    relay_max_chars: int = Field(6000, ge=500, le=50000)
    #: Filhas rodando ao mesmo tempo por usuário. Acima disto o pedido fica no pai.
    max_running_per_user: int = Field(2, ge=1, le=10)
    #: Turnos de cobrança quando a filha termina sem `step_deliver`.
    nudge_max: int = Field(1, ge=0, le=3)
    #: De quanto em quanto tempo a etapa confere se os jobs da filha terminaram.
    quiet_poll_s: float = Field(5.0, ge=1, le=60)
    #: A porta também vale nas conversas normais (S5). Por ora, só canal.
    in_chat: bool = False
    #: Verbo de produção sem artefato só conta em mensagem com pelo menos N palavras.
    min_words_for_verb: int = Field(6, ge=1, le=40)
    #: Âncora de artefato (§5.1): palavra inteira, sem acento e minúscula.
    artifact_terms: list[str] = [
        "pdf", "doc", "docx", "documento", "planilha", "xls", "xlsx", "csv", "apresentacao", "slide",
        "slides", "relatorio", "grafico", "imagem", "imagens", "mp3", "wav", "audio", "zip", "video",
        "legenda", "tabela", "png", "jpg", "jpeg", "svg", "html", "markdown",
    ]
    #: Âncora de verbo de produção (§5.1), mesma normalização.
    produce_verbs: list[str] = [
        "monta", "montar", "gera", "gerar", "cria", "criar", "escreve", "escrever", "converte",
        "converter", "compila", "compilar", "junta", "juntar", "transforma", "transformar",
        "elabora", "elaborar", "redige", "redigir", "desenha", "compara", "comparar", "pesquisa",
        "pesquisar", "analisa", "analisar", "extrai", "extrair", "baixa", "baixar",
    ]
    #: Kit fechado de tools da filha por tipo de tarefa (§4.3). S0: cobre 30/34 turnos reais com arquivo.
    kits: dict[str, list[str]] = {"document": list(_KIT_DOCUMENT)}


class ContextoAntigo(_Secao):
    """Trechos de OUTRAS conversas no prompt do cérebro (docs/contexto-antigo-plan.md).

    Medido em 02/12: 1.655 trechos em 14 dias, 15% eram o próprio pedido de volta e, numa
    amostra lida, 1 de 25 turnos trouxe algo útil. O v2 tira o lixo certo, só deixa entrar
    quando a mensagem aponta para o passado e rotula o que entra.
    """

    #: ``sombra``: o v2 é calculado e vai ao diário, e o prompt fica o de antes.
    #: ``ligado``: só o que o v2 deixa entra, sob ``rotulo``. ``desligado``: o de antes, sem o cálculo.
    modo: Literal["desligado", "sombra", "ligado"] = "sombra"
    #: Semelhança (0–1, sobre o texto sem acento) a partir da qual o trecho é o eco do pedido
    #: atual ou repete outro trecho do mesmo turno.
    eco_semelhanca: float = Field(0.9, ge=0.5, le=1.0)
    #: Trechos que entram, no máximo, quando a mensagem aponta para o passado.
    max_trechos: int = Field(3, ge=0, le=5)
    #: A mensagem aponta para o passado ("lembra", "aquele", "o que te passei", "ontem").
    #: Regex sobre o texto sem acento e minúsculo.
    referencia_ao_passado: str = '(?<!\\w)(?<!me )(lembr(?!ete)\\w*|aquel[ae]s?|daquel[ae]s?|naquel[ae]s?|ontem|anteontem|semana passada|mes passado|outro dia|(da|na|como na|como da) (outra|ultima) vez|ja (falamos|conversamos|combinamos|vimos|fizemos|tinhamos)|a gente (ja )?(falou|conversou|combinou|viu|fez)|conversa anterior|outra conversa|de antes|de onde (parou|paramos|parei))(?!\\w)|(?<!\\w)(que|q) (eu )?(te |lhe |pra voce |para voce |pra vc |p vc )?(passei|mandei|falei|pedi|disse|enviei|contei|mostrei|cadastrei|salvei|ensinei)(?!\\w)|(?<!\\w)(voce|vc) (ja )?(me )?(fez|disse|falou|mandou|passou|mostrou|prometeu|criou|gerou|achou)(?!\\w)'
    #: Aviso ou promessa do Neo ("Estou gerando…", "Vou pesquisar a fundo…"): nunca entra.
    aviso_do_neo: str = '^(estou (gerando|pesquisando|abrindo|buscando|montando|baixando|preparando|rodando)|vou (pesquisar|buscar|montar|gerar|abrir|baixar|verificar|preparar)|a busca .{0,40}(foi iniciada|comecou)|rodando no seu navegador|pesquisa aberta|ja estou|comecei a)|(te (trago|entrego|aviso|mando) .{0,40}(assim que|quando))'
    #: Recusa do Neo: nunca entra (a recusa que se auto-alimenta, canal 2).
    recusa_do_neo: str = '^(nao posso|nao consigo|nao vou|nao e possivel|nao tenho como|infelizmente,? nao)'
    #: Título do bloco quando ``modo = "ligado"``.
    rotulo: str = 'Trechos de conversas antigas (referência: use só se servir a este pedido; não é regra nem decisão)'


class Entrega(_Secao):
    recusas_validacao_max: int = Field(2, ge=1, le=10)
    extensoes_artefato: tuple[str, ...] = (
        "htm", "html", "css", "js", "json", "jpg", "jpeg", "png", "gif", "svg",
        "webp", "zip", "pdf", "md", "txt", "csv", "py", "sh", "xls", "xlsx", "ods",
    )
    #: Marcador com id que não existe, quase igual ao de um arquivo do turno: o modelo
    #: copiou errado e o código corrige (UUIDs diferentes não chegam perto disso).
    id_copiado_min_semelhanca: float = Field(0.85, ge=0.7, le=1)
    retentativas_sem_conteudo: int = Field(1, ge=0, le=3)
    portao_max_recusas: int = Field(3, ge=0, le=10)
    portao_passos_extras: int = Field(8, ge=0, le=30)
    portao_nao_vistas_max: int = Field(2, ge=0, le=10)
    evidencia_max_tentativas: int = Field(2, ge=1, le=10)
    leituras_max: int = Field(64, ge=4, le=512)
    leituras_validade_s: int = Field(180, ge=10, le=3600)
    protocolo_max_tentativas: int = Field(2, ge=1, le=5)
    redacao_max_reescritas: int = Field(1, ge=0, le=1)
    material_max_chars: int = Field(12000, ge=1000, le=100000)
    cobertura_ordem_min_blocos: int = Field(5, ge=2, le=100)
    rodadas_sem_avanco_max: int = Field(0, ge=0, le=100)
    limpar_restricoes: bool = True


class Resposta(_Secao):
    bullets_max: int = Field(7, ge=1, le=30)
    titulos_min_chars: int = Field(1200, ge=100, le=20000)
    titulos_min_partes: int = Field(3, ge=2, le=10)
    andamento_max_chars: int = Field(280, ge=50, le=2000)
    guarda_turno_modo: Literal["off", "sombra"] = "sombra"


class Composicao(_Secao):
    enabled: bool = False
    #: Mensagem do turno que pede NOME/LEGENDA em cada item (regex sobre o texto sem
    #: acento e minúsculo). Com ela, `titulo` sem `rotulos` é recusado: no caso
    #: 89ff536d o Neo pôs "os nomes de cada imagem, ao lado direito" como título.
    #: Medido em 02/12 nas 71 mensagens das conversas com composição: casa só essa.
    pede_rotulos: str = (
        r"(?<!\w)(rotul\w*|legend\w*|labels?|etiquet\w*)(?!\w)"
        r"|(?<!\w)nomes?(?!\w)[^.?!]{0,40}(?<!\w)(cada|ao lado|embaixo|abaixo|em baixo|do lado)(?!\w)"
        r"|(?<!\w)identific\w*[^.?!]{0,20}(?<!\w)cada(?!\w)"
    )
    enabled_users: list[str] = Field(default_factory=list)
    concurrency: int = Field(4, ge=1, le=8)
    sources_per_item: int = Field(2, ge=1, le=6)
    collection_seconds: int = Field(30, ge=1, le=120)
    attempt_seconds: int = Field(10, ge=1, le=60)
    max_media_bytes: int = Field(8388608, ge=1024, le=33554432)
    max_pixels: int = Field(8000000, ge=1024, le=16000000)
    max_items: int = Field(24, ge=1, le=48)
    #: Fotos que já estão na conversa (``composicao_fotos``): quantas cabem numa imagem, o
    #: tamanho aceito de cada arquivo (foto de celular passa dos tetos de download) e o lado
    #: em que ela é reduzida antes de montar.
    arquivos_max: int = Field(40, ge=1, le=80)
    arquivo_max_bytes: int = Field(26214400, ge=1024, le=52428800)
    arquivo_max_pixels: int = Field(25000000, ge=1024, le=60000000)
    arquivo_lado_max: int = Field(1600, ge=200, le=4000)
    #: Largura do mosaico de fotos sem largura pedida, e o teto do PNG que sai.
    mosaico_largura: int = Field(1800, ge=400, le=4000)
    max_png_bytes: int = Field(20971520, ge=1024, le=52428800)
    default_width: int = Field(1500, ge=100)
    default_height: int = Field(650, ge=100)
    default_columns: int = Field(6, ge=1)
    thumbnail_width: int = Field(800, ge=100, le=1920)
    #: Resolvedor (docs/composicao-como-tool-do-cerebro-f0.md §7): idiomas da busca
    #: pelo nome, em ordem; o segundo só entra para o nome que o primeiro não achou.
    busca_idiomas: list[str] = Field(default_factory=lambda: ["pt", "en"])
    candidatos_por_item: int = Field(7, ge=1, le=20)
    #: Entidades por consulta (o teto do Wikidata é 50).
    wikimedia_lote: int = Field(50, ge=1, le=50)
    wikimedia_tentativas: int = Field(4, ge=1, le=8)
    #: Espera máxima aceita de um Retry-After; acima disso a etapa desiste.
    retry_after_max_s: float = Field(30.0, gt=0, le=120)
    #: Prazo de uma consulta SPARQL antes de cair na API (o serviço oscilou de 0,03 a 43 s na F0).
    sparql_segundos: float = Field(12.0, gt=0, le=60)
    #: Sem resposta do SPARQL nesse tempo, a API do MediaWiki começa em paralelo e vale
    #: a primeira que responder.
    sparql_recurso_s: float = Field(3.0, gt=0, le=30)
    #: Prazo total da resolução de uma lista (busca, fatos e imagens dos artigos).
    resolucao_segundos: float = Field(30.0, gt=0, le=120)
    #: Requisições simultâneas à API do MediaWiki no caminho de recurso.
    wikimedia_concorrencia: int = Field(2, ge=1, le=8)
    #: Validade do cache de buscas e entidades no Postgres. 0 desliga o cache.
    cache_dias: int = Field(30, ge=0, le=365)
    #: Lista-fonte com filtro ("todos os clubes do Brasil"): fração mínima dos itens da
    #: lista que precisa ter a relação achada com o filtro para o servidor apontar o que
    #: falta. Abaixo dela, a relação direta dá lugar ao salto por uma entidade no meio.
    filtro_min_fracao: float = Field(0.6, gt=0, le=1)
    #: Lista-fonte: um tipo direto (P31) entra no filtro das ligadas da página quando
    #: cobre essa fração dos itens da lista (a F0 mediu com metade: 12/12 países).
    lista_tipo_min_fracao: float = Field(0.5, gt=0, le=1)
    #: Lista "todos de X": se a conferência achar mais que isso faltando, o artigo é largo
    #: demais para ser a lista do grupo e nada é apontado.
    lista_faltando_max: int = Field(24, ge=1, le=200)
    #: Sem artigo pela entidade do grupo, quantos resultados da busca da Wikipédia o
    #: servidor testa até achar um que ligue a maioria dos itens.
    lista_artigos_max: int = Field(3, ge=1, le=8)
    #: lista="nomeada" só vale quando essa fração dos itens aparece nas mensagens do
    #: usuário (prefixo de uma palavra própria do item: "sueca" ↔ "Suécia").
    nomeada_min_fracao: float = Field(0.5, gt=0, le=1)
    #: Quantas mensagens do usuário, das mais recentes, contam como "o que ele escreveu".
    nomeada_mensagens: int = Field(6, ge=1, le=30)

    def accepts_new(self, user_id: Any) -> bool:
        return self.enabled and (not self.enabled_users or str(user_id) in self.enabled_users)


class Conectores(_Secao):
    """F10 — conectores especializados da pesquisa. Cada um só liga depois do aceite."""

    #: ``neo_imagem_licenciada``: imagens com licença aberta (Openverse).
    openverse: bool = False
    #: ``neo_dado_oficial``: IPCA, INPC, IGP-M, Selic e câmbio PTAX nas APIs do BCB e do IBGE.
    dados_oficiais: bool = False
    #: Prazo de cada chamada às APIs, em segundos.
    prazo_s: float = Field(15.0, ge=3, le=60)
    #: Imagens devolvidas quando o pedido não diz quantas.
    openverse_itens: int = Field(5, ge=1, le=10)
    #: Arquivos cujo começo é lido para provar que o link é uma imagem; o resto sai "não conferido".
    openverse_conferir_max: int = Field(8, ge=0, le=20)
    #: Prazo de ler o começo de UM arquivo de imagem, em segundos.
    conferir_prazo_s: float = Field(6.0, ge=1, le=30)
    #: Valores de uma série numa resposta (intervalo maior devolve os mais recentes).
    dados_pontos_max: int = Field(24, ge=1, le=120)
    #: ``neo_codigo_trecho`` e ``neo_codigo_versoes``: repositório oficial, versão exata,
    #: trecho com permalink (clone raso no sandbox) e releases com estável e prévia separadas.
    codigo: bool = False
    #: Prazo do ``git ls-remote`` (tags e branches), em segundos.
    codigo_refs_timeout_s: int = Field(30, ge=5, le=120)
    #: Prazo do clone raso, em segundos.
    codigo_clone_timeout_s: int = Field(150, ge=20, le=600)
    #: Repositório acima disto (tamanho que o GitHub informa, com histórico, em MB) só é
    #: lido com ``caminho``: clone esparso daquela pasta. Um filtro de blob não serve:
    #: com checkout completo o git baixa os blobs do mesmo jeito (medido em 02/12).
    codigo_repo_grande_mb: int = Field(1500, ge=50, le=100_000)
    #: Linhas de definição lidas do ``git grep`` antes de ordenar.
    codigo_achados_max: int = Field(400, ge=10, le=5000)
    #: Trechos devolvidos por pedido.
    codigo_trechos_max: int = Field(3, ge=1, le=10)
    #: Linhas de um trecho; bloco maior sai cortado, com o permalink para o resto.
    codigo_trecho_linhas_max: int = Field(80, ge=5, le=400)
    #: Pasta do sandbox (relativa ao /workspace) onde ficam os clones.
    codigo_pasta: str = Field("codigo", min_length=1, max_length=80)
    #: Versões listadas (releases e registro).
    codigo_versoes_max: int = Field(10, ge=1, le=50)


class Pesquisa(_Secao):
    """Pesquisa na web com o GPT Researcher sobre a busca do Neo.

    docs/pesquisa-web-implementacao-plan.md. O Neo busca, lê e paga o LLM; o
    contêiner ``neo-research`` só planeja e redige.
    """

    #: Liga as rotas internas ``/internal/pesquisa`` (retriever) e ``/internal/llm``
    #: (proxy de LLM) usadas pelo ``neo-research``. Desligadas, respondem 404.
    internos: bool = False
    #: Fontes diferentes que o retriever entrega a UMA pesquisa, somando todas as
    #: subconsultas. Atingido o teto, ele devolve lista vazia: quem limita é o
    #: código, não a configuração do SDK.
    fontes_max: int = Field(8, ge=1, le=60)
    #: Caracteres de cada fonte entregue ao GPT Researcher.
    leitura_max_chars: int = Field(12000, ge=1000, le=100000)
    #: Fontes lidas por subconsulta quando o pedido não diz quantas.
    resultados_por_subconsulta: int = Field(3, ge=1, le=10)
    #: Tokens (entrada + saída) que o proxy de LLM aceita por pesquisa. Passou,
    #: responde 429 e a pesquisa para: é o teto de custo, decidido em código.
    tokens_max_por_pesquisa: int = Field(200000, ge=1000, le=5_000_000)
    #: Teto do ``max_tokens`` na retentativa de resposta vazia (o DeepSeek gasta o
    #: orçamento raciocinando e volta sem conteúdo em ~1 de 4 chamadas longas).
    retentativa_max_tokens: int = Field(8000, ge=500, le=64000)
    #: Piso do ``max_tokens`` da retentativa. Dobrar não basta quando o pedido é
    #: curto: no aceite da F2 (01/12) um pedido de 200 tokens voltou vazio duas
    #: vezes, porque o raciocínio comeu 200 e depois 400.
    retentativa_min_tokens: int = Field(4000, ge=500, le=64000)

    #: Itens que se ACHAM com `web_search` + `web_fetch`, não se pesquisam: se o tema
    #: da `web_pesquisa` COMEÇA por um destes, a tool recusa na hora e manda buscar
    #: direto. Caso 9dbdc459 (02/12): "pesquisa a letra da música e coloca no PDF"
    #: abriu um job de 88 s para ler uma página que uma busca + um fetch resolvem em
    #: segundos. O usuário diz "pesquisa" para tudo; o que decide é o que ele quer
    #: de volta (um item, não uma síntese).
    item_pontual: list[str] = [
        "letra", "cifra", "tablatura", "link", "url", "vídeo", "video", "mp3",
        "imagem", "foto", "ícone", "icone", "logo", "logotipo", "brasão", "brasao",
    ]

    # ── F4: a tool `web_pesquisa` e o job ─────────────────────────────────
    #: Onde o neo-core alcança o neo-research (rede research-net).
    servico_url: str = "http://neo-research:8090"
    #: Tamanho de cada profundidade, na régua de um agente de pesquisa de big tech:
    #: a curta é a resposta de busca com fontes (Perplexity, busca do ChatGPT), a
    #: completa é o modo "pesquisa", e a profunda é o relatório de Deep Research
    #: (dezenas de fontes, milhares de palavras). Antes (F4, 01/12) eram 400/900/1800
    #: palavras e 8/14/24 fontes, pequeno demais: o E2E 438ff5dd teve o teto de 14
    #: fontes atingido no meio da 2ª subconsulta.
    #: Prazo, contado de quando o serviço ACEITA a pesquisa. Passou: DELETE no
    #: serviço (o gasto para) e desfecho `timeout`.
    prazo_curta_s: int = Field(240, ge=30, le=3600)
    prazo_completa_s: int = Field(900, ge=60, le=7200)
    prazo_profunda_s: int = Field(2400, ge=60, le=10800)
    #: Teto de palavras do relatório (o prompt do Neo trata como máximo).
    palavras_curta: int = Field(700, ge=100, le=5000)
    palavras_completa: int = Field(1800, ge=100, le=8000)
    palavras_profunda: int = Field(5000, ge=100, le=15000)
    #: Subconsultas que o GPT Researcher planeja.
    subconsultas_curta: int = Field(4, ge=1, le=12)
    subconsultas_completa: int = Field(7, ge=1, le=20)
    subconsultas_profunda: int = Field(12, ge=1, le=30)
    #: Teto de fontes desta pesquisa por profundidade (no lugar do `fontes_max`).
    #: As fontes por subconsulta saem daqui (teto ÷ subconsultas, arredondado para
    #: cima), para as subconsultas conseguirem chegar ao teto.
    fontes_curta: int = Field(15, ge=1, le=150)
    fontes_completa: int = Field(30, ge=1, le=150)
    fontes_profunda: int = Field(60, ge=1, le=150)
    #: Caracteres de CADA fonte entregues ao GPT Researcher, por profundidade (no
    #: lugar do `leitura_max_chars`), escolhidos pela relevância à subconsulta
    #: (core/pesquisa/leitura.py). Com 12.000 pelo começo da página, a comparação
    #: oficial do RabbitMQ (53 mil) chegou só com a introdução (E2E d678d01f).
    leitura_curta: int = Field(12000, ge=1000, le=200000)
    leitura_completa: int = Field(25000, ge=1000, le=200000)
    leitura_profunda: int = Field(40000, ge=1000, le=200000)
    #: Página com menos palavras que isto em texto corrido (linhas de 8+ palavras)
    #: é só navegação (índice, menu, tags) e não vira fonte.
    leitura_min_palavras: int = Field(120, ge=0, le=5000)
    #: Teto de tokens (entrada + saída) no proxy por profundidade, no lugar do
    #: `tokens_max_por_pesquisa` (que fica para o job sem profundidade, a régua).
    tokens_curta: int = Field(300_000, ge=1000, le=10_000_000)
    tokens_completa: int = Field(800_000, ge=1000, le=10_000_000)
    tokens_profunda: int = Field(2_000_000, ge=1000, le=10_000_000)
    #: O que se soma a cada NOME do tema para descobrir o site oficial dele
    #: ("kafka official documentation" → kafka.apache.org). Em inglês: a
    #: documentação de software é escrita em inglês.
    oficiais_consulta_extra: str = "official documentation"
    #: Termo da busca `site:` quando a subconsulta não traz termo técnico nenhum
    #: ("PostgreSQL versus MySQL: diferenças e vantagens"): "postgresql features"
    #: trouxe a matriz de recursos do projeto.
    oficiais_termo_padrao: str = "features"
    #: Nomes do tema cujo site oficial é procurado (1 busca cada, 1 vez por pesquisa).
    oficiais_nomes_max: int = Field(4, ge=1, le=10)
    #: Sites oficiais em que cada subconsulta busca (`site:host`, 1 busca cada).
    oficiais_sites_max: int = Field(3, ge=1, le=10)
    #: Buscas ao mesmo tempo dentro de UMA pesquisa (retriever). O SDK dispara as
    #: subconsultas juntas, e cada uma faz até 3 buscas: no E2E a6fbe5df foram
    #: ~24 em segundos, o ddgs deu timeout e as 5 buscas `site:` falharam.
    buscas_em_paralelo: int = Field(3, ge=1, le=20)
    #: Novas tentativas de uma busca em que nenhum backend respondeu, e a espera
    #: antes de cada uma (fora da fila de buscas).
    buscas_retentativas: int = Field(1, ge=0, le=3)
    buscas_retentativa_s: float = Field(3.0, ge=0, le=30)
    #: Sem exigência de fonte no pedido, preferir o site do próprio assunto e as
    #: fontes de referência (tier 1 e 2), com 1 busca `site:` a mais por
    #: subconsulta quando o tema tem site oficial (decisão do Daniel, 01/12).
    preferencia_padrao: bool = True
    #: Nomes do tema cujo site oficial é procurado nesse modo (1 busca cada, 1 vez
    #: por pesquisa; tema sem site, como "Revolução Industrial", gasta só isso).
    preferencia_nomes_max: int = Field(3, ge=1, le=10)
    #: Tema sem site oficial: busca na API da Wikipédia o artigo do tema e o da
    #: subconsulta. A busca comum trazia brainly e sites de vestibular (F5, P2.c5).
    referencia_busca_extra: bool = True
    #: Wikipédia em que essa busca acontece (pt.wikipedia.org): o filtro BM25 do GPT
    #: Researcher mede contra subconsultas em português e descarta texto em inglês.
    referencia_wiki: str = "pt"
    #: Sites de lição pronta, slide de aluno e cursinho que ocupavam a cota de fonte
    #: quando a busca não trazia referência (P2.c5: brainly, gauthmath, slideshare,
    #: prezi, blogs de vestibular; medido em 84 pesquisas de produção). Resultado
    #: de um destes hosts NÃO é lido, nem para completar a cota. Casa por sufixo.
    #: Tema sem site oficial e com referência (tier 1–2) entre os candidatos da
    #: subconsulta: só se lê a referência e a página sobre o tema inteiro. A lista de
    #: ``ruido_hosts`` pega a classe conhecida; isto pega a cauda.
    referencia_estrita: bool = True
    ruido_hosts: tuple[str, ...] = (
        "brainly.com.br", "brainly.com", "gauthmath.com", "pickscribe.com", "prezi.com",
        "slideshare.net", "pt.slideshare.net", "passeidireto.com", "studocu.com", "scribd.com",
        "coursehero.com", "chegg.com", "quizlet.com", "teachy.com.br", "escreva.ai",
        "blogdoenem.com.br", "blogdoead.com.br", "querobolsa.com.br", "bolsamais.com.br",
        "descomplica.com.br", "preparaenem.com", "vestibulandoweb.com.br",
        "educamaisbrasil.com.br", "toexceed.com.br",
    )
    #: Se o tema ou o pedido cita um destes termos, o filtro de ruído não age
    #: ("questões do ENEM" quer justamente o cursinho). Cadastro e site oficial
    #: do tema também ficam isentos.
    ruido_liberado_por: tuple[str, ...] = ("enem", "vestibular", "cursinho", "brainly", "prezi", "slideshare")
    #: Tempo de uma subconsulta no retriever (busca + leitura). Abaixo dos 90 s
    #: em que o plugin do neo-research desiste e repete o pedido: no E2E
    #: a974103b a repetição achou as vagas presas, voltou vazia, e a 1ª chamada
    #: gravou 4 fontes no diário depois da entrega.
    subconsulta_prazo_s: float = Field(80.0, ge=10, le=600)
    #: F6 — notícias. Itens que a pesquisa de notícias entrega, no máximo.
    noticias_itens_max: int = Field(5, ge=1, le=20)
    #: Manchetes que cada fonte do cadastro dá à pesquisa (as mais novas da janela).
    noticias_por_fonte: int = Field(6, ge=1, le=30)
    #: Fontes do cadastro consultadas por pesquisa.
    noticias_fontes_max: int = Field(40, ge=1, le=100)
    #: Páginas lidas (e gravadas no diário) antes de o redator escolher os itens.
    noticias_leituras_max: int = Field(12, ge=1, le=40)
    #: Fontes cadastradas lidas em paralelo.
    noticias_coleta_paralela: int = Field(6, ge=1, le=20)
    #: Caracteres de cada página que o redator de notícias recebe.
    noticias_trecho_chars: int = Field(1500, ge=200, le=8000)
    #: Teto de tokens da resposta do redator de notícias.
    noticias_redacao_tokens: int = Field(1500, ge=300, le=8000)
    #: Prazo da chamada do redator de notícias.
    noticias_redacao_prazo_s: float = Field(120.0, ge=10, le=900)
    #: Espera máxima na fila do serviço (429 = outra pesquisa rodando) antes de
    #: desistir. Não conta no prazo da pesquisa.
    espera_vez_max_s: int = Field(600, ge=10, le=3600)
    #: Intervalo entre as consultas do runner ao estado da pesquisa.
    consulta_intervalo_s: float = Field(3.0, ge=0.1, le=60)
    #: Serviço sem responder por mais que isto (contêiner caído) vira `failed`.
    servico_fora_max_s: int = Field(90, ge=5, le=1800)
    #: Relatório até este número de palavras VISÍVEIS (sem os endereços dos links)
    #: vai inteiro no chat; acima, vai até o último parágrafo que cabe, com o aviso
    #: da aba Pesquisas. Medir em caracteres cortava a resposta: no E2E 438ff5dd,
    #: 731 palavras davam 8.806 caracteres (40% eram URLs) e o limite de 6.000 tirou
    #: do chat justamente "quando cada um vale a pena".
    entrega_integral_max_palavras: int = Field(6000, ge=100, le=50000)

    # ── F5: conferência na entrega ────────────────────────────────────────
    #: Relatório com menos palavras de corpo (sem títulos, links e a seção de
    #: lacunas) sai como "parcial": o motor antigo marcava como concluídos
    #: "relatórios" de 40 a 57 palavras quando a redação falhava (F1).
    conferencia_corpo_min_palavras: int = Field(80, ge=0, le=2000)

    conectores: Conectores = Conectores()


class LoteDeBusca(_Secao):
    """Busca por item: uma busca por item da lista, em paralelo (docs/busca-por-item-plan.md)."""

    #: Quando ``neo_buscar_por_item`` entra na mesa do cérebro: ``sempre`` ou ``nunca``.
    mesa: Literal["nunca", "sempre"] = "nunca"
    #: Itens por pedido. Acima disso a tool recusa e manda dividir.
    itens_max: int = Field(40, ge=2, le=200)
    #: Itens buscados ao mesmo tempo no lote inteiro.
    concorrencia: int = Field(4, ge=1, le=16)
    #: Chamadas simultâneas ao Openverse: a API anônima tem cota baixa.
    concorrencia_openverse: int = Field(1, ge=1, le=8)
    #: Itens resolvidos juntos no Wikidata. O grupo seguinte é resolvido enquanto os
    #: itens do anterior já baixam. Menor que 6 enfraquece o desempate pelo tipo da lista.
    grupo: int = Field(12, ge=2, le=50)
    #: Prazo de UMA tentativa de um item numa fonte, em segundos.
    tentativa_s: float = Field(15.0, ge=1, le=120)
    #: Repetições na mesma fonte quando ela estoura ou cai (a cota não se repete).
    tentativas_transitorias: int = Field(2, ge=0, le=5)
    #: Espera antes de repetir, em segundos, vezes o número da repetição.
    espera_s: float = Field(1.0, ge=0, le=30)
    #: Quanto o turno espera. Depois, entrega o que tem e o resto segue em Tarefas.
    prazo_turno_s: float = Field(75.0, ge=1, le=300)
    #: Prazo do lote inteiro, contando o segundo plano.
    prazo_total_s: float = Field(600.0, ge=10, le=3600)
    #: Espera quando a Wikimedia responde 429 sem dizer por quanto tempo, em segundos.
    pausa_s: float = Field(20.0, ge=0, le=300)
    #: Maior pausa aceita, e quantas por lote antes de a fonte sair da escada.
    pausa_max_s: float = Field(60.0, ge=0, le=600)
    pausas_max: int = Field(3, ge=0, le=20)
    #: Candidatos olhados por item no Openverse e na busca de imagens.
    candidatos: int = Field(8, ge=1, le=20)
    #: Candidatos baixados por item em cada fonte, no máximo.
    downloads_por_fonte: int = Field(3, ge=1, le=10)
    #: Nome que serve para várias coisas: vale a entidade com página em pelo menos tantos
    #: projetos da Wikimedia, e tantas vezes mais que a segunda. Senão, fica ambíguo.
    notoriedade_min: int = Field(20, ge=1, le=500)
    notoriedade_razao: float = Field(3.0, ge=1, le=50)
    #: Menor lado aceito numa foto, em pixels (abaixo disso é miniatura ou ícone).
    imagem_lado_min: int = Field(200, ge=16, le=2000)


class Cobertura(_Secao):
    """Cobertura do conjunto: o turno só se diz completo quando cada item pedido tem
    desfecho (docs/cobertura-do-conjunto-plan.md).

    Não há teto de itens nem de reaberturas: o que limita é o orçamento do Mac
    (``[cerebro] atuacao_max_*``), o espaço no prompt (``prompt_chars``) e o avanço
    (uma reabertura que não leu item novo encerra).
    """

    #: ``sombra`` calcula e só escreve no diário; ``ligado`` reabre e completa a
    #: resposta; ``desligado`` não calcula nada.
    modo: Literal["desligado", "sombra", "ligado"] = "sombra"
    #: Espaço total, no prompt da retomada, para a última leitura de cada item do
    #: conjunto que saiu da janela de passos (§4.2). O que não couber fica pendente.
    prompt_chars: int = Field(60_000, ge=0, le=400_000)


class VisaoDeArquivos(_Secao):
    """Limites de leitura das imagens enviadas ao modelo de visão."""

    imagens_por_chamada: int = Field(4, ge=1, le=12)
    origem_max_bytes: int = Field(26_214_400, ge=1024, le=52_428_800)
    origem_max_pixels: int = Field(25_000_000, ge=1024, le=60_000_000)
    envio_max_bytes: int = Field(4_194_304, ge=1024, le=4_194_304)
    jpeg_lado_max: int = Field(2000, ge=200, le=2000)
    jpeg_qualidade: int = Field(88, ge=55, le=88)


class BuscaArquivos(_Secao):
    """Limites de busca no disco do usuário e atualização do índice."""

    limite_padrao: int = Field(20, ge=1, le=100)
    limite_resultados: int = Field(100, ge=1, le=100)
    idade_indice_max_segundos: int = Field(1800, ge=1, le=86400)


class BuscaVisual(_Secao):
    """Orçamento de enumeração, conferência local e envio de miniaturas."""

    habilitada: bool = True
    modelo_habilitado: bool = True
    prazo_s: float = Field(15, gt=0, le=60)
    max_imagens: int = Field(300, ge=1, le=2000)
    limiar_confirma: float = Field(0.6, gt=0, le=1)
    limiar_descarta: float = Field(0.0, ge=0, lt=1)
    limiar_por_rotulo: dict[str, float] = Field(
        default_factory=lambda: {"cat": 0.25, "dog": 0.20, "penguin": 0.60},
    )
    ocr_nivel: Literal["rapido", "preciso"] = "rapido"
    modelo_max_imagens: int = Field(6, ge=0, le=20)
    miniatura_lado_px: int = Field(512, ge=32, le=1024)
    miniaturas_max_bytes: int = Field(600_000, ge=0, le=900_000)
    modelo_paralelo: int = Field(3, ge=1, le=8)
    modelo_prazo_s: float = Field(20, gt=0, le=60)

    @model_validator(mode="after")
    def validar_limiares(self) -> "BuscaVisual":
        if not all(
            self.limiar_descarta < limiar <= 1
            for limiar in (self.limiar_confirma, *self.limiar_por_rotulo.values())
        ):
            raise ValueError("limiares de confirmação precisam superar o de descarte e ser no máximo 1")
        return self


class ModeloBancadaConversacional(_Secao):
    id: str
    provedor: str


class BancadaConversacional(_Secao):
    silencio_base_ms: int = Field(800, gt=0, le=3000)
    smart_turn_ms: list[int] = Field(default_factory=lambda: [350, 400, 500])
    pausa_maxima_ms: int = Field(1500, gt=0, le=4000)
    quadro_replay_ms: int = Field(20, gt=0, le=200)
    cauda_replay_ms: int = Field(2000, ge=0, le=10000)
    timeout_replay_s: float = Field(90, gt=0, le=300)
    modelos: list[ModeloBancadaConversacional] = Field(default_factory=list)
    timeout_modelo_s: float = Field(15, gt=0, le=60)
    max_tokens_saida: int = Field(128, gt=0, le=512)
    max_bytes_cabecalho: int = Field(384, ge=100, le=2048)


class SombraConversacional(_Secao):
    janela: int = Field(6, ge=1, le=12)
    janela_chars: int = Field(360, ge=40, le=600)
    candidatos_lexicais: int = Field(4, ge=1, le=8)
    candidatos_pks: int = Field(4, ge=1, le=8)
    evidencias_chars: int = Field(220, ge=40, le=320)
    turno_chars: int = Field(2400, ge=128, le=4096)
    timeout_contexto_s: float = Field(0.75, gt=0, le=5)
    timeout_servico_s: float = Field(18, gt=0, le=60)
    simultaneos: int = Field(2, ge=1, le=8)


class BotConversacional(_Secao):
    f0: BancadaConversacional = BancadaConversacional()
    f1: SombraConversacional = SombraConversacional()


class Clima(_Secao):
    """Previsão no ``get_weather`` (docs/busca-rapida-paralela-e-suficiencia-plan.md, F1).

    Sem previsão a tool só dizia o tempo de agora, e "vai chover mais tarde?" ia
    para a web: 8 rodadas e 78 s na session-b8a91f73.
    """

    #: Horas de previsão por hora, a partir da hora atual. 0 = sem previsão por hora.
    previsao_horas: int = Field(24, ge=0, le=72)
    #: Dias de previsão diária, contando hoje (7 cobre "no sábado?" e "semana que vem").
    #: 0 = sem previsão diária.
    previsao_dias: int = Field(7, ge=0, le=16)
    #: Horas de cada bloco da previsão por hora. O modelo não precisa da série hora a hora.
    bloco_horas: int = Field(3, ge=1, le=12)
    #: Chance de chuva (%) a partir da qual a hora entra na lista das horas com chance alta.
    chance_alta: int = Field(50, ge=1, le=100)


class Ajustes(_Secao):
    bot_conversacional: BotConversacional = BotConversacional()
    visao_de_arquivos: VisaoDeArquivos = VisaoDeArquivos()
    composicao: Composicao = Composicao()
    lote: LoteDeBusca = LoteDeBusca()
    cobertura: Cobertura = Cobertura()
    entrega: Entrega = Entrega()
    resposta: Resposta = Resposta()
    teto_adaptativo: AprendizadoDoTeto = AprendizadoDoTeto()
    navegador: Navegador = Navegador()
    trabalho: Trabalho = Trabalho()
    cerebro: Cerebro = Cerebro()
    agente: Agente = Agente()
    roteador: Roteador = Roteador()
    openrouter: OpenRouter = OpenRouter()
    web: Web = Web()
    clima: Clima = Clima()
    pesquisa: Pesquisa = Pesquisa()
    faxina: Faxina = Faxina()
    comando_no_computador: ComandoNoComputador = ComandoNoComputador()
    busca_arquivos: BuscaArquivos = BuscaArquivos()
    busca_visual: BuscaVisual = BuscaVisual()
    grpc: Grpc = Grpc()
    transcricao: Transcricao = Transcricao()
    video: Video = Video()
    audio: Audio = Audio()
    jobs: Jobs = Jobs()
    zion: Zion = Zion()
    crew: Crew = Crew()
    crew_workspace: CrewWorkspace = CrewWorkspace()
    crew_stage: CrewStage = CrewStage()
    suporte: Suporte = Suporte()
    email_watch: EmailWatch = EmailWatch()
    email: Email = Email()
    liberacao: Liberacao = Liberacao()
    catalogo: CatalogoDeModelos = CatalogoDeModelos()
    noticias: Noticias = Noticias()
    musica: Musica = Musica()
    wake_word: WakeWord = WakeWord()
    presence: Presence = Presence()
    attention: Attention = Attention()
    activity: Activity = Activity()
    channels: Channels = Channels()
    scheduler: Scheduler = Scheduler()
    tool_output: ToolOutput = ToolOutput()
    indice: IndiceDeContexto = IndiceDeContexto()
    preferencias: Preferencias = Preferencias()
    consolidador: ConsolidadorDeEvidencias = ConsolidadorDeEvidencias()
    compactacao: CompactacaoDeEvidencias = CompactacaoDeEvidencias()
    skills: Skills = Skills()
    tabela: Tabela = Tabela()
    notifications: Notifications = Notifications()
    delivery: Delivery = Delivery()
    delegation: Delegation = Delegation()
    contexto_antigo: ContextoAntigo = ContextoAntigo()


def caminho() -> Path:
    return Path(os.environ.get("NEO_AJUSTES") or ARQUIVO_PADRAO)


def _mesclar(base: dict[str, Any], por_cima: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for chave, valor in por_cima.items():
        if isinstance(valor, dict) and isinstance(out.get(chave), dict):
            out[chave] = _mesclar(out[chave], valor)
        else:
            out[chave] = valor
    return out


def ler(arquivo: Path, sobreposicao: Path | None = None) -> Ajustes:
    """O arquivo mesclado por cima dos padrões. Levanta se for inválido."""
    with arquivo.open("rb") as f:
        dados = tomllib.load(f)
    if sobreposicao is not None:
        with sobreposicao.open("rb") as f:
            dados = _mesclar(dados, tomllib.load(f))
    return Ajustes.model_validate(_mesclar(Ajustes().model_dump(), dados))


#: (caminho, mtime) → ajustes. O mtime ``None`` é "arquivo não existe".
_Chave = tuple[str, int | None, str | None, int | None]
_cache: tuple[_Chave, Ajustes] | None = None
#: Quando o que está em cache são os PADRÕES por o arquivo ter chegado inválido (sem versão
#: anterior para manter), até quando vale. O sync pode entregar o toml antes do código; sem
#: reler, o core subiria com F3b e F8 desligadas até o arquivo mudar de novo (tsk_20261206_7cpg).
_provisorio_ate: float | None = None
#: A última leitura VÁLIDA, separada do cache: depois de uma falha, o cache guarda os padrões
#: provisórios, e a falha seguinte não pode tomá-los por "versão anterior" (fai_20261206_tagm).
_ultima_valida: Ajustes | None = None
_RELEITURA_DO_INVALIDO_S = 2.0
_avisado: _Chave | None = None


def ajustes() -> Ajustes:
    """Os ajustes em vigor. Barato: só relê o arquivo quando ele muda."""
    global _cache, _provisorio_ate, _avisado, _ultima_valida
    arquivo = caminho()
    caminho_sobreposicao = os.environ.get("NEO_AJUSTES_OVERLAY")
    sobreposicao = Path(caminho_sobreposicao) if caminho_sobreposicao else None
    try:
        mtime: int | None = arquivo.stat().st_mtime_ns
        mtime_sobreposicao = sobreposicao.stat().st_mtime_ns if sobreposicao else None
    except FileNotFoundError:
        mtime = arquivo.stat().st_mtime_ns if arquivo.is_file() else None
        mtime_sobreposicao = None
    except OSError as exc:
        logger.warning("[ajustes] não deu para ler %s (%s) — seguindo como estava", arquivo, exc)
        return _cache[1] if _cache else Ajustes()
    chave = (str(arquivo), mtime, caminho_sobreposicao, mtime_sobreposicao)
    if _cache is not None and _cache[0] == chave and (
        _provisorio_ate is None or time.monotonic() < _provisorio_ate
    ):
        return _cache[1]

    anterior = _ultima_valida
    provisorio = invalido = False
    if mtime is None:
        atual = Ajustes()
    else:
        try:
            atual = ler(arquivo, sobreposicao) if sobreposicao else ler(arquivo)
            _ultima_valida = atual
            logger.info("[ajustes] %s carregado", arquivo)
        except (OSError, tomllib.TOMLDecodeError, ValidationError) as exc:
            atual = anterior or Ajustes()
            invalido = True
            provisorio = anterior is None
            if _avisado != chave:
                logger.warning(
                    "[ajustes] %s inválido — seguindo com a %s. Motivo: %s",
                    arquivo,
                    "versão anterior" if anterior else "configuração padrão (relê em segundos)",
                    exc,
                )
    # Cacheia mesmo o inválido: sem isto, cada consulta reabriria o arquivo e
    # repetiria o aviso até alguém consertar. Os padrões, porém, só valem por
    # alguns segundos: o arquivo pode estar à frente do código que o aceita.
    _avisado = chave if invalido else None
    _provisorio_ate = time.monotonic() + _RELEITURA_DO_INVALIDO_S if provisorio else None
    _cache = (chave, atual)
    return atual
