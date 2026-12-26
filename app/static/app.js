const $ = id => document.getElementById(id);
const state = { topic: '', q: '', clips: [], me: null };
const PAGE = 40;

function el(tag, props = {}, ...children) {
  const n = Object.assign(document.createElement(tag), props);
  n.append(...children.filter(c => c !== null && c !== ''));
  return n;
}
function say(text) { $('message').textContent = text; $('message').hidden = !text; }
function show(name) {
  for (const s of ['connect', 'list', 'setup']) $(s).hidden = s !== name;
  $('nav').hidden = name === 'connect';
  $('to-list').setAttribute('aria-current', name === 'list');
  $('to-setup').setAttribute('aria-current', name === 'setup');
}
async function api(path, options = {}) {
  let r;
  try { r = await fetch(path, options); } catch { throw new Error('Clips could not be reached.'); }
  if (r.status === 401) { show('connect'); throw new Error(''); }
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.error || `Something went wrong (${r.status}).`);
  return body;
}
const post = (path, data) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
const guard = fn => async (...a) => { a[0]?.preventDefault?.(); try { say(''); await fn(...a); } catch (e) { say(e.message); } };

// --- saved clips ---
const when = iso => new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
function card(c) {
  const name = c.ai_title || c.title || c.text.slice(0, 120) || c.note.slice(0, 120) || c.url || 'Picture';
  const host = c.url ? new URL(c.url).hostname.replace(/^www\./, '') : '';
  const title = c.url ? el('a', { href: c.url, target: '_blank', rel: 'noopener noreferrer', textContent: name }) : name;
  const status = c.status === 'sorted' ? c.topic : c.status === 'failed' ? 'Could not be sorted' : 'Not sorted yet';
  const node = el('article', { id: 'c' + c.id },
    el('h3', {}, title),
    el('p', { className: 'meta', textContent: [status, host, when(c.created)].filter(Boolean).join(' · ') }),
    c.summary ? el('p', { textContent: c.summary }) : '',
    c.why ? el('p', { className: 'why', textContent: c.why }) : '',
    c.note ? el('p', { textContent: 'Your note: ' + c.note }) : '',
    c.text ? el('p', { className: 'quote', textContent: c.text.slice(0, 600) }) : '');
  if (c.image) {
    const img = el('img', { src: `/images/${c.id}.jpg`, alt: 'Screenshot of ' + name, loading: 'lazy' });
    node.append(el('a', { href: `/images/${c.id}.jpg`, target: '_blank', className: 'shot' }, img));
  }
  const del = el('button', { type: 'button', className: 'quiet', textContent: 'Delete' });
  del.addEventListener('click', guard(async () => {
    if (del.dataset.sure !== 'yes') {
      del.dataset.sure = 'yes'; del.textContent = 'Delete for good?';
      setTimeout(() => { del.dataset.sure = ''; del.textContent = 'Delete'; }, 4000);
      return;
    }
    await api('/api/clips/' + c.id, { method: 'DELETE' });
    await load();
  }));
  node.append(el('p', { className: 'actions' }, del));
  return node;
}
let ticket = 0;
async function load(older = false) {
  const mine = ++ticket;
  const p = new URLSearchParams({ topic: state.topic, q: state.q, limit: PAGE });
  if (older && state.clips.length) p.set('before', state.clips.at(-1).id);
  const r = await api('/api/clips?' + p);
  if (mine !== ticket) return;   // a newer search has started
  state.clips = older ? state.clips.concat(r.clips) : r.clips;
  const total = r.topics.reduce((n, t) => n + t.n, 0);
  $('topics').replaceChildren(...[{ topic: '', n: total }, ...r.topics].map(t => {
    const b = el('button', { type: 'button', textContent: `${t.topic || 'All'} ${t.n}` });
    b.setAttribute('aria-pressed', state.topic === t.topic);
    b.addEventListener('click', guard(async () => { state.topic = t.topic; await load(); }));
    return b;
  }));
  $('clips').replaceChildren(...state.clips.map(card));
  if (!state.clips.length) $('clips').append(el('p', { className: 'meta', textContent: total ? 'Nothing matches.' : 'Nothing saved yet. Add a device to start.' }));
  $('more').hidden = r.clips.length < PAGE;
  say(r.problem);
}
let typing;
$('search').addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(guard(async () => { state.q = $('search').value; await load(); }), 250); });
$('more').addEventListener('click', guard(() => load(true)));

// --- devices ---
async function setup() {
  const r = await api('/api/devices');
  $('devices').replaceChildren(...r.devices.map(d => {
    const b = el('button', { type: 'button', className: 'quiet', textContent: 'Disconnect' });
    b.addEventListener('click', guard(async () => { await api('/api/devices/' + d.id, { method: 'DELETE' }); await setup(); }));
    const used = d.last_used ? 'last used ' + when(d.last_used) : 'not used yet';
    const what = (d.scope === 'full' ? 'can see everything' : 'can only send') + ', ' + used;
    return el('li', {}, el('span', {}, el('b', { textContent: d.name + (d.id === r.this ? ' (this one)' : '') }), el('br'), el('span', { className: 'meta', textContent: what })), b);
  }));
}
for (const b of document.querySelectorAll('[data-code]')) b.addEventListener('click', guard(async () => {
  const r = await post('/api/devices/code', { kind: b.dataset.code });
  $('new-code').replaceChildren(el('b', { className: 'code', textContent: r.code.slice(0, 4) + ' ' + r.code.slice(4) }), ` works once, for ${r.minutes} minutes.`);
  b.closest('p').after($('new-code'));   // show it beside the button that asked
  $('new-code').hidden = false;
}));
$('post-to').textContent = location.origin + '/api/clips';
$('iphone').addEventListener('click', guard(async () => {
  const { code } = await post('/api/devices/code', { kind: 'sender' });
  const { key } = await post('/api/pair', { code, name: 'iPhone Shortcut', kind: 'sender' });
  await setup();
  $('key').value = 'Bearer ' + key;
  $('new-key').hidden = false;
}));
$('copy').addEventListener('click', guard(async () => { await navigator.clipboard.writeText($('key').value); $('copy').textContent = 'Copied'; }));
$('bookmarklet').href = 'javascript:' + encodeURIComponent(
  `(()=>{const c={u:location.href,t:document.title.slice(0,300),s:String(getSelection()).slice(0,3000)};` +
  `if(!window.open(${JSON.stringify(location.origin)}+'/add#'+encodeURIComponent(JSON.stringify(c)),'_blank','width=520,height=460'))alert('Allow pop-ups to use Clips here.')})()`);
$('bookmarklet').addEventListener('click', e => { e.preventDefault(); say('Drag that button to your bookmarks bar.'); });
$('to-setup').addEventListener('click', guard(async () => { show('setup'); await setup(); }));
$('to-list').addEventListener('click', guard(async () => { $('new-key').hidden = true; $('key').value = ''; $('copy').textContent = 'Copy'; show('list'); await load(); }));

// --- start ---
$('pair').addEventListener('submit', guard(async e => {
  e.preventDefault();
  await post('/api/pair', { code: $('code').value, name: $('device-name').value, kind: 'browser' });
  $('code').value = '';
  await start();
}));
async function start() {
  const hash = location.hash.slice(1);
  if (hash) history.replaceState(null, '', '/');
  state.me = await api('/api/me');
  show('list');
  await load();
  if (hash === 'share-failed') say('That could not be saved. Try sharing a link, some text or a picture.');
  else if (/^[0-9a-f]{16}$/.test(hash)) $('c' + hash)?.scrollIntoView();
}
guard(start)();
