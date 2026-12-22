import { useEffect, useState } from 'react';
import DesktopIcon from './DesktopIcon';
import NeoMark from './NeoMark';
import { crew, type CrewAvatarKind, type CrewBotProfile, type CrewRoomIcon } from '../lib/crew';

const images = new Map<string, Promise<string>>();

/**
 * Avatar de um bot ou de uma sala. `kind` vem da identidade do bot (crewAvatarKind), nunca do cérebro escolhido:
 * trocar o modelo não troca a cara do bot. Sem `kind`, mostra o ícone da sala.
 */
export default function CrewAvatar({ name, kind, icon = 'rooms', profile, botId, size = 'regular' }: {
  name: string; kind?: CrewAvatarKind; icon?: CrewRoomIcon; profile?: Partial<CrewBotProfile>; botId?: string; size?: 'regular' | 'small' | 'large';
}) {
  const file = profile?.avatar_file_id;
  const key = botId && file ? `${botId}:${file}` : '';
  const [image, setImage] = useState<{ key: string; url: string }>();
  useEffect(() => {
    if (!key || !botId || !file) return;
    let pending = images.get(key);
    if (!pending) {
      pending = crew.botAvatar(botId, file).then((reply) => reply.image);
      images.set(key, pending);
    }
    let active = true;
    void pending.then((url) => { if (active) setImage({ key, url }); }, () => images.delete(key));
    return () => { active = false; };
  }, [botId, file, key]);
  const tone = kind && kind !== 'bot' ? kind : 'room';
  const symbol = profile?.avatar || (!kind ? icon : null);
  const colorClass = profile?.color ? ` crew-bot-color--${profile.color}` : '';
  return <span className={`crew-avatar crew-avatar--${tone} crew-avatar--${size}${colorClass}`} aria-hidden="true">
    {image?.key === key ? <img src={image.url} alt="" /> : symbol
      ? <DesktopIcon name={symbol} size={size === 'large' ? 26 : 17} />
      : kind === 'neo' ? <NeoMark size={32} /> : name.slice(0, 1).toLocaleUpperCase('pt-BR')}
  </span>;
}
