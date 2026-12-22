// Áudio do resumo de notícias no chat (lib/noticiasAudio.ts): no Mac com o notch,
// o Neo já põe o resumo para tocar no player da ilha (tool `player_noticias`),
// então o mp3 não é o assunto da bolha — o cartão diz para onde o áudio foi e
// deixa o download discreto no canto. Sem notch (outro sistema, ou ele fechado),
// o mesmo cartão avisa e o download vira o caminho para ouvir.

import { memo, useEffect, useState } from 'react';
import type { GeneratedFile } from '../types';
import type { NoticiasAudio } from '../lib/noticiasAudio';
import './NoticiasPlayerCard.css';

// Último valor visto: as bolhas seguintes (rolar o histórico, outra resposta)
// já nascem com ele, sem piscar o texto enquanto o Rust responde.
let ultimoDisponivel: boolean | null = null;

function usePlayerDisponivel(): boolean | null {
  const [disponivel, setDisponivel] = useState<boolean | null>(ultimoDisponivel);
  useEffect(() => {
    let vivo = true;
    // Dentro do `then`: fora do app (prévia no navegador) não há ponte, e o
    // erro cai no `catch` como "sem player".
    Promise.resolve()
      .then(() => window.electronAPI.noticiasPlayerDisponivel())
      .then((sim) => {
        ultimoDisponivel = Boolean(sim);
        if (vivo) setDisponivel(Boolean(sim));
      })
      .catch(() => {
        if (vivo) setDisponivel(false);
      });
    return () => {
      vivo = false;
    };
  }, []);
  return disponivel;
}

function tamanho(bytes: number): string {
  if (!bytes) return '';
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

// Alturas das barras do ícone (fração do quadro). Estático de propósito: o cartão
// fica no histórico, e animação parada na tela custa CPU à toa.
const BARRAS = [0.45, 0.8, 0.55, 1, 0.65];

interface Props {
  file: GeneratedFile;
  info: NoticiasAudio;
  baixando: boolean;
  onBaixar: () => void;
}

function NoticiasPlayerCard({ file, info, baixando, onBaixar }: Props) {
  const disponivel = usePlayerDisponivel();
  const semPlayer = disponivel === false;
  const extensao = (file.name.split('.').pop() || 'mp3').toLowerCase();
  const peso = tamanho(file.sizeBytes);
  const dica = `Baixar o ${extensao}${peso ? ` · ${peso}` : ''}`;

  let principal = 'Áudio do resumo';
  if (disponivel === true) principal = 'Enviado para o player';
  else if (semPlayer) principal = 'O player do notch está fechado — baixe o áudio';

  return (
    <div className={`noticias-player-card${semPlayer ? ' sem-player' : ''}`}>
      <div className="noticias-player-icone" aria-hidden="true">
        <svg viewBox="0 0 20 20" width="20" height="20">
          {BARRAS.map((h, i) => (
            <rect
              key={i}
              x={1.5 + i * 3.6}
              y={10 - h * 8}
              width="2.2"
              height={h * 16}
              rx="1.1"
              fill="currentColor"
            />
          ))}
        </svg>
      </div>

      <div className="noticias-player-corpo">
        <span className="noticias-player-rotulo">
          {info.titulo} · {info.quando}
        </span>
        <span className="noticias-player-principal">{principal}</span>
        {/* Sem "tocando": o cartão fica no histórico, e o player segue a vida. */}
        {disponivel === true && (
          <span className="noticias-player-detalhe">
            Ilha do notch · diga “pausa”, “pula” ou “repete essa”
          </span>
        )}
      </div>

      <button
        type="button"
        className="noticias-player-baixar"
        title={dica}
        aria-label={dica}
        disabled={baixando}
        onClick={onBaixar}
      >
        {baixando ? (
          <span className="noticias-player-girando" aria-hidden="true" />
        ) : (
          <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor"
            strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M12 4v11" />
            <path d="m7 10 5 5 5-5" />
            <path d="M5 20h14" />
          </svg>
        )}
      </button>
    </div>
  );
}

export default memo(NoticiasPlayerCard);
