// Leitor de evidência comum ao CDP e à extensão. Não lê valores de inputs.
// Texto literal da página não pode forjar as fronteiras reservadas.
globalThis.__neoReadEvidence = function (root, limit, options = {}) {
  const encoder = new TextEncoder();
  const byteLimit = options.bytes ?? Math.min(limit * 4, 48000);
  let bytes = 0;
  let reserve = 0;
  let reserveBytes = 0;
  let cut = false;
  const parts = [];
  let size = 0;
  let visited = 0;
  const add = text => {
    if (!text || cut) return;
    text = text.replace(/[ \t]+/g, ' ').replace(/\n{3,}/g, '\n\n');
    const room = limit - size - reserve;
    const space = byteLimit - bytes - reserveBytes;
    let used = encoder.encode(text).length;
    if (text.length > room || used > space) {
      let fit = '';
      used = 0;
      for (const char of text) {
        const width = encoder.encode(char).length;
        if (fit.length + char.length > room || used + width > space) break;
        fit += char;
        used += width;
      }
      // Não converter o prefixo de uma palavra cortada em prova literal.
      text = fit && /[\p{L}\p{N}]/u.test(text[fit.length - 1] || '') &&
        /[\p{L}\p{N}]/u.test(text[fit.length] || '') ? fit.replace(/[^\s]+$/u, '') : fit;
      used = encoder.encode(text).length;
      cut = true;
    }
    parts.push(text);
    size += text.length;
    bytes += used;
  };
  const framed = (open, close, emit) => {
    const openBytes = encoder.encode(open).length;
    const closeBytes = encoder.encode(close).length;
    if (size + reserve + open.length + close.length >= limit ||
        bytes + reserveBytes + openBytes + closeBytes >= byteLimit) {
      cut = true;
      return;
    }
    parts.push(open);
    size += open.length;
    bytes += openBytes;
    reserve += close.length;
    reserveBytes += closeBytes;
    emit();
    reserve -= close.length;
    reserveBytes -= closeBytes;
    parts.push(close);
    size += close.length;
    bytes += closeBytes;
  };
  const clean = text => String(text || '').replace(/⟦/g, '［').replace(/⟧/g, '］');
  const splitPrice = node => {
    if (!node.matches('.a-price,.priceToPay') || node.querySelector('.a-price,a[href],del,s,strike')) return '';
    const groups = ['.a-price-whole', '.a-price-fraction'].map(selector => node.querySelectorAll(selector));
    if (groups.some(group => group.length !== 1)) return '';
    const [amount, cents] = groups.map(group => group[0]);
    if ([amount, cents].some(part => {
      const style = getComputedStyle(part);
      return !part.getClientRects().length || style.visibility !== 'visible' || style.opacity === '0';
    })) return '';
    // Os componentes do preço fornecem a posição decimal. Dígitos de texto
    // livre nunca são divididos por heurística.
    const whole = amount.innerText.trim().replace(/[,.]$/, '').trim();
    const fraction = cents.innerText.trim();
    if (!/^(?:\d{1,3}(?:\.\d{3})+|\d+)$/.test(whole) || !/^\d{2}$/.test(fraction)) return '';
    const symbols = node.querySelectorAll('.a-price-symbol');
    const accessible = node.querySelectorAll('.a-offscreen');
    const label = accessible.length === 1 && accessible[0].textContent.trim().match(/^R\$\s*([\d.]+),(\d{2})$/);
    if (symbols.length !== 1 || symbols[0].textContent.trim() !== 'R$') {
      // A alternativa de acessibilidade tem de confirmar os dígitos visíveis do mesmo preço.
      if (!label || label[1].replace(/\./g, '') !== whole.replace(/\./g, '') || label[2] !== fraction) return '';
    }
    return 'R$ ' + whole + ',' + fraction;
  };
  const generated = (node, side) => {
    const value = getComputedStyle(node, side).content;
    if (!value || value === 'none' || value === 'normal') return;
    // Somente conteúdo literal renderizado, jamais URL ou atributo adivinhado.
    try { if (value[0] === '"') add(clean(JSON.parse(value))); } catch (_) { /* CSS composto não é texto literal */ }
  };
  const visit = node => {
    if (!node || cut) return;
    if (++visited > 20000) { cut = true; return; }
    if (node.nodeType === 3) { add(clean(node.textContent)); return; }
    if (node.nodeType !== 1) return;
    if (/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|INPUT|TEXTAREA|SELECT)$/.test(node.tagName)) return;
    if (node.hidden || (options.exclude && node.matches(options.exclude))) return;
    const style = getComputedStyle(node);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return;
    const link = node.tagName === 'A' && /^https?:/.test(node.href || '') ? node.href : '';
    const previous = /^(DEL|S|STRIKE)$/.test(node.tagName) || node.matches('.a-price[data-a-strike="true"]') || style.textDecorationLine.includes('line-through');
    const emit = () => {
      const block = /^(DIV|P|LI|ARTICLE|SECTION|H[1-6]|TR|BR)$/.test(node.tagName);
      if (block) add('\n');
      generated(node, '::before');
      const amount = splitPrice(node);
      const children = node.tagName === 'SLOT' ? node.assignedNodes({flatten: true}) :
        (node.shadowRoot ? node.shadowRoot.childNodes : node.childNodes);
      if (amount) add(' ' + amount + ' ');
      else for (const child of children.length ? children : node.childNodes) {
        visit(child);
        if (cut) break;
      }
      generated(node, '::after');
      if (block) add('\n');
    };
    const content = previous ? () => framed(' ⟦anterior⟧ ', ' ⟦/anterior⟧ ', emit) : emit;
    if (link) framed(' ⟦→' + clean(link) + '⟧ ', ' ⟦/→⟧ ', content);
    else content();
  };
  visit(root);
  const text = parts.join('').replace(/[ \t]+/g, ' ').replace(/\n{3,}/g, '\n\n').trim();
  return options.details ? {text, cut} : text;
};

