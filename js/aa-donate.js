/* ANARCHISM.AFRICA — Pay-what-you-can donate button
 *
 * One-tap donate that works on every page. Click → amount sheet
 * (preset $3/5/10/25 or custom) → Stripe-hosted checkout → thank-you
 * page. No cart, no account creation, no cookies.
 *
 * Public API:
 *   AA.donate.open({ fund?: 'pan-africa'|'editor'|'general', note?: string })
 *   AA.donate.buttonHtml({ fund, label, kind: 'chip'|'icon' }) — HTML string
 *
 * Any [data-aa-donate] element in the DOM auto-opens the sheet on click
 * with the attributes:
 *   data-aa-donate-fund   (optional, default 'general')
 *   data-aa-donate-note   (optional, pre-fills message to the collective)
 *   data-aa-donate-amount (optional, skip the sheet and go straight to Stripe)
 */
(function () {
  'use strict';

  const CSS = `
    .aa-donate-btn {
      display: inline-flex; align-items: center; justify-content: center; gap: 6px;
      padding: 8px 14px;
      background: var(--accent, #ffd700);
      color: #000;
      border: 2px solid var(--fg, #eee);
      font: 700 .74rem 'JetBrains Mono', monospace;
      letter-spacing: .08em; text-transform: uppercase;
      cursor: pointer;
      box-shadow: 3px 3px 0 0 rgba(0,0,0,.4);
      transition: transform .12s ease, box-shadow .12s ease;
    }
    .aa-donate-btn:hover { transform: translate(-1px,-1px); box-shadow: 4px 4px 0 0 rgba(0,0,0,.4); }
    .aa-donate-btn:active { transform: translate(1px,1px); box-shadow: 1px 1px 0 0 rgba(0,0,0,.4); }
    .aa-donate-btn svg { width: 14px; height: 14px; }

    .aa-donate-sheet {
      position: fixed; inset: 0; z-index: 9500;
      display: none; align-items: center; justify-content: center;
      padding: 16px;
      background: rgba(0,0,0,.78); backdrop-filter: blur(6px);
    }
    .aa-donate-sheet.open { display: flex; animation: aa-donate-in .2s ease-out; }
    @keyframes aa-donate-in { from { opacity: 0 } to { opacity: 1 } }

    .aa-donate-card {
      max-width: 440px; width: 100%;
      background: var(--bg, #0a0a0a);
      color: var(--fg, #eee);
      border: 1px solid var(--line, #333);
      padding: 24px;
      display: flex; flex-direction: column; gap: 14px;
      max-height: calc(100vh - 32px);
      overflow-y: auto;
    }
    .aa-donate-card h3 {
      margin: 0; font: 700 1.1rem/1.2 'Space Grotesk', sans-serif;
      display: flex; justify-content: space-between; align-items: center;
    }
    .aa-donate-card h3 button {
      background: transparent; border: 0; color: var(--fg); font: 400 1.6rem/1 'Space Grotesk'; cursor: pointer; padding: 0 4px;
    }
    .aa-donate-card .aa-donate-blurb {
      margin: 0; font: 500 .82rem/1.4 'Space Grotesk', sans-serif;
      color: var(--fg-dim, #aaa);
    }
    .aa-donate-card .aa-donate-funds {
      display: grid; gap: 6px; grid-template-columns: repeat(3, 1fr);
    }
    .aa-donate-card .aa-donate-funds button {
      background: var(--bg-2, #111);
      border: 1px solid var(--line, #333);
      color: var(--fg-dim, #999);
      padding: 10px 6px;
      font: 500 .68rem 'JetBrains Mono', monospace;
      letter-spacing: .04em; text-transform: uppercase;
      cursor: pointer;
    }
    .aa-donate-card .aa-donate-funds button.is-on {
      background: var(--accent, #ffd700); color: #000; border-color: var(--accent, #ffd700);
      font-weight: 700;
    }
    .aa-donate-card .aa-donate-amounts {
      display: grid; gap: 8px; grid-template-columns: repeat(4, 1fr);
    }
    .aa-donate-card .aa-donate-amounts button {
      background: transparent;
      border: 1px solid var(--line, #333);
      color: var(--fg, #eee);
      padding: 14px 4px;
      font: 700 1rem 'Space Grotesk', sans-serif;
      cursor: pointer;
      transition: background .12s, color .12s;
    }
    .aa-donate-card .aa-donate-amounts button:hover,
    .aa-donate-card .aa-donate-amounts button.is-on {
      background: var(--fg, #eee); color: var(--bg, #000);
    }
    .aa-donate-card .aa-donate-custom {
      display: flex; align-items: center; gap: 8px;
      border: 1px solid var(--line, #333); padding: 10px 12px;
      background: var(--bg-2, #111);
    }
    .aa-donate-card .aa-donate-custom span { color: var(--fg-dim); font-weight: 700; }
    .aa-donate-card .aa-donate-custom input {
      flex: 1; background: transparent; border: 0; color: var(--fg);
      font: 600 1rem 'Space Grotesk', sans-serif; outline: none;
    }
    .aa-donate-card textarea.aa-donate-note {
      width: 100%; min-height: 60px;
      background: var(--bg-2, #111);
      border: 1px solid var(--line, #333);
      color: var(--fg);
      padding: 10px 12px;
      font: 500 .82rem/1.4 'Space Grotesk', sans-serif;
      resize: vertical;
      box-sizing: border-box;
    }
    .aa-donate-card .aa-donate-go {
      background: var(--accent, #ffd700); color: #000;
      border: 2px solid var(--fg, #eee);
      padding: 14px 18px;
      font: 800 .9rem 'JetBrains Mono', monospace;
      letter-spacing: .1em; text-transform: uppercase;
      cursor: pointer;
      box-shadow: 3px 3px 0 0 rgba(0,0,0,.4);
    }
    .aa-donate-card .aa-donate-go:disabled { opacity: .5; cursor: not-allowed; }
    .aa-donate-card .aa-donate-err {
      font: 500 .78rem 'JetBrains Mono', monospace;
      color: #ef4444;
      padding: 8px 10px;
      background: color-mix(in srgb, #ef4444 15%, transparent);
      border: 1px solid #ef4444;
    }
    .aa-donate-card .aa-donate-small {
      font: 500 .68rem 'JetBrains Mono', monospace;
      color: var(--fg-dim, #999);
      text-align: center;
    }
  `;

  const HEART_SVG = `<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 21s-7-4.35-9.5-9A5.5 5.5 0 0 1 12 6a5.5 5.5 0 0 1 9.5 6C19 16.65 12 21 12 21z"/></svg>`;

  function esc (s) { return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

  function ensureStyles () {
    if (document.getElementById('aa-donate-styles')) return;
    const s = document.createElement('style'); s.id = 'aa-donate-styles'; s.textContent = CSS;
    document.head.appendChild(s);
  }

  const FUNDS = [
    { key: 'general',    label: 'General',    blurb: 'Keeps the servers on, the writers paid, the archive growing.' },
    { key: 'pan-africa', label: 'Pan.Africa', blurb: 'Fund to acquire the pan.africa domain for the collective.' },
    { key: 'editor',     label: 'Editorial',  blurb: 'Pays editors + ambassadors across Africa and the diaspora.' }
  ];

  function sheetHtml ({ fund = 'general', note = '' }) {
    const f = FUNDS.find(x => x.key === fund) || FUNDS[0];
    return `
      <div class="aa-donate-card" role="dialog" aria-modal="true" aria-label="Pay what you can">
        <h3>Pay what you can <button type="button" data-aa-donate-close aria-label="Close">×</button></h3>
        <p class="aa-donate-blurb" data-aa-donate-blurb>${esc(f.blurb)}</p>
        <div class="aa-donate-funds">
          ${FUNDS.map(x => `<button type="button" class="${x.key === fund ? 'is-on' : ''}" data-aa-donate-fund="${x.key}">${esc(x.label)}</button>`).join('')}
        </div>
        <div class="aa-donate-amounts">
          <button type="button" data-aa-donate-amt="300">$3</button>
          <button type="button" data-aa-donate-amt="500" class="is-on">$5</button>
          <button type="button" data-aa-donate-amt="1000">$10</button>
          <button type="button" data-aa-donate-amt="2500">$25</button>
        </div>
        <label class="aa-donate-custom">
          <span>$</span>
          <input type="number" min="1" max="5000" step="1" placeholder="other amount" data-aa-donate-custom />
        </label>
        <textarea class="aa-donate-note" maxlength="180" placeholder="Note (optional) — tell the collective what you're supporting">${esc(note)}</textarea>
        <button type="button" class="aa-donate-go" data-aa-donate-go>Give →</button>
        <div class="aa-donate-err" data-aa-donate-err hidden></div>
        <p class="aa-donate-small">Secured by Stripe. No account needed. One-tap Apple Pay / Google Pay / card.</p>
      </div>`;
  }

  function open (opts = {}) {
    ensureStyles();
    const existing = document.getElementById('aa-donate-sheet');
    if (existing) existing.remove();
    const el = document.createElement('div');
    el.id = 'aa-donate-sheet';
    el.className = 'aa-donate-sheet';
    el.innerHTML = sheetHtml(opts);
    document.body.appendChild(el);
    requestAnimationFrame(() => el.classList.add('open'));

    let state = {
      fund:   opts.fund || 'general',
      amount: 500,
      note:   opts.note || ''
    };

    el.addEventListener('click', e => { if (e.target === el) close(); });
    el.querySelector('[data-aa-donate-close]').addEventListener('click', close);

    el.querySelectorAll('[data-aa-donate-fund]').forEach(btn => {
      btn.addEventListener('click', () => {
        state.fund = btn.dataset.aaDonateFund;
        el.querySelectorAll('[data-aa-donate-fund]').forEach(b => b.classList.toggle('is-on', b === btn));
        const f = FUNDS.find(x => x.key === state.fund);
        const blurb = el.querySelector('[data-aa-donate-blurb]');
        if (blurb && f) blurb.textContent = f.blurb;
      });
    });
    el.querySelectorAll('[data-aa-donate-amt]').forEach(btn => {
      btn.addEventListener('click', () => {
        state.amount = Number(btn.dataset.aaDonateAmt);
        el.querySelectorAll('[data-aa-donate-amt]').forEach(b => b.classList.toggle('is-on', b === btn));
        el.querySelector('[data-aa-donate-custom]').value = '';
      });
    });
    el.querySelector('[data-aa-donate-custom]').addEventListener('input', (e) => {
      const v = Number(e.target.value);
      if (Number.isFinite(v) && v > 0) {
        state.amount = Math.round(v * 100);
        el.querySelectorAll('[data-aa-donate-amt]').forEach(b => b.classList.remove('is-on'));
      }
    });
    el.querySelector('.aa-donate-note').addEventListener('input', (e) => { state.note = e.target.value; });

    const goBtn = el.querySelector('[data-aa-donate-go]');
    const errBox = el.querySelector('[data-aa-donate-err]');
    goBtn.addEventListener('click', async () => {
      goBtn.disabled = true; goBtn.textContent = 'Opening Stripe…';
      errBox.hidden = true; errBox.textContent = '';
      try {
        const r = await fetch('/api/donate/create-checkout', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ amount_cents: state.amount, fund: state.fund, note: state.note, currency: 'usd' })
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok || !d.url) {
          errBox.hidden = false;
          errBox.textContent = d?.error || `Error ${r.status}`;
          goBtn.disabled = false; goBtn.textContent = 'Give →';
          return;
        }
        window.location.href = d.url;
      } catch (e) {
        errBox.hidden = false; errBox.textContent = 'Network error: ' + (e.message || e);
        goBtn.disabled = false; goBtn.textContent = 'Give →';
      }
    });

    document.addEventListener('keydown', escHandler);
  }
  function escHandler (e) { if (e.key === 'Escape') close(); }
  function close () {
    const el = document.getElementById('aa-donate-sheet');
    if (el) el.classList.remove('open');
    setTimeout(() => el?.remove(), 220);
    document.removeEventListener('keydown', escHandler);
  }

  function buttonHtml (opts = {}) {
    const { fund = 'general', label = 'Donate', note = '', kind = 'chip', className = '' } = opts;
    const body = kind === 'icon' ? HEART_SVG : `${HEART_SVG}<span>${esc(label)}</span>`;
    return `<button type="button" class="aa-donate-btn ${className}"
      data-aa-donate
      data-aa-donate-fund="${esc(fund)}"
      data-aa-donate-note="${esc(note)}"
      aria-label="Donate">${body}</button>`;
  }

  // Delegation — any [data-aa-donate] opens the sheet.
  function bind () {
    document.addEventListener('click', e => {
      const t = e.target?.closest?.('[data-aa-donate]');
      if (!t) return;
      e.preventDefault(); e.stopPropagation();
      open({
        fund: t.dataset.aaDonateFund,
        note: t.dataset.aaDonateNote
      });
    }, true);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();

  window.AA = window.AA || {};
  window.AA.donate = { open, close, buttonHtml };
})();
