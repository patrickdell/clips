import { SERVER } from './config.js';

const MAX_WAITING = 8;   // the browser gives an extension about 10 MB of storage

chrome.runtime.onInstalled.addListener(async ({ reason }) => {
  if (reason === 'install') chrome.runtime.openOptionsPage();
});

chrome.action.onClicked.addListener(async tab => {
  const { key } = await chrome.storage.local.get('key');
  if (!key) return chrome.runtime.openOptionsPage();
  let clip;
  try {
    // Picture first, before anything of ours appears on the page.
    const picture = await chrome.tabs.captureVisibleTab(tab.windowId, { format: 'jpeg', quality: 82 });
    const page = await readPage(tab.id);
    clip = { client_id: crypto.randomUUID(), url: tab.url || '', title: tab.title || '', ...page, picture };
  } catch {
    return tell(tab.id, 'This page cannot be clipped. Take a screenshot instead.', false);
  }
  const result = await send(clip, key);
  if (result.ok) await tell(tab.id, result.warning || 'Clipped', true);
  else if (result.retry) {
    const kept = await keep(clip);
    await tell(tab.id, kept ? 'Clips is out of reach. Saved here, will send later.' : 'Not saved: Clips is out of reach and the waiting list is full.', kept);
  } else await tell(tab.id, 'Not saved: ' + result.error, false);
  if (result.ok) flush();
});

async function readPage(tabId) {
  try {
    const [{ result }] = await chrome.scripting.executeScript({ target: { tabId }, func: () => {
      const main = document.querySelector('shreddit-post, article, main, [role=main]') || document.body;
      return { text: String(getSelection()).slice(0, 10000), page_text: (main?.innerText || '').slice(0, 8000) };
    } });
    return result || {};
  } catch { return {}; }   // PDFs and the like: the picture and link are still worth having
}

async function send(clip, key) {
  const body = new FormData();
  for (const [k, v] of Object.entries(clip)) if (k !== 'picture' && v) body.set(k, v);
  if (clip.picture) body.set('image', await (await fetch(clip.picture)).blob(), 'screenshot.jpg');
  try {
    const r = await fetch(SERVER + '/api/clips', { method: 'POST', body, credentials: 'omit', headers: { Authorization: 'Bearer ' + key }, signal: AbortSignal.timeout(30000) });
    const answer = await r.json().catch(() => null);
    if (r.ok && answer?.id) return { ok: true, warning: answer.warning };
    if (r.status === 401) return { error: 'this browser is not connected any more. Open the extension options.' };
    if (r.status >= 500 || r.status === 429 || !answer) return { retry: true };
    return { error: answer.error || 'the server said no.' };
  } catch { return { retry: true }; }
}

// --- waiting list, for when the server cannot be reached. client_id stops doubles. ---
let line = Promise.resolve();
const inTurn = job => (line = line.then(job, job));

const keep = clip => inTurn(async () => {
  const { waiting = [] } = await chrome.storage.local.get('waiting');
  if (waiting.length >= MAX_WAITING) return false;
  try { await chrome.storage.local.set({ waiting: [...waiting, clip] }); } catch { return false; }
  await chrome.alarms.create('retry', { periodInMinutes: 2 });
  await badge();
  return true;
});

const flush = () => inTurn(async () => {
  const { waiting = [], key } = await chrome.storage.local.get(['waiting', 'key']);
  if (!key) return;
  const left = [...waiting];
  while (left.length) {
    const r = await send(left[0], key);
    if (!r.ok) break;   // keep it, whatever the reason: nothing is thrown away silently
    left.shift();
    await chrome.storage.local.set({ waiting: left });
  }
  if (!left.length) await chrome.alarms.clear('retry');
  await badge();
});
chrome.alarms.onAlarm.addListener(a => { if (a.name === 'retry') return flush(); });
chrome.runtime.onMessage.addListener(m => { if (m === 'connected') flush(); });

async function badge() {
  const { waiting = [] } = await chrome.storage.local.get('waiting');
  await chrome.action.setBadgeBackgroundColor({ color: '#854f0b' });
  await chrome.action.setBadgeText({ text: waiting.length ? String(waiting.length) : '' });
  await chrome.action.setTitle({ title: waiting.length ? `${waiting.length} waiting to be sent` : 'Clip this page' });
}

async function tell(tabId, message, good) {
  await chrome.action.setBadgeBackgroundColor({ color: good ? '#0f5e54' : '#a32d2d' });
  await chrome.action.setBadgeText({ text: good ? 'ok' : '!', tabId });
  await chrome.action.setTitle({ title: message, tabId });
  setTimeout(() => chrome.action.setBadgeText({ text: null, tabId }).catch(() => {}), 4000);
  try {
    await chrome.scripting.executeScript({ target: { tabId }, args: [message, good], func: (text, ok) => {
      document.getElementById('clips-said')?.remove();
      const box = document.createElement('div');
      box.id = 'clips-said';
      box.setAttribute('role', 'status');
      box.textContent = text;
      box.style.cssText = `all:initial;position:fixed;top:16px;right:16px;z-index:2147483647;max-width:320px;padding:12px 16px;border-radius:8px;font:15px/1.4 system-ui,sans-serif;color:#fff;background:${ok ? '#0f5e54' : '#a32d2d'}`;
      document.documentElement.append(box);
      setTimeout(() => box.remove(), ok ? 1800 : 5000);
    } });
  } catch { /* the badge already said it */ }
}
