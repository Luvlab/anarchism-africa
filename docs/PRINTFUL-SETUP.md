# Printful — first product live in 90 minutes

Backend is already built. These are the only steps left.

## 1. Printful account (5 min)

1. Go to **[printful.com/dashboard/signup](https://printful.com/dashboard/signup)**
2. Sign up with info@luvlab.io
3. Dashboard → **Stores** → **+ Add store** → "Manual order platform / API"
4. Name it: **ANARCHISM.AFRICA**
5. Save and note the **Store ID** at the top of the Store Settings page

## 2. Generate API token (3 min)

1. Dashboard → **Settings** → **API** (or go to **[developers.printful.com/dashboard](https://developers.printful.com/dashboard)**)
2. Click **New token**
3. Scopes: tick all of these — `stores:read`, `stores:write`,
   `sync_products:read`, `sync_products:write`, `orders:read`,
   `orders:write`, `catalog:read`, `webhooks:read`, `webhooks:write`
4. Expiry: **No expiry**
5. Click **Create** → copy the token (one chance to see it)

## 3. Paste into Vercel (2 min)

Vercel dashboard → project → **Settings → Environment Variables**

Add two:

| Name | Value |
|---|---|
| `PRINTFUL_API_KEY` | the token you just copied |
| `PRINTFUL_STORE_ID` | the Store ID from step 1 |

Apply to **Production, Preview, Development**. Save. Vercel
auto-redeploys in ~30s.

## 4. Verify connection (1 min)

Open **admin.html → Merch tab** (or hit `/api/pod/overview` directly).
The Printful card should flip to **✓ connected · 1 store**. If it
doesn't, open the browser console on the admin page and look for a
Printful error — most likely cause is the token missing a scope.

## 5. Design your first product (30 min)

Use the admin's **Design Studio** (Studio tab in the rail):

- Pick T-Shirt as the mock surface
- Add a text layer: **ANARCHISM.AFRICA** in Bebas Neue, 220pt, white
- OR use the Generate via AI button to make a slogan tee
- OR upload a Fela/Sankara/Lumumba portrait from the Media Library
- Hit **Download PNG (print)** — this is your design file (DPI 300,
  transparent background, print-ready)

Repeat for 2 more designs so you launch with a 3-product collection.

## 6. Push to Printful (10 min per product)

Two options — easiest to hardest:

### Option A: Printful web UI
1. Printful → **Stores → ANARCHISM.AFRICA → + Add product**
2. Pick product type (unisex staple tee is a safe default — Bella+Canvas 3001)
3. Upload the PNG from step 5
4. Position + preview
5. Set retail price (Printful fulfilment ~$12 → list at **$28**)
6. Save as sync product
7. Copy the **product ID** from the URL

### Option B: via admin Merch Lab
Admin → **Merch Lab** → **Create product**. Fill in design, product
type, price. Hits `/api/pod/printful.js?op=create-product` which POSTs
to `/store/products`. (This path works but has fewer options than
Printful's own UI, so Option A is the way for the first batch.)

## 7. Make them visible on the public site (5 min)

Edit `data/seed.json`, add each product to the `merch[]` array:

```json
{
  "id": "aa-tee-01",
  "title": "ANARCHISM.AFRICA — black tee",
  "image": "https://files.cdn.printful.com/.../mockup.jpg",
  "price_eur": 28,
  "currency": "USD",
  "provider": "printful",
  "provider_product_id": "123456789",
  "external_url": "https://printful.com/.../product/123456789",
  "tags": ["tshirt", "wordmark", "unisex"]
}
```

Commit + push + deploy. Products render at
**anarchism.africa/#merch** immediately.

## 8. Promote (same day)

Pin the collection to your site hero. One Instagram post, one X post,
one Mastodon post. First sale usually comes within 48h of posting if
your audience knows the project.

## Pricing cheat sheet

| Item | Fulfilment cost | Retail at 2.3× | Margin per unit |
|---|---|---|---|
| Unisex tee (Bella 3001) | ~$12 | $28 | ~$14 |
| Heavyweight tee (Gildan 5000) | ~$10 | $24 | ~$12 |
| Hoodie | ~$28 | $65 | ~$33 |
| Tote bag | ~$14 | $32 | ~$16 |
| Mug 11oz | ~$7 | $18 | ~$9 |
| Poster 18×24 | ~$10 | $26 | ~$14 |

## Payments

For now use **Printful's Hosted Checkout** — zero code, works today.
Each product gets a public /sell link; buyers pay Printful directly,
Printful pays you net 30 via Payoneer / Wise / bank.

Later: wire Stripe Connect for direct checkout on-site. That's a
2-day project; not blocking you today.

## When something breaks

- Admin shows red X on Printful? → API token scope mismatch. Regenerate
  with all 9 scopes above.
- 429 when pushing products? → You're hitting Printful's 120 req/min.
  Add a 500ms sleep between products.
- Mockup looks wrong? → Design PNG wasn't 300dpi + transparent. Open
  Design Studio → re-export.
