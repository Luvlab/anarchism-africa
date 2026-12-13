// End-to-end check of the panel against the mock host and mock models.
//   node tests/e2e_panel.js [screenshot.png]      (needs `playwright`, or `playwright-core` plus Google Chrome)
const { spawn } = require('child_process');
const path = require('path');
const os = require('os');
const fs = require('fs');
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) { ({ chromium } = require('playwright-core')); }

(async () => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'ffhome-'));
  const srv = spawn('python3', ['-m', 'frameforge', '--mock', '--no-browser'], {
    cwd: path.join(__dirname, '..', 'core'), env: { ...process.env, FRAMEFORGE_HOME: home, PYTHONUNBUFFERED: '1' } });
  srv.stderr.on('data', d => process.stderr.write(d));
  const url = await new Promise(res => srv.stdout.once('data', d => res(String(d).trim())));
  const browser = await chromium.launch().catch(() => chromium.launch({ channel: 'chrome' }));   // fall back to installed Chrome
  const page = await browser.newPage({ viewport: { width: 1500, height: 900 } });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('console', m => m.type() === 'error' && errors.push(m.text()));
  const ok = (cond, what) => { if (!cond) throw new Error('FAILED: ' + what); console.log('ok  ' + what); };
  try {
    await page.goto(url);
    await page.click('#capture');
    await page.waitForFunction(() => document.querySelector('#cv').width > 0);
    ok(await page.evaluate(() => E.W === 1280 && E.H === 720), 'captured frame from host');

    const box = await page.locator('#cv').boundingBox();
    await page.mouse.move(box.x + box.width * .45, box.y + box.height * .45);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * .55, box.y + box.height * .55, { steps: 8 });
    await page.mouse.up();
    ok(await page.evaluate(() => !!maskBBox()), 'brush selection registered');

    await page.fill('#prompt', 'the license plate');
    await page.click('#go');
    await page.waitForSelector('.layer', { timeout: 20000 });
    const px = await page.evaluate(() => {
      const c = comp().getContext('2d');
      return { inside: [...c.getImageData(640, 360, 1, 1).data], corner: [...c.getImageData(5, 5, 1, 1).data], base: (() => { const b = mkCanvas(E.W, E.H); b.getContext('2d').drawImage(E.base, 0, 0); return [...b.getContext('2d').getImageData(5, 5, 1, 1).data]; })() };
    });
    ok(px.inside[0] < 60 && px.inside[1] > 180, 'generated patch composited inside the selection');
    ok(String(px.corner) === String(px.base), 'pixels outside the selection are untouched');

    await page.click('#view [data-v=diff]');
    await page.click('#send');
    await page.waitForFunction(() => /Imported/.test(document.querySelector('#toast').textContent));
    ok(true, 'flattened frame sent to host');

    await page.reload();
    await page.waitForSelector('.layer');
    ok(await page.evaluate(() => E.layers.length === 1 && E.layers[0].box.w > 0), 'layer stack restored after reload');

    await page.click('#tovideo');
    await page.waitForSelector('#vstart[src]');
    await page.fill('#vprompt', 'slow push in');
    await page.click('#vgo');
    await page.waitForSelector('.job video', { timeout: 20000 });
    ok(true, 'video job produced an output card');

    await page.evaluate(() => {
      G = { nodes: [{ id: 'n1', type: 'frame', x: 30, y: 30, params: {} }, { id: 'n2', type: 'prompt', x: 30, y: 200, params: { text: 'make it teal' } },
        { id: 'n3', type: 'edit', x: 300, y: 60, params: { model: 'mock-image' } }, { id: 'n4', type: 'output', x: 580, y: 80, params: {} }],
        wires: [{ from: 'n1', to: 'n3', port: 'image' }, { from: 'n2', to: 'n3', port: 'prompt' }, { from: 'n3', to: 'n4', port: 'media' }] };
      saveGraph();
    });
    await page.click('#tabs [data-tab=nodes]');
    await page.click('#nrun');
    await page.waitForSelector('[data-val=n3] img', { timeout: 20000 });
    ok(await page.locator('#wires path').count() === 3, 'node graph ran and wires drawn');
    if (process.argv[2]) { await page.screenshot({ path: process.argv[2].replace('.png', '_nodes.png') }); await page.click('#tabs [data-tab=frame]'); await page.click('#view [data-v=split]'); await page.screenshot({ path: process.argv[2] }); }
    ok(errors.length === 0, 'no console errors' + (errors.length ? ': ' + errors.join(' | ') : ''));
  } finally {
    await browser.close(); srv.kill(); fs.rmSync(home, { recursive: true, force: true });
  }
})().catch(e => { console.error(e.message); process.exit(1); });
