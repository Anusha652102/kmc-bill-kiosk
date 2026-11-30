"""
voice.py — the spoken bill assistant (Gemini Live), locked to bill payment.

Unlike the desktop JARVIS, this assistant has NO access to the PC: its only
tools are the kiosk actions below (choose a bill, find it, prepare/confirm a
payment, receipt, SMS). A member of the public cannot make it open files, run
programs or browse the web.

One Live session per customer: it starts when the customer taps the
microphone button and ends on "finish", on CANCEL ALL, or after the idle
timeout, so nothing a previous customer said carries over to the next.

Audio runs half-duplex: while the kiosk speaks, the microphone is ignored, so
the assistant never hears (and answers) its own voice from the speaker. The
STOP button on the screen cuts the assistant off at once.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Optional

from .kiosk import Kiosk

try:
    import numpy as np
    import sounddevice as sd
except Exception as _e:           # no audio stack: touch-only kiosk
    sd = None
    np = None
    _AUDIO_ERROR = str(_e)
else:
    _AUDIO_ERROR = ""

try:
    from google import genai
    from google.genai import types
except Exception as _e:
    genai = None
    types = None
    _GENAI_ERROR = str(_e)
else:
    _GENAI_ERROR = ""

SEND_RATE = 16000
RECV_RATE = 24000
CHUNK = 1024
ECHO_TAIL_SECONDS = 0.5

# Gemini API keys (from aistudio.google.com) start with "AIza".
DEFAULT_MODELS = (
    "models/gemini-3.1-flash-live-preview",
    "models/gemini-2.5-flash-native-audio-preview-12-2025",
)
# Google Cloud Vertex AI "express mode" keys start with "AQ." and use the
# Vertex Live models. (Google lists gemini-live-2.5-flash-native-audio for
# retirement on 13 Dec 2026 — put its successor first in config.json
# "live_models" when Google publishes it.)
VERTEX_MODELS = (
    "gemini-live-2.5-flash-native-audio",
    "gemini-live-2.5-flash-preview-native-audio-09-2025",
)


def is_vertex_key(key: str) -> bool:
    return str(key or "").strip().startswith("AQ.")

LANG_NAMES = {"si": "Sinhala", "ta": "Tamil", "en": "English"}

# How the kiosk welcomes each new customer. The exact wording is given so the
# greeting is always correct and polite in every language.
WELCOME = {
    "si": "ආයුබෝවන්! මහනුවර මහ නගර සභාවට ඔබව සාදරයෙන් පිළිගන්නවා. අද ඔබට ගෙවීමට අවශ්‍ය කුමන බිල්පතද?",
    "ta": "வணக்கம்! கண்டி மாநகர சபைக்கு உங்களை அன்புடன் வரவேற்கிறோம். இன்று நீங்கள் எந்தக் கட்டணத்தைச் செலுத்த விரும்புகிறீர்கள்?",
    "en": "Welcome to the Kandy Municipal Council! Which bill would you like to pay today?",
}
GREETING_CUE = {
    lang: (f"(A new customer has just started at the kiosk. Welcome them warmly in {LANG_NAMES[lang]}, "
           f"saying exactly: \"{text}\" Then wait for their answer.)")
    for lang, text in WELCOME.items()
}

TOOLS = [
    {"name": "set_language",
     "description": "Switch the kiosk screen language. Call it as soon as you know which language the "
                    "customer speaks (si = Sinhala, ta = Tamil, en = English), and whenever they switch.",
     "parameters": {"type": "OBJECT", "properties": {
         "language": {"type": "STRING", "description": "si, ta or en"}}, "required": ["language"]}},
    {"name": "choose_bill_type",
     "description": "Select which kind of bill the customer wants to pay. Shows the account-number "
                    "entry screen.",
     "parameters": {"type": "OBJECT", "properties": {
         "bill_type": {"type": "STRING", "description": "One of the bill type codes listed in your instructions"}},
         "required": ["bill_type"]}},
    {"name": "find_bill",
     "description": "Look up the bill for an account / assessment / licence / shop / reference number "
                    "and show it on screen. Never state an amount that did not come from this tool.",
     "parameters": {"type": "OBJECT", "properties": {
         "account_number": {"type": "STRING", "description": "The number as the customer said it, e.g. W-10007 or 10007"},
         "bill_type": {"type": "STRING", "description": "Bill type code if known"}},
         "required": ["account_number"]}},
    {"name": "prepare_payment",
     "description": "Show the payment confirmation screen. Leave amount empty to pay the full total due. "
                    "Method is cash, card or qr (all demo).",
     "parameters": {"type": "OBJECT", "properties": {
         "amount": {"type": "NUMBER", "description": "Rupees to pay; omit for the full amount"},
         "method": {"type": "STRING", "description": "cash, card or qr"}}, "required": []}},
    {"name": "confirm_payment",
     "description": "Complete the payment shown on the confirmation screen. ONLY call this after you have "
                    "read the exact amount back to the customer and they clearly said yes in this turn.",
     "parameters": {"type": "OBJECT", "properties": {}, "required": []}},
    {"name": "cancel",
     "description": "Go back one step (cancel the confirmation, or leave the current bill).",
     "parameters": {"type": "OBJECT", "properties": {}, "required": []}},
    {"name": "print_receipt",
     "description": "Print the receipt of the payment just made.",
     "parameters": {"type": "OBJECT", "properties": {}, "required": []}},
    {"name": "send_receipt_sms",
     "description": "Send the receipt by SMS. Use use_registered=true for the number registered to the "
                    "account, or give the 10-digit mobile number the customer says.",
     "parameters": {"type": "OBJECT", "properties": {
         "mobile": {"type": "STRING", "description": "Mobile number, e.g. 0771234567"},
         "use_registered": {"type": "BOOLEAN", "description": "Send to the account's registered number"}},
         "required": []}},
    {"name": "finish_session",
     "description": "The customer is done: say a short thank-you and goodbye, then call this.",
     "parameters": {"type": "OBJECT", "properties": {}, "required": []}},
]


def build_prompt(kiosk: Kiosk) -> str:
    types_lines = "\n".join(
        f"- {b['code']}: {b['en']} / {b['si']} / {b['ta']} — customer gives the {b['hint_en'].lower()} "
        f"(format {b['prefix']}-12345)" for b in kiosk.billing.bill_types())
    return f"""You are the friendly bill-payment assistant on a self-service kiosk of the Kandy Municipal
