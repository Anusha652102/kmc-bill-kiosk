"""
server.py — runs the kiosk: a small local web server (only on this PC,
127.0.0.1) that serves the full-screen kiosk page, keeps it in sync over a
WebSocket, hosts the voice assistant, and has a PIN-protected admin page.

Start:  python -m kiosk.server        (start_kiosk.bat does this for you)
"""

from __future__ import annotations

import asyncio
import time
import html
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Form, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .billing import Billing
from .kiosk import Kiosk
from .presence import PresenceDetector
from .voice import DEFAULT_MODELS, VoiceAssistant

APP_DIR = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
CONFIG_PATH = APP_DIR / "config.json"
PRESET_PATH = APP_DIR / "config.default.json"     # shipped with the installer
DEFAULT_CONFIG = {
    "gemini_api_key": "",
    "live_models": list(DEFAULT_MODELS),
    "voice_name": "Kore",
    "idle_seconds": 90,
    "admin_pin": "2580",
    "port": 8417,
    "voice_greeting": True,
    "camera_greeting": True,     # greet a customer who walks up (webcam face detection)
    "camera_index": 0,
    "greet_cooldown": 25,        # seconds before the same/next person is greeted again
}


def load_preset() -> dict:
    try:
        data = json.loads(PRESET_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(load_preset())
    try:
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"[Kiosk] config.json unreadable ({e}); using defaults")
    if not cfg.get("gemini_api_key"):
        cfg["gemini_api_key"] = load_preset().get("gemini_api_key", "")
    if os.environ.get("GEMINI_API_KEY"):
        cfg["gemini_api_key"] = os.environ["GEMINI_API_KEY"]
    return cfg


class Hub:
    """Holds the kiosk, the voice assistant and the connected screens."""

    def __init__(self, cfg: dict, db_path: Path):
        self.cfg = cfg
        self.billing = Billing(db_path)
        self.kiosk = Kiosk(self.billing, idle_seconds=int(cfg.get("idle_seconds", 90)))
        self.clients: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.kiosk.subscribe(self._broadcast)
        self.voice = VoiceAssistant(self.kiosk, cfg.get("gemini_api_key", ""),
                                    tuple(cfg.get("live_models") or DEFAULT_MODELS),
                                    cfg.get("voice_name", "Kore"))
        self._last_greet = 0.0
        self._last_seen_touch = 0.0
        self.camera = PresenceDetector(self._customer_arrived, on_present=self._customer_present,
                                       on_leave=self._customer_left,
                                       camera_index=int(cfg.get("camera_index", 0)))

    # ── camera: a customer walked up / is standing there / went away ─────────
    def _customer_arrived(self) -> None:
        now = time.monotonic()
        if self.kiosk.screen != "home":
            self.kiosk.touch()
            return
        if now - self._last_greet < float(self.cfg.get("greet_cooldown", 25)):
            return
        self._last_greet = now
        self.kiosk.touch()
        print("[Camera] customer arrived - greeting")
        self._broadcast({"type": "greet"})

    def _customer_present(self) -> None:
        # Someone is still standing at the kiosk: don't let the idle timer reset them.
        now = time.monotonic()
        if self.kiosk.screen != "home" and now - self._last_seen_touch > 5:
            self._last_seen_touch = now
            self.kiosk.touch()
            self._broadcast({"type": "presence", "present": True})

    def _customer_left(self) -> None:
        self._broadcast({"type": "presence", "present": False})

    def _broadcast(self, event: dict) -> None:
        if not self.clients or self.loop is None:
            return
        text = json.dumps(event, ensure_ascii=False)
        off_loop = _not_in_loop(self.loop)
        for ws in list(self.clients):
            if off_loop:
                asyncio.run_coroutine_threadsafe(self._send(ws, text), self.loop)
            else:
                asyncio.ensure_future(self._send(ws, text))

    async def _send(self, ws: WebSocket, text: str) -> None:
        try:
            await ws.send_text(text)
        except Exception:
            self.clients.discard(ws)

    async def handle(self, msg: dict) -> dict:
        k = self.kiosk
        a = str(msg.get("action", ""))
        if a == "language":
            starting = k.screen == "home"
            r = k.set_language(msg.get("lang", ""))
            # Welcome the new customer by voice as soon as they choose a language.
            if (r.get("ok") and starting and self.cfg.get("voice_greeting", True)
                    and not self.voice.unavailable_reason()):
                self.voice.start()
            elif r.get("ok") and self.voice.active:
                pass            # mid-session language change: the assistant follows set_language
            return r
        if a == "choose_type":
            return k.choose_type(msg.get("bill_type", ""))
        if a == "find":
            return k.find_bill(str(msg.get("account", "")))
        if a == "pay":
            amt = msg.get("amount")
            return k.prepare_payment(float(amt) if amt not in (None, "") else None,
                                     str(msg.get("method", "cash")))
        if a == "confirm":
            return k.confirm_payment(channel="touch")
        if a == "cancel":
            return k.cancel()
        if a == "another":
            return k.another_bill()
        if a == "print":
            return k.print_receipt()
        if a == "sms":
            return k.send_sms(str(msg.get("mobile", "")), bool(msg.get("use_registered")))
        if a == "home":
            await self.voice.stop()
            return k.reset()
        if a == "voice_start":
            k.touch()
            return self.voice.start()
        if a == "voice_stop":
            await self.voice.stop()
            return {"ok": True}
        if a == "voice_interrupt":
            self.voice.interrupt()
            return {"ok": True}
        if a == "ping":
            k.touch()
            return {"ok": True}
        return {"ok": False, "error": "unknown_action"}

    async def idle_watch(self) -> None:
        while True:
            await asyncio.sleep(2)
            if self.kiosk.idle_expired():
                await self.voice.stop()
                self.kiosk.reset()


