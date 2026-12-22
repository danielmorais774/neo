import devMark from '../../src-tauri/icons/icon-dev.png';

export default function NeoMark({ size, className }: { size: number; className?: string }) {
  const src = import.meta.env.VITE_NEO_DESKTOP_DEV === '1'
    ? devMark
    : `${import.meta.env.BASE_URL}neo-brand.png`;
  return <img className={className} src={src} width={size} height={size} alt="" />;
}
