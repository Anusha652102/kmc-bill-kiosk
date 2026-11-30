"""
kiosk.py — one customer session at a time, shared by the touch screen and the
voice assistant.

Both the screen (through the WebSocket in server.py) and the voice assistant
(through its tools in voice.py) call the same methods here, so whatever the
customer says or taps, the screen always shows the true state and the
assistant always speaks about the true state.

Every method returns a plain dict. "ok": False results carry an "error" code
that the screen translates (static/index.html) and the assistant explains.
"""

from __future__ import annotations

import time
from typing import Callable, Optional

from .billing import Billing, PAYMENT_METHODS, normalize_mobile, mask_mobile

LANGS = ("si", "ta", "en")
CONFIRM_MIN_SECONDS = 1.0      # a payment cannot be confirmed in the same instant it is shown

SCREENS = ("home", "choose_type", "enter_account", "bill", "confirm", "receipt")

SMS_TEXT = {
    "si": "මහනුවර මහ නගර සභාව: {type} {acc} සඳහා රු. {amt} ගෙවීම ලැබුණි. රිසිට්පත {rcpt}. ශේෂය රු. {bal}. ස්තූතියි.",
    "ta": "கண்டி மாநகர சபை: {type} {acc} க்கு ரூ. {amt} செலுத்தப்பட்டது. ரசீது {rcpt}. மீதி ரூ. {bal}. நன்றி.",
    "en": "Kandy Municipal Council: Rs. {amt} received for {type} {acc}. Receipt {rcpt}. Balance Rs. {bal}. Thank you.",
}


def _money(v: float) -> str:
    return f"{v:,.2f}"