def _not_in_loop(loop) -> bool:
    try:
        return asyncio.get_running_loop() is not loop
    except RuntimeError:
        return True


def create_app(cfg: dict | None = None, db_path: Path | None = None) -> FastAPI:
    cfg = cfg or load_config()
    hub = Hub(cfg, db_path or APP_DIR / "data" / "kiosk.db")

    @asynccontextmanager
    async def lifespan(app):
        hub.loop = asyncio.get_running_loop()
        watcher = asyncio.create_task(hub.idle_watch())
        if cfg.get("camera_greeting", True):
            hub.camera.start()
        yield
        watcher.cancel()
        hub.camera.stop()
        await hub.voice.stop()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.hub = hub
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    async def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/logo")
    async def logo():
        for name in ("logo.png", "logo.jpg", "logo.svg"):
            p = APP_DIR / name
            if p.exists():
                return FileResponse(p)
        return FileResponse(STATIC / "crest.svg")

    @app.get("/api/whoami")
    async def whoami():
        # start_kiosk.bat checks for this text so it never opens another
        # program that happens to use the same port.
        return JSONResponse({"app": "KMC-BILL-KIOSK"})

    @app.get("/api/state")
    async def state():
        snap = hub.kiosk.snapshot()
        snap["camera"] = hub.camera.status()
        return JSONResponse(snap)

    @app.websocket("/ws")
    async def ws(socket: WebSocket):
        await socket.accept()
        hub.clients.add(socket)
        await socket.send_text(json.dumps({"type": "state", "state": hub.kiosk.snapshot()}, ensure_ascii=False))
        try:
            while True:
                raw = await socket.receive_text()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                result = await hub.handle(msg)
                await socket.send_text(json.dumps({"type": "result", "action": msg.get("action"),
                                                   "result": result}, ensure_ascii=False))
        except WebSocketDisconnect:
            pass
        finally:
            hub.clients.discard(socket)

    # ── admin (PIN) ──────────────────────────────────────────────────────────
    def _admin_page(body: str) -> HTMLResponse:
        return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8"><title>KMC Kiosk admin</title>
