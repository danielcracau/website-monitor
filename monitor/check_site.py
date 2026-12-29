#!/usr/bin/env python3
"""
it-u.at uptime + permalink monitor.

Run every 5 minutes (GitHub Actions, cron, systemd timer, ...). Standard library only.

What it does on each run:
  1. Checks the homepage and a set of "deep" URLs (pretty permalinks). A broken
     permalink setup usually leaves the homepage working but makes every
     sub-page return 404, so checking only "/" would miss the problem.
  2. Optionally auto-discovers current page/post URLs through the REST API using
     the ?rest_route= form, which keeps working even when permalinks are broken.
  3. Classifies the result:
        OK        -> everything returns 2xx/3xx
        PERMALINK -> homepage OK, but sub-pages return 404
        DOWN      -> homepage unreachable / 5xx / timeout
  4. PERMALINK: if a fixer is configured, triggers it, re-checks, and reports.
     Otherwise (or if the fix did not help) it notifies you so you can do it by hand.
     DOWN: notifies you (a permalink flush will not help here).

Configuration is via environment variables (see README.md / .env.example).
Exit code: 0 = OK or fixed, 1 = problem still present (makes failures visible in CI).
"""
from __future__ import annotations

import base64
import json
import os
import smtplib
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage

# --------------------------------------------------------------------------- config
SITE = os.environ.get("SITE_URL", "https://it-u.at").rstrip("/")
# Comma-separated paths or full URLs that must NOT 404 (pick stable, important pages).
CHECK_PATHS = [p.strip() for p in os.environ.get("CHECK_PATHS", "").split(",") if p.strip()]
AUTO_DISCOVER = int(os.environ.get("AUTO_DISCOVER", "3"))  # how many URLs to discover via REST (0 = off)
TIMEOUT = float(os.environ.get("TIMEOUT", "20"))
RETRY_DELAY = float(os.environ.get("RETRY_DELAY", "20"))   # re-check once before declaring a failure
USER_AGENT = os.environ.get("USER_AGENT", "itu-site-monitor/1.0")

# Fixer (step 2). FIX_MODE: "none" | "rest" | "browser"
FIX_MODE = os.environ.get("FIX_MODE", "none").lower()
WP_USER = os.environ.get("WP_USER", "")
WP_APP_PASSWORD = os.environ.get("WP_APP_PASSWORD", "")      # for FIX_MODE=rest
WP_PASSWORD = os.environ.get("WP_PASSWORD", "")              # for FIX_MODE=browser

# Optional state file to avoid repeating the same alert every 5 minutes.
STATE_FILE = os.environ.get("STATE_FILE", "")
REALERT_MINUTES = int(os.environ.get("REALERT_MINUTES", "60"))


# --------------------------------------------------------------------------- http
def fetch(url: str, method: str = "GET", headers: dict | None = None, data: bytes | None = None):
    """Return (status_code, body_text). status 0 = network error/timeout."""
    req = urllib.request.Request(url, method=method, data=data)
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Cache-Control", "no-cache")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, r.read(200_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read(20_000).decode("utf-8", "replace")
        except Exception:
            body = ""
        return e.code, body
    except Exception as e:  # DNS, TLS, timeout, connection refused ...
        return 0, f"{type(e).__name__}: {e}"


def bust(url: str) -> str:
    """Add a cache-busting query param so a CDN/page cache can't hide a 404 or mask a fix."""
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}_mon={int(time.time())}"


def discover_urls(n: int) -> list[str]:
    """Get current page/post permalinks via ?rest_route= (works with broken permalinks)."""
    urls: list[str] = []
    for kind in ("pages", "posts"):
        if len(urls) >= n:
            break
        q = urllib.parse.urlencode({"rest_route": f"/wp/v2/{kind}", "per_page": n, "_fields": "link"})
        status, body = fetch(f"{SITE}/?{q}")
        if status != 200:
            continue
        try:
            for item in json.loads(body):
                link = item.get("link", "")
                if link and "?" not in link and link.rstrip("/") != SITE:  # only pretty permalinks
                    urls.append(link)
        except Exception:
            pass
    return urls[:n]


def target_urls() -> list[str]:
    urls = []
    for p in CHECK_PATHS:
        urls.append(p if p.startswith("http") else f"{SITE}/{p.lstrip('/')}")
    if AUTO_DISCOVER:
        urls += [u for u in discover_urls(AUTO_DISCOVER) if u not in urls]
    return urls


# --------------------------------------------------------------------------- check
def check_once(urls: list[str]) -> dict:
    home_status, _ = fetch(bust(SITE + "/"))
    results = {u: fetch(bust(u))[0] for u in urls}
    not_found = [u for u, s in results.items() if s == 404]
    other_bad = [u for u, s in results.items() if s == 0 or s >= 500]

    if home_status == 0 or home_status >= 500:
        state = "DOWN"
    elif not_found:
        state = "PERMALINK"
    elif other_bad:
        state = "DEGRADED"
    else:
        state = "OK"
    return {"state": state, "home": home_status, "results": results, "not_found": not_found}


def check(urls: list[str]) -> dict:
    r = check_once(urls)
    if r["state"] != "OK" and RETRY_DELAY > 0:
        time.sleep(RETRY_DELAY)          # filter out one-off blips
        r = check_once(urls)
    return r


