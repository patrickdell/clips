import json
import re

from conftest import SITE, connect


def test_page_and_bookmark(server, strict_page, pw):
    b = pw.chromium.launch(headless=True)
    ctx = b.new_context(viewport={"width": 1000, "height": 800})
    ctx.set_default_timeout(8000); page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "401" not in m.text else None)
    page.on("pageerror", lambda e: errors.append(str(e)))

    page.goto(SITE)
    page.wait_for_selector("#connect:not([hidden])")
    page.fill("#code", "AAAA AAAA"); page.fill("#device-name", "x"); page.click("#pair button")
    page.wait_for_selector("text=wrong, used or expired")
    errors.clear()
    connect(page, server)
    page.screenshot(path="/out/empty.png")

    # The bookmark button, run on a page whose policy blocks everything.
    page.click("#to-setup")
    link = page.get_attribute("#bookmarklet", "href")
    assert link.startswith("javascript:")
    from urllib.parse import unquote
    other = ctx.new_page(); other.goto(strict_page)
    other.evaluate("getSelection().selectAllChildren(document.getElementById('pick'))")
    with ctx.expect_page() as pop:
        other.evaluate(unquote(link[len("javascript:"):]))
    add = pop.value
    add.wait_for_selector("text=I built a thing <b>")
    assert "#" not in add.url
    add.screenshot(path="/out/add.png")
    add.fill("#note", "try this"); add.keyboard.press("Enter")
    add.wait_for_selector("text=Saved.")

    page.bring_to_front(); page.click("#to-list")
    page.click("article .face")
    page.wait_for_selector("#reader[open]")
    text = page.inner_text("#r-page")
    assert "I built a thing <b>" in text and "forty terabytes" in text and "try this" in text
    assert page.get_attribute("#r-page a.main", "href") == strict_page
    page.keyboard.press("Escape"); page.wait_for_selector("#reader", state="hidden")

    # Search, delete with a second click, revoke.
    page.fill("#search", "nomatch"); page.wait_for_selector("text=Nothing here.")
    page.fill("#search", "forty"); page.wait_for_selector("article")
    page.hover("article"); page.click("article >> text=Delete"); page.click("text=Delete for good?")
    page.wait_for_selector("text=Nothing saved yet")
    page.click("#to-setup"); page.click("[data-code=sender]")
    page.wait_for_selector("#new-code:not([hidden])")
    assert re.search(r"[A-Z0-9]{4} [A-Z0-9]{4}", page.inner_text("#new-code"))
    with page.expect_download() as d:
        page.click("text=Download the button")
    import zipfile
    names = zipfile.ZipFile(d.value.path()).namelist()
    assert "clips-button/manifest.json" in names and "clips-button/background.js" in names
    page.click("#iphone"); page.wait_for_selector("#new-key:not([hidden])")
    key = page.input_value("#key")
    sent = page.request.post(SITE + "/api/clips", headers={"Authorization": key}, form={"item": "https://redd.it/x"})
    assert sent.status == 201 and page.request.get(SITE + "/api/clips", headers={"Authorization": key}).status == 403
    page.screenshot(path="/out/devices.png", full_page=True)
    page.click("#devices li:has-text('this one') >> text=Disconnect")
    page.wait_for_selector("#connect:not([hidden])")
    assert [e for e in errors if "Failed to load" not in e] == []
    b.close()


def test_hostile_clip_stays_text(server, pw):
    b = pw.chromium.launch(); ctx = b.new_context(viewport={"width": 390, "height": 800}); page = ctx.new_page()
    connect(page, server)
    bad = "<img src=x onerror=\"document.title='owned'\"><script>document.title='owned'</script>"
    page.evaluate("""async bad => { const f = new FormData();
        for (const k of ['title','text','note','page_text']) f.set(k, bad); f.set('url','https://a.example/'); await fetch('/api/clips',{method:'POST',body:f}) }""", bad)
    page.reload(); page.wait_for_selector("article")
    assert page.title() == "Clips" and page.locator("article img").count() == 0
    page.click("article .face"); page.wait_for_selector("#reader[open]")
    assert page.title() == "Clips" and page.locator("#r-page img").count() == 0
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    b.close()


def test_android_can_install_it(server, pw):
    b = pw.chromium.launch(); ctx = b.new_context(); page = ctx.new_page()
    connect(page, server)
    r = ctx.new_cdp_session(page).send("Page.getAppManifest")
    assert r["errors"] == [] and json.loads(r["data"])["share_target"]["action"] == "/share"
    b.close()
