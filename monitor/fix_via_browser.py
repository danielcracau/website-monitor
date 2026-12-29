#!/usr/bin/env python3
"""
Fallback fixer: literally does what you do by hand.
Logs into wp-admin, opens Settings -> Permalinks and clicks "Save Changes".

Use this only if you cannot install the mu-plugin (FIX_MODE=rest is more robust:
no HTML scraping, works with 2FA/CAPTCHA login plugins, least-privilege account).
Will NOT work if the login page has 2FA or a CAPTCHA for this user.

  pip install playwright && playwright install chromium
  WP_USER=... WP_PASSWORD=... python fix_via_browser.py
"""
from __future__ import annotations

import os
import sys


def save_permalinks(site: str, user: str, password: str) -> tuple[bool, str]:
    from playwright.sync_api import sync_playwright

    if not (user and password):
        return False, "WP_USER / WP_PASSWORD not set"
    site = site.rstrip("/")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        try:
            # wp-login.php is a real file, so it works even when rewrites are broken.
            page.goto(f"{site}/wp-login.php", timeout=60_000)
            page.fill("#user_login", user)
            page.fill("#user_pass", password)
            page.click("#wp-submit")
            page.wait_for_load_state("networkidle")
            if "wp-login.php" in page.url:
                return False, "login failed (wrong credentials, 2FA or CAPTCHA?)"

            page.goto(f"{site}/wp-admin/options-permalink.php", timeout=60_000)
            page.click("#submit")  # the "Save Changes" button
            page.wait_for_load_state("networkidle")
            if page.locator("#setting-error-settings_updated, .notice-success, .updated").count():
                return True, "permalink settings saved via wp-admin"
            return False, "clicked Save Changes but saw no success notice"
        except Exception as e:
            return False, f"browser fix failed: {e}"
        finally:
            browser.close()


if __name__ == "__main__":
    ok, info = save_permalinks(os.environ.get("SITE_URL", "https://it-u.at"),
                               os.environ.get("WP_USER", ""), os.environ.get("WP_PASSWORD", ""))
    print(info)
    sys.exit(0 if ok else 1)
