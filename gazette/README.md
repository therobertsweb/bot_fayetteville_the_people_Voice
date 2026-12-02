# NWA Gazette draft bot

This bot prepares English Drafts for Fayetteville The People Voice from recent
Northwest Arkansas Democrat-Gazette **headlines and links**. It creates an
individual, original short article for a prison sentence only when reviewed case
notes are available in `case_notes.json`. All other recent NWA headlines, including
sentencing headlines awaiting review, go into a daily link roundup.
It never publishes or shares the drafts. Another bot may publish them later.

Gazette's `robots.txt` disallows this agent and its `Content-Signal` says
`ai-input=no`. This bot does not fetch article bodies or send them to an AI model.
It uses Google News RSS to discover public headline metadata. Each draft links to
the original report through Google News and attributes the headline to Gazette.
The current three case notes are explicitly attributed to the Gazette; one also
cites an independent KNWA/KFTA report. They do **not** claim to have verified a
court docket, appeal status, or current custody. A title about an arrest, charge, or future sentencing is not
classified as a prison sentence. No case photographs are taken from Gazette.

The bot does not independently research new cases. A new individual sentencing
article requires a reviewed entry keyed by the SHA-256 prefix of the Google News
link in `case_notes.json`; otherwise the item appears only in the roundup. Each
entry needs a title, summary, at least three factual paragraphs, and optional
corroborating source URLs. Do not add claims beyond the reviewed evidence.

The feed is an index, not a complete record of Gazette coverage. It may miss
articles, and Google News links can require an extra click. The bot does not copy
article bodies or bypass a subscription. The site receives a generic cover image.

## Commands

```sh
python3 -m unittest -q
python3 bot.py run --local-only
python3 bot.py list
python3 bot.py site-check
python3 bot.py run
python3 bot.py send-draft KEY
python3 service.py status
python3 service.py install
python3 service.py stop
```

`run --local-only` reserves stories as local drafts; a later `run` or scheduled
cycle sends them. The site's credential is read from `user_password.txt` in
`email|password` format or from `FTPV_EMAIL` and `FTPV_PASSWORD`. Do not commit
the credential file. The service copies code, configuration, credential, and the
initial SQLite ledger into a private Application Support directory because macOS
LaunchAgents may not read Desktop. Future installations preserve the active ledger.
The local `data/service-runtime.json` points manual commands at that active ledger.

The default LaunchAgent checks daily while the Mac is on and the user session is
available. A new item is recorded before a POST to Drafts. If that POST has an
ambiguous response, subsequent cycles inspect the account's existing drafts and
never repeat the POST automatically. `sent` means the API confirmed the article
belongs to the account and remains unpublished after readback.

The source site: https://www.nwaonline.com/robots.txt

Drafts API contract: https://fayettevillethepeoplevoice.com/api/v1/openapi.json
