/**
 * Pausa o enfeite animado (orbs do fundo, linha de scan) quando a janela não
 * está em foco ou está escondida.
 *
 * Por quê: as orbs se mexem sob um `backdrop-filter` que cobre a janela
 * inteira, então o WebKit refaz o blur do fundo todo a cada frame — mesmo com
 * a janela aberta ao lado do editor, sem ninguém olhando. Isso soma no
 * WebContent e no WindowServer e o Mac acaba limitando a CPU. Só o enfeite
 * pausa; spinners e indicadores de progresso continuam rodando.
 *
 * Marca `data-pausa-visual` no <html>; o CSS decide o que pausar.
 */
const ATTR = 'data-pausa-visual'

function aplicar(): void {
  const parado = document.hidden || !document.hasFocus()
  const root = document.documentElement
  if (parado) root.setAttribute(ATTR, '')
  else root.removeAttribute(ATTR)
}

export function iniciarPausaVisual(): void {
  aplicar()
  window.addEventListener('focus', aplicar)
  window.addEventListener('blur', aplicar)
  document.addEventListener('visibilitychange', aplicar)
}
