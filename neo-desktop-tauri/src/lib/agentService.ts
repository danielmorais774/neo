export class AgentService {
  static async executeWithLoop(
    message: string,
    // Sem modelo, o core decide (padrão do servidor). Era `= 'gpt-4o'`: quem passava
    // `undefined` (o compositor do canal) caía na OpenAI direta, cuja carteira zerou,
    // e o Neo respondia "o provedor recusou por limite/crédito" (25/11).
    model?: string,
    mode: string = 'agent',
    provider?: string,
    // Ids do File Store anexados a este turno (o Neo lê por fatias; o conteúdo
    // não passa pelo chat).
    attachments?: string[],
    // Origem da entrada: 'voice' (STT, o core tolera erro de transcrição) ou
    // 'external' (POST /v1/input, só marca a origem).
    voice?: { source: 'voice' | 'external'; raw?: string; engine?: string },
    // Caracteres colados do clipboard nesta mensagem — o core marca o turno como
    // contaminado acima do limiar (release-request-plan §21).
    pastedChars?: number,
    // Turno de CANAL (neo-core/docs/canais-plan.md §7): o core escolhe o bloco e a
    // resposta não entra na conversa aberta.
    channel?: string,
    channelPick?: string | null
  ): Promise<void> {
    try {
      await window.electronAPI?.executeWithLoop(message, model, mode, provider, attachments, voice, pastedChars, channel, channelPick);
    } catch (error: any) {
      console.error('Erro ao executar agente:', error);
      throw new Error(error.message || 'Falha ao processar mensagem');
    }
  }

  static stopExecution(): void {
    console.log('[AgentService] Stop requested');
    window.electronAPI?.stopExecution();
  }
}
