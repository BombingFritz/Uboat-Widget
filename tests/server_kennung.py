"""1.5.0: Kennung gegenüber dem Companion-Server (Issue #30): client=enigma und client_version=APP_VERSION an jeder Anfrage."""
import json, os, re, sys
from urllib.parse import urlparse, parse_qs
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import ROOT, WIDGET, BEEP, Checks
from playwright.sync_api import sync_playwright

check = Checks()
version = re.search(r'const APP_VERSION = "([^"]+)";', open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()).group(1)
server_calls = []   # (Methode, Pfad, Abfrageparameter, Inhalt)
sent = {"request": False}


def handle(route):
    u = route.request.url
    if u.startswith("file://"): return route.continue_()
    if u.endswith(".wav") or "/raw/" in u: return route.fulfill(status=200, content_type="audio/wav", body=BEEP)
    p = urlparse(u)
    if p.netloc == "localhost:3000":
        server_calls.append((route.request.method, p.path, parse_qs(p.query), route.request.post_data))
        if p.path == "/api/bdu/stream":
            # Ein älterer Server übergeht unbekannte Parameter; die Antwort ist dieselbe
            body = "retry: 60000\n\nevent: hello\ndata: {}\n\n"
            if not sent["request"]:
                sent["request"] = True
                body += 'event: request\ndata: {"id":"bdu-1","text":"Wie ist die Lage?"}\n\n'
            return route.fulfill(status=200, headers={"Content-Type": "text/event-stream", "Access-Control-Allow-Origin": "*"}, body=body)
        if p.path == "/api/bdu/answer":
            if route.request.method == "OPTIONS":
                return route.fulfill(status=204, headers={"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "POST"})
            return route.fulfill(status=200, headers={"Access-Control-Allow-Origin": "*"}, content_type="application/json", body='{"ok":true}')
        return route.fulfill(status=404, body="")
    if ":generateContent" in u:
        return route.fulfill(status=200, content_type="application/json", body=json.dumps({
            "candidates": [{"content": {"parts": [{"text": "Lage ruhig, Wachsamkeit halten."}]}, "finishReason": "STOP"}]}))
    return route.fulfill(status=404, body="")


def kennung_ok(q):
    return q.get("client") == ["enigma"] and q.get("client_version") == [version]


with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(); pg.route("**/*", handle)
    errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))

    # Ohne Chat-Modus: keine Anfrage an den Server
    pg.add_init_script("localStorage.setItem('bdu_api_key','K');")
    pg.goto(WIDGET); pg.wait_for_timeout(800)
    check("Ohne Chat-Modus keine Anfrage an den Server", not server_calls, server_calls)

    # Mit Chat-Modus: eigene Seite, Einstellungen vor dem Laden gesetzt (kein Neuladen, siehe tests/README.md)
    pg.close()
    pg = b.new_page(); pg.route("**/*", handle); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.add_init_script("localStorage.setItem('bdu_api_key','K'); localStorage.setItem('bdu_chat_enabled','true'); localStorage.setItem('bdu_chat_server_url','http://localhost:3000');")
    pg.goto(WIDGET); pg.wait_for_timeout(300)
    ok = False
    for _ in range(40):
        if any(c[1] == "/api/bdu/answer" and c[0] == "POST" for c in server_calls): ok = True; break
        pg.wait_for_timeout(250)
    streams = [c for c in server_calls if c[1] == "/api/bdu/stream"]
    answers = [c for c in server_calls if c[1] == "/api/bdu/answer" and c[0] == "POST"]
    check(f"Strom /api/bdu/stream mit client=enigma und client_version={version}", streams and all(kennung_ok(c[2]) for c in streams), [c[2] for c in streams])
    check(f"Antwort POST /api/bdu/answer mit Kennung", ok and answers and all(kennung_ok(c[2]) for c in answers), [c[2] for c in answers])
    body = json.loads(answers[0][3]) if answers else {}
    check("Antwort inhaltlich unverändert (id, status ok, Text)", body.get("id") == "bdu-1" and body.get("status") == "ok" and "Lage ruhig" in body.get("text", ""), body)
    check("Keine weiteren Parameter außer der Kennung", all(set(c[2].keys()) == {"client", "client_version"} for c in streams + answers))
    check("Server-Adresse in den Einstellungen bleibt ohne Kennung", pg.evaluate("chatServerUrl") == "http://localhost:3000")
    check("Keine JS-Fehler", not errs, errs)
    b.close()
check.finish()
