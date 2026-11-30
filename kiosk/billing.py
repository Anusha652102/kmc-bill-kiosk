"""
billing.py — the bill database and payment rules for the KMC Bill Kiosk.

DEMO SYSTEM: every account, name and amount here is invented sample data, and
no real money moves. When Kandy Municipal Council provides a real billing API,
replace the three functions marked "INTEGRATION POINT" (find_account,
record_payment, send_sms) — the kiosk screen and the voice assistant only ever
call this module, so nothing else has to change.

Storage: one SQLite file (data/kiosk.db) created and filled with sample data on
first start.
"""

from __future__ import annotations

import json
import random
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

# ── Bill types ───────────────────────────────────────────────────────────────
# Data, not code: an administrator can add more types to the bill_types table
# (or this list, before first start) and the kiosk and the voice assistant pick
# them up automatically.
DEFAULT_BILL_TYPES = [
    {"code": "water", "prefix": "W",
     "si": "ජල බිල්පත", "ta": "நீர் கட்டணம்", "en": "Water bill",
     "hint_si": "ජල ගිණුම් අංකය", "hint_ta": "நீர் கணக்கு இலக்கம்", "hint_en": "Water account number"},
    {"code": "assessment", "prefix": "A",
     "si": "වරිපනම් බද්ද", "ta": "சொத்து வரி", "en": "Assessment tax",
     "hint_si": "වරිපනම් අංකය", "hint_ta": "மதிப்பீட்டு இலக்கம்", "hint_en": "Assessment number"},
    {"code": "trade_license", "prefix": "T",
     "si": "වෙළඳ බලපත්‍ර ගාස්තු", "ta": "வர்த்தக அனுமதிப்பத்திர கட்டணம்", "en": "Trade licence fee",
     "hint_si": "බලපත්‍ර අංකය", "hint_ta": "அனுமதிப்பத்திர இலக்கம்", "hint_en": "Licence number"},
    {"code": "shop_rent", "prefix": "S",
     "si": "කඩ කුලිය", "ta": "கடை வாடகை", "en": "Shop rent",
     "hint_si": "කඩ අංකය", "hint_ta": "கடை இலக்கம்", "hint_en": "Shop number"},
    {"code": "building", "prefix": "B",
     "si": "ගොඩනැගිලි සැලසුම් ගාස්තු", "ta": "கட்டிட வரைபட கட்டணம்", "en": "Building plan fee",
     "hint_si": "අයදුම්පත් අංකය", "hint_ta": "விண்ணப்ப இலக்கம்", "hint_en": "Application number"},
    {"code": "other", "prefix": "O",
     "si": "වෙනත් ගාස්තු", "ta": "ஏனைய கட்டணங்கள்", "en": "Other fees",
     "hint_si": "යොමු අංකය", "hint_ta": "குறிப்பு இலக்கம்", "hint_en": "Reference number"},
]

PAYMENT_METHODS = ("cash", "card", "qr")
MIN_PAYMENT = 100.00
MOBILE_RE = re.compile(r"^(?:\+94|0094|94|0)?(7\d{8})$")

_SAMPLE_NAMES = [
    "K. M. Perera", "S. Wijesinghe", "R. Fernando", "A. Rajapaksha", "M. Bandara",
    "N. Senanayake", "P. Jayasuriya", "T. Kumarasinghe", "S. Navaratnam", "V. Shanmugam",
    "F. Mohamed", "H. Ratnayake", "D. Herath", "L. Dissanayake", "I. Abeysekara",
    "R. Sivakumar", "M. Rizwan", "C. Gunawardena", "J. Karunaratne", "U. Weerasinghe",
]
_SAMPLE_STREETS = [
    "Peradeniya Road", "William Gopallawa Mawatha", "Dalada Veediya", "Yatinuwara Veediya",
    "Katugastota Road", "Rajapihilla Mawatha", "Sangaraja Mawatha", "Colombo Street",
    "Trincomalee Street", "Hewaheta Road", "Anagarika Dharmapala Mawatha", "Deveni Rajasinghe Mawatha",
]
_OTHER_FEES = ["Garbage collection fee", "Advertisement board fee", "Crematorium fee",
               "Road cutting fee", "Certificate fee", "Library membership"]


