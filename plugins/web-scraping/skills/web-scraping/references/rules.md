# Rules

These hold for every site and every owner. They are what keeps this skill a data collection tool and not an intrusion tool.

## Hard stops

- **Logins you do not own.** Never get past one. An owner may use their own logged-in session for their own data (their saved posts, their orders) with their own account. Report what sits behind any other login.
- **Paywalls and CAPTCHAs.** Report them. Do not solve or bypass.
- **The origin behind the CDN.** Never reach the origin server around the CDN (origin IP, an unlisted origin host).

## Ask the owner first

- A route the site did not publish (suffix tricks, unlinked endpoints, paths disallowed in `robots.txt`).
- Any paid proxy or unblocker. Say the cost per request and set a spend cap per monitor.
- Collecting personal data about people.

## Pace

- One request at a time per site, with random pauses. No concurrency unless the owner asks for it and the site is unprotected.
- From the owner's own IP, never burst at a protected site. A ban on a home IP costs more than a proxy request.
- A route without anti-bot protection was often never sized for crawlers. Go slower there, not faster.

## Honesty

- Report `stuck` with evidence, never "impossible" from a hunch.
- Report what was verified and what was not. Cite attempt ids.
- Read the site's terms and `robots.txt`, note them, and tell the owner when what they asked conflicts with them.
