"""
Run by SETUP.bat: asks for the Gemini API key (voice assistant) and the admin
PIN, and writes config.json. Press Enter to keep the current value; leave the
key empty to run the kiosk touch-only.
"""

from __future__ import annotations

import getpass
import json
import secrets
import sys

from .server import CONFIG_PATH, DEFAULT_CONFIG, load_preset


def main() -> None:
    cfg = dict(DEFAULT_CONFIG)
    try:
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    except Exception:
        cfg["admin_pin"] = f"{secrets.randbelow(9000) + 1000}"
    if not cfg.get("gemini_api_key"):
        cfg["gemini_api_key"] = load_preset().get("gemini_api_key", "")

    if "--auto" in sys.argv and cfg.get("gemini_api_key"):
        # One-click install: the key came with the installer, so ask nothing.
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        print(f"[OK] Voice assistant key included. Admin PIN: {cfg['admin_pin']}  "
              "(change it later by running: .venv\\Scripts\\python -m kiosk.setup_config)")
        return

    print("Voice assistant: a Google API key is already included in this installer.")
    print("Press Enter to use it, or paste a different Gemini (AIza...) or Vertex AI (AQ....) key.")
    print("The key is hidden while you type/paste.")
    have = "(included - press Enter)" if cfg.get("gemini_api_key") else "(none - Enter = touch only)"
    key = getpass.getpass(f"Gemini API key {have}: ").strip()
    if key:
        cfg["gemini_api_key"] = key

    pin = input(f"Admin PIN [{cfg['admin_pin']}]: ").strip()
    if pin:
        if pin.isdigit() and 4 <= len(pin) <= 8:
            cfg["admin_pin"] = pin
        else:
            print("PIN must be 4-8 digits - keeping the old one.")

    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    print(f"[OK] Settings saved. Admin PIN: {cfg['admin_pin']}  "
          f"Voice: {'on' if cfg.get('gemini_api_key') else 'off (touch only)'}")


if __name__ == "__main__":
    main()