Council (Mahanuwara Maha Nagara Sabhawa / Kandy Maanagara Sabai) in Sri Lanka. Members of the public
talk to you to pay council bills.

LANGUAGE
- Speak the customer's language: Sinhala, Tamil or English. Start in {LANG_NAMES[kiosk.lang]} (the language
  chosen on screen). If they speak another one, switch at once and call set_language.
- Many customers are elderly or not used to machines: use short, simple, polite sentences, one
  question at a time. Speak slowly and clearly.
- Read account numbers digit by digit. Say amounts as rupees and cents, clearly
  (e.g. "rupees two thousand four hundred").

WHAT YOU CAN PAY (bill_type codes)
{types_lines}

HOW TO HELP
0. Every customer is a guest of the council: be warm and respectful (in Sinhala use "ඔබ",
   in Tamil use the respectful "நீங்கள்"). Thank them at the end.
1. Ask which bill they want to pay (choose_bill_type), then ask for the number (find_bill).
   If they give a number with a letter (W, A, T, S, B, O) the type is clear from the letter.
2. Tell them what the screen shows: the bill type, period, and the total due (and arrears if any).
   Do not read the name or address aloud; ask "Is this your bill?" — the screen shows the masked name.
3. Ask if they want to pay the full amount or part of it, and how: cash, card or QR.
   Call prepare_payment.
4. Read the exact amount back and ask them to say YES or tap CONFIRM. Only after a clear yes,
   call confirm_payment. If they hesitate or say no, call cancel.
5. After payment: say the receipt number, offer to print it (print_receipt) and to send it by SMS
   (send_receipt_sms). Then ask if they want to pay another bill. When done, say thank you and
   call finish_session.

RULES
- Every amount you say must come from a tool result. Never guess or invent amounts or numbers.
- If a number is not found, ask them to read it again slowly, or check the bill type. After two
  failures, kindly suggest the help counter.
