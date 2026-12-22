// Galeria de desenvolvimento, sem API, conta ou dados reais.
import { createRoot } from 'react-dom/client';
import RichMarkdown from '../components/RichMarkdown';
import { ResultCard, BackstagePanel } from '../components/DeliveryParts';
import type { Delivery } from '../types';

const evidence = { value: 'Produto de teste', url: 'https://store.test/item', excerpt: 'Produto de teste · R$ 100,00 no PIX', at: '2026-11-28T23:00:00Z', tab: 'C', step: 23 };
const imageUrl = 'https://store.test/ssd.png';
// Só nesta página de desenvolvimento: miniatura sintética, sem fetch externo.
window.electronAPI = { ...window.electronAPI, loadChatImage: async () => ({
  dataUrl: 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128"><rect x="12" y="40" width="104" height="48" rx="6" fill="#198455"/><rect x="30" y="48" width="34" height="28" fill="#222"/><path d="M18 80h92" stroke="#c6a548" stroke-width="8"/><text x="70" y="65" font-size="12" fill="white">SSD</text></svg>'),
  name: 'SSD sintético', mime: 'image/svg+xml', sizeBytes: 300,
}) } as typeof window.electronAPI;
const delivery: Delivery = {
  v: 2, conclusion: '**A entrega ficou parcial.**', facts: [], result: [], report: `| Imagem | Produto | À vista | Vendedor |
|---|---|--:|---|
| ![SSD](${imageUrl}) | [Alpha NVMe 1TB](https://store.test/alpha) | R$ 100,00 | Loja A |
| | [Beta NVMe 1TB](https://store.test/beta) | R$ 120,00 | Loja B |

Falta conferir uma oferta que apareceu na busca.

Conferido na página de cada item às 20:00 · li 5 de 754 resultados · comparação limitada aos itens lidos`,
  result_open: true, result_preview: 3,
  backstage: { footers: [], for_brain: [], images: [], job: { id: 'synthetic', kind: 'browser_local', title: 'Consulta sintética', status: 'completed', duration_s: 20 },
    conferencia: { outcome: 'partial', checks: ['fallback em código'], raw_notes: ['Nota bruta de teste, sem dado pessoal.'],
      result: { items: [{ key: 'https://store.test/item', fields: { nome: evidence, imagem: { ...evidence, value: imageUrl } } }], candidates: [], gaps: ['Falta conferir uma oferta.'] } },
  },
};

createRoot(document.getElementById('root')!).render(
  <main style={{ maxWidth: 1020, margin: '32px auto', font: '16px system-ui', color: '#e5e7eb' }}>
    <style>{'body{background:#14161b}article{border:1px solid #353b46;border-radius:14px;padding:24px;margin-bottom:24px}a{color:#8ab4ff}h1{font-size:26px}h2{font-size:20px}'}</style>
    <h1>Galeria da entrega</h1>
    <article><h2>Ranking parcial e recibo</h2><RichMarkdown>{delivery.conclusion}</RichMarkdown><ResultCard delivery={delivery} /></article>
    <article><h2>Conferência no ⓘ</h2><BackstagePanel delivery={delivery} /></article>
    <article><h2>Comparação sem job</h2><RichMarkdown>{`**Para uma fila simples, comece pela alternativa com menos operação.**

| Opção | Uso | Operação |
| - | - | - |
| A | Fila simples | Baixa |
| B | Roteamento de mensagens | Média |
| C | Histórico de eventos | Alta |`}</RichMarkdown></article>
    <article><h2>Resposta curta</h2><RichMarkdown>{'De nada!'}</RichMarkdown></article>
  </main>,
);
