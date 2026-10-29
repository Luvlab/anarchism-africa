// POST /api/donate/create-checkout  { amount_cents, currency?, note?, fund? }
//
// Creates a Stripe Checkout session for a "pay what you can" donation
// and returns the hosted checkout URL. Public endpoint — anyone can
// donate; no admin auth. amount_cents is clamped 100..500000 ($1..$5000).
//
// Env required: STRIPE_SECRET_KEY. Without it the endpoint returns 503
// with a clear message so the client can degrade gracefully.
//
// Why no @stripe/stripe-js SDK: this project is plain JS. Stripe's REST
// API is a stable surface — one fetch() to /v1/checkout/sessions does
// what we need and keeps the serverless cold-start fast.

module.exports = async function handler (req, res) {
  res.setHeader('Cache-Control', 'no-store');
  if (req.method !== 'POST') { res.setHeader('Allow', 'POST'); return res.status(405).json({ error: 'method not allowed' }); }

  const key = process.env.STRIPE_SECRET_KEY;
  if (!key) return res.status(503).json({ error: 'Donations not configured yet — STRIPE_SECRET_KEY missing in Vercel env.' });

  let body = req.body;
  if (typeof body === 'string') { try { body = JSON.parse(body); } catch { body = {}; } }

  const amount   = Math.max(100, Math.min(500000, Number(body?.amount_cents) || 0));
  const currency = String(body?.currency || 'usd').toLowerCase().slice(0, 3);
  const note     = String(body?.note || '').slice(0, 180);
  const fund     = String(body?.fund || 'general').toLowerCase().slice(0, 40);

  if (!amount) return res.status(400).json({ error: 'amount_cents required (100..500000)' });

  const origin = originOf(req);
  const label  = fund === 'pan-africa'
    ? 'ANARCHISM.AFRICA — Pan.Africa domain fund'
    : fund === 'editor'
      ? 'ANARCHISM.AFRICA — Editor stipend'
      : 'ANARCHISM.AFRICA — General support';

  const params = new URLSearchParams();
  params.set('mode', 'payment');
  params.set('success_url', `${origin}/donate-success.html?s={CHECKOUT_SESSION_ID}`);
  params.set('cancel_url',  `${origin}/#thanks-for-stopping-by`);
  params.set('submit_type', 'donate');
  params.set('billing_address_collection', 'auto');
  params.set('allow_promotion_codes', 'false');
  params.set('line_items[0][quantity]', '1');
  params.set('line_items[0][price_data][currency]', currency);
  params.set('line_items[0][price_data][unit_amount]', String(amount));
  params.set('line_items[0][price_data][product_data][name]', label);
  if (note) params.set('line_items[0][price_data][product_data][description]', note);
  // Keep a trace of which fund the admin should route this to.
  params.set('metadata[fund]', fund);
  if (note) params.set('metadata[note]', note);

  try {
    const r = await fetch('https://api.stripe.com/v1/checkout/sessions', {
      method: 'POST',
      headers: {
        'Authorization': 'Bearer ' + key,
        'Content-Type':  'application/x-www-form-urlencoded'
      },
      body: params.toString()
    });
    const data = await r.json();
    if (!r.ok) return res.status(r.status).json({ error: data?.error?.message || 'stripe error', detail: data });
    return res.status(200).json({ ok: true, url: data.url, id: data.id });
  } catch (e) {
    return res.status(500).json({ error: String(e.message || e).slice(0, 300) });
  }
};

function originOf (req) {
  const host  = req.headers['x-forwarded-host'] || req.headers.host || 'anarchism.africa';
  const proto = req.headers['x-forwarded-proto'] || 'https';
  return `${proto}://${host}`;
}
