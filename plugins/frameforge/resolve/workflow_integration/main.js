// Workspace > Workflow Integrations > FrameForge (DaVinci Resolve Studio).
// Starts the same Python panel server the Scripts-menu entry uses and shows it in a docked window.
const { app, BrowserWindow, dialog } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');

const cfg = JSON.parse(fs.readFileSync(path.join(__dirname, 'frameforge.json'), 'utf8'));   // written by install.py
let child = null;

function start() {
  const win = new BrowserWindow({ width: 1500, height: 900, title: 'FrameForge', webPreferences: { nodeIntegration: false, contextIsolation: true } });
  child = spawn(cfg.python, [cfg.script, '--no-browser'], { env: { ...process.env, FRAMEFORGE_CORE: cfg.core, ...cfg.env } });
  let out = '';
  child.stdout.on('data', d => {
    out += d;
    const m = out.match(/https?:\/\/127\.0\.0\.1:\d+\/\?t=\S+/);
    if (m && !win.isDestroyed() && !win.webContents.getURL()) win.loadURL(m[0]);
  });
  child.stderr.on('data', d => { out += d; });
  child.on('exit', code => { if (!win.isDestroyed() && !win.webContents.getURL()) dialog.showErrorBox('FrameForge', 'The panel server did not start.\n\n' + out.slice(-800)); });
  win.on('closed', () => { if (child) child.kill(); app.quit(); });
}
app.whenReady().then(start);
app.on('window-all-closed', () => app.quit());
