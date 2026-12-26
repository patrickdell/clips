const $ = id => document.getElementById(id);
const PAGE = 40;
const state = { clips: [], topics: [], choices: [], loaded: null, total: 0, hidden: 0, open: null, fromList: false };

function el(tag, props = {}, ...children) {
  const n = Object.assign(document.createElement(tag), props);
  n.append(...children.filter(c => c !== null && c !== ''));
  return n;
}
function button(text, className, run) {
  const b = el('button', { type: 'button', className, textContent: text });
  b.addEventListener('click', guard(() => run(b)));
  return b;
}
function say(text) { $('message').textContent = text; $('message').hidden = !text; }
function show(name) {
  for (const s of ['connect', 'list', 'groups', 'takeaways', 'setup']) $(s).hidden = s !== name;
  $('nav').hidden = name === 'connect';
  $('search').hidden = name === 'connect' || name === 'setup';
}
async function api(path, options = {}) {
  let r;
  try { r = await fetch(path, options); } catch { throw new Error('Clips could not be reached.'); }
  if (r.status === 401) { hideReader(); show('connect'); throw new Error(''); }
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.error || `Something went wrong (${r.status}).`);
  return body;
}
const withBody = method => (path, data) => api(path, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
const post = withBody('POST'), patch = withBody('PATCH');
const guard = fn => async (...a) => { a[0]?.preventDefault?.(); try { await fn(...a); } catch (e) { say(e.message); } };

let toastTimer;
function toast(text, undo) {
  $('toast').replaceChildren(text, undo ? button('Undo', '', async () => { $('toast').hidden = true; await undo(); }) : '');
  ($('reader').open ? $('reader') : document.body).append($('toast'));   // or an open clip would cover it
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 7000);
}