(() => {
  const chrome = 'nav,header,footer,[role="navigation"],[role="banner"],[role="contentinfo"]';
  const fold = text => text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
  const visible = node => !!node?.getClientRects().length && getComputedStyle(node).visibility !== 'hidden';
  const currency = /(?:r\$|[€£$])\s*[\d\u200b]/i;
  const payment = /\b(?:pix|boleto|pagamento|payment|a vista|parcelas|installments)\b/;
  const commerceControl = /\b(?:comprar|compra|carrinho|buy now|add to cart|avise-me)\b/;
  const solidRegion = (root, selector) => [...root.querySelectorAll(selector)].filter(
    el => visible(el) && !el.closest(chrome)
  );
  const titleOf = root => {
    const headings = solidRegion(root, 'h1').filter(el => !el.closest('a[href]'));
    const titles = headings.length ? headings : solidRegion(root, '[itemprop="name"]').filter(el => !el.closest('a[href]'));
    const unique = [...new Set(titles.map(el => el.innerText.trim()).filter(Boolean))];
    return unique.length === 1 ? {node: titles.find(el => el.innerText.trim() === unique[0]), text: unique[0]} : null;
  };
  const selectedOffer = root => {
    const semantic = solidRegion(root, '[itemprop="offers"],aside,[role="complementary"],section[aria-label]');
    const explicit = semantic.filter(el => {
      const label = fold(el.getAttribute('aria-label') || '');
      return /\b(?:oferta selecionada|selected offer|opcoes de compra|buying options)\b/.test(label)
        && currency.test(el.innerText);
    });
    if (explicit.length === 1) return explicit[0];
    if (explicit.length > 1) return null;
    const scopes = semantic.filter(el => {
      if (el.innerText.length > 5000 || !currency.test(el.innerText)) return false;
      return el.matches('[itemprop="offers"]') || [...el.querySelectorAll('button,[role="button"],input[type="submit"]')]
        .some(control => visible(control) && commerceControl.test(fold(control.innerText || control.value || control.getAttribute('aria-label') || '')));
    });
    return scopes.length === 1 ? scopes[0] : null;
  };
  const searchRegions = (root, term) => {
    const nodes = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const scopes = new Set();
    let node;
    for (let visited = 0; visited < 15000 && scopes.size < 12 && (node = nodes.nextNode()); visited++) {
      if (!fold(node.nodeValue).includes(term)) continue;
      const first = node.parentElement;
      if (!visible(first) || first.closest(chrome + ',script,style,template')) continue;
      let region = first;
      for (let parent = first; parent && parent !== root && !parent.matches(chrome); parent = parent.parentElement) {
        const text = parent.innerText || '';
        if (text.length > 1500) break;
        region = parent;
        if (currency.test(text) && payment.test(fold(text))) break;
        if (parent.matches('p,li,dt,dd,tr,h1,h2,h3') && !payment.test(term)) break;
      }
      const enclosingLink = first.closest('a[href]');
      if (enclosingLink && !region.contains(enclosingLink)) region = enclosingLink;
      if ([...scopes].some(el => el.contains(region))) continue;
      for (const el of scopes) if (region.contains(el)) scopes.delete(el);
      scopes.add(region);
    }
    return [...scopes];
  };

  globalThis.__neoEvidencePayload = function (root, limit, {region = 'document', term} = {}) {
    if (!root) return {};
    const inDocument = region === 'document';
    const productTitle = inDocument && solidRegion(root, '#productTitle').find(node =>
      !node.closest('a[href]') && node.innerText.trim());
    const amazonPrice = productTitle && solidRegion(root, '#apex_desktop,#corePriceDisplay_desktop_feature_div')
      .find(node => currency.test(node.innerText));
    const amazonPage = Boolean(productTitle && (amazonPrice || root.querySelector('#desktop_buybox,#buybox')));
    const title = amazonPage ? {node: productTitle, text: productTitle.innerText.trim()} : titleOf(root);
    const offer = inDocument && title ? selectedOffer(root) || amazonPrice : null;
    const query = typeof term === 'string' ? fold(term).trim() : '';
    const searchScope = query && offer ? searchRegions(offer, query) : [];
    const scopes = query
      ? (searchScope.length ? [offer] : searchRegions(root, query))
      : (offer ? [...new Set([title.node, offer])] : [root]);
    const encoder = new TextEncoder();
    const bytes = Math.min(limit * 4, 48000);
    const separator = '\n ⟦regiao⟧ \n';
    let text = '';
    let cut = false;
    for (const scope of scopes) {
      const prefix = text ? separator : '';
      const room = limit - text.length - prefix.length;
      const space = bytes - encoder.encode(text + prefix).length;
      if (room <= 0 || space <= 0) { cut = true; break; }
      const proof = globalThis.__neoReadEvidence(scope, room, {exclude: chrome, details: true, bytes: space});
      if (proof.text) text += prefix + proof.text;
      cut ||= proof.cut;
    }
    const imageRoot = amazonPage ? root.querySelector('#imgTagWrapperId') || root :
      (offer && (scopes.includes(offer) || !query) ? offer : root);
    return {
      evidence_text: text,
      evidence_links: Boolean(text),
      evidence_region: query ? 'busca:' + query : region,
      evidence_title: title?.text || '',
      evidence_item_page: Boolean(amazonPage || title && offer),
      evidence_truncated: cut,
      evidence_images: globalThis.__neoReadImages(imageRoot, limit),
    };
  };
})();

