import type { CSSProperties } from 'react';
import claude from '../assets/providers/claude.svg';
import codex from '../assets/providers/codex.svg';
import type { CrewBotProvider } from '../lib/crew';
import NeoMark from './NeoMark';

const icons = { claude, codex };

export default function CrewProviderIcon({ provider }: { provider: CrewBotProvider }) {
  const style = provider === 'neo' ? undefined : { '--provider-icon': `url("${icons[provider]}")` } as CSSProperties;
  return <span aria-hidden="true" className="crew-provider-icon" data-provider={provider} style={style}>
    {provider === 'neo' && <NeoMark size={20} />}
  </span>;
}