<style>body{{font:15px system-ui,sans-serif;margin:24px;color:#1b2b3a}}table{{border-collapse:collapse;margin:8px 0 24px}}
td,th{{border:1px solid #c9d3dd;padding:6px 10px;text-align:left}}th{{background:#eef3f7}}
input,button{{font-size:15px;padding:8px 12px}}h1{{font-size:22px}}h2{{font-size:17px;margin-top:28px}}
.demo{{background:#fff4d6;padding:8px 12px;border:1px solid #e8c35a;display:inline-block}}</style></head>
<body><h1>KMC Bill Kiosk — admin</h1><p class="demo">DEMO system — sample data, no real payments.</p>{body}
<p><a href="/">Back to kiosk</a></p></body></html>""")

    @app.get("/admin")
    async def admin_form():
        return _admin_page('<form method="post" action="/admin"><input type="password" name="pin" '
                           'placeholder="Admin PIN" autofocus> <button>Open</button></form>')

    @app.post("/admin")
    async def admin(pin: str = Form(""), action: str = Form("")):
        if pin != str(cfg.get("admin_pin", "")):
            return _admin_page('<p style="color:#b00">Wrong PIN.</p><a href="/admin">Try again</a>')
        b = hub.billing
        msg = ""
        if action == "reset_demo":
            b.seed_demo()
            hub.kiosk.reset()
            msg = '<p style="color:#070">Demo data restored.</p>'
        pays = b.payments_on()
        total = sum(p["amount"] for p in pays)
        rows = "".join(
            f"<tr><td>{html.escape(p['receipt_no'])}</td><td>{html.escape(p['paid_at'][11:])}</td>"
            f"<td>{html.escape(p['account_no'])}</td><td>{html.escape(p['bill_type'])}</td>"
            f"<td style='text-align:right'>{p['amount']:,.2f}</td><td>{html.escape(p['method'])}</td>"
            f"<td>{html.escape(p['channel'])}</td><td>{html.escape(p['language'])}</td></tr>" for p in pays)
        sms = "".join(f"<tr><td>{html.escape(s['created_at'])}</td><td>{html.escape(s['receipt_no'])}</td>"
                      f"<td>{html.escape(s['mobile'])}</td><td>{html.escape(s['status'])}</td></tr>"
                      for s in b.sms_log())
        accs = {}
        for a in b.sample_accounts():
            accs.setdefault(a["bill_type"], []).append(a["account_no"])
        acc_rows = "".join(f"<tr><td>{html.escape(t)}</td><td>{', '.join(map(html.escape, v))}</td></tr>"
                           for t, v in accs.items())
        voice = hub.kiosk.voice
        body = f"""{msg}
<h2>Today: {len(pays)} payments, Rs. {total:,.2f}</h2>
<table><tr><th>Receipt</th><th>Time</th><th>Account</th><th>Type</th><th>Amount</th><th>Method</th><th>Via</th><th>Lang</th></tr>{rows or '<tr><td colspan=8>None yet</td></tr>'}</table>
<h2>SMS (demo — not really sent)</h2>
<table><tr><th>Time</th><th>Receipt</th><th>Mobile</th><th>Status</th></tr>{sms or '<tr><td colspan=4>None yet</td></tr>'}</table>
<h2>Sample account numbers for testing</h2><table>{acc_rows}</table>
<h2>Voice assistant</h2><p>{'Available' if voice.get('available') else 'Not available: ' + html.escape(voice.get('reason', ''))}</p>
<h2>Camera (customer greeting)</h2><p>{html.escape(hub.camera.state)}{(' - ' + html.escape(hub.camera.error)) if hub.camera.error else ''}</p>
<form method="post" action="/admin" onsubmit="return confirm('Restore all demo data? Today\\'s demo payments are deleted.')">
<input type="hidden" name="pin" value="{html.escape(pin)}"><input type="hidden" name="action" value="reset_demo">
<button>Restore demo data</button></form>"""
        return _admin_page(body)

    return app


def _free_port(preferred: int) -> int:
    """The configured port, or the next free one if another program has it."""
    import socket
    for port in [preferred, *range(preferred + 1, preferred + 60)]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("no free port")


def _ensure_console_streams() -> None:
    """Under pythonw.exe (no console window) sys.stdout/stderr are None and
    uvicorn crashes on start-up (it calls .isatty() on them). Send them to
    data/server.log instead, which also leaves a log to look at."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log = APP_DIR / "data" / "server.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        if log.exists() and log.stat().st_size > 1_000_000:
            log.unlink()
    except OSError:
        pass
    fh = open(log, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = fh
    if sys.stderr is None:
        sys.stderr = fh


def main() -> None:
    _ensure_console_streams()
    import uvicorn
    cfg = load_config()
    port = _free_port(int(cfg.get("port", 8417)))
    # start_kiosk.bat / admin.bat read the port actually in use from here.
    port_file = APP_DIR / "data" / "port.txt"
    port_file.parent.mkdir(parents=True, exist_ok=True)
    port_file.write_text(str(port), encoding="ascii")
    print(f"[Kiosk] http://127.0.0.1:{port}  (admin: /admin)")
    uvicorn.run(create_app(cfg), host="127.0.0.1", port=port, log_level="warning", use_colors=False)


if __name__ == "__main__":
    sys.exit(main())
