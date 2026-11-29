'use strict';
/* LegiClone : amélioration progressive, sans dépendance, sans accès réseau externe. */
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const el = (tag, props = {}, ...kids) => {
    const n = Object.assign(document.createElement(tag), props);
    n.append(...kids);
    return n;
  };
  const store = {
    get(key, fallback) {
      try { const v = JSON.parse(localStorage.getItem(key)); return v ?? fallback; } catch { return fallback; }
    },
    set(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* navigation privée */ } },
  };
  const MAX = 10;
  const isField = (e) => e && (e.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName));

  // Raccourci « / » et Échap
  function shortcuts() {
    const q = $('input#q');
    if (!q) return;
    document.addEventListener('keydown', (ev) => {
      if (ev.key === '/' && !ev.ctrlKey && !ev.metaKey && !ev.altKey && !isField(document.activeElement)) {
        ev.preventDefault();
        q.focus();
        q.select();
      } else if (ev.key === 'Escape' && document.activeElement === q) {
        q.blur();
      }
    });
  }

  // Copie de l'identifiant
  function legacyCopy(text) {
    const t = el('textarea', { value: text });
    t.style.cssText = 'position:fixed;top:0;left:0;opacity:0';
    document.body.append(t);
    t.select();
    try { document.execCommand('copy'); } finally { t.remove(); }
  }
  function copy() {
    document.addEventListener('click', async (ev) => {
      const b = ev.target.closest('button.copy[data-copy]');
      if (!b || b.classList.contains('copied')) return;
      const text = b.dataset.copy;
      try {
        if (window.isSecureContext && navigator.clipboard) await navigator.clipboard.writeText(text);
        else legacyCopy(text);
      } catch { try { legacyCopy(text); } catch { return; } }
      const label = b.textContent;
      b.classList.add('copied');
      b.textContent = 'Copié';
      setTimeout(() => { b.classList.remove('copied'); b.textContent = label; }, 1500);
    });
  }

  // Défilement infini
  function infinite() {
    if (!('IntersectionObserver' in window)) return;
    $$('ol.hits[data-next]').forEach((list) => {
      const pages = list.parentElement.querySelector('nav.pages');
      if (pages) pages.hidden = true;
      const sentinel = el('div', { className: 'sentinel' });
      sentinel.setAttribute('aria-hidden', 'true');
      list.after(sentinel);
      let busy = false;
      let obs = null;
      const done = () => { if (obs) obs.disconnect(); sentinel.remove(); };
      const load = async () => {
        if (busy || !list.dataset.next) return;
        busy = true;
        sentinel.classList.add('loading');
        try {
          const r = await fetch(list.dataset.next, { headers: { Accept: 'text/html' }, credentials: 'same-origin' });
          if (!r.ok) throw new Error(r.status);
          list.insertAdjacentHTML('beforeend', await r.text());
          const next = r.headers.get('X-Next');
          if (next) list.dataset.next = next; else { delete list.dataset.next; done(); }
        } catch {
          done();
          if (pages) pages.hidden = false;
        } finally {
          busy = false;
          sentinel.classList.remove('loading');
        }
      };
      obs = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) load(); }, { rootMargin: '400px' });
      obs.observe(sentinel);
    });
  }

  // Épingles
  const pins = () => store.get('lc.pins', []).filter((p) => p && p.cid);
  function syncPins() {
    const cids = new Set(pins().map((p) => p.cid));
    $$('li[data-cid] button.pin').forEach((b) => {
      b.setAttribute('aria-pressed', String(cids.has(b.closest('li[data-cid]').dataset.cid)));
    });
  }
  function pinned() {
    const sec = $('section#pinned');
    const list = sec && $('ul', sec);
    const mine = pins();
    if (!list || !mine.length) return;
    const h = $('h2', sec);
    const title = sec.dataset.pinnedTitle || (h && h.dataset.pinnedTitle);
    if (h && title) h.textContent = title;
    list.replaceChildren(...mine.map((p) => {
      const b = el('button', { type: 'button', className: 'pin', title: 'Désépingler', textContent: '★' });
      b.setAttribute('aria-pressed', 'true');
      b.setAttribute('aria-label', 'Désépingler');
      const li = el('li', {}, el('a', { href: '/legi/textes/' + encodeURIComponent(p.cid), textContent: p.title || p.cid }), ' ', b);
      li.dataset.cid = p.cid;
      li.dataset.title = p.title || '';
      return li;
    }));
  }
  function pinning() {
    syncPins();
    pinned();
    document.addEventListener('click', (ev) => {
      const b = ev.target.closest('button.pin');
      const li = b && b.closest('li[data-cid]');
      if (!li) return;
      const { cid, title } = li.dataset;
      const mine = pins();
      const has = mine.some((p) => p.cid === cid);
      store.set('lc.pins', has ? mine.filter((p) => p.cid !== cid) : [...mine, { cid, title: title || cid }]);
      syncPins();
    });
  }

  // Historique
  // Une recherche est identifiée par sa requête normalisée (casse, espaces) : la plus récente l'emporte.
  const searchKey = (s) => String(s.q || '').trim().replace(/\s+/g, ' ').toLowerCase();
  const dedupe = (arr, key) => {
    const seen = new Set();
    return arr.filter((x) => { const k = key(x); if (!k || seen.has(k)) return false; seen.add(k); return true; });
  };
  const history = () => {
    const h = store.get('lc.history', {});
    return {
      searches: dedupe(Array.isArray(h.searches) ? h.searches : [], searchKey),
      docs: dedupe(Array.isArray(h.docs) ? h.docs : [], (d) => d.url),
    };
  };
  const push = (arr, item, same) => [item, ...arr.filter((x) => !same(x))].slice(0, MAX);
  function record() {
    const h = history();
    let changed = false;
    if (location.pathname === '/recherche') {
      const p = new URLSearchParams(location.search);
      const q = (p.get('q') || '').trim().replace(/\s+/g, ' ');
      if (q) {
        const item = { q, type: p.get('type') || '', date: p.get('date') || '' };
        h.searches = push(h.searches, item, (x) => searchKey(x) === searchKey(item));
        changed = true;
      }
    }
    const doc = $('meta[name=lc-doc]');
    if (doc) {
      const item = { url: location.pathname + location.search, title: doc.content, id: doc.dataset.id || '' };
      h.docs = push(h.docs, item, (x) => x.url === item.url);
      changed = true;
    }
    if (changed) store.set('lc.history', h);
  }
  function showHistory() {
    const sec = $('section#history');
    if (!sec) return;
    const h = history();
    const fill = (name, items, build) => {
      let ul = $(`ul[data-list=${name}]`, sec);
      if (!ul) { ul = el('ul'); ul.dataset.list = name; sec.append(ul); }
      ul.replaceChildren(...items.map(build));
    };
    fill('searches', h.searches, (s) => {
      const p = new URLSearchParams({ q: s.q });
      if (s.type) p.set('type', s.type);
      if (s.date) p.set('date', s.date);
      return el('li', {}, el('a', { href: '/recherche?' + p, textContent: s.q }));
    });
    fill('docs', h.docs, (d) => el('li', {}, el('a', { href: d.url, textContent: d.title || d.id || d.url })));
    sec.hidden = !(h.searches.length || h.docs.length);
    const clear = $('[data-clear-history]', sec);
    if (clear) clear.addEventListener('click', () => {
      store.set('lc.history', { searches: [], docs: [] });
      $$('ul[data-list]', sec).forEach((u) => u.replaceChildren());
      sec.hidden = true;
    });
  }

  // Filtre de liste
  const norm = (s) => s.toLowerCase().normalize('NFD').replace(/\p{Diacritic}/gu, '');
  function filters() {
    $$('input[data-filter]').forEach((input) => {
      input.addEventListener('input', () => {
        const needle = norm(input.value.trim());
        $$(input.dataset.filter + ' li').forEach((li) => { li.hidden = !norm(li.textContent).includes(needle); });
      });
    });
  }

  // Thème clair / sombre (appliqué au chargement par theme.js)
  function theme() {
    const b = $('button[data-theme-toggle]');
    if (!b) return;
    const root = document.documentElement;
    const dark = () => (root.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')) === 'dark';
    const show = () => {
      const d = dark();
      b.textContent = d ? '☀' : '☾';
      b.title = d ? 'Passer en mode clair' : 'Passer en mode sombre';
      b.setAttribute('aria-label', b.title);
      b.setAttribute('aria-pressed', String(d));
    };
    b.hidden = false;
    show();
    b.addEventListener('click', () => {
      const t = dark() ? 'light' : 'dark';
      root.dataset.theme = t;
      try { localStorage.setItem('lc.theme', t); } catch { /* navigation privée */ }
      show();
    });
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', show);
  }

  for (const f of [theme, shortcuts, copy, infinite, pinning, record, showHistory, filters]) {
    try { f(); } catch (e) { console.error(e); }
  }
})();
