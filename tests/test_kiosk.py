"""Tests for the KMC Bill Kiosk: bill database, kiosk flow, server + WebSocket,
and the voice assistant's tools (without a microphone or the internet)."""

import asyncio
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kiosk.billing import Billing, normalize_account, normalize_mobile, mask_name  # noqa: E402
from kiosk import kiosk as kiosk_mod                                               # noqa: E402
from kiosk.kiosk import Kiosk                                                      # noqa: E402
from kiosk.voice import VoiceAssistant, TOOLS, build_prompt                        # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.billing = Billing(Path(self.tmp.name) / "k.db")
        kiosk_mod.CONFIRM_MIN_SECONDS = 0.0
        self.k = Kiosk(self.billing)
        self.events = []
        self.k.subscribe(self.events.append)

    def tearDown(self):
        self.billing._con.close()
        self.tmp.cleanup()

    def first_due(self, code):
        for a in self.billing.sample_accounts():
            if a["bill_type"] == code:
                acc = self.billing.find_account(a["account_no"])
                if acc["total_due"] > 0:
                    return acc
        raise AssertionError("no due account")


class BillingTests(Base):
    def test_all_bill_types_have_sample_accounts(self):
        codes = {b["code"] for b in self.billing.bill_types()}
        self.assertEqual(codes, {"water", "assessment", "trade_license", "shop_rent", "building", "other"})
        have = {a["bill_type"] for a in self.billing.sample_accounts()}
        self.assertEqual(have, codes)

    def test_normalizers_and_masking(self):
        self.assertEqual(normalize_account("w 10 007"), "W-10007")
        self.assertEqual(normalize_account("W-10007"), "W-10007")
        self.assertEqual(normalize_mobile("+94 77 123 4567"), "0771234567")
        self.assertIsNone(normalize_mobile("12345"))
        self.assertEqual(mask_name("K. M. Perera"), "K. M. Pe****")

    def test_digits_only_lookup_uses_bill_type(self):
        acc = self.first_due("water")
        digits = acc["account_no"].split("-")[1]
        self.assertEqual(self.billing.find_account(digits, "water")["account_no"], acc["account_no"])
        self.assertIsNone(self.billing.find_account(acc["account_no"], "assessment"))

    def test_payment_updates_balance_and_receipt_numbers(self):
        acc = self.first_due("assessment")
        r1 = self.billing.record_payment(acc["account_no"], 100, "cash", "touch", "si")
        r2 = self.billing.record_payment(acc["account_no"], 100, "card", "voice", "ta")
        self.assertNotEqual(r1["receipt_no"], r2["receipt_no"])
        after = self.billing.find_account(acc["account_no"])
        self.assertAlmostEqual(after["total_due"], acc["total_due"] - 200, places=2)
        self.assertEqual(r2["balance_after"], after["total_due"])

    def test_cannot_overpay_or_pay_tiny(self):
        acc = self.first_due("water")
        with self.assertRaises(ValueError):
            self.billing.record_payment(acc["account_no"], acc["total_due"] + 1, "cash", "touch", "en")
        with self.assertRaises(ValueError):
            self.billing.record_payment(acc["account_no"], 5, "cash", "touch", "en")


class KioskFlowTests(Base):
    def test_full_touch_flow(self):
        k = self.k
        self.assertEqual(k.set_language("ta")["language"], "ta")
        self.assertEqual(k.screen, "choose_type")
        k.choose_type("water")
        acc = self.first_due("water")
        r = k.find_bill(acc["account_no"])
        self.assertTrue(r["ok"])
        self.assertEqual(k.screen, "bill")
        self.assertNotIn("address", r["bill"])          # assistant never gets the address
        p = k.prepare_payment(None, "qr")
        self.assertEqual(p["amount"], acc["total_due"])
        self.assertEqual(k.screen, "confirm")
        done = k.confirm_payment()
        self.assertTrue(done["ok"])
        self.assertEqual(k.screen, "receipt")
        self.assertEqual(done["balance_after"], 0)
        self.assertTrue(k.print_receipt()["ok"])
        self.assertTrue(any(e["type"] == "print" for e in self.events))
        sms = k.send_sms(use_registered=True)
        self.assertTrue(sms["ok"])
        self.assertIn("****", sms["sent_to"])
        self.assertEqual(self.billing.sms_log()[0]["status"], "demo")
        k.another_bill()
        self.assertEqual((k.screen, k.lang), ("choose_type", "ta"))

    def test_confirm_requires_prepare_and_delay(self):
        k = self.k
        self.assertFalse(k.confirm_payment()["ok"])
        kiosk_mod.CONFIRM_MIN_SECONDS = 5.0
        acc = self.first_due("shop_rent")
        k.find_bill(acc["account_no"])
        k.prepare_payment()
        self.assertEqual(k.confirm_payment()["error"], "too_fast")
        kiosk_mod.CONFIRM_MIN_SECONDS = 0.0

    def test_not_found_and_bad_inputs(self):
        k = self.k
        k.choose_type("water")
        self.assertEqual(k.find_bill("W-99999")["error"], "account_not_found")
        self.assertEqual(k.notice["key"], "not_found")
        acc = self.first_due("water")
        k.find_bill(acc["account_no"])
        self.assertEqual(k.prepare_payment(acc["total_due"] + 50)["error"], "too_large")
        self.assertEqual(k.prepare_payment(None, "bitcoin")["error"], "bad_method")

    def test_paid_up_account_has_nothing_due(self):
        paid = [a for a in self.billing.sample_accounts()
                if self.billing.find_account(a["account_no"])["total_due"] == 0]
        self.assertTrue(paid)
        self.k.find_bill(paid[0]["account_no"])
        self.assertEqual(self.k.prepare_payment()["error"], "nothing_due")

    def test_idle_reset(self):
        k = self.k
        k.idle_seconds = 0
        k.set_language("en")
        time.sleep(0.01)
        self.assertTrue(k.idle_expired())
        k.reset()
        self.assertFalse(k.idle_expired())