class Kiosk:
    def __init__(self, billing: Billing, idle_seconds: int = 90):
        self.billing = billing
        self.idle_seconds = idle_seconds
        self._listeners: list[Callable[[dict], None]] = []
        self.voice = {"available": False, "active": False, "state": "off",
                      "reason": "", "user_text": "", "assistant_text": ""}
        self._reset_fields()

    # ── events ───────────────────────────────────────────────────────────────
    def subscribe(self, cb: Callable[[dict], None]) -> None:
        self._listeners.append(cb)

    def emit(self, event: dict) -> None:
        for cb in list(self._listeners):
            try:
                cb(event)
            except Exception:
                pass

    def _changed(self) -> None:
        self.emit({"type": "state", "state": self.snapshot()})

    def touch(self) -> None:
        self.last_activity = time.monotonic()

    # ── state ────────────────────────────────────────────────────────────────
    def _reset_fields(self) -> None:
        self.lang = "si"
        self.screen = "home"
        self.bill_type: Optional[str] = None
        self.account: Optional[dict] = None
        self.pending: Optional[dict] = None
        self.receipt: Optional[dict] = None
        self.sms: Optional[dict] = None
        self.notice: Optional[dict] = None      # {"key": ..., "params": {...}}
        self.last_activity = time.monotonic()

    def snapshot(self) -> dict:
        return {
            "lang": self.lang, "screen": self.screen, "bill_type": self.bill_type,
            "bill_types": self.billing.bill_types(), "account": self.account,
            "pending": self.pending, "receipt": self.receipt, "sms": self.sms,
            "notice": self.notice, "voice": dict(self.voice),
            "idle_seconds": self.idle_seconds,
        }

    def _note(self, key: str, **params) -> None:
        self.notice = {"key": key, "params": params}

    # ── actions (touch + voice) ──────────────────────────────────────────────
    def reset(self, keep_lang: bool = False) -> dict:
        lang = self.lang
        self._reset_fields()
        if keep_lang:
            self.lang = lang
        self._changed()
        return {"ok": True, "screen": "home"}

    def set_language(self, lang: str) -> dict:
        lang = str(lang or "").lower()[:2]
        lang = {"sinhala": "si", "tamil": "ta", "english": "en"}.get(lang, lang)
        if lang not in LANGS:
            return {"ok": False, "error": "bad_language"}
        self.lang = lang
        self.touch()
        if self.screen == "home":
            self.screen = "choose_type"
        self._changed()
        return {"ok": True, "language": lang}

    def choose_type(self, bill_type: str) -> dict:
        bt = self.billing.bill_type(bill_type)
        if not bt:
            self._note("unknown_type")
            self._changed()
            return {"ok": False, "error": "unknown_bill_type",
                    "available": [b["en"] for b in self.billing.bill_types()]}
        self.touch()
        self.bill_type = bt["code"]
        self.account = None
        self.pending = None
        self.receipt = None
        self.notice = None
        self.screen = "enter_account"
        self._changed()
        return {"ok": True, "bill_type": bt["en"], "ask_for": bt["hint_en"],
                "example": f"{bt['prefix']}-1xxxx"}

    def find_bill(self, account_no: str, bill_type: str = "") -> dict:
        self.touch()
        if bill_type:
            r = self.choose_type(bill_type)
            if not r["ok"]:
                return r
        acct = self.billing.find_account(account_no, self.bill_type or "")
        if not acct:
            self.account = None
            self.screen = "enter_account"
            self._note("not_found", account=account_no)
            self._changed()
            return {"ok": False, "error": "account_not_found", "account_no": account_no,
                    "tip": "Ask the customer to read the number again digit by digit, or check the bill type."}
        self.bill_type = acct["bill_type"]
        self.account = acct
        self.pending = None
        self.receipt = None
        self.sms = None
        self.notice = None
        self.screen = "bill"
        self._changed()
        return {"ok": True, "bill": {
            "account_no": acct["account_no"], "type": acct["bill_type_names"]["en"],
            "holder": acct["holder_masked"], "description": acct["description"],
            "period": acct["period"], "due_date": acct["due_date"], "overdue": acct["overdue"],
            "current_amount": acct["current_amount"], "arrears": acct["arrears"],
            "already_paid": acct["paid_total"], "total_due": acct["total_due"],
            "nothing_to_pay": acct["total_due"] <= 0,
        }}

    def prepare_payment(self, amount: Optional[float] = None, method: str = "cash") -> dict:
        self.touch()
        if not self.account:
            return {"ok": False, "error": "no_bill_selected"}
        method = str(method or "cash").lower()
        if method not in PAYMENT_METHODS:
            return {"ok": False, "error": "bad_method", "methods": list(PAYMENT_METHODS)}
        # Re-read so a payment made a moment ago is reflected.
        acct = self.billing.find_account(self.account["account_no"])
        self.account = acct
        amt, err = self.billing.validate_amount(acct, amount)
        if err:
            self._note(err, due=_money(acct["total_due"]))
            self._changed()
            return {"ok": False, "error": err, "total_due": acct["total_due"]}
        self.pending = {"amount": amt, "method": method, "created": time.time(),
                        "account_no": acct["account_no"]}
        self.notice = None
        self.screen = "confirm"
        self._changed()
        return {"ok": True, "amount": amt, "method": method, "account_no": acct["account_no"],
                "next": "Read the amount back and ask the customer to say YES or tap CONFIRM."}

    def confirm_payment(self, channel: str = "touch") -> dict:
        self.touch()
        p = self.pending
        if not p or self.screen != "confirm":
            return {"ok": False, "error": "nothing_to_confirm"}
        if time.time() - p["created"] < CONFIRM_MIN_SECONDS:
            return {"ok": False, "error": "too_fast",
                    "tip": "Wait for the customer to confirm the amount shown on screen."}
        try:
            receipt = self.billing.record_payment(p["account_no"], p["amount"], p["method"],
                                                  channel=channel, language=self.lang)
        except ValueError as e:
            self._note(str(e))
            self.screen = "bill"
            self.pending = None
            self._changed()
            return {"ok": False, "error": str(e)}
        self.pending = None
        self.receipt = receipt
        self.account = self.billing.find_account(receipt["account_no"])
        self.screen = "receipt"
        self.notice = None
        self._changed()
        return {"ok": True, "demo_payment": True, "receipt_no": receipt["receipt_no"],
                "amount": receipt["amount"], "balance_after": receipt["balance_after"],
                "sms_to_registered_number_available": bool(self.account and self.account["has_mobile"])}

    def cancel(self) -> dict:
        self.touch()
        if self.screen == "confirm":
            self.pending = None
            self.screen = "bill"
        elif self.screen in ("bill", "enter_account"):
            self.screen = "choose_type"
            self.account = None
        else:
            return self.reset(keep_lang=True)
        self._changed()
        return {"ok": True, "screen": self.screen}

    def another_bill(self) -> dict:
        """After a payment: same customer, same language, pay something else."""
        self.touch()
        self.bill_type = None
        self.account = None
        self.pending = None
        self.receipt = None
        self.sms = None
        self.notice = None
        self.screen = "choose_type"
        self._changed()
        return {"ok": True, "screen": "choose_type"}

    def print_receipt(self) -> dict:
        self.touch()
        if not self.receipt:
            return {"ok": False, "error": "no_receipt"}
        self.emit({"type": "print", "receipt_no": self.receipt["receipt_no"]})
        return {"ok": True, "printing": self.receipt["receipt_no"]}

    def send_sms(self, mobile: str = "", use_registered: bool = False) -> dict:
        self.touch()
        r = self.receipt
        if not r:
            return {"ok": False, "error": "no_receipt"}
        if use_registered or not mobile:
            num = self.billing.registered_mobile(r["account_no"])
            if not num:
                return {"ok": False, "error": "no_registered_mobile",
                        "tip": "Ask the customer for a mobile number."}
        else:
            num = normalize_mobile(mobile)
            if not num:
                self._note("bad_mobile")
                self._changed()
                return {"ok": False, "error": "bad_mobile",
                        "tip": "A Sri Lankan mobile number has 10 digits starting with 07."}
        msg = SMS_TEXT[self.lang].format(
            type=r["bill_type_names"][self.lang], acc=r["account_no"], amt=_money(r["amount"]),
            rcpt=r["receipt_no"], bal=_money(r["balance_after"]))
        res = self.billing.send_sms(r["receipt_no"], num, msg)
        self.sms = {"mobile_masked": mask_mobile(num), "status": res["status"]}
        self._changed()
        return {"ok": True, "sent_to": mask_mobile(num), "demo_sms": True}

    # ── voice status (from voice.py) ─────────────────────────────────────────
    def set_voice(self, **fields) -> None:
        self.voice.update(fields)
        self.emit({"type": "voice", "voice": dict(self.voice)})

    def idle_expired(self) -> bool:
        if self.screen == "home" and not self.voice.get("active"):
            return False
        if self.voice.get("state") == "speaking":
            return False
        return time.monotonic() - self.last_activity > self.idle_seconds
