// Regras de texto e prazo da lista "Pendências" (ReleasePending.tsx), em módulo à
// parte para serem testáveis sem tela.

import type { ReleaseItem } from './tauriApi';

/** `pks:endereco.cep` → `endereco.cep`: o prefixo é ruído para quem lê. */
export function campoLegivel(campo: string): string {
  return campo.includes(':') ? campo.split(':', 2)[1] : campo;
}

/** Minutos que faltam para o pedido expirar; `null` quando o core não disse. */
export function minutosRestantes(expiraEm: string | null, agora: number): number | null {
  if (!expiraEm) return null;
  const alvo = Date.parse(expiraEm.endsWith('Z') || /[+-]\d\d:?\d\d$/.test(expiraEm) ? expiraEm : `${expiraEm}Z`);
  if (Number.isNaN(alvo)) return null;
  return Math.max(0, Math.ceil((alvo - agora) / 60_000));
}

/** O aviso de quem escreveu o pedido: vem ANTES da finalidade, que pode ser do atacante. */
export function avisoDeOrigem(item: ReleaseItem): string {
  if (item.origem === 'externo') return `Este pedido veio de ${item.origem_ref || 'um terceiro'}, não de você.`;
  if (item.origem === 'agenda') return 'Pedido de uma tarefa agendada, sem ninguém na frente.';
  if (item.nasceu_de_terceiro) return 'Este pedido nasceu de conteúdo de terceiro neste turno, não de um pedido seu.';
  return '';
}