class VoiceToolTests(Base):
    def test_unavailable_without_key_and_tools_drive_kiosk(self):
        v = VoiceAssistant(self.k, api_key="")
        self.assertEqual(v.unavailable_reason(), "no_api_key")
        self.assertFalse(self.k.voice["available"])
        names = {t["name"] for t in TOOLS}
        # Locked down: only kiosk actions, nothing that touches the PC.
        self.assertEqual(names, {"set_language", "choose_bill_type", "find_bill", "prepare_payment",
                                 "confirm_payment", "cancel", "print_receipt", "send_receipt_sms",
                                 "finish_session"})
        acc = self.first_due("trade_license")

        async def flow():
            r = await v._run_tool("set_language", {"language": "si"})
            r = await v._run_tool("find_bill", {"account_number": acc["account_no"].replace("-", " ")})
            assert r["ok"], r
            r = await v._run_tool("prepare_payment", {"method": "card"})
            assert r["ok"], r
            r = await v._run_tool("confirm_payment", {})
            assert r["ok"], r
            return await v._run_tool("send_receipt_sms", {"mobile": "0771234567"})
        res = asyncio.run(flow())
        self.assertTrue(res["ok"])
        self.assertEqual(self.k.screen, "receipt")
        self.assertEqual(self.billing.payments_on()[0]["channel"], "voice")
        prompt = build_prompt(self.k)
        self.assertIn("Sinhala", prompt)
        self.assertIn("W-12345", prompt)


class ServerTests(unittest.TestCase):
    def test_websocket_flow_and_admin(self):
        from fastapi.testclient import TestClient
        from kiosk.server import create_app
        tmp = tempfile.TemporaryDirectory()
        kiosk_mod.CONFIRM_MIN_SECONDS = 0.0
        cfg = {"gemini_api_key": "", "admin_pin": "1111", "idle_seconds": 90}
        app = create_app(cfg, Path(tmp.name) / "k.db")
        with TestClient(app) as c:
            self.assertIn("KMC Bill Kiosk", c.get("/").text)
            self.assertEqual(c.get("/logo").status_code, 200)
            hub = app.state.hub
            acc = next(hub.billing.find_account(a["account_no"]) for a in hub.billing.sample_accounts()
                       if hub.billing.find_account(a["account_no"])["total_due"] > 0)
            with c.websocket_connect("/ws") as ws:
                first = json.loads(ws.receive_text())
                self.assertEqual(first["state"]["screen"], "home")

                def act(**m):
                    ws.send_text(json.dumps(m))
                    while True:
                        msg = json.loads(ws.receive_text())
                        if msg["type"] == "result":
                            return msg["result"]
                self.assertTrue(act(action="language", lang="en")["ok"])
                self.assertTrue(act(action="find", account=acc["account_no"])["ok"])
                self.assertTrue(act(action="pay", method="cash")["ok"])
                self.assertTrue(act(action="confirm")["ok"])
                self.assertFalse(act(action="voice_start")["ok"])        # no key → touch-only
            self.assertIn("Wrong PIN", c.post("/admin", data={"pin": "0"}).text)
            page = c.post("/admin", data={"pin": "1111"}).text
            self.assertIn("1 payments", page)
            self.assertIn("Camera", page)
            hub.billing._con.close()
        tmp.cleanup()

    def test_camera_greets_only_on_home_with_cooldown(self):
        from kiosk.server import Hub
        tmp = tempfile.TemporaryDirectory()
        hub = Hub({"gemini_api_key": "", "greet_cooldown": 25}, Path(tmp.name) / "k.db")
        sent = []
        hub._broadcast = sent.append
        hub._customer_arrived()
        self.assertEqual(sent, [{"type": "greet"}])
        hub._customer_arrived()                       # same person again within cooldown
        self.assertEqual(len(sent), 1)
        hub._last_greet -= 30
        hub.kiosk.set_language("si")                  # customer already using the kiosk
        sent.clear()
        hub._customer_arrived()
        self.assertEqual(sent, [])                    # never interrupts a customer
        hub.billing._con.close()
        tmp.cleanup()

    def test_presence_needs_consecutive_frames(self):
        from kiosk.presence import PresenceDetector
        ev = []
        d = PresenceDetector(lambda: ev.append("arrive"), on_leave=lambda: ev.append("left"),
                             frames_needed=3, leave_seconds=6)
        t = 0.0
        for f in (True, False, True, True):          # a passer-by glimpse is not enough
            d.feed(f, t); t += 0.2
        self.assertEqual(ev, [])
        d.feed(True, t)
        self.assertEqual(ev, ["arrive"])
        for _ in range(8):
            t += 1; d.feed(False, t)
        self.assertEqual(ev, ["arrive", "left"])


if __name__ == "__main__":
    unittest.main()
