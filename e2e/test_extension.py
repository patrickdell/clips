"""Real Chromium window, real hotkey (Alt+Shift+S), extension permissions exactly as shipped."""
import io
import subprocess
import time

from conftest import SITE, connect
from PIL import Image


def hotkey():
    subprocess.run(["xdotool", "key", "alt+shift+s"], check=True)


def until(check, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        r = check()
        if r:
            return r
        time.sleep(0.2)
    raise AssertionError("timed out")


def test_button(server, strict_page, extension, pw, tmp_path):
    ctx = pw.chromium.launch_persistent_context(str(tmp_path / "profile"), headless=False, viewport=None, args=[
        f"--disable-extensions-except={extension}", f"--load-extension={extension}", "--no-sandbox", "--window-size=1200,860"])
    ctx.set_default_timeout(8000)
    sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
    ext = sw.url.split("/")[2]
    page = ctx.pages[0]
    connect(page, server)
    page.click("#to-setup"); page.click("[data-code=sender]")
    code = page.inner_text("#new-code .code")
    opt = ctx.new_page(); opt.goto(f"chrome-extension://{ext}/options.html")
    opt.fill("#code", code); opt.fill("#name", "Button"); opt.click("button")
    opt.wait_for_selector("text=Connected.")
    opt.screenshot(path="/out/options.png"); opt.close()
    clips = lambda: page.evaluate("fetch('/api/clips').then(r => r.json()).then(r => r.clips)")

    # 1. Press the hotkey on a page with a strict policy, with some words highlighted.
    site = ctx.new_page(); site.goto(strict_page); site.bring_to_front()
    site.evaluate("getSelection().selectAllChildren(document.getElementById('pick'))")
    hotkey()
    site.wait_for_selector("#clips-said"); assert site.inner_text("#clips-said") == "Clipped"
    c = clips()[0]
    assert c["url"] == strict_page and c["title"] == "I built a thing <b>" and c["text"] == "forty terabytes"
    assert "My NAS tool v2" in c["page_text"] and "MENU JUNK" not in c["page_text"]
    raw = page.evaluate("id => fetch(`/images/${id}.jpg`).then(r => r.arrayBuffer()).then(b => [...new Uint8Array(b)])", c["id"])
    im = Image.open(io.BytesIO(bytes(raw)))
    im.save("/out/captured.png")
    r, g, b = im.getpixel((im.width // 2, im.height - 20))
    assert abs(r - 200) < 12 and abs(g - 30) < 12 and abs(b - 90) < 12     # really the page
    r, g, b = im.getpixel((im.width - 40, 24))
    assert abs(r - 200) < 12                                               # and our own message is not in it

    # The cover is the picture inside the post, even when the site tucks it away in a component.
    assert c["cover"].endswith("-cover.jpg")
    raw = page.evaluate("u => fetch(u).then(r => r.arrayBuffer()).then(b => [...new Uint8Array(b)])", c["cover"])
    im = Image.open(io.BytesIO(bytes(raw)))
    assert abs(im.width / im.height - 2) < 0.05
    for spot in ((5, 5), (im.width - 6, im.height - 6)):
        r, g, b = im.getpixel(spot)
        assert abs(r - 20) < 15 and abs(g - 160) < 15 and abs(b - 60) < 15

    # In a feed, the words and link belong to the post on screen, not the first one.
    feed = ctx.new_page(); feed.goto("http://localhost:9000/feed"); feed.bring_to_front()
    feed.evaluate("document.querySelectorAll('shreddit-post')[4].scrollIntoView()"); time.sleep(0.3)
    hotkey(); until(lambda: len(clips()) == 2)
    c = clips()[0]
    assert c["url"] == "http://localhost:9000/r/homelab/comments/id5/post_5/" and c["title"] == "Post number 5"
    assert "words of post 5" in c["page_text"] and "words of post 1" not in c["page_text"] and "words of post 6" not in c["page_text"]
    # Several posts equally visible: say nothing rather than guess.
    feed.goto("http://localhost:9000/short"); time.sleep(0.3); hotkey(); until(lambda: len(clips()) == 3)
    c = clips()[0]
    assert c["page_text"] == "" and c["url"].endswith("/short") and c["image"]
    feed.close(); site.bring_to_front(); time.sleep(0.3)

    # 2. Server down: the clip waits here, then goes out once, without doubles.
    server.stop(); hotkey()
    until(lambda: "will send later" in (site.inner_text("#clips-said") if site.locator("#clips-said").count() else ""))
    assert sw.evaluate("chrome.storage.local.get('waiting').then(r => r.waiting.length)") == 1
    server.start()
    time.sleep(2); hotkey()
    until(lambda: len(clips()) == 5)
    until(lambda: sw.evaluate("chrome.storage.local.get('waiting').then(r => r.waiting.length)") == 0)
    time.sleep(1); assert len(clips()) == 5

    # 3. A send-only key cannot read, and a disconnected one is told so.
    status = sw.evaluate(f"chrome.storage.local.get('key').then(r => fetch('{SITE}/api/clips', {{headers: {{Authorization: 'Bearer ' + r.key}}}})).then(r => r.status)")
    assert status == 403
    page.evaluate("""async () => { const d = (await (await fetch('/api/devices')).json()).devices.find(d => d.name === 'Button');
        await fetch('/api/devices/' + d.id, {method: 'DELETE'}) }""")
    time.sleep(2); hotkey()
    until(lambda: "not connected any more" in (site.inner_text("#clips-said") if site.locator("#clips-said").count() else ""))
    assert len(clips()) == 5
    ctx.close()
