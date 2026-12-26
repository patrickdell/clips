// Opened by the bookmark button. The clip arrives after the #, which browsers never send to a server.
// Saving takes a click on purpose: any website could open this page with junk in it.
const $ = id => document.getElementById(id);
const say = text => { $('message').textContent = text; $('message').hidden = false; };
let clip = {};
try { clip = JSON.parse(decodeURIComponent(location.hash.slice(1))); } catch { /* handled below */ }
history.replaceState(null, '', '/add');
const text = v => typeof v === 'string' ? v : '';
const url = /^https?:\/\//.test(text(clip.u)) ? clip.u : '';
if (!url) {
  $('add').hidden = true;
  say('There is no page here to save. Use the bookmark button on the page you want.');
} else {
  $('what').textContent = text(clip.t) || url;
  $('where').textContent = new URL(url).hostname;
  if (text(clip.s)) { $('picked').textContent = clip.s.slice(0, 400); $('picked').hidden = false; }
  $('save').focus();
}
const id = crypto.randomUUID();
$('add').addEventListener('submit', async e => {
  e.preventDefault();
  $('save').disabled = true;
  const body = new FormData();
  body.set('client_id', id);
  body.set('url', url);
  body.set('title', text(clip.t));
  body.set('text', text(clip.s));
  body.set('note', $('note').value);
  try {
    const r = await fetch('/api/clips', { method: 'POST', body });
    if (r.status === 401) throw new Error('This browser is not connected yet. Open Clips, connect it, then try again.');
    if (!r.ok) throw new Error((await r.json()).error);
    $('add').hidden = true;
    say('Saved.');
    setTimeout(() => window.close(), 900);
  } catch (err) {
    $('save').disabled = false;
    say(err instanceof TypeError ? 'Clips could not be reached. Try again.' : err.message);
  }
});
