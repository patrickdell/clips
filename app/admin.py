"""Commands for the server itself:  docker exec clips python -m app.admin code|status|digest|sent|backup"""
import json
import os
import sys
import urllib.request


def call(path, body=None):
    token = open(os.environ.get("CLIPS_ADMIN_FILE", "/tmp/clips-admin")).read()
    req = urllib.request.Request("http://127.0.0.1:8080/admin/" + path, data=json.dumps(body or {}).encode(), method="POST",
                                 headers={"X-Admin-Token": token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "code":
        r = call("code")
        print(f"\n   {r['code'][:4]} {r['code'][4:]}\n\nType this on the Clips page. It works once, for {r['minutes']} minutes.")
    elif what in ("digest", "status"):
        print(json.dumps(call(what)))
    elif what == "sent":
        call("digest/sent", {"ids": sys.stdin.read().split()})
    elif what == "backup":
        call("backup")
    else:
        sys.exit(__doc__)