globalThis.__neoReadEffect = function (root, limit) {
  const forms = Array.from(document.forms).filter(form => {
    const style = getComputedStyle(form);
    return form.getAttribute('role') !== 'search' && style.display !== 'none' && style.visibility !== 'hidden'
      && Array.from(form.elements).some(el => !/^(hidden|search|submit|button|reset)$/.test(el.type));
  });
  if (forms.length > 1) return null;
  const form = forms[0];
  const fields = form ? Array.from(form.elements).filter(el =>
    !/^(password|hidden|submit|button|reset|file)$/.test(el.type) && el.value && (!/^(checkbox|radio)$/.test(el.type) || el.checked)
  // Rádio e caixa: o `value` é interno do site ("Alternativa 5: …: 12345" no
  // job 542b36dc). O que vale para quem lê é que a opção ficou marcada.
  ).map(el => ((el.labels && el.labels[0]?.innerText) || el.name || 'Campo') + ': '
    + (/^(checkbox|radio)$/.test(el.type) ? 'marcado' : el.value)) : [];
  return { text: globalThis.__neoReadEvidence(form || root, limit), form_present: Boolean(form), fields, url: location.href };
};

globalThis.__neoReadImages = function (root, limit) {
  const images = [];
  let size = 0;
  const add = (url, owner, label) => {
    if (!/^https?:/.test(url || '') || size >= limit) return;
    images.push({url, owner, label});
    size += url.length + owner.length + label.length;
  };
  const og = document.querySelector('meta[property="og:image"]');
  if (og?.content) {
    try { add(new URL(og.content, location.href).href, location.href, 'og:image'); } catch { /* meta inválida não derruba a leitura */ }
  }
  for (const image of (root || document.body).querySelectorAll('img')) {
    const link = image.closest('a[href]');
    add(image.currentSrc || image.src, link?.href || location.href, image.alt || 'imagem');
    if (size >= limit) break;
  }
  return images;
};