def normalize_account(text: str) -> str:
    """'w 10 001', 'W-10001', 'w10001' → 'W-10001'. Digits alone stay digits."""
    t = re.sub(r"[\s\-_/\.]", "", str(text or "").upper())
    m = re.match(r"^([A-Z]?)(\d{1,10})$", t)
    if not m:
        return t
    letter, digits = m.groups()
    return f"{letter}-{digits}" if letter else digits


def normalize_mobile(text: str) -> Optional[str]:
    t = re.sub(r"[\s\-()]", "", str(text or ""))
    m = MOBILE_RE.match(t)
    return f"0{m.group(1)}" if m else None


def mask_name(name: str) -> str:
    """Show enough to recognise, not enough to profile: 'K. M. Perera' → 'K. M. Pe****'."""
    parts = str(name or "").split()
    if not parts:
        return ""
    last = parts[-1]
    parts[-1] = last[:2] + "*" * max(2, len(last) - 2)
    return " ".join(parts)


def mask_address(addr: str) -> str:
    """Keep only the street part: '45, Peradeniya Road, Kandy' → '***, Peradeniya Road, Kandy'."""
    bits = [b.strip() for b in str(addr or "").split(",")]
    if len(bits) > 1:
        bits[0] = "***"
    return ", ".join(bits)


def mask_mobile(m: str) -> str:
    return (m[:3] + "****" + m[-3:]) if m and len(m) == 10 else "**********"


