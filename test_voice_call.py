"""
Free Twilio Voice trial test — no phone number purchase required.

Speaks a ~1 minute machine-learning lesson via /voice/twilio-say?preset=machine_learning.

Keep python main.py running (ngrok required for custom speech).
From is omitted — Twilio assigns the trial number automatically.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

SID = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
TO = os.getenv("EMERGENCY_CONTACT_NUMBER", "").strip()


def e164(n: str) -> str:
    n = n.strip()
    return n if n.startswith("+") else "+" + "".join(c for c in n if c.isdigit())


def public_base() -> str | None:
    try:
        r = requests.get("http://127.0.0.1:4040/api/tunnels", timeout=2)
        for t in r.json().get("tunnels") or []:
            u = t.get("public_url") or ""
            if u.startswith("https://"):
                return u.rstrip("/")
    except Exception:
        return None
    return None


def main() -> int:
    if not SID or not TOKEN:
        print("Set TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN in .env")
        return 1
    if not TO:
        print("Set EMERGENCY_CONTACT_NUMBER (must be Verified Caller ID on this account)")
        return 1

    to_e164 = e164(TO)
    base = public_base()
    if not base:
        print(
            "ngrok not detected. Start python main.py first so the ~1 min "
            "machine-learning speech can be served from /voice/twilio-say."
        )
        return 1

    # Preset keeps the long script server-side (avoids URL length limits)
    url = f"{base}/voice/twilio-say?preset=machine_learning"

    print("---- SwasthMitra FREE Voice trial ----")
    print("Topic: Machine Learning (~1 minute)")
    print(f"TO:   {to_e164}")
    print("FROM: (omitted — Twilio assigns trial number)")
    print(f"Url:  {url}")
    print("(Keep python main.py running)")

    api = f"https://api.twilio.com/2010-04-01/Accounts/{SID}/Calls.json"
    resp = requests.post(
        api,
        data={"To": to_e164, "Url": url},
        auth=(SID, TOKEN),
        timeout=30,
    )
    print(f"HTTP {resp.status_code}")
    body = resp.json() if resp.content else {}
    print(json.dumps(body, indent=2))

    if resp.status_code >= 400:
        print(
            "\nCommon fixes:\n"
            "- TO must be Verified Caller ID on THIS account\n"
            "- Trial: calls only within your signup country\n"
            "- Keep main.py + ngrok running\n"
            "- Do not send From or Twiml on trial Create Call"
        )
        return 1

    print("\nPhone should ring and play a ~1 minute machine-learning lesson.")
    if body.get("from"):
        print(f"Assigned FROM: {body.get('from')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
