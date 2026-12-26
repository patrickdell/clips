import { SERVER } from './config.js';
const $ = id => document.getElementById(id);
const say = t => { $('status').textContent = t; };
const { key } = await chrome.storage.local.get('key');
say(key ? 'Connected. Click the Clips button or press Alt+Shift+S on any page. Connect again only if it stops working.' : 'Not connected yet.');
$('pair').addEventListener('submit', async e => {
  e.preventDefault();
  try {
    const r = await fetch(SERVER + '/api/pair', { method: 'POST', credentials: 'omit', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code: $('code').value, name: $('name').value, kind: 'sender' }) });
    const answer = await r.json().catch(() => ({}));
    if (!r.ok || !answer.key) return say(answer.error || `Clips answered with an error (${r.status}).`);
    await chrome.storage.local.set({ key: answer.key });
    chrome.runtime.sendMessage('connected').catch(() => {});
    $('pair').hidden = true;
    say('Connected. Click the Clips button or press Alt+Shift+S on any page. To keep the button visible, open the puzzle-piece menu and pin Clips.');
  } catch { say('Clips could not be reached. Is this computer online?'); }
});