def describe(r: dict) -> str:
    lines = [f"State: {r['state']}", f"Homepage {SITE}/ -> {r['home'] or 'no response'}"]
    for u, s in r["results"].items():
        lines.append(f"  {s or 'ERR'}  {u}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- fix
def fix_rest() -> tuple[bool, str]:
    """Call the mu-plugin endpoint (wordpress/itu-permalink-flush.php) with an Application Password."""
    if not (WP_USER and WP_APP_PASSWORD):
        return False, "WP_USER / WP_APP_PASSWORD not set"
    token = base64.b64encode(f"{WP_USER}:{WP_APP_PASSWORD}".encode()).decode()
    # ?rest_route= instead of /wp-json/ because /wp-json/ itself needs working rewrites.
    url = f"{SITE}/?rest_route=/itu-maint/v1/flush-permalinks"
    status, body = fetch(url, method="POST", data=b"{}",
                         headers={"Authorization": f"Basic {token}", "Content-Type": "application/json"})
    return status == 200, f"HTTP {status}: {body[:300]}"


def fix_browser() -> tuple[bool, str]:
    """Log into wp-admin and press 'Save Changes' on Settings -> Permalinks (needs Playwright)."""
    try:
        from fix_via_browser import save_permalinks  # same folder
    except ImportError as e:
        return False, f"Playwright fixer unavailable: {e}"
    return save_permalinks(SITE, WP_USER, WP_PASSWORD)


def run_fix() -> tuple[bool, str]:
    if FIX_MODE == "rest":
        return fix_rest()
    if FIX_MODE == "browser":
        return fix_browser()
    return False, "auto-fix disabled (FIX_MODE=none)"


# --------------------------------------------------------------------------- notify
def notify(subject: str, body: str) -> None:
    print(f"\n=== NOTIFY: {subject}\n{body}\n")
    sent = False

    # 1) ntfy (push notification to phone; free app, no account needed)
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if topic:
        server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
        # JSON publishing: HTTP headers can't carry emojis, a JSON body can.
        payload = json.dumps({"topic": topic, "title": subject, "message": body,
                              "priority": 4, "tags": ["warning"]}).encode()
        s, resp = fetch(server, method="POST", data=payload, headers={"Content-Type": "application/json"})
        if 200 <= s < 300:
            sent = True
        else:
            print(f"ntfy failed: HTTP {s} {resp[:200]}", file=sys.stderr)

    # 2) Generic webhook (Teams / Slack / Mattermost / Discord incoming webhook)
    hook = os.environ.get("WEBHOOK_URL")
    if hook:
        payload = json.dumps({"text": f"**{subject}**\n\n{body}"}).encode()
        s, _ = fetch(hook, method="POST", data=payload, headers={"Content-Type": "application/json"})
        sent |= 200 <= s < 300

    # 3) E-mail via SMTP
    if os.environ.get("SMTP_HOST") and os.environ.get("ALERT_EMAIL"):
        try:
            msg = EmailMessage()
            msg["Subject"], msg["To"] = subject, os.environ["ALERT_EMAIL"]
            msg["From"] = os.environ.get("SMTP_FROM", os.environ.get("SMTP_USER", "monitor@localhost"))
            msg.set_content(body)
            port = int(os.environ.get("SMTP_PORT", "587"))
            with smtplib.SMTP(os.environ["SMTP_HOST"], port, timeout=30) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                if os.environ.get("SMTP_USER"):
                    smtp.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
                smtp.send_message(msg)
            sent = True
        except Exception as e:
            print(f"SMTP failed: {e}", file=sys.stderr)

    if not sent:
        print("WARNING: no notification channel delivered the alert", file=sys.stderr)


# --------------------------------------------------------------------------- state (dedupe)
def load_state() -> dict:
    if STATE_FILE and os.path.exists(STATE_FILE):
        try:
            return json.load(open(STATE_FILE))
        except Exception:
            pass
    return {}


def save_state(st: dict) -> None:
    if STATE_FILE:
        json.dump(st, open(STATE_FILE, "w"))


def should_alert(st: dict, state: str) -> bool:
    if st.get("state") != state:
        return True
    return time.time() - st.get("alerted_at", 0) > REALERT_MINUTES * 60


# --------------------------------------------------------------------------- main
def main() -> int:
    urls = target_urls()
    if not urls:
        print("WARNING: no deep URLs to check - set CHECK_PATHS, otherwise permalink 404s go unnoticed.")
    r = check(urls)
    print(describe(r))
    st = load_state()

    if r["state"] == "OK":
        if st.get("state") not in (None, "OK"):
            notify("✅ it-u.at recovered", describe(r))
        save_state({"state": "OK"})
        return 0

    if r["state"] == "PERMALINK":
        ok, info = run_fix()
        if FIX_MODE != "none":
            time.sleep(5)
            after = check_once(urls)
            if after["state"] == "OK":
                notify("🔧 it-u.at permalinks auto-fixed",
                       f"Detected 404s, flushed permalinks, site OK again.\n\nBefore:\n{describe(r)}\n\nFix: {info}")
                save_state({"state": "OK"})
                return 0
            r = after
        if should_alert(st, r["state"]):
            notify("❌ it-u.at: 404 on sub-pages (permalinks) – please re-save permalinks",
                   f"{describe(r)}\n\nAuto-fix: {'ok' if ok else 'not done'} – {info}\n\n"
                   f"Manual fix: {SITE}/wp-admin/options-permalink.php -> 'Save Changes'")
            st = {"state": r["state"], "alerted_at": time.time()}
        save_state(st)
        return 1

    # DOWN / DEGRADED: no automatic action, just tell a human
    if should_alert(st, r["state"]):
        notify(f"🚨 it-u.at {r['state']}", describe(r))
        st = {"state": r["state"], "alerted_at": time.time()}
    save_state(st)
    return 1


if __name__ == "__main__":
    sys.exit(main())
