import RichMarkdown from './RichMarkdown';
import 'highlight.js/styles/github-dark.css';
import { memo, useCallback, useMemo, useState } from 'react';
import type { GeneratedFile, Message, PlanStep } from '../types';
import PlanTracker from './PlanTracker';
import NoticiasPlayerCard from './NoticiasPlayerCard';
import { noticiasAudio } from '../lib/noticiasAudio';
import InlineImages from './InlineImages';
import LocalFiles from './LocalFiles';
import { CopyButton } from './CodeBlock';
import { extractInlineImages } from '../lib/inlineImages';
import { extractLocalFiles } from '../lib/localFiles';
import FileChangeCard from './FileChangeCard';
import ClaudeNoBalao from './ClaudeNoBalao';
import ThoughtLine from './ThoughtLine';
import { BackstagePanel, ResultCard } from './DeliveryParts';
import { displayOf } from '../lib/trail';
import './MessageBubble.css';
import RetryButton from './RetryButton';
import { ColumnIcon } from './ColumnIcon';
import NeoMark from './NeoMark';

interface MessageBubbleProps {
  message: Message;
  onPermissionResponse: (messageId: string, requestId: string, approved: boolean) => void;
  onMissionResponse?: (missionId: string, approved: boolean, editedText?: string) => void;
  /** Presente só na resposta que falhou e pode ser repetida. */
  onRetry?: () => void;
}

function humanFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function MessageBubble({ message, onPermissionResponse, onMissionResponse, onRetry }: MessageBubbleProps) {
  const [responding, setResponding] = useState(false);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [detailsOpen, setDetailsOpen] = useState(false);

  // Imagens que a resposta pediu via `[[IMAGE:…]]`: o marcador sai do texto e
  // vira imagem de verdade abaixo dele (bytes lidos do disco pelo Rust, nunca
  // pelo prompt — ver lib/inlineImages.ts). Como o marcador fica salvo no
  // conteúdo da mensagem, reabrir uma sessão antiga redesenha as imagens.
  // Arquivos locais citados na resposta aparecem com "Mostrar no Finder".
  // Marcadores `[[FILE:…]]` explícitos saem do texto, assim como os de imagem.
  //
  // Relatórios de pesquisa são o corpo da mensagem. As outras entregas
  // usam a conclusão e o cartão de resultado, com bastidores no ⓘ.
  const delivery = message.delivery;
  const researchReport = delivery?.backstage?.job?.kind === 'research' ? delivery.report?.trim() : undefined;
  // Pergunta de job que espera o dono: o ícone é desenhado aqui, não embutido
  // como emoji no texto (o core manda só `display.role`, ver lib/trail.ts).
  const isQuestion = displayOf(message)?.role === 'question';
  const { displayText, inlineImages, localFiles } = useMemo(() => {
    const imgs = extractInlineImages(message.content || '');
    const facts = delivery?.facts ?? [];
    const sections = researchReport ? [...facts, researchReport] : [delivery?.conclusion, ...facts];
    const base = delivery
      ? extractInlineImages(sections.filter(Boolean).join('\n\n')).text
      : imgs.text;
    const locais = extractLocalFiles(base, message.role === 'assistant');
    return { displayText: locais.text, inlineImages: imgs.images, localFiles: locais.files };
  }, [message.content, message.role, delivery, researchReport]);

  // Lido no clique (o comando pode chegar depois, junto do evento de permissão).
  const getCommandText = useCallback(() => message.command?.cmd ?? '', [message.command?.cmd]);

  const handleDownload = async (fileId: string, fileName: string) => {
    setDownloadingId(fileId);
    try {
      await window.electronAPI?.downloadGeneratedFile(fileId, fileName);
    } catch (err) {
      // "cancelled" = usuário fechou o diálogo "Salvar como" sem escolher — não é erro.
      if (err !== 'cancelled') {
        console.error('[MessageBubble] download falhou:', err);
      }
    } finally {
      setDownloadingId(null);
    }
  };

  const renderFiles = () => {
    if (!message.files || message.files.length === 0) return null;
    // O áudio do resumo de notícias já foi para o player do notch: ganha o
    // cartão próprio (download discreto no canto) em vez do botão genérico.
    const noticias = message.files.flatMap((f) => {
      const info = noticiasAudio(f.name);
      return info ? [{ file: f, info }] : [];
    });
    const outros = message.files.filter((f) => !noticiasAudio(f.name));
    return (
      <>
        {noticias.map(({ file, info }) => (
          <NoticiasPlayerCard
            key={file.id}
            file={file}
            info={info}
            baixando={downloadingId === file.id}
            onBaixar={() => handleDownload(file.id, file.name)}
          />
        ))}
        {outros.length > 0 && renderDownloads(outros)}
      </>
    );
  };

  const renderDownloads = (files: GeneratedFile[]) => {
    return (
      <div className="message-file-list">
        {files.map((f) => (
          <button
            key={f.id}
            type="button"
            className="message-file-download"
            title={`Baixar ${f.name}`}
            disabled={downloadingId === f.id}
            onClick={() => handleDownload(f.id, f.name)}
          >
            {downloadingId === f.id ? '⏳' : '⬇'} {f.name}
            <span className="message-file-download-size">{humanFileSize(f.sizeBytes)}</span>
          </button>
        ))}
      </div>
    );
  };

  const getStatusLabel = (status: string) => {
    switch (status) {
      case 'pending': return 'Aguardando permissão';
      case 'approved': return 'Aprovado';
      case 'rejected': return 'Rejeitado';
      case 'executed': return 'Executado';
      case 'auto': return 'Executado sem pedir';
      default: return status;
    }
  };

  const getThinkingIcon = (type?: string) => {
    switch (type) {
      case 'planning': return '🧠';
      case 'analyzing': return '🔍';
      case 'deciding': return '🤔';
      case 'executing': return '⚡';
      case 'error_handling': return '🔧';
      case 'success': return '✅';
      case 'retry': return '🔄';
      default: return '💭';
    }
  };

  const getThinkingLabel = (type?: string) => {
    switch (type) {
      case 'planning': return 'Planejando';
      case 'analyzing': return 'Analisando';
      case 'deciding': return 'Decidindo';
      case 'executing': return 'Executando';
      case 'error_handling': return 'Tratando Erro';
      case 'success': return 'Sucesso';
      case 'retry': return 'Tentando Novamente';
      default: return 'Pensando';
    }
  };

  const getStepStatusIcon = (status?: string) => {
    switch (status) {
      case 'pending': return '⏳';
      case 'running': return '🔄';
      case 'success': return '✅';
      case 'error': return '❌';
      case 'skipped': return '⏭️';
      default: return '•';
    }
  };

  // Andamento de um job (a resposta que abriu a tarefa, um aviso do meio) cuja
  // entrega ainda não chegou: linha de pensamento, não balão. Quando a entrega
  // chega, lib/trail.ts a tira da lista e ela vai para o ⓘ da entrega.
  if (displayOf(message)?.role === 'progress') {
    return <ThoughtLine message={message} />;
  }

  // Renderizar mensagem de pensamento (mais sutil)
  if (message.messageType === 'thinking' && message.thinking) {
    const argus = message.thinking.engine === 'argus';
    return (
      <div className={`thinking-indicator${argus ? ' thinking-argus' : ''}`} role={argus ? 'status' : undefined}>
        <div className="thinking-spinner">
          {argus ? <ColumnIcon name="search" /> : <div className="spinner" />}
        </div>
        <div className="thinking-text-inline">
          <span className="thinking-label">{argus ? 'Argus' : getThinkingLabel(message.thinking.type)}</span>
          {message.thinking.content && (
            <span className="thinking-detail">— {message.thinking.content}</span>
          )}
        </div>
      </div>
    );
  }

  // Renderizar plan tracker (real-time updates from neo-core).
  // Sem a classe `plan-content`: ela é o cartão do plano ESTÁTICO (fundo, borda e
  // 16px de padding próprios, mais o que cada tema aplica em cima). O PlanTracker
  // já é o cartão — aninhar um no outro deixava moldura dentro de moldura.
  if (message.messageType === 'plan_update' && message.plan) {
    return (
      <div className="message assistant plan-message">
        <div className="message-avatar">📋</div>
        <div className="message-content plan-tracker-content">
          <PlanTracker plan={message.plan} />
        </div>
      </div>
    );
  }

  // Renderizar plano de execução
  if (message.messageType === 'plan' && message.plan) {
    return (
      <div className="message assistant plan-message">
        <div className="message-avatar">📋</div>
        <div className="message-content plan-content">
          <div className="plan-header">
            <span className="plan-title">📋 Plano de Execução</span>
          </div>
          <div className="plan-goal">
            <strong>🎯 Objetivo:</strong> {message.plan.goal}
          </div>
          <div className="plan-reasoning">
            <strong>💡 Análise:</strong> {message.plan.reasoning}
          </div>
          <div className="plan-steps">
            <strong>📝 Etapas:</strong>
            <ol className="steps-list">
              {message.plan.steps.map((step: PlanStep) => (
                <li key={step.id} className={`plan-step status-${step.status}`}>
                  <span className="step-icon">{getStepStatusIcon(step.status)}</span>
                  <span className="step-title">{step.title}</span>
                  {step.description && (
                    <span className="step-description"> - {step.description}</span>
                  )}
                </li>
              ))}
            </ol>
          </div>
        </div>
      </div>
    );
  }

  // Renderizar step em execução
  if (message.messageType === 'step' && message.step) {
    const step = message.step;
    return (
      <div className={`message assistant step-message status-${step.status}`}>
        <div className="message-avatar step-avatar">
          {getStepStatusIcon(step.status)}
        </div>
        <div className="message-content step-content">
          <div className="step-header">
            <span className="step-title">{step.title}</span>
            <span className={`step-status-badge ${step.status}`}>
              {step.status}
            </span>
          </div>
          {step.description && (
            <div className="step-description-text">{step.description}</div>
          )}
          {step.command && (
            <div className="step-command">
              <code>{step.command}</code>
            </div>
          )}
          {step.output && (
            <div className="step-output">
              <div className="output-label">✓ Resultado:</div>
              <pre>{step.output}</pre>
            </div>
          )}
          {step.error && (
            <div className="step-error">
              <div className="error-label">✗ Erro:</div>
              <pre>{step.error}</pre>
            </div>
          )}
        </div>
      </div>
    );
  }

  // Renderizar iteração
  if (message.messageType === 'iteration') {
    return (
      <div className="message assistant iteration-message">
        <div className="iteration-badge">
          🔄 Iteração {(message as any).iteration?.current || '?'}/{(message as any).iteration?.max || '?'}
        </div>
      </div>
    );
  }

  // Renderizar missão WhatsApp pendente de aprovação
  if (message.messageType === 'mission' && message.mission) {
    const mission = message.mission;
    const draftMessages = mission.draftMessages?.length ? mission.draftMessages : [mission.draftText];
    const isReplySuggestion = message.details?.eventType === 'whatsapp_reply_draft';
    const cardTitle = isReplySuggestion ? `Sugestão de resposta para ${mission.contactLabel}:` : `Mensagem para ${mission.contactLabel}:`;

    const handleEdit = () => {
      const currentText = draftMessages.join('\n');
      const edited = window.prompt('Editar mensagem antes de enviar:', currentText);
      if (edited === null) return;
      const normalized = edited.trim();
      if (!normalized) return;
      onMissionResponse?.(mission.missionId, true, normalized);
    };

    return (
      <div className="message assistant mission-message">
        <div className="message-avatar">📱</div>
        <div className="message-body">
          {message.content && message.content.trim() && (
            <div className="mission-intro">{message.content}</div>
          )}
          <div className="message-content">
            <div className="mission-header">
              <span className="mission-title">{cardTitle}</span>
            </div>
            <div className="mission-info">
              <div className="mission-draft">
                <span className="mission-draft-text">
                  {draftMessages.map((draft, index) => (
                    <span key={index} style={{ display: 'block' }}>
                      {draftMessages.length > 1 ? `${index + 1}. ` : ''}"{draft}"
                    </span>
                  ))}
                </span>
              </div>
            </div>
            {mission.status === 'pending' && (
              <div className="mission-actions">
                <button
                  className="btn-approve-inline"
                  onClick={() => onMissionResponse?.(mission.missionId, true)}
                >
                  Enviar
                </button>
                <button
                  className="btn-edit-inline"
                  onClick={handleEdit}
                >
                  Editar
                </button>
              </div>
            )}
            {mission.status !== 'pending' && (
              <div className="mission-status">
                {mission.status === 'approved' && <span className="status-approved">Enviado ✅</span>}
                {mission.status === 'rejected' && <span className="status-rejected">❌ Rejeitada</span>}
                {mission.status === 'cancelled' && <span className="status-cancelled">⚠️ Cancelada</span>}
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  const renderDetails = () => {
    if (delivery || message.trail?.length) {
      return <BackstagePanel delivery={delivery} trail={message.trail} details={message.details} />;
    }
    const detailEntries = [
      ...(message.details ? Object.entries(message.details) : []),
      ...(message.command ? Object.entries({ command: message.command }) : [])
    ];

    if (detailEntries.length === 0) return null;

    return (
      <div className="message-details-panel">
        {detailEntries.map(([key, value]) => (
          <div key={key} className="detail-row">
            <span className="detail-key">{key}:</span>
            <span className="detail-value">
              {typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)}
            </span>
          </div>
        ))}
      </div>
    );
  };

  const hasDetails = Boolean(message.details || message.command || delivery || message.trail?.length);

  // Renderizar mensagem normal (texto, comando, resultado, erro)
  return (
    <div className={`message ${message.role}${delivery ? ' message-delivery' : ''}`}>
      {message.role === 'user' ? (
        <div className="message-avatar"><span className="avatar-letter">U</span></div>
      ) : message.messageType === 'error' ? (
        <div className="message-avatar">❌</div>
      ) : (
        <NeoMark className="message-neo-mark" size={32} />
      )}
      <div className="message-body">
        <div className="message-content">
          <div className="message-actions-top">
            {isQuestion ? (
              <span className="message-question-icon" title="Aguardando sua resposta" role="img" aria-label="Pergunta do Neo">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <circle cx="12" cy="12" r="9" />
                  <path d="M9.6 9a2.5 2.5 0 1 1 4.2 1.8c-.9.8-1.8 1.2-1.8 2.7" />
                  <path d="M12 17h.01" />
                </svg>
              </span>
            ) : null}
            {hasDetails && (
              <button
                className="message-details-button"
                onClick={() => setDetailsOpen(open => !open)}
                title={delivery || message.trail?.length ? 'Bastidores: como cheguei aqui' : 'Ver detalhes da mensagem'}
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="10" />
                  <line x1="12" y1="16" x2="12" y2="12" />
                  <line x1="12" y1="8" x2="12.01" y2="8" />
                </svg>
              </button>
            )}
          </div>
          <div
            className={`message-text${message.messageType === 'error' ? ' error-text' : ''}${researchReport ? ' message-text--research' : ''}`}
          >
            <RichMarkdown research={Boolean(researchReport)}>
              {displayText}
            </RichMarkdown>
            {delivery && !researchReport && <ResultCard delivery={delivery} />}
          </div>

          <InlineImages images={inlineImages} />

          <LocalFiles files={localFiles} />

          {renderFiles()}

          {/* O processo do Claude que esta resposta pediu ou entregou. */}
          {message.jobs
            ?.filter((j) => j.kind === 'claude_code')
            .map((j) => <ClaudeNoBalao key={j.id} jobId={j.id} />)}

          {message.fileChange && <FileChangeCard change={message.fileChange} />}

          {message.command && (
            <div className="command-box">
              <div className="command-header">
                <span>💻 Comando Terminal</span>
                <div className="command-status">
                  <span className={`status-dot ${message.command.status}`}></span>
                  <span>{getStatusLabel(message.command.status)}</span>
                  <CopyButton getText={getCommandText} />
                </div>
              </div>
              
              {message.command.explanation && (
                <div className="command-explanation">
                  💡 {message.command.explanation}
                </div>
              )}

              {message.command.status === 'auto' && message.command.autoReason && (
                <div className="command-explanation command-auto-reason">
                  ⚡ Rodou sem perguntar: {message.command.autoReason}
                </div>
              )}
              
              <div className="command-code-wrapper">
                <div className="command-code">
                  {message.command.cmd}
                </div>
              </div>
              
              {message.command.status === 'pending' && (
                <div className="command-actions">
                  <button 
                    className="btn-reject-inline"
                    disabled={responding}
                    onClick={() => {
                      setResponding(true);
                      onPermissionResponse(message.id, message.command!.requestId || '', false);
                    }}
                  >
                    ✕ Rejeitar
                  </button>
                  <button 
                    className="btn-approve-inline"
                    disabled={responding}
                    onClick={() => {
                      setResponding(true);
                      onPermissionResponse(message.id, message.command!.requestId || '', true);
                    }}
                  >
                    {responding ? '⏳ Aguardando...' : '✓ Aprovar e Executar'}
                  </button>
                </div>
              )}
              
              {message.command.output && (
                <div className="command-output">
                  <div className="output-label">Saída:</div>
                  {message.command.output}
                </div>
              )}
            </div>
          )}
        </div>
        {detailsOpen && renderDetails()}
        {onRetry ? <RetryButton onRetry={onRetry} /> : null}
        <div className="message-time">
          {message.timestamp.toLocaleTimeString('pt-BR', { 
            hour: '2-digit', 
            minute: '2-digit' 
          })}
        </div>
      </div>
    </div>
  );
}

// Memo: com a lista virtualizada as bolhas montadas re-renderizam só quando a
// PRÓPRIA mensagem muda (os updates de `messages` são imutáveis, então as
// outras chegam com a mesma referência). Exige callbacks estáveis do ChatPage.
export default memo(MessageBubble);
