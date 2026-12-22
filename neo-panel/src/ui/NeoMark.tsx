export default function NeoMark({ size, className }: { size: number; className?: string }) {
  return <img className={className} src={`${import.meta.env.BASE_URL}neo-brand.png`} width={size} height={size} alt="" />;
}
