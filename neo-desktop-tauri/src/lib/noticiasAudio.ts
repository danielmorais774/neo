// Áudio do resumo de notícias entregue no chat: em vez do botão genérico de
// download, a bolha mostra o cartão "enviado para o player" (NoticiasPlayerCard).
//
// O reconhecimento é pelo NOME, que o core monta em código e nunca passa pelo
// modelo (neo-core/core/jobs/runner_noticias.py):
//   noticias-edicao-AAAA-MM-DD-HHhMM.mp3      a edição inteira (até 5 min)
//   noticias-<categoria>-AAAA-MM-DD-HHhMM.mp3 o resumo de uma categoria só
// As faixas por notícia (`noticias-<cat>-NN-<carimbo>`) não chegam ao chat e não
// casam aqui. Sem ffmpeg na VPS o core grava .wav.

export interface NoticiasAudio {
  /** Rótulo do resumo: "Resumo das notícias", "Resumo de política"… */
  titulo: string;
  /** Quando a edição foi gerada, no fuso do core: "22/11 às 13h52". */
  quando: string;
}

const NOME_RE =
  /^noticias-(edicao|tecnologia|ia|politica)-(\d{4})-(\d{2})-(\d{2})-(\d{2})h(\d{2})\.(mp3|wav)$/i;

const TITULOS: Record<string, string> = {
  edicao: 'Resumo das notícias',
  tecnologia: 'Resumo de tecnologia',
  ia: 'Resumo de inteligência artificial',
  politica: 'Resumo de política',
};

/** O arquivo é o áudio de um resumo de notícias? `null` para qualquer outro. */
export function noticiasAudio(nome: string): NoticiasAudio | null {
  const m = NOME_RE.exec((nome || '').trim());
  if (!m) return null;
  const [, chave, , mes, dia, hora, minuto] = m;
  return {
    titulo: TITULOS[chave.toLowerCase()] ?? 'Resumo das notícias',
    quando: `${dia}/${mes} às ${hora}h${minuto}`,
  };
}
