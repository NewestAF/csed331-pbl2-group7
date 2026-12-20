import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const CANDIDATES = [
  process.env.CHROME,
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  '/usr/bin/google-chrome',
  '/usr/bin/chromium',
].filter(Boolean);

const [page, out, ...rest] = process.argv.slice(2);
if (!page || !out) {
  console.error('usage: node render.mjs PAGE.html OUT.mp4 [--stills 0,300,900]');
  process.exit(2);
}
const stillsAt = rest[0] === '--stills' ? rest[1].split(',').map(Number) : null;
const chrome = CANDIDATES.find(p => existsSync(p));
if (!chrome) {
  console.error('Chrome not found; set CHROME to its path');
  process.exit(2);
}

const profile = mkdtempSync(join(tmpdir(), 'ersim-replay-'));
const proc = spawn(chrome, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
  '--hide-scrollbars', '--force-device-scale-factor=1', '--window-size=1920,1080', 'about:blank'],
  {stdio: ['ignore', 'ignore', 'pipe']});
const browserUrl = await new Promise((ok, fail) => {
  let buf = '';
  proc.stderr.on('data', d => {
    buf += d;
    const m = buf.match(/DevTools listening on (ws:\/\/\S+)/);
    if (m) ok(m[1]);
  });
  proc.on('exit', () => fail(new Error('Chrome exited')));
});
const port = new URL(browserUrl).port;
const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
const ws = new WebSocket(targets.find(t => t.type === 'page').webSocketDebuggerUrl);
await new Promise(ok => ws.addEventListener('open', ok, {once: true}));

let next = 0;
const waiting = new Map(), listeners = [];
ws.addEventListener('message', ev => {
  const msg = JSON.parse(ev.data);
  if (msg.id && waiting.has(msg.id)) {
    const {ok, fail} = waiting.get(msg.id);
    waiting.delete(msg.id);
    msg.error ? fail(new Error(msg.error.message)) : ok(msg.result);
  } else if (msg.method) {
    for (const l of listeners) l(msg);
  }
});
const send = (method, params = {}) => new Promise((ok, fail) => {
  const id = ++next;
  waiting.set(id, {ok, fail});
  ws.send(JSON.stringify({id, method, params}));
});
const evaluate = async expr => (await send('Runtime.evaluate', {expression: expr, returnByValue: true})).result.value;

await send('Page.enable');
await send('Emulation.setDeviceMetricsOverride', {width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false});
const loaded = new Promise(ok => listeners.push(m => m.method === 'Page.loadEventFired' && ok()));
await send('Page.navigate', {url: pathToFileURL(resolve(page)).href + '#still'});
await loaded;
const count = await evaluate('window.replay.count');
const fps = await evaluate('window.replay.fps');
const shot = async i => {
  await evaluate(`window.replay.seek(${i})`);
  const {data} = await send('Page.captureScreenshot', {format: 'png'});
  return Buffer.from(data, 'base64');
};

try {
  if (stillsAt) {
    for (const i of stillsAt) writeFileSync(`${out}-${i}.png`, await shot(i));
  } else {
    const ffmpeg = spawn('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', String(fps),
      '-i', '-', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18', out], {stdio: ['pipe', 'inherit', 'inherit']});
    const done = new Promise((ok, fail) => ffmpeg.on('exit', c => c === 0 ? ok() : fail(new Error(`ffmpeg exited ${c}`))));
    for (let i = 0; i < count; i++) {
      const png = await shot(i);
      if (!ffmpeg.stdin.write(png)) await new Promise(ok => ffmpeg.stdin.once('drain', ok));
      if (i % 300 === 0) console.log(`${out}: frame ${i}/${count}`);
    }
    ffmpeg.stdin.end();
    await done;
    console.log(`wrote ${out} (${(count / fps).toFixed(1)} s)`);
  }
} finally {
  ws.close();
  const exited = new Promise(ok => proc.once('exit', ok));
  proc.kill();
  await exited;
  rmSync(profile, {recursive: true, force: true, maxRetries: 5, retryDelay: 200});
}