// --- words about a clip ---
const when = iso => new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
const time = iso => new Date(iso).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
const nameOf = c => c.ai_title || c.title.replace(/ : r\/\w+$/, '') || c.text.slice(0, 160) || c.note.slice(0, 160) || c.url || 'Picture';
const color = topic => 't-' + (topic || 'unsorted').toLowerCase().replace(/[^a-z]+/g, '-');
function dayName(iso) {
  const d = new Date(iso), midnight = new Date(); midnight.setHours(0, 0, 0, 0);
  const ago = Math.round((midnight - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 864e5);
  if (ago <= 0) return 'Today';
  if (ago === 1) return 'Yesterday';
  if (ago < 7) return d.toLocaleDateString(undefined, { weekday: 'long' });
  return d.toLocaleDateString(undefined, { month: 'long', day: 'numeric', ...(d.getFullYear() === midnight.getFullYear() ? { weekday: 'long' } : { year: 'numeric' }) });
}

// --- hide and delete ---
async function setHidden(c, hidden) {
  await patch('/api/clips/' + c.id, { hidden });
  leaveReader();
  await load();
  toast(hidden ? 'Hidden.' : 'Back in your clips.', async () => { await patch('/api/clips/' + c.id, { hidden: !hidden }); await load(); });
}
async function remove(c, b) {
  if (b.dataset.sure !== 'yes') {
    b.dataset.sure = 'yes'; b.textContent = 'Delete for good?';
    setTimeout(() => { b.dataset.sure = ''; b.textContent = 'Delete'; }, 4000);
    return;
  }
  await api('/api/clips/' + c.id, { method: 'DELETE' });
  leaveReader();
  await load();
  toast('Deleted.');
}
const actions = c => [button(c.hidden ? 'Unhide' : 'Hide', '', () => setHidden(c, !c.hidden)), button('Delete', '', b => remove(c, b))];

// --- the magazine ---
function tile(c, size) {
  const link = el('a', { href: '#/clip/' + c.id, className: 'face' },
    c.cover ? el('img', { src: c.cover, alt: '', loading: 'lazy' }) : '',
    el('div', { className: 'words' },
      el('h3', { textContent: nameOf(c) }),
      (c.summary || c.text || c.note) && !(c.cover && size === 'small') ? el('p', { className: 'blurb', textContent: c.summary || c.text || c.note }) : '',
      el('p', { className: 'from', textContent: [c.site, c.topic, time(c.created)].filter(Boolean).join(' · ') })));
  link.addEventListener('click', () => { state.fromList = true; });
  return el('article', { className: `tile ${size} ${c.cover ? 'pic' : ''} ${color(c.topic)}` }, link, el('div', { className: 'quick' }, ...actions(c)));
}
const SHAPES = { 1: ['full'], 2: ['big half', 'big half'], 3: ['big', 'wide', 'wide'], 4: ['big', 'wide', 'small', 'small'], 5: ['big', 'small', 'small', 'small', 'small'] };
function magazine(clips) {
  const blocks = [];
  for (let i = 0; i < clips.length; i += 5) {
    const five = clips.slice(i, i + 5);
    const lead = five.findIndex(c => c.cover);
    if (lead > 0) five.unshift(...five.splice(lead, 1));   // the large spot goes to a clip with a picture
    blocks.push(el('div', { className: 'block' + (i % 10 ? ' flip' : '') }, ...five.map((c, n) => tile(c, SHAPES[five.length][n]))));
  }
  return blocks;
}
function draw() {
  const days = new Map();
  for (const c of state.clips) { const d = dayName(c.created); days.set(d, [...(days.get(d) || []), c]); }
  $('clips').replaceChildren(...[...days].flatMap(([d, clips]) => [el('h2', { className: 'day', textContent: d }), ...magazine(clips)]));
}
function chips(want) {
  const chip = (text, href, on) => {
    const a = el('a', { href, textContent: text });
    if (on) a.setAttribute('aria-current', 'true');
    return a;
  };
  const list = [];
  if (want.site) list.push(chip(want.site + ' ×', '#/', true));
  if (state.topics.length > 1 || want.topic || want.hidden || state.hidden) {
    list.push(chip('All ' + state.total, '#/', !want.topic && !want.site && !want.hidden));
    for (const t of state.topics) list.push(chip(`${t.topic} ${t.n}`, '#/topic/' + encodeURIComponent(t.topic), want.topic === t.topic));
    if (state.hidden || want.hidden) list.push(chip('Hidden ' + state.hidden, '#/hidden', want.hidden));
  }
  $('chips').replaceChildren(...list);
}
let ticket = 0, want = { topic: '', site: '', hidden: false };
async function load(older = false) {
  const mine = ++ticket;
  const p = new URLSearchParams({ ...want, q: $('search').value, limit: older ? PAGE : Math.min(100, Math.max(PAGE, state.clips.length)) });
  if (older && state.clips.length) p.set('before', state.clips.at(-1).id);
  const asked = Number(p.get('limit')), r = await api('/api/clips?' + p);
  if (mine !== ticket) return;   // a newer request has started
  state.clips = older ? state.clips.concat(r.clips) : r.clips;
  Object.assign(state, { topics: r.topics, choices: r.choices, hidden: r.hidden, total: r.topics.reduce((n, t) => n + t.n, 0), loaded: JSON.stringify(want) });
  chips(want);
  draw();
  if (!state.clips.length) $('clips').append(el('p', { className: 'meta', textContent: state.total || state.hidden ? 'Nothing here.' : 'Nothing saved yet. Add a device to start.' }));
  $('more').hidden = r.clips.length < asked;
  say(r.problem);
}
let typing;
$('search').addEventListener('input', () => {
  clearTimeout(typing);
  typing = setTimeout(guard(async () => { if ($('list').hidden) location.hash = '#/'; else await load(); }), 250);
});
$('more').addEventListener('click', guard(() => load(true)));
new IntersectionObserver(guard(async seen => { if (seen[0].isIntersecting && !$('more').hidden) await load(true); }), { rootMargin: '600px' }).observe($('more'));
document.addEventListener('visibilitychange', guard(async () => {   // coming back after clipping something
  if (!document.hidden && !$('list').hidden && !$('reader').open) await load();
}));

// --- topics and sites ---
async function groups(by) {
  const r = await api('/api/groups?by=' + by);
  $('groups').replaceChildren(el('div', { className: 'shelf' }, ...r.groups.map(g => el('article', { className: `tile ${g.cover ? 'pic' : ''} ${by === 'topic' ? color(g.name === 'Unsorted' ? '' : g.name) : 't-site'}` },
    el('a', { className: 'face', href: `#/${by}/${encodeURIComponent(g.name)}` },
      g.cover ? el('img', { src: g.cover, alt: '', loading: 'lazy' }) : '',
      el('div', { className: 'words' }, el('h3', { textContent: g.name }), el('p', { className: 'from', textContent: g.n === 1 ? '1 clip' : g.n + ' clips' })))))));
  if (!r.groups.length) $('groups').append(el('p', { className: 'meta', textContent: 'Nothing saved yet.' }));
}

// --- takeaways: to-dos, ideas, insights and projects found in the clips ---
const KINDS = { 'To-do': 'To-dos', Idea: 'Ideas', Insight: 'Insights', Project: 'Projects' };
async function takeaways(pick) {
  const done = pick === 'done', kind = Object.hasOwn(KINDS, pick) ? pick : '';
  const r = await api('/api/items?' + new URLSearchParams({ kind, state: done ? 'done' : 'open' }));
  const all = Object.values(r.open).reduce((a, n) => a + n, 0);
  const chip = (text, to, on) => { const a = el('a', { href: '#/takeaways' + to, textContent: text }); if (on) a.setAttribute('aria-current', 'true'); return a; };
  $('kinds').replaceChildren(chip('All ' + all, '', !kind && !done), ...r.kinds.map(k => chip(KINDS[k] + ' ' + (r.open[k] || 0), '/' + k, kind === k)),
    r.done || done ? chip('Done ' + r.done, '/done', done) : '');
  const move = (i, state, words) => async () => {
    await patch('/api/items/' + i.id, { state }); await takeaways(pick);
    toast(words, async () => { await patch('/api/items/' + i.id, { state: i.state }); if (!$('takeaways').hidden) await takeaways(pick); });
  };
  const source = i => { const a = el('a', { href: '#/clip/' + i.clip, textContent: i.title }); a.addEventListener('click', () => { state.fromList = true; }); return a; };
  const row = i => el('article', { className: 'item' + (done ? ' done' : '') },
    el('div', {}, el('p', { className: 'what', textContent: i.text }),
      el('p', { className: 'meta' }, source(i), i.site ? ' · ' + i.site : ''),
      el('details', {}, el('summary', { textContent: 'Quote' }), el('q', { textContent: i.quote }))),
    done ? button('Put back', '', move(i, 'open', 'Back on the list.')) : i.kind === 'To-do' ? button('Done', '', move(i, 'done', 'Done.')) : '',
    done ? '' : button('Remove', '', move(i, 'removed', 'Removed.')));
  for (const i of r.items) i.state = done ? 'done' : 'open';
  $('items').replaceChildren(...(done ? r.items.map(row) : r.kinds.flatMap(k => {
    const some = r.items.filter(i => i.kind === k);
    return some.length ? [el('h2', { textContent: KINDS[k] }), ...some.map(row)] : [];
  })));
  if (!r.items.length) $('items').append(el('p', { className: 'meta', textContent: done ? 'Nothing done yet.' : 'Nothing here yet. Claude adds things as it reads your clips.' }));
}

// --- one clip ---
async function read(id) {
  const c = state.clips.find(c => c.id === id) || await api('/api/clips/' + id);
  state.open = id;
  const at = state.clips.findIndex(c => c.id === id);
  $('r-prev').disabled = at < 1;
  $('r-next').disabled = at < 0 || at >= state.clips.length - 1;
  const pick = el('select', { ariaLabel: 'Topic' }, ...['', ...state.choices].map(t => el('option', { value: t, textContent: t || 'No topic', selected: t === c.topic })));
  pick.addEventListener('change', guard(async () => { await patch('/api/clips/' + id, { topic: pick.value }); c.topic = pick.value; await load(); toast('Topic saved.'); }));
  const part = (title, text, cls) => text ? [el('h3', { textContent: title }), el('p', { className: cls, textContent: text })] : [];
  const open = { target: '_blank', rel: 'noopener noreferrer' };
  $('r-page').replaceChildren(
    c.image ? el('a', { href: `/images/${id}.jpg`, className: 'shot', ...open }, el('img', { src: `/images/${id}.jpg`, alt: 'Screenshot' })) : '',
    el('div', { className: 'story' },
      el('h2', { id: 'r-title', textContent: nameOf(c) }),
      el('p', { className: 'meta', textContent: [c.site, when(c.created)].filter(Boolean).join(' · ') }),
      el('div', { className: 'actions' }, c.url ? el('a', { className: 'mark main', href: c.url, textContent: 'Open the page', ...open }) : '', pick, ...actions(c)),
      c.summary ? el('p', { className: 'summary', textContent: c.summary }) : '',
      ...part('From the comments', c.comment_note, ''), ...part('Your note', c.note, ''), ...part('Highlighted', c.text, 'quote'), ...part('From the page', c.page_text, 'quote')));
  if (!$('reader').open) $('reader').showModal();
  $('reader').scrollTop = 0;
}
function hideReader() { if ($('reader').open) $('reader').close(); state.open = null; }
function leaveReader() {   // Back, so the phone's own Back button and this one do the same thing
  if (!state.open) return;
  hideReader();
  if (state.fromList) { state.fromList = false; history.back(); }
  else { history.replaceState(null, '', '#/'); guard(route)(); }
}
function flip(step) {
  const next = state.clips[state.clips.findIndex(c => c.id === state.open) + step];
  if (!state.open || !next || !state.clips.some(c => c.id === state.open)) return;
  history.replaceState(null, '', '#/clip/' + next.id);
  guard(read)(next.id);
  const page = $('r-page');
  page.classList.remove('from-left', 'from-right'); void page.offsetWidth;
  page.classList.add(step > 0 ? 'from-right' : 'from-left');
}
$('r-prev').addEventListener('click', () => flip(-1));
$('r-next').addEventListener('click', () => flip(1));
$('r-close').addEventListener('click', leaveReader);
$('reader').addEventListener('cancel', e => { e.preventDefault(); leaveReader(); });
$('reader').addEventListener('click', e => { if (e.target === $('reader')) leaveReader(); });
$('reader').addEventListener('keydown', e => {
  if (e.target.tagName === 'SELECT') return;
  if (e.key === 'ArrowRight') flip(1);
  if (e.key === 'ArrowLeft') flip(-1);
});
let touch = null;
$('reader').addEventListener('touchstart', e => { touch = e.touches.length === 1 ? e.touches[0] : null; }, { passive: true });
$('reader').addEventListener('touchend', e => {
  if (!touch) return;
  const x = e.changedTouches[0].clientX - touch.clientX, y = e.changedTouches[0].clientY - touch.clientY;
  if (Math.abs(x) > 60 && Math.abs(x) > 2 * Math.abs(y)) flip(x < 0 ? 1 : -1);
}, { passive: true });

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
for (const a of document.querySelectorAll('header a[href="#/"]')) a.addEventListener('click', guard(async () => {   // everything, from the top
  $('search').value = ''; state.loaded = null;
  if (location.hash === '#/') await route(); else location.hash = '#/';
  scrollTo(0, 0);
}));

// --- where we are, kept in the address so Back works ---
async function route() {
  let hash = location.hash.slice(1), trouble = '';
  if (/^[0-9a-f]{16}$/.test(hash)) { hash = '/clip/' + hash; history.replaceState(null, '', '#' + hash); }   // from the phone's share menu
  if (hash === 'share-failed') { trouble = 'That could not be saved. Try sharing a link, some text or a picture.'; hash = '/'; history.replaceState(null, '', '#/'); }
  const [, view = '', raw = ''] = hash.split('/');
  let arg = '';
  try { arg = decodeURIComponent(raw); } catch { /* a broken address shows everything */ }
  if (view !== 'clip') hideReader();
  if (view !== 'devices') { $('new-key').hidden = true; $('key').value = ''; $('copy').textContent = 'Copy'; }
  const tab = { topics: 'to-topics', topic: 'to-topics', takeaways: 'to-takeaways', sites: 'to-sites', site: 'to-sites', devices: 'to-setup' }[view] || 'to-list';
  if (view !== 'clip') for (const a of $('nav').children) a.toggleAttribute('data-on', a.id === tab);
  if (view === 'devices') { show('setup'); say(''); return setup(); }
  if (view === 'topics' || view === 'sites') { show('groups'); say(''); return groups(view.slice(0, -1)); }
  if (view === 'takeaways') { show('takeaways'); say(''); return takeaways(arg); }
  if (view === 'clip') {
    if (!state.loaded) { show('list'); await load(); }
    return read(arg);
  }
  want = { topic: view === 'topic' ? arg : '', site: view === 'site' ? arg : '', hidden: view === 'hidden' };
  show('list');
  if (state.loaded !== JSON.stringify(want) || state.asked !== $('search').value) { state.clips = []; await load(); }
  state.asked = $('search').value;
  if (trouble) say(trouble);
}
addEventListener('hashchange', guard(route));

// --- start ---
$('pair').addEventListener('submit', guard(async () => {
  say('');
  await post('/api/pair', { code: $('code').value, name: $('device-name').value, kind: 'browser' });
  $('code').value = '';
  await route();
}));
guard(async () => { await api('/api/me'); await route(); })();