// Censo de cartões irmãos, com ou sem marcação semântica de lista.
// Links com preço definem a estrutura; menus e anúncios não definem o catálogo.
globalThis.__neoReadCatalog = function (root, limit) {
  if (!root) return {text: '', certain: false};
  const groupsByScope = new Map();
  const excluded = 'nav,header,footer,aside,[role="navigation"],[role="banner"],[role="contentinfo"],[role="complementary"]';
  const ad = /\b(patrocinad[oa]|sponsored|publicidade)\b/i;
  const texts = new Map();
  const read = node => {
    if (!texts.has(node)) texts.set(node, globalThis.__neoReadEvidence(node, limit));
    return texts.get(node);
  };
  const labelledAd = node => ad.test(node.getAttribute('aria-label') || '') ||
    [...node.children].some(c => c.matches('h1,h2,h3,h4,h5,h6,[role="heading"]') && ad.test(c.innerText));
  for (const anchor of root.querySelectorAll('a[href]')) {
    if (!/^https?:/.test(anchor.href) || anchor.closest(excluded)) continue;
    if (!/\d[\d.\s]*,\s*\d\s*\d/.test(read(anchor))) continue;
    let child = anchor;
    for (let scope = child.parentElement; scope && root.contains(scope); child = scope, scope = scope.parentElement) {
      if (!groupsByScope.has(scope)) groupsByScope.set(scope, new Map());
      const rows = groupsByScope.get(scope);
      if (!rows.has(child)) rows.set(child, new Set());
      rows.get(child).add(anchor.href);
      if (scope === root) break;
    }
  }
  const groups = [];
  for (const [scope, rows] of groupsByScope) {
    if (scope.closest(excluded) || labelledAd(scope)) continue;
    const owners = new Set();
    const rowTexts = [];
    let incomplete = false;
    for (const [row, links] of rows) {
      if (row.closest(excluded) || labelledAd(row) || ad.test(read(row))) continue;
      // Um bloco com vários produtos não é um cartão. Não sumir com ele
      // silenciosamente ao declarar a região inteira como inequívoca.
      if (links.size !== 1) { incomplete = true; continue; }
      const owner = [...links][0];
      if (owners.has(owner)) { incomplete = true; continue; }
      owners.add(owner);
      rowTexts.push(read(row));
    }
    if (rowTexts.length > 1) groups.push({scope, texts: rowTexts, incomplete});
  }
  groups.sort((a,b) => b.texts.length - a.texts.length);
  if (!groups.length) return {text: '', certain: false};
  const chosen = groups[0];
  const text = chosen.texts.join('\n');
  const ambiguous = groups.slice(1).some(g => !chosen.scope.contains(g.scope) && !g.scope.contains(chosen.scope));
  return {text: text.slice(0, limit), certain: !ambiguous && !chosen.incomplete && text.length <= limit,
          count: chosen.texts.length, truncated: text.length > limit};
};
