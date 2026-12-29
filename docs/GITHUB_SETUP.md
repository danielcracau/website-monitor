# GitHub setup for the IT:U Outreach Division

Goal: a GitHub **organization** (not a personal account) that the Outreach Division runs now
and that the university can take over later without anything breaking.

## 1. Create the organization (web only, ~5 min)
1. Log in to github.com with your account, which should have 2FA enabled →
   <https://github.com/account/organizations/new?plan=free> → **Free** plan.
2. Organization name: e.g. `itu-outreach` (becomes `github.com/itu-outreach`; check that it's free).
3. Contact email: use a **shared/role mailbox** of the division (e.g. an outreach@ address),
   not a personal one. It's the account's recovery and billing contact, and it survives staff changes.
4. "This organization belongs to": **A business or institution** →
   name `IT:U Interdisciplinary Transformation University Austria`.
   This puts the organization under GitHub's Corporate Terms with the university as the legal
   owner, which is exactly what makes a later handover straightforward.

## 2. Secure it (Settings of the organization)
- **Authentication security** → *Require two-factor authentication* for everyone.
- **People**: add **at least one second Owner** (a colleague in Outreach or IT). One owner who
  leaves = locked organization.
- **Member privileges** → base permission *Read*; switch off "members can create public repositories"
  if you want control over what gets published.
- **Teams**: create `outreach-web` (Maintain on website-related repositories). Give access through
  teams, not individuals, so handovers are one change instead of many.
- Optional, best done together with university IT: **Verified domains** → `it-u.at`
  (one DNS TXT record). Shows the verified badge and restricts notification emails to it-u.at addresses.

## 3. Create the repository `website-monitor`
- Owner: the organization. Visibility: **Public** (see "Costs" below), no README (we push one).
- Secrets and variables → Actions (at **repository level**, not organization level, so they
  move with the repository on a transfer):
  - Secret `NTFY_TOPIC` (or `WEBHOOK_URL` / SMTP secrets), later `WP_USER`, `WP_APP_PASSWORD`
  - Variable `FIX_MODE` = `none` (later `rest`)
- Settings → Branches: protect `main` (require pull request), optional.

### Costs and why public
The monitor runs every 5 minutes, about 8,600 runs a month. GitHub bills each run as at least
1 minute, so a **private** repository on the Free plan (2,000 min/month) would run out after about a week.
**Public repositories get unlimited free Actions minutes.** The code contains no secrets.
Passwords sit in encrypted GitHub secrets, which are never visible, even in a public repository,
and the site URL is public anyway.
If it has to be private: run the monitor every 15 minutes (`*/15`), use a cron server instead
(README, Option B), or ask whether the university has a GitHub Enterprise/Education plan.

## 4. Handover to the university later
Two ways, both keep history, issues and Actions:
- **Hand over the whole organization:** add the university's IT people as Owners, then remove
  yourself. Nothing moves, URLs stay the same. Simplest.
- **Move repositories into a central university organization:** repository *Settings → Danger
  Zone → Transfer*. GitHub redirects old URLs and git remotes automatically. Afterwards check
  that the secrets and variables are present, and re-enable the scheduled workflow (*Actions → Enable*).

Keep that handover cheap from day one:
- shared mailbox as the contact, ≥2 owners, access via teams;
- all credentials as repository secrets, documented by name in the README (never the values);
- the WordPress bot user `permalink-bot` belongs to the site, not to a person.