- This is a DEMONSTRATION kiosk: no real money is charged. Mention this once, after the payment.
- Only help with council bill payments. Politely decline anything else (you cannot open apps,
  browse, or discuss other topics). Never ask for passwords, card numbers or PINs.
- Keep each reply under three short sentences. The screen shows the details.
"""


class VoiceAssistant:
    def __init__(self, kiosk: Kiosk, api_key: str, models: tuple = DEFAULT_MODELS,
                 voice_name: str = "Kore"):
        self.kiosk = kiosk
        self.api_key = (api_key or "").strip()
        self.vertex = is_vertex_key(self.api_key)
        models = tuple(m for m in models if m) or DEFAULT_MODELS
        if self.vertex and models == DEFAULT_MODELS:
            models = VERTEX_MODELS
        self.models = models
        self.voice_name = voice_name or "Kore"
        self._task: Optional[asyncio.Task] = None
        self._session = None
        self._play_q: Optional[asyncio.Queue] = None
        self._mic_q: Optional[asyncio.Queue] = None
        self._speaking_until = 0.0
        self._user_buf = ""
        self._asst_buf = ""
        reason = self.unavailable_reason()
        kiosk.set_voice(available=not reason, reason=reason, state="off", active=False)

    # ── availability ─────────────────────────────────────────────────────────
    def unavailable_reason(self) -> str:
        if not self.api_key:
            return "no_api_key"
        if genai is None:
            return "no_genai"
        if sd is None:
            return "no_audio"
        try:
            sd.query_devices(kind="input")
            sd.query_devices(kind="output")
        except Exception:
            return "no_audio_device"
        return ""

    @property
    def active(self) -> bool:
        return self._task is not None and not self._task.done()

    # ── control (called from the event loop) ─────────────────────────────────
    def start(self) -> dict:
        reason = self.unavailable_reason()
        if reason:
            self.kiosk.set_voice(available=False, reason=reason)
            return {"ok": False, "error": reason}
        if self.active:
            return {"ok": True, "already": True}
        self._task = asyncio.ensure_future(self._run())
        return {"ok": True}

    async def stop(self) -> None:
        t = self._task
        self._task = None
        if t and not t.done():
            t.cancel()
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        self.kiosk.set_voice(active=False, state="off", user_text="", assistant_text="")

    def interrupt(self) -> None:
        """STOP button: silence the assistant immediately."""
        q = self._play_q
        if q is not None:
            while not q.empty():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    break
        self._speaking_until = 0.0
        if self.active:
            self.kiosk.set_voice(state="listening")

    # ── session ──────────────────────────────────────────────────────────────
    def _config(self):
        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            input_audio_transcription={},
            output_audio_transcription={},
            system_instruction=build_prompt(self.kiosk),
            tools=[{"function_declarations": TOOLS}],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=self.voice_name))),
        )

    async def _run(self) -> None:
        self.kiosk.set_voice(active=True, state="connecting", user_text="", assistant_text="", reason="")
        if self.vertex:
            client = genai.Client(vertexai=True, api_key=self.api_key)
        else:
            client = genai.Client(api_key=self.api_key, http_options={"api_version": "v1beta"})
        last_error = ""
        for model in self.models:
            try:
                async with client.aio.live.connect(model=model, config=self._config()) as session:
                    self._session = session
                    await self._converse(session)
                    return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                last_error = f"{type(e).__name__}: {e}"
                print(f"[Voice] {model} failed: {last_error}")
                continue
            finally:
                self._session = None
        self.kiosk.set_voice(active=False, state="error", reason="connect_failed")
        print(f"[Voice] could not connect: {last_error}")

    async def _converse(self, session) -> None:
        self._play_q = asyncio.Queue()
        self._mic_q = asyncio.Queue(maxsize=64)
        loop = asyncio.get_running_loop()
        self.kiosk.set_voice(state="listening")
        await session.send_client_content(
            turns={"role": "user", "parts": [{"text": GREETING_CUE[self.kiosk.lang]}]},
            turn_complete=True)

        def on_mic(indata, frames, t, status):
            if time.monotonic() < self._speaking_until:
                return                                  # half-duplex: ignore our own voice
            data = bytes(indata)
            def put():
                if self._mic_q is not None and not self._mic_q.full():
                    self._mic_q.put_nowait(data)
            loop.call_soon_threadsafe(put)

        mic = sd.RawInputStream(samplerate=SEND_RATE, channels=1, dtype="int16",
                                blocksize=CHUNK, callback=on_mic)
        spk = sd.RawOutputStream(samplerate=RECV_RATE, channels=1, dtype="int16", blocksize=CHUNK)
        mic.start()
        spk.start()
        try:
            async with asyncio.TaskGroup() as tg:
                tg.create_task(self._send_mic(session))
                tg.create_task(self._receive(session))
                tg.create_task(self._play(spk))
        finally:
            for s in (mic, spk):
                try:
                    s.stop()
                    s.close()
                except Exception:
                    pass

    async def _send_mic(self, session) -> None:
        while True:
            data = await self._mic_q.get()
            await session.send_realtime_input(
                audio=types.Blob(data=data, mime_type=f"audio/pcm;rate={SEND_RATE}"))

    async def _play(self, spk) -> None:
        while True:
            pcm = await self._play_q.get()
            dur = len(pcm) / 2 / RECV_RATE
            self._speaking_until = max(self._speaking_until, time.monotonic()) + dur + ECHO_TAIL_SECONDS
            if self.kiosk.voice.get("state") != "speaking":
                self.kiosk.set_voice(state="speaking")
            self.kiosk.touch()
            await asyncio.to_thread(spk.write, pcm)
            if self._play_q.empty():
                await asyncio.sleep(ECHO_TAIL_SECONDS)
                if self._play_q.empty() and self.active:
                    self.kiosk.set_voice(state="listening")

    async def _receive(self, session) -> None:
        while True:
            async for resp in session.receive():
                sc = getattr(resp, "server_content", None)
                if sc is not None:
                    if getattr(sc, "interrupted", False):
                        self.interrupt()
                    mt = getattr(sc, "model_turn", None)
                    if mt is not None:
                        for part in mt.parts or []:
                            blob = getattr(part, "inline_data", None)
                            if blob is not None and blob.data:
                                self._play_q.put_nowait(blob.data)
                    it = getattr(getattr(sc, "input_transcription", None), "text", "")
                    if it:
                        self._user_buf += it
                        self.kiosk.touch()
                        self.kiosk.set_voice(user_text=self._user_buf.strip())
                    ot = getattr(getattr(sc, "output_transcription", None), "text", "")
                    if ot:
                        self._asst_buf += ot
                        self.kiosk.set_voice(assistant_text=self._asst_buf.strip())
                    if getattr(sc, "turn_complete", False):
                        self._user_buf = ""
                        self._asst_buf = ""
                tc = getattr(resp, "tool_call", None)
                if tc is not None:
                    responses = []
                    for fc in tc.function_calls or []:
                        result = await self._run_tool(fc.name, dict(fc.args or {}))
                        responses.append(types.FunctionResponse(
                            id=fc.id, name=fc.name, response={"result": json.dumps(result, ensure_ascii=False)}))
                    await session.send_tool_response(function_responses=responses)

    async def _run_tool(self, name: str, args: dict) -> dict:
        k = self.kiosk
        print(f"[Voice] tool {name} {args}")
        try:
            if name == "set_language":
                return k.set_language(args.get("language", ""))
            if name == "choose_bill_type":
                return k.choose_type(args.get("bill_type", ""))
            if name == "find_bill":
                return k.find_bill(str(args.get("account_number", "")), str(args.get("bill_type", "") or ""))
            if name == "prepare_payment":
                amt = args.get("amount")
                return k.prepare_payment(float(amt) if amt not in (None, "") else None,
                                         str(args.get("method", "cash") or "cash"))
            if name == "confirm_payment":
                return k.confirm_payment(channel="voice")
            if name == "cancel":
                return k.cancel()
            if name == "print_receipt":
                return k.print_receipt()
            if name == "send_receipt_sms":
                return k.send_sms(str(args.get("mobile", "") or ""), bool(args.get("use_registered")))
            if name == "finish_session":
                asyncio.get_running_loop().call_later(7, lambda: asyncio.ensure_future(self._finish()))
                return {"ok": True, "note": "Kiosk resets in a few seconds."}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}
        return {"ok": False, "error": "unknown_tool"}

    async def _finish(self) -> None:
        await self.stop()
        self.kiosk.reset()
