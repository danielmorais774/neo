import { useCallback, useState, useEffect, useLayoutEffect, useRef } from 'react';
import Chat from '../components/Chat';
import LiveOverlay from '../components/LiveOverlay';
import PasswordModal from '../components/PasswordModal';
import type { Message } from '../types';
import {
  useMessages,
  useAgentState,
  useAgentEvents,
  useAppStartup,
  useLiveMode,
  useWakeWord,
  useWakeEnabled
} from '../hooks';
import type { VoiceInputMeta } from '../hooks/useLiveMode';
import { setActiveSession } from '../lib/activeSession';
import { setLiveActive } from '../lib/liveStatus';
import { belongsToOpenConversation, clearSessionUnread, markSessionUnread } from '../lib/unreadSessions';
import { isFailedReply } from '../lib/retry';
import { refreshSessions } from '../hooks/useSessionsList';
import { setExternalInputHandler, type ExternalInputHandler } from '../lib/externalInput';
import {
  HistoryService,
  CommandService,
  AgentService,
  WindowService
} from '../lib';

export const ChatPage = () => {
  const {
    messages,
    setMessages,
    addMessage,
    clearMessages,
    loadMessages
  } = useMessages();

  const {
    isLoading,
    isExecuting,
    setIsExecuting: setIsExecutingState,
    currentIteration,
    setCurrentIteration,
    maxIterations,
    setMaxIterations,
    windowMode,
    setWindowMode,
    selectedModel,
    setSelectedModel,
    selectedProvider,
    setSelectedProvider,
    modelCatalog,
    chatMode,
    setChatMode,
    startupNotification,
    setStartupNotification
  } = useAgentState();

  // Espelho SÍNCRONO de `isExecuting`: a entrada externa decide "ocupado" no meio
  // de um evento, antes do re-render, e um espelho por efeito ficava velho quando o
  // turno falhava logo (true→false sem render no meio). Todo set passa por aqui:
  // o envio (runTurn) e os eventos do turno (useAgentEvents).
  const executingRef = useRef(false);
  const setIsExecuting = useCallback(
    (value: boolean) => {
      executingRef.current = value;
      setIsExecutingState(value);
    },
    [setIsExecutingState]
  );

  // A conversa aberta, espelho do `session_id` do Rust: muda nos três lugares
  // que chamam `resetAgent` (novo chat, sessão antiga, rotação do core). Hoje só
  // a faixa do Claude usa — a tarefa aparece na conversa onde nasceu.
  const [sessionId, setSessionId] = useState('');
  useEffect(() => {
    window.electronAPI
      ?.getSessionId()
      .then((id) => setSessionId((atual) => atual || id))
      .catch(() => {
        /* sem id, a faixa só não aparece */
      });
  }, []);
  // As colunas do chat largo moram fora daqui (App.tsx) e leem a conversa aberta
  // de lib/activeSession; só publica, não muda nada do turno.
  // Espelho para os listeners de notificação, que não re-inscrevem a cada troca.
  const openSessionRef = useRef('');
  useEffect(() => {
    openSessionRef.current = sessionId;
    setActiveSession(sessionId);
    // Abriu a conversa: o que chegou nela com outra aberta já está na tela.
    clearSessionUnread(sessionId);
  }, [sessionId]);

  // Hook para carregar histórico e configurar startup
  const loadHistory = useCallback(async () => {
    const history = await HistoryService.loadHistory();
    if (history.length > 0) {
      loadMessages(history);
    }
  }, [loadMessages]);

  useAppStartup({
    setWindowMode,
    setStartupNotification,
    loadHistory
  });

  // Abrir uma sessão anterior pelo sidebar. `resetAgent` aponta o AppState do
  // Rust pro sessionId escolhido; como `loadHistory` busca
  // /desktop/session/{atual}/history, ele já traz o histórico da sessão certa —
  // por isso a ordem (resetAgent ANTES de carregar) importa.
  useEffect(() => {
    const handleLoadSession = async (e: Event) => {
      const { sessionId } = (e as CustomEvent).detail || {};
      if (!sessionId) return;

      if (isExecuting) AgentService.stopExecution();

      try {
        await window.electronAPI?.resetAgent(sessionId);
        setSessionId(sessionId);
        const history = await HistoryService.loadHistory();
        // Troca o conteúdo mesmo se vier vazio: manter as mensagens da conversa
        // anterior na tela faria parecer que a sessão escolhida é outra.
        loadMessages(history ?? []);
        setCurrentIteration(0);
      } catch (err) {
        console.error('[Neo] Falha ao abrir sessão:', err);
      }
    };

    window.addEventListener('neo-load-session', handleLoadSession);
    return () => window.removeEventListener('neo-load-session', handleLoadSession);
  }, [loadMessages, isExecuting, setCurrentIteration]);

  // Password prompt state
  const [passwordPrompt, setPasswordPrompt] = useState<string | null>(null);

  useEffect(() => {
    window.electronAPI?.onPasswordRequest((prompt: string) => {
      setPasswordPrompt(prompt);
    });
  }, []);

  useEffect(() => {
    HistoryService.saveHistory(messages);
  }, [messages]);

  useEffect(() => {
    const unlisten = window.electronAPI?.onNotificationAction?.((event) => {
      const payload = event.action_payload || {};
      const missionId = String((payload as any).mission_id || (payload as any).missionId || '').trim();
      if (!missionId) return;

      const missionStatus =
        event.action_type === 'approve' || event.action_type === 'retry'
          ? 'approved'
          : event.action_type === 'cancel'
            ? 'cancelled'
            : 'pending';

      setMessages(prev =>
        prev.map(msg =>
          msg.mission?.missionId === missionId && msg.mission.status === 'pending'
            ? { ...msg, mission: { ...msg.mission, status: missionStatus as any } }
            : msg
        )
      );
    });

    return () => {
      unlisten?.();
    };
  }, [setMessages]);

  useEffect(() => {
    const unlisten = window.electronAPI?.onNotification?.((notification: any) => {
      const kind = String(notification.kind || '').trim();
      if (!['confirm_reply', 'unsolicited_message', 'mission_completed'].includes(kind)) {
        return;
      }

      const payload = notification.payload || {};
      const inboundText = String(payload.inbound_text || payload.inboundText || '').trim();

      const notificationId = String(notification.id || `${Date.now()}`);
      const missionId = String(
        notification.mission_id || notification.missionId || payload.mission_id || payload.missionId || ''
      ).trim();
      const contactLabel = String(payload.contact_label || payload.contactLabel || 'Contato');
      const contactJid = String(payload.contact_jid || payload.contactJid || '');
      const contactPhone = String(payload.contact_phone_e164 || payload.contactPhone || '');
      const draftText = String(payload.draft_text || payload.draftText || '').trim();
      const draftMessages = Array.isArray(payload.draft_messages)
        ? payload.draft_messages.map(String).filter(Boolean)
        : Array.isArray(payload.draftMessages)
          ? payload.draftMessages.map(String).filter(Boolean)
          : draftText
            ? [draftText]
            : [];

      setMessages(prev => {
        if (prev.some(msg => msg.details?.notificationId === notificationId)) {
          return prev;
        }

        if (kind === 'mission_completed') {
          return prev.map(msg =>
            msg.mission?.missionId === missionId && msg.mission.status === 'pending'
              ? { ...msg, mission: { ...msg.mission, status: 'approved' as any } }
              : msg
          );
        }

        if (!inboundText) {
          return prev;
        }

        const inboundDedup = prev.some(
          msg =>
            msg.details?.eventType === 'whatsapp_inbound' &&
            msg.details?.missionId === missionId &&
            msg.details?.inboundText === inboundText
        );
        const inboundMessage: Message = {
          id: `${notificationId}-inbound`,
          role: 'assistant',
          content: `${contactLabel} respondeu:\n"${inboundText}"`,
          messageType: 'text',
          timestamp: new Date(),
          details: {
            eventType: 'whatsapp_inbound',
            notificationId,
            missionId,
            contactLabel,
            contactJid,
            contactPhone,
            inboundText,
          },
        };

        const withInbound = inboundDedup ? prev : [...prev, inboundMessage];
        if (kind !== 'confirm_reply' || !missionId || draftMessages.length === 0) {
          return withInbound;
        }

        const replyCardDedup = withInbound.some(
          msg =>
            msg.messageType === 'mission' &&
            msg.mission?.missionId === missionId &&
            msg.mission?.status === 'pending' &&
            msg.mission?.draftText === (draftText || draftMessages[0])
        );
        if (replyCardDedup) {
          return withInbound;
        }
        const replyCard: Message = {
          id: `${notificationId}-reply-card`,
          role: 'assistant',
          content: '',
          messageType: 'mission',
          timestamp: new Date(),
          mission: {
            missionId,
            contactLabel,
            contactJid,
            contactPhone,
            draftText: draftText || draftMessages[0],
            draftMessages,
            status: 'pending',
            backendStatus: 'awaiting_confirmation',
            nextActionType: 'send_whatsapp',
          },
          details: {
            eventType: 'whatsapp_reply_draft',
            notificationId,
            inboundText,
          },
        };

        return [...withInbound, replyCard];
      });
    });

    return () => {
      unlisten?.();
    };
  }, [setMessages]);

  // Proactive chat messages from background jobs (workbench): the neo-core pushes a
  // kind="chat_message" notification when a job it ran for us finishes. Append it to
  // the timeline as a normal assistant bubble (deduped by notification id) and, if
  // Live mode is on, ask it to speak the text. See workbench-background-jobs-plan.md.
  //
  // Regra da bolha (neo-core/docs/canais-plan.md §10): a bolha entra só se
  // `payload.session_id` for a conversa ABERTA. Resultado de outra conversa, de
  // tarefa agendada ou sem dono não entra aqui: o core já o salvou na sessão
  // dona, o Rust mostra o popup mesmo com o chat focado (websocket.rs), e a
  // conversa dona ganha a marca "novo" na lista.
  useEffect(() => {
    const unlisten = window.electronAPI?.onNotification?.(async (notification: any) => {
      if (String(notification.kind || '').trim() !== 'chat_message') return;

      const payload = notification.payload || {};
      const text = String(
        payload.text || notification.body || notification.description || ''
      ).trim();
      if (!text) return;
      const owner = String(payload.session_id || payload.sessionId || '').trim();
      // Logo na abertura o espelho pode estar vazio; o Rust já sabe a conversa.
      const open =
        openSessionRef.current ||
        (await window.electronAPI?.getSessionId().catch(() => '')) ||
        '';
      if (!belongsToOpenConversation(owner, open)) {
        if (owner) {
          markSessionUnread(owner);
          // A conversa dona subiu de atividade: a lista reordena.
          void refreshSessions();
        }
        return;
      }
      const notificationId = String(notification.id || `${Date.now()}`);
      const jobId = String(payload.job_id || payload.jobId || '').trim();
      // Arquivo entregue pelo job (ex.: o .txt da continuação de um OCR): mesma forma
      // {id, name, sizeBytes} das respostas normais, para a bolha mostrar o download.
      const rawFiles: Array<Record<string, unknown>> = Array.isArray(payload.files) ? payload.files : [];
      const files = rawFiles
        .filter((f) => f && f.id)
        .map((f) => ({
          id: String(f.id),
          name: String(f.name || 'arquivo'),
          sizeBytes: Number(f.sizeBytes ?? f.size_bytes ?? 0),
        }));
      // A entrega de uma tarefa do Claude leva ao processo dela, como no histórico.
      const jobs = jobId && payload.kind_detail === 'claude_code'
        ? [{ id: jobId, kind: 'claude_code' }]
        : undefined;

      setMessages(prev => {
        if (prev.some(msg => msg.details?.notificationId === notificationId)) {
          return prev;
        }
        const jobMessage: Message = {
          id: `${notificationId}-job`,
          role: 'assistant',
          content: text,
          messageType: 'text',
          timestamp: new Date(),
          details: {
            eventType: 'agent_job_result',
            notificationId,
            jobId,
          },
          ...(files.length ? { files } : {}),
          ...(jobs ? { jobs } : {}),
          // Camadas da entrega e papel na trilha (neo-core/docs/resposta-final-e-bastidores-plan.md):
          // o mesmo que o histórico traz, para ao vivo e reaberto ficarem iguais.
          ...(payload.display ? { display: payload.display } : {}),
          ...(payload.delivery ? { delivery: payload.delivery } : {}),
        };
        return [...prev, jobMessage];
      });

      // Best-effort: speak it when Live mode is active and idle between turns.
      // Só a CONCLUSÃO vai para a voz: o texto inteiro levava o bloco de itens e o
      // caminho do diário para a fala. Andamento do meio não é falado.
      const fala = String(payload.conclusion || text).trim();
      if (!payload.attention_quiet && payload.display?.role !== 'progress') {
        try {
          window.dispatchEvent(
            new CustomEvent('neo:proactive-speak', { detail: { text: fala } })
          );
        } catch {
          /* noop */
        }
      }
    });

    return () => {
      unlisten?.();
    };
  }, [setMessages]);

  const handlePasswordSubmit = (password: string) => {
    window.electronAPI?.respondToPassword(password);
    setPasswordPrompt(null);
  };

  const handlePasswordCancel = () => {
    window.electronAPI?.respondToPassword(null);
    setPasswordPrompt(null);
  };

  // Hook para eventos do agente
  useAgentEvents({
    setMessages,
    setIsExecuting,
    setCurrentIteration,
    setMaxIterations,
    setSessionId
  });

  // O último envio desta tela, para o "Tentar de novo" repetir igual (anexos, voz,
  // texto colado). O histórico relido do core não traz isso: lá o botão não aparece.
  const [lastSend, setLastSend] = useState<{
    messageId: string;
    content: string;
    mode?: string;
    attachmentIds?: string[];
    voice?: VoiceInputMeta;
    pastedChars?: number;
  } | null>(null);

  // Handlers
  /** O turno de uma mensagem que já está na tela (envio novo ou nova tentativa). */
  const runTurn = async (
    content: string,
    mode: string | undefined,
    attachmentIds?: string[],
    voice?: VoiceInputMeta,
    pastedChars?: number
  ) => {
    setIsExecuting(true);
    setCurrentIteration(0);

    try {
      await AgentService.executeWithLoop(
        content,
        selectedModel,
        mode,
        selectedProvider,
        attachmentIds,
        voice,
        pastedChars
      );
    } catch (error: any) {
      console.error('Erro:', error);
      addMessage({
        role: 'assistant',
        content: `❌ Erro: ${error.message || 'Falha ao processar mensagem'}`,
        messageType: 'error'
      });
      setIsExecuting(false);
    }
  };

  const handleSendMessage = async (
    content: string,
    modeOverride?: string,
    attachmentIds?: string[],
    voice?: VoiceInputMeta,
    // Quantos caracteres desta mensagem foram COLADOS (o Chat conta; ver §21 do
    // release-request-plan). O core usa para marcar o turno como contaminado.
    pastedChars?: number
  ) => {
    const messageId = addMessage({
      role: 'user',
      content,
      messageType: 'text'
    });

    // modeOverride vem do Live (="live") p/ resposta falada/compacta; senão usa chatMode.
    const mode = modeOverride ?? chatMode;
    setLastSend({ messageId, content, mode, attachmentIds, voice, pastedChars });
    await runTurn(content, mode, attachmentIds, voice, pastedChars);
  };

  // Modo Live (voz): captura mic → STT (neo-voice) → mesmo pipeline de texto;
  // resposta final do agente é falada de volta via TTS (neo-voice).
  const {
    isLive,
    liveState,
    partialText,
    spokenText,
    micLevel,
    liveError,
    toggleLive,
    startInChannel,
    liveChannel,
    interrupt,
  } = useLiveMode({
    conversationId: sessionId,
    // O Live não anexa arquivos; o 3º arg de handleSendMessage é `attachmentIds`,
    // então o `voice` entra na posição certa por este wrapper.
    onSendMessage: (text, mode, voice) => handleSendMessage(text, mode, undefined, voice),
    // Live de canal (canais-plan §7, D4): sem bolha nesta conversa; o core põe a
    // fala no bloco do assunto e a resposta volta só para ser falada.
    onSendChannel: (text, channel, voice) => {
      void AgentService.executeWithLoop(text, selectedModel, 'live', selectedProvider, undefined, voice, undefined, channel).catch(
        (err) => console.error('[Neo] Live no canal falhou:', err),
      );
    },
  });

  // O App mostra o chat (com o overlay) por cima de um canal aberto enquanto o Live roda.
  useEffect(() => {
    setLiveActive(isLive);
  }, [isLive]);

  // Wake word (Estágio 1): "Ei Neo" reconhecido localmente → acende o Modo Live.
  // Usa um ref de isLive p/ o callback não capturar um valor velho.
  const isLiveRef = useRef(isLive);
  useEffect(() => {
    isLiveRef.current = isLive;
  }, [isLive]);
  const [wakeEnabled] = useWakeEnabled();
  // A wake word "Ei Neo" é roteada pelo Rust conforme a janela: se ela está
  // VISÍVEL na tela, o Rust emite `wake-live-inapp` e abrimos o Modo Live DENTRO
  // do app (overlay, abaixo); se está escondida/minimizada, o Rust sobe o chip
  // nativo do notch. Por isso o onWake do sidecar aqui é no-op (a decisão mora
  // no Rust) — mantido só para não competir pelo microfone.
  const handleWake = useCallback(() => {
    /* no-op: o roteamento notch-vs-in-app é decidido no Rust (wake-detected) */
  }, []);
  // "pare": interrompe o overlay Live in-app (webview). O chip nativo trata a
  // mesma interrupção pelo caminho Rust; `interrupt()` é no-op se o overlay não
  // estiver ativo, então não há conflito entre as duas sessões.
  useWakeWord({ enabled: wakeEnabled, onWake: handleWake, onInterrupt: interrupt });

  // Janela visível + "Ei Neo" -> abre o Modo Live in-app. Guardado por isLiveRef
  // para não FECHAR uma sessão já aberta (toggleLive alterna) nem abrir em dobro.
  // D4 (canais-plan §7): a wake word fala no #geral, não na conversa aberta (o
  // botão de microfone do compositor continua sendo desta conversa).
  useEffect(() => {
    const unlisten = window.electronAPI?.onWakeLiveInApp(() => {
      if (!isLiveRef.current) startInChannel('geral');
    });
    return () => unlisten?.();
  }, [startInChannel]);

  // "Live no # geral" no cabeçalho do canal (lib/liveStatus.ts).
  useEffect(() => {
    const onLiveChannel = (e: Event) => {
      const channel = String((e as CustomEvent).detail?.channel || '');
      if (channel && !isLiveRef.current) startInChannel(channel);
    };
    window.addEventListener('neo-live-channel', onLiveChannel);
    return () => window.removeEventListener('neo-live-channel', onLiveChannel);
  }, [startInChannel]);

  // O chip nativo fechou (X ou auto-desligar por inatividade) -> fecha também o
  // overlay in-app, se estiver aberto. Guardado por isLiveRef porque toggleLive
  // alterna: sem isso, um live_close com o overlay já fechado o ABRIRIA.
  useEffect(() => {
    const unlisten = window.electronAPI?.onLiveCloseRequested(() => {
      if (isLiveRef.current) toggleLive();
    });
    return () => unlisten?.();
  }, [toggleLive]);

  const handleStop = () => {
    AgentService.stopExecution();
  };

  // A aprovação é casada pelo requestId (o command_id do neo-core), NUNCA pelo id da
  // bolha: com ids colidindo, o find por messageId achava a bolha de thinking (sem
  // .command) e a função saía antes de enviar, deixando o botão travado em
  // "Aguardando..." e o core esperando até o timeout de 300s. O envio vem primeiro e
  // não depende de encontrar a bolha — o estado visual é consequência, não pré-requisito.
  // useCallback (aqui e no de missão): as bolhas são memoizadas e recebem estes
  // handlers; recriá-los a cada render re-renderizaria a lista inteira.
  const handlePermissionResponse = useCallback((messageId: string, requestId: string, approved: boolean) => {
    if (!requestId) {
      console.error('[ChatPage] aprovação sem requestId — nada a enviar', { messageId, approved });
      return;
    }

    CommandService.respondToPermission(requestId, approved);

    setMessages(prev =>
      prev.map(msg =>
        msg.command?.requestId === requestId
          ? {
              ...msg,
              command: {
                ...msg.command,
                status: approved ? 'approved' : 'rejected'
              }
            }
          : msg
      )
    );
  }, [setMessages]);

  const handleMissionResponse = useCallback(async (missionId: string, approved: boolean, editedText?: string) => {
    setMessages(prev =>
      prev.map(msg =>
        msg.mission?.missionId === missionId && msg.mission.status === 'pending'
          ? { ...msg, mission: { ...msg.mission, status: approved ? 'approved' : 'rejected' } }
          : msg
      )
    );

    try {
      // Via Rust, não `fetch`: a chamada precisa do token do aparelho, e o
      // webview não o tem. Enquanto isso era `fetch` puro, a rota respondia 401
      // e o botão do card não fazia nada (neo-core/docs/api-auth-plan.md F1).
      const command = approved ? (editedText ? 'edit' : 'approve') : 'cancel';
      await window.electronAPI.missionCommand(missionId, command, editedText);
    } catch (e) {
      console.error('[ChatPage] handleMissionResponse failed:', e);
    }
  }, [setMessages]);

  // "Tentar de novo" (lib/retry.ts): só na falha que é a última bolha e responde ao
  // último envio. Some a falha, a bolha dele fica, e o mesmo envio vai de novo com
  // o modelo escolhido AGORA.
  const lastMessage = messages[messages.length - 1];
  const retryId =
    !isExecuting &&
    lastMessage?.role === 'assistant' &&
    isFailedReply(lastMessage.content) &&
    lastSend &&
    messages.findLast(m => m.role === 'user')?.id === lastSend.messageId
      ? lastMessage.id
      : undefined;

  // Identidade estável: a MessageList é memoizada e o ChatPage re-renderiza a cada
  // nível do microfone no Live.
  const retryRef = useRef(() => {});
  useLayoutEffect(() => {
    retryRef.current = () => {
      if (!retryId || !lastSend) return;
      setMessages(prev => prev.filter(m => m.id !== retryId));
      void runTurn(lastSend.content, lastSend.mode, lastSend.attachmentIds, lastSend.voice, lastSend.pastedChars);
    };
  });
  const handleRetry = useCallback(() => retryRef.current(), []);

  // Entrada externa (POST /v1/input — src-tauri/src/entrada.rs, lib/externalInput.ts;
  // doc em neo-core/docs/desktop-entrada-externa.md). Os passos são os de um envio
  // digitado: os do "Novo chat" (conversa nova, id que o Rust gerou e já devolveu
  // no HTTP) ou os do seletor de sessões (existente), e depois o MESMO
  // handleSendMessage. A única regra nova é a de ocupado: com turno em andamento a
  // entrada é recusada (409) — o "Novo chat" para o turno; uma entrada externa, nunca.
  const externalRef = useRef<ExternalInputHandler>(async () => {});
  useLayoutEffect(() => {
    externalRef.current = async (req, ack) => {
      if (executingRef.current) {
        ack({ ok: false, code: 'busy', openSessionId: openSessionRef.current });
        return;
      }
      // Reserva antes de responder: o próximo pedido da fila já vê o chat ocupado.
      executingRef.current = true;
      ack({ ok: true });
      try {
        if (req.isNew) {
          await window.electronAPI?.resetAgent(req.sessionId);
          setSessionId(req.sessionId);
          await HistoryService.clearHistory();
          clearMessages();
          setCurrentIteration(0);
        } else if (req.sessionId !== openSessionRef.current) {
          // resetAgent ANTES do histórico: o Rust monta a URL com a sessão do AppState.
          await window.electronAPI?.resetAgent(req.sessionId);
          setSessionId(req.sessionId);
          const history = await HistoryService.loadHistory();
          loadMessages(history ?? []);
          setCurrentIteration(0);
        }
        // `source: 'external'` vira `input_source` no metadata: o turno fica
        // separável dos digitados (o core só muda de comportamento com 'voice').
        await handleSendMessage(req.text, req.mode, undefined, { source: 'external' });
      } catch (err) {
        console.error('[Neo] entrada externa falhou:', err);
        setIsExecuting(false);
      }
    };
  });
  useEffect(() => setExternalInputHandler((req, ack) => externalRef.current(req, ack)), []);

  const handleNewChat = async () => {
    if (isExecuting) {
      handleStop();
    }
    // A sessão que está saindo não precisa ser registrada aqui: o neo-core já a
    // persistiu em conversation_session conforme as mensagens foram trocadas, e
    // é de lá que a lista de sessões é lida.
    const newSessionId = crypto.randomUUID();
    await window.electronAPI?.resetAgent(newSessionId);
    setSessionId(newSessionId);
    await HistoryService.clearHistory();
    clearMessages();
    setCurrentIteration(0);
  };

  const handleClearHistory = async () => {
    await HistoryService.clearHistory();
    clearMessages();
  };

  return (
    <>
      {startupNotification && (
        <div className="startup-banner" role="status">
          <span>{startupNotification}</span>
          <button className="startup-close" onClick={() => setStartupNotification(null)}>✕</button>
        </div>
      )}

      {passwordPrompt && (
        <PasswordModal
          prompt={passwordPrompt}
          onSubmit={handlePasswordSubmit}
          onCancel={handlePasswordCancel}
        />
      )}

      <Chat
        messages={messages}
        isLoading={isLoading}
        isExecuting={isExecuting}
        currentIteration={currentIteration}
        maxIterations={maxIterations}
        // O Chat manda anexos no 2º arg; o Live usa esse mesmo slot para o mode
        // (useLiveMode chama handleSendMessage(texto, 'live')) — daí o wrapper.
        onSendMessage={(msg, attachmentIds, pastedChars) =>
          handleSendMessage(msg, undefined, attachmentIds, undefined, pastedChars)
        }
        onClearHistory={handleClearHistory}
        onNewChat={handleNewChat}
        onStop={handleStop}
        onPermissionResponse={handlePermissionResponse}
        onMissionResponse={handleMissionResponse}
        retryMessageId={retryId}
        onRetry={handleRetry}
        onModelChange={setSelectedModel}
        onModeChange={setChatMode}
        onProviderChange={setSelectedProvider}
        selectedModel={selectedModel}
        selectedMode={chatMode}
        selectedProvider={selectedProvider}
        modelCatalog={modelCatalog}
        windowMode={windowMode}
        sessionId={sessionId}
        // initialInput={`manda uma mensagem para minha irmã avisando que vou chegar mais tarde`}
        initialInput={``}
        isLive={isLive}
        liveState={liveState}
        livePartialText={partialText}
        liveMicLevel={micLevel}
        liveError={liveError}
        onToggleLive={toggleLive}
      />

      {isLive && (
        <LiveOverlay
          liveState={liveState}
          partialText={partialText}
          spokenText={spokenText}
          micLevel={micLevel}
          onClose={toggleLive}
          channel={liveChannel}
        />
      )}
    </>
  );
};