class Billing:
    def __init__(self, db_path: Path, seed: bool = True, rng_seed: int = 7):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._con = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        self._con.execute("PRAGMA journal_mode=WAL")
        self._con.execute("PRAGMA foreign_keys=ON")
        self._create()
        if seed and not self._con.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
            self.seed_demo(rng_seed)

    @contextmanager
    def _tx(self):
        with self._lock:
            try:
                yield self._con
                self._con.commit()
            except Exception:
                self._con.rollback()
                raise

    def _create(self) -> None:
        with self._tx() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS bill_types (
                code TEXT PRIMARY KEY, prefix TEXT NOT NULL, data TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1, sort INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS accounts (
                account_no TEXT PRIMARY KEY, bill_type TEXT NOT NULL REFERENCES bill_types(code),
                holder TEXT NOT NULL, address TEXT NOT NULL, mobile TEXT,
                description TEXT NOT NULL, period TEXT NOT NULL, due_date TEXT NOT NULL,
                current_amount REAL NOT NULL, arrears REAL NOT NULL, paid_total REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS payments (
                receipt_no TEXT PRIMARY KEY, account_no TEXT NOT NULL REFERENCES accounts(account_no),
                bill_type TEXT NOT NULL, amount REAL NOT NULL, method TEXT NOT NULL,
                balance_after REAL NOT NULL, paid_at TEXT NOT NULL, channel TEXT NOT NULL,
                language TEXT NOT NULL, demo INTEGER NOT NULL DEFAULT 1);
            CREATE TABLE IF NOT EXISTS sms_outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT, receipt_no TEXT NOT NULL, mobile TEXT NOT NULL,
                message TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL);
            """)

    # ── demo data ───────────────────────────────────────────────────────────
    def seed_demo(self, rng_seed: int = 7) -> None:
        rnd = random.Random(rng_seed)
        today = date.today()
        with self._tx() as c:
            c.execute("DELETE FROM sms_outbox")
            c.execute("DELETE FROM payments")
            c.execute("DELETE FROM accounts")
            c.execute("DELETE FROM bill_types")
            for i, bt in enumerate(DEFAULT_BILL_TYPES):
                c.execute("INSERT INTO bill_types(code,prefix,data,sort) VALUES(?,?,?,?)",
                          (bt["code"], bt["prefix"], json.dumps(bt, ensure_ascii=False), i))
            q = (today.month - 1) // 3 + 1
            for bt in DEFAULT_BILL_TYPES:
                for n in range(1, 9):
                    acc = f"{bt['prefix']}-{10000 + n * 7 + DEFAULT_BILL_TYPES.index(bt) * 1000}"
                    code = bt["code"]
                    if code == "water":
                        units = rnd.randint(8, 45)
                        cur = round(units * 52.5 + 300, 2)
                        desc, period = f"{units} units used", today.strftime("%B %Y")
                    elif code == "assessment":
                        cur = float(rnd.choice([1850, 2400, 3150, 4600, 7200, 9800]))
                        desc, period = "Property rates", f"Q{q} {today.year}"
                    elif code == "trade_license":
                        cur = float(rnd.choice([2500, 3500, 5000, 7500, 12000]))
                        desc, period = rnd.choice(["Grocery", "Restaurant", "Pharmacy", "Hardware",
                                                   "Textile shop", "Communication centre"]) + " licence", str(today.year)
                    elif code == "shop_rent":
                        cur = float(rnd.choice([8500, 12500, 15000, 22000]))
                        desc, period = f"Market stall no. {rnd.randint(1, 140)}", today.strftime("%B %Y")
                    elif code == "building":
                        cur = float(rnd.choice([4500, 7800, 15500, 26000]))
                        desc, period = "Building plan approval fee", today.strftime("%Y")
                    else:
                        cur = float(rnd.choice([500, 750, 1200, 2000, 3500]))
                        desc, period = rnd.choice(_OTHER_FEES), today.strftime("%B %Y")
                    arrears = 0.0 if n % 3 else round(cur * rnd.choice([0.5, 1, 2]), 2)
                    if n == 8:              # one account per type is already fully paid
                        cur, arrears = 0.0, 0.0
                    holder = _SAMPLE_NAMES[(n * 3 + DEFAULT_BILL_TYPES.index(bt)) % len(_SAMPLE_NAMES)]
                    addr = f"{rnd.randint(1, 250)}, {rnd.choice(_SAMPLE_STREETS)}, Kandy"
                    mobile = f"07{rnd.choice('01245678')}{rnd.randint(1000000, 9999999)}"
                    due = (today + timedelta(days=rnd.randint(-20, 25))).isoformat()
                    c.execute("""INSERT INTO accounts(account_no,bill_type,holder,address,mobile,description,
                                 period,due_date,current_amount,arrears) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                              (acc, code, holder, addr, mobile, desc, period, due, cur, arrears))

    # ── bill types ──────────────────────────────────────────────────────────
    def bill_types(self) -> list[dict]:
        with self._lock:
            rows = self._con.execute(
                "SELECT data FROM bill_types WHERE active=1 ORDER BY sort").fetchall()
        return [json.loads(r["data"]) for r in rows]

    def bill_type(self, code: str) -> Optional[dict]:
        code = str(code or "").strip().lower()
        for bt in self.bill_types():
            if code in (bt["code"], bt["prefix"].lower()) or code in (
                    bt["en"].lower(), bt["si"], bt["ta"]):
                return bt
        return None

    # ── INTEGRATION POINT 1: look up an account ─────────────────────────────
    def find_account(self, account_no: str, bill_type: str = "") -> Optional[dict]:
        acc = normalize_account(account_no)
        bt = self.bill_type(bill_type) if bill_type else None
        if bt and re.fullmatch(r"\d+", acc):
            acc = f"{bt['prefix']}-{acc}"          # customer said only the digits
        with self._lock:
            row = self._con.execute("SELECT * FROM accounts WHERE account_no=?", (acc,)).fetchone()
        if not row:
            return None
        if bt and row["bill_type"] != bt["code"]:
            return None
        return self._public(dict(row))

    def _public(self, row: dict) -> dict:
        total = round(max(0.0, row["current_amount"] + row["arrears"] - row["paid_total"]), 2)
        bt = self.bill_type(row["bill_type"]) or {}
        overdue = False
        try:
            overdue = total > 0 and date.fromisoformat(row["due_date"]) < date.today()
        except ValueError:
            pass
        return {
            "account_no": row["account_no"], "bill_type": row["bill_type"],
            "bill_type_names": {k: bt.get(k, row["bill_type"]) for k in ("si", "ta", "en")},
            "holder_masked": mask_name(row["holder"]),
            "address_masked": mask_address(row["address"]),
            "has_mobile": bool(row.get("mobile")),
            "mobile_masked": mask_mobile(row.get("mobile") or ""),
            "description": row["description"], "period": row["period"],
            "due_date": row["due_date"], "overdue": overdue,
            "current_amount": round(row["current_amount"], 2),
            "arrears": round(row["arrears"], 2),
            "paid_total": round(row["paid_total"], 2),
            "total_due": total,
        }

    def registered_mobile(self, account_no: str) -> Optional[str]:
        with self._lock:
            row = self._con.execute("SELECT mobile FROM accounts WHERE account_no=?",
                                    (normalize_account(account_no),)).fetchone()
        return row["mobile"] if row and row["mobile"] else None

    # ── INTEGRATION POINT 2: take a payment ─────────────────────────────────
    def validate_amount(self, account: dict, amount: Optional[float]) -> tuple[Optional[float], str]:
        due = account["total_due"]
        if due <= 0:
            return None, "nothing_due"
        if amount is None:
            return due, ""
        try:
            amt = round(float(amount), 2)
        except (TypeError, ValueError):
            return None, "bad_amount"
        if amt < min(MIN_PAYMENT, due):
            return None, "too_small"
        if amt > due:
            return None, "too_large"
        return amt, ""

    def record_payment(self, account_no: str, amount: float, method: str,
                       channel: str, language: str) -> dict:
        if method not in PAYMENT_METHODS:
            raise ValueError("bad method")
        with self._tx() as c:
            row = c.execute("SELECT * FROM accounts WHERE account_no=?", (account_no,)).fetchone()
            if not row:
                raise KeyError(account_no)
            acct = self._public(dict(row))
            amt, err = self.validate_amount(acct, amount)
            if err:
                raise ValueError(err)
            now = datetime.now()
            seq = c.execute("SELECT COUNT(*) FROM payments WHERE paid_at LIKE ?",
                            (now.strftime("%Y-%m-%d") + "%",)).fetchone()[0] + 1
            receipt_no = f"KMC-{now:%Y%m%d}-{seq:05d}"
            balance = round(acct["total_due"] - amt, 2)
            c.execute("UPDATE accounts SET paid_total = paid_total + ? WHERE account_no=?",
                      (amt, account_no))
            c.execute("""INSERT INTO payments(receipt_no,account_no,bill_type,amount,method,balance_after,
                         paid_at,channel,language) VALUES(?,?,?,?,?,?,?,?,?)""",
                      (receipt_no, account_no, acct["bill_type"], amt, method, balance,
                       now.isoformat(timespec="seconds"), channel, language))
        return self.receipt(receipt_no)

    def receipt(self, receipt_no: str) -> Optional[dict]:
        with self._lock:
            p = self._con.execute("SELECT * FROM payments WHERE receipt_no=?", (receipt_no,)).fetchone()
            if not p:
                return None
            a = self._con.execute("SELECT * FROM accounts WHERE account_no=?",
                                  (p["account_no"],)).fetchone()
        bt = self.bill_type(p["bill_type"]) or {}
        return {
            "receipt_no": p["receipt_no"], "account_no": p["account_no"],
            "bill_type": p["bill_type"],
            "bill_type_names": {k: bt.get(k, p["bill_type"]) for k in ("si", "ta", "en")},
            "holder_masked": mask_name(a["holder"]), "description": a["description"],
            "period": a["period"], "amount": p["amount"], "method": p["method"],
            "balance_after": p["balance_after"], "paid_at": p["paid_at"], "demo": bool(p["demo"]),
        }

    # ── INTEGRATION POINT 3: SMS ────────────────────────────────────────────
    def send_sms(self, receipt_no: str, mobile: str, message: str) -> dict:
        """Demo: the SMS is stored in sms_outbox with status 'demo' and not sent.
        To go live, call the council's SMS gateway here and store its status."""
        with self._tx() as c:
            c.execute("INSERT INTO sms_outbox(receipt_no,mobile,message,status,created_at) VALUES(?,?,?,?,?)",
                      (receipt_no, mobile, message, "demo", datetime.now().isoformat(timespec="seconds")))
        return {"status": "demo", "mobile_masked": mask_mobile(mobile)}

    # ── admin ───────────────────────────────────────────────────────────────
    def payments_on(self, day: Optional[str] = None) -> list[dict]:
        day = day or date.today().isoformat()
        with self._lock:
            rows = self._con.execute(
                "SELECT * FROM payments WHERE paid_at LIKE ? ORDER BY paid_at DESC", (day + "%",)).fetchall()
        return [dict(r) for r in rows]

    def sms_log(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._con.execute(
                "SELECT receipt_no, mobile, status, created_at FROM sms_outbox ORDER BY id DESC LIMIT ?",
                (limit,)).fetchall()
        return [{**dict(r), "mobile": mask_mobile(r["mobile"])} for r in rows]

    def sample_accounts(self) -> list[dict]:
        """For the admin page and testers: the demo account numbers."""
        with self._lock:
            rows = self._con.execute("SELECT account_no, bill_type FROM accounts ORDER BY bill_type, account_no").fetchall()
        return [dict(r) for r in rows]
