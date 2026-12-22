(() => {
  const sessionId = crypto.randomUUID();
  const pending = [];
  let timer;
  let sending = false;

  function schedule(delay = 450) {
    if (!timer) timer = window.setTimeout(flush, delay);
  }

  async function flush() {
    timer = undefined;
    if (sending || !pending.length) return;
    sending = true;
    const events = pending.splice(0, 40);
    try {
      const response = await fetch('/diagnostics/events', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({session_id: sessionId, events}),
        keepalive: true,
      });
      if (response.status >= 500) throw new Error('Servidor de diagnóstico indisponível');
    } catch {
      pending.unshift(...events);
    } finally {
      sending = false;
      if (pending.length > 240) pending.splice(0, pending.length - 240);
      if (pending.length) schedule(1200);
    }
  }

  function record(event, turn, details = {}) {
    const now = performance.now();
    pending.push({
      event, at_ms: Math.round(performance.timeOrigin + now), clock_ms: Math.round(now),
      turn_id: turn?.id, details,
    });
    if (pending.length > 240) pending.shift();
    schedule();
  }

  function snippets(details) {
    if (!document.querySelector('#trace-text')?.checked) return {};
    return Object.fromEntries(Object.entries(details)
      .filter(([, value]) => typeof value === 'string')
      .map(([key, value]) => [key, Array.from(value).slice(0, 240).join('')]));
  }

  function newTurn() {
    return {id: crypto.randomUUID(), start: performance.now()};
  }

  window.previewTrace = {
    record, snippets, newTurn,
    elapsed: start => Math.round(performance.now() - start),
    link: turn => ({session_id: sessionId, turn_id: turn.id}),
    close,
  };
  const diagnosticLink = document.querySelector('#diagnostics-link');
  diagnosticLink.href += '?sessao=' + encodeURIComponent(sessionId);
  record('sessao.aberta');
  document.querySelector('#trace-text').addEventListener('change', event => {
    record('sessao.trechos', undefined, {enabled: event.target.checked});
  });
  function close() {
    record('sessao.saida');
    if (pending.length) {
      const events = pending.splice(0, 40);
      const body = new Blob([JSON.stringify({session_id: sessionId, events})], {type: 'application/json'});
      navigator.sendBeacon('/diagnostics/events', body);
    }
  }
})();
