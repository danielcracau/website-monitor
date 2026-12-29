# it-u.at monitor & permalink auto-fix

Two stages:

| Stage | What | Status |
|---|---|---|
| **1. Monitor** | Every 5 minutes: check that it-u.at is up and that sub-pages don't return 404. Notify you on failure. | works without touching WordPress |
| **2. Auto-fix** | On permalink 404s: re-save the permalink settings automatically, re-check, then tell you it was fixed. | needs a small WordPress plugin + a bot account |

```
 every 5 min ──► check_site.py ──► homepage + 3–6 sub-pages
                     │
        ┌────────────┼──────────────────────────┐
        OK         PERMALINK (home OK, subs 404)   DOWN (home 5xx/timeout)
        │            │                             │
   (recovery msg)   FIX_MODE=rest? ──yes──► POST flush endpoint ──► re-check ──► "auto-fixed" msg
                     │ no / fix failed                                   │ still broken
                     └──────────────► alert: "please re-save permalinks" ◄┘
                                                                   alert: "site down"
```

Why check sub-pages: when permalinks break, the homepage usually still works and only
pretty URLs like `/studium/` return 404. A plain uptime check on `/` won't catch it.

---

## Stage 1: the monitor

### Option A: GitHub Actions (no server needed, recommended to start)
1. Push this folder to a **public** GitHub repo in the organization (public = unlimited free Actions minutes; see docs/GITHUB_SETUP.md).
2. Repo → Settings → Secrets and variables → Actions:
   - **Variable** `CHECK_PATHS` = 3–6 important, stable sub-pages, e.g. `/studium/,/forschung/,/kontakt/`
   - **Secret** for at least one notification channel:
     - `NTFY_TOPIC`: easiest. Install the *ntfy* app on your phone, subscribe to a long random topic name, and put the same name here. That gives you push notifications.
     - or `WEBHOOK_URL` (Teams/Slack incoming webhook)
     - or `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `ALERT_EMAIL`
3. Actions tab → "it-u.at monitor" → **Run workflow** to test.

Caveats: GitHub's 5-minute schedule is best-effort, and runs are often 5–15 min late. Scheduled
workflows are paused after 60 days without commits; GitHub emails you, and one click re-enables them.

### Option B: cron on any Linux server (exact timing)
```bash
sudo mkdir -p /opt/itu-monitor /var/lib/itu-monitor && sudo cp -r monitor .env.example /opt/itu-monitor/
```
```bash
sudo cp /opt/itu-monitor/.env.example /opt/itu-monitor/.env   # then edit it
```
crontab line:
```
*/5 * * * * set -a; . /opt/itu-monitor/.env; set +a; python3 /opt/itu-monitor/monitor/check_site.py >> /var/log/itu-monitor.log 2>&1
```

Ideally the monitor runs **outside** the web server, so it can also report "site down".

### Behaviour
- Before alerting, the monitor re-checks after 20 s, so a one-off blip doesn't trigger anything.
- Cache-busting query parameters stop a page cache or CDN from hiding the 404.
- Each failure produces one alert, repeated every 60 min while it lasts (`REALERT_MINUTES`), plus a "recovered" message.
- `AUTO_DISCOVER=3` also checks the newest pages, found through `?rest_route=` (which keeps working while permalinks are broken).

---

## Stage 2: the auto-fix

What "Save Changes" on *Settings → Permalinks* actually does is call
`flush_rewrite_rules(true)`, which rebuilds the rewrite rules and rewrites `.htaccess`.
We expose exactly that, nothing more, through one authenticated endpoint.
No browser automation and no admin password stored anywhere.

### Setup (once, ~10 min, needs WordPress admin + FTP/SFTP or file manager access)
1. Upload `wordpress/itu-permalink-flush.php` to `wp-content/mu-plugins/` (create the folder
   if needed). Must-use plugins load automatically and can't be deactivated by accident.
2. In wp-admin → Users → Add New: user `permalink-bot`, role **Permalink Maintainer**
   (created by the plugin; it can do *nothing* except flush permalinks).
3. Edit that user → *Application Passwords* → name "monitor" → **Add**. Copy the password.
4. Add GitHub secrets `WP_USER=permalink-bot`, `WP_APP_PASSWORD=<that password>`, and the
   variable `FIX_MODE=rest`. (For cron, put them in `.env`.)
5. Test manually:
   ```bash
   curl -X POST -u 'permalink-bot:xxxx xxxx xxxx xxxx xxxx xxxx' 'https://it-u.at/?rest_route=/itu-maint/v1/flush-permalinks'
   ```
   Expected: `{"flushed":true,...}`.

If the call returns 401 even though the password is right: some security plugins (Wordfence,
iThemes, …) or hosts block Application Passwords or Basic-Auth headers. Allow them there.

### Fallback without a plugin: `FIX_MODE=browser`
`monitor/fix_via_browser.py` logs into wp-admin with Playwright and clicks *Save Changes*,
exactly like you do. It needs a real password with admin rights and breaks with 2FA or CAPTCHA,
so use it only if the plugin route isn't possible.

### Alternative with SSH access: WP-CLI
If the server has SSH and WP-CLI, `wp rewrite flush --hard` does the same thing.
The monitor could run it over SSH instead of calling the endpoint.

---

## Live check of it-u.at (2026-12-28)

All checks passed (HTTP 200, about 0.8–1.2 s per page). What the site runs, and what it means here:

| Finding | Consequence |
|---|---|
| `/` redirects to `/en/`, and `/de/` also redirects to `/en/` | The homepage is followed through the redirect. `/de/` isn't used as a check page because it's only a redirect. |
| **WPML** (multilingual, `/en/` and `/de/` URL prefixes) | WPML adds its own rewrite rules for the language prefixes. It's a prime suspect for the daily breakage (see root cause below). |
| **Wordfence Login Security with 2FA + reCAPTCHA** on `wp-login.php` | `FIX_MODE=browser` **won't work**, so use the REST plugin route. Wordfence has a setting to turn off Application Passwords; check that it's off (*Wordfence → Login Security → Settings*). |
| **Code Snippets** plugin installed | You don't need FTP. Add the fix through wp-admin as a snippet (see below). |
| Pages are not cached (nginx, PHP 8.2, Plesk) | A 404 shows up immediately; no CDN hides it. |
| `?rest_route=` works | Page discovery and the fix endpoint stay reachable while permalinks are broken. |

Default check pages (already set in the workflow and `.env.example`):
`/en/podcast/, /en/innovationlab/, /en/research/research-ethics-committee-rec/` (nested page),
`/de/trust-ai4schools/` (German), `/en/news/`, plus the newest pages, found automatically.

### Installing the fix via Code Snippets (no file upload)
wp-admin → *Snippets → Add New* → title "ITU permalink flush endpoint" → paste the content of
`wordpress/code-snippet-version.txt` → *Run everywhere* → **Save Changes and Activate**.
Then continue with steps 2–5 of Stage 2 (bot user, Application Password, secrets, curl test).
(A must-use plugin is a bit more robust, because nobody can deactivate it from the admin area.
Both work.)

---

## Worth fixing the root cause
Losing the permalinks about once a day almost always has a cause you can find:
- a plugin/theme calling `flush_rewrite_rules()` on every request, or at the wrong time;
- `.htaccess` being overwritten (by a deploy, a backup restore or a security/cache plugin);
- **WPML** (installed on it-u.at) clearing or rebuilding its language rules, e.g. after a WPML/String Translation
  update, a translation-sync job or saving WPML settings;
- a snippet in **Code Snippets** (installed) that calls `flush_rewrite_rules()`;
- object-cache issues that make the `rewrite_rules` option disappear.

The plugin logs every flush in the `itu_flush_log` option. Compare those timestamps with plugin
updates, cron jobs and backups to narrow it down.
