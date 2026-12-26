"""The front page with a realistic set of clips. Pictures of it land in /out."""
import time

from conftest import connect


def until(check, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return
        time.sleep(0.05)
    raise AssertionError("timed out")


def test_magazine(server, pw):
    """Thirteen clips over three days: layout, topics, sites, hiding, flipping and the Back button."""
    import sqlite3
    from datetime import datetime, timedelta, timezone
    b = pw.chromium.launch(); ctx = b.new_context(viewport={"width": 1300, "height": 900}); ctx.set_default_timeout(8000); page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text else None)
    connect(page, server)
    page.evaluate("""async () => {
        const words = ['A home server that syncs forty terabytes a night', 'I re-created my cat in 3D and it runs at 40 FPS', 'Postgres tip: partial indexes', 'New mapping tool for satellite images',
          'How to light an interview with one lamp', 'Docker networking, finally explained', 'A tiny hex map engine'];
        for (let i = 0; i < 13; i++) {
          const f = new FormData(); f.set('title', words[i % 7] + ' (' + i + ')'); f.set('url', i % 3 ? 'https://www.reddit.com/r/' + (i % 2 ? 'selfhosted' : 'ClaudeAI') + '/comments/' + i + '/' : 'https://news.example.com/' + i);
          if (i % 4 !== 2) { const c = new OffscreenCanvas(1200, 700), x = c.getContext('2d'), g = x.createLinearGradient(0, 0, 1200, 700);
            g.addColorStop(0, 'hsl(' + i * 47 + ' 60% 60%)'); g.addColorStop(1, 'hsl(' + (i * 47 + 90) + ' 60% 30%)'); x.fillStyle = g; x.fillRect(0, 0, 1200, 700); f.set('image', await c.convertToBlob(), 's.png'); }
          else f.set('text', 'Something worth keeping, in the words of the person who wrote it.');
          const { id } = await (await fetch('/api/clips', { method: 'POST', body: f })).json();
          if (i % 5) await fetch('/api/clips/' + id, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ topic: ['AI', 'Coding', 'Home lab', 'Games'][i % 4] }) });
        } }""")
    server.stop()
    db = sqlite3.connect(server.data / "clips.db")
    for n, (i,) in enumerate(db.execute("SELECT id FROM clips ORDER BY created DESC").fetchall()):
        day = 0 if n < 7 else 1 if n < 10 else 9
        db.execute("UPDATE clips SET created=? WHERE id=?", ((datetime.now(timezone.utc) - timedelta(days=day, seconds=n)).isoformat(timespec="milliseconds"), i))
    ids = [i for (i,) in db.execute("SELECT id FROM clips ORDER BY created DESC")]
    for i, kind, text in ((0, "To-do", "Look at the Gauntlet loop technique for improving generated work step by step"), (1, "Project", "CouchDoom: a free library and launcher for Doom mods"),
                          (1, "Insight", "Put the measurements in a table before drawing anything, so mistakes are fixed in one place"), (2, "Idea", "Sketch the game on paper and photograph it as the brief")):
        db.execute("INSERT INTO items(clip_id,kind,text,quote) VALUES(?,?,?,?)", (ids[i], kind, text, "the exact words from the page <b>"))
    db.commit(); db.close(); server.start()
    page.reload(); page.wait_for_selector("article")
    days = page.locator(".day").all_inner_texts()
    assert len(days) >= 3 and "Yesterday" in days and page.locator("article").count() == 13
    # Every row is filled and nothing overlaps.
    holes = page.evaluate("""() => [...document.querySelectorAll('.block')].filter(b => { const r = b.getBoundingClientRect();
        const used = [...b.children].reduce((n, t) => { const q = t.getBoundingClientRect(); return n + (q.width + 12) * (q.height + 12); }, 0);
        return Math.abs(used - (r.width + 12) * (r.height + 12)) > 60; }).length""")
    assert holes == 0
    page.wait_for_timeout(400); page.screenshot(path="/out/magazine.png", full_page=True)

    page.evaluate("scrollTo(0, 500)")
    title = page.inner_text("article >> nth=8 >> h3"); page.click("article >> nth=8 >> .face"); page.wait_for_selector("#reader[open]")
    y = page.evaluate("scrollY"); assert y > 200
    assert page.inner_text("#r-title") == title
    page.keyboard.press("ArrowRight"); until(lambda: page.inner_text("#r-title") != title)
    page.wait_for_timeout(400); page.screenshot(path="/out/reader.png")
    page.go_back(); page.wait_for_selector("#reader", state="hidden")
    assert abs(page.evaluate("scrollY") - y) < 5 and page.locator("article").count() == 13     # same place as before

    page.evaluate("scrollTo(0, 0)"); first = page.inner_text("article >> nth=0 >> h3")
    page.hover("article >> nth=0"); page.click("article >> nth=0 >> text=Hide"); page.wait_for_selector("text=Hidden 1")
    assert page.locator("article").count() == 12
    page.click("text=Undo"); until(lambda: page.locator("#list article").count() == 13)
    page.click("article >> nth=0 >> .face"); page.click("#reader >> text=Hide"); page.wait_for_selector("text=Hidden 1")
    until(lambda: page.locator("#list article").count() == 12); assert not page.evaluate("document.getElementById('reader').open")
    page.click("text=Hidden 1"); until(lambda: page.locator("#list article").count() == 1)
    assert page.inner_text("article h3") == first
    page.click("article .face"); page.click("#reader >> text=Unhide"); page.wait_for_selector("text=Nothing here.")

    page.click("#to-topics"); page.wait_for_selector(".shelf article"); page.wait_for_timeout(300); page.screenshot(path="/out/topics.png")
    page.click(".shelf >> text=Games"); page.wait_for_selector("#chips a[aria-current] >> text=Games")
    page.click("#list article .face"); page.select_option("#reader select", "Coding"); page.wait_for_selector("text=Topic saved."); page.keyboard.press("Escape")
    page.click("#to-sites"); page.click(".shelf >> text=r/ClaudeAI"); page.wait_for_selector("text=r/ClaudeAI ×")
    assert all("r/ClaudeAI" in t for t in page.locator("#list article .from").all_inner_texts())
    page.click("#to-topics"); page.fill("#search", "hex map"); page.wait_for_selector("#list:not([hidden]) article")
    assert all("hex map" in t for t in page.locator("#list article h3").all_inner_texts())
    page.click("#to-list"); until(lambda: page.locator("#list article").count() == 13)

    # Takeaways: grouped, ticked off, undone, and Back from the clip returns here.
    page.click("#to-takeaways"); page.wait_for_selector(".item"); rows = page.locator(".item")
    assert rows.count() == 4 and page.locator("#items h2").all_inner_texts() == ["To-dos", "Ideas", "Insights", "Projects"]
    page.screenshot(path="/out/takeaways.png")
    page.click(".item >> text=Done"); until(lambda: rows.count() == 3); page.click("text=Undo"); until(lambda: rows.count() == 4)
    page.click(".item >> text=Done"); page.click("#kinds >> text=Done 1"); until(lambda: page.locator(".item.done").count() == 1)
    page.click("text=Put back"); page.wait_for_selector("text=Nothing done yet."); page.click("#kinds >> text=Insights 1"); until(lambda: rows.count() == 1)
    page.click(".item summary"); assert "exact words from the page <b>" in page.inner_text(".item q")
    page.click(".item .meta a"); page.wait_for_selector("#reader[open]"); page.click("#r-close"); page.wait_for_selector("#reader", state="hidden")
    until(lambda: page.locator(".item:visible").count() == 1); assert page.evaluate("location.hash") == "#/takeaways/Insight"
    page.click(".item >> text=Remove"); page.wait_for_selector("text=Insights 0")
    page.set_viewport_size({"width": 390, "height": 844}); page.click("#kinds >> text=All 3"); until(lambda: rows.count() == 3)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"); page.screenshot(path="/out/phone-takeaways.png")
    page.click("#to-list"); until(lambda: page.locator("#list article").count() == 13)

    page.wait_for_timeout(300)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path="/out/phone.png"); page.click("article >> nth=0 >> .face"); page.wait_for_selector("#reader[open]"); page.wait_for_timeout(300)
    assert page.evaluate("document.getElementById('reader').scrollWidth <= innerWidth"); page.screenshot(path="/out/phone-reader.png")
    page.emulate_media(color_scheme="dark"); page.keyboard.press("Escape"); page.set_viewport_size({"width": 1300, "height": 900}); page.wait_for_timeout(300)
    page.screenshot(path="/out/dark.png")
    assert errors == []
    b.close()
