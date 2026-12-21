# FathomFleet — complete Full-stack app command-line tool example app

**FathomFleet** is a free, open-source command-line tool written in Full-stack app. FathomFleet is a single-file, standard-library-only Python command-line tool for marine draft surveyors working in metric. Every FathomFleet file — code, design, seeded demo data — ships in this repository under the Apache-2.0 license. Self-host it, or [remix FathomFleet on cenius.ai](https://cenius.ai/marketplace/p/fathomfleet?ref=gh&utm_campaign=fathomfleet-webapp) to get a custom build with full rebrand rights.


[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE) ![Stack](https://img.shields.io/badge/Stack-Full--stack%20app-3b82f6) [![Built with cenius.ai](https://img.shields.io/badge/Built%20with-cenius.ai-8b5cf6)](https://cenius.ai)

[![Open in cenius.ai](https://img.shields.io/badge/▶%20Open%20%26%20edit%20in-cenius.ai-8b5cf6?style=for-the-badge)](https://cenius.ai/marketplace/p/fathomfleet?ref=gh&utm_campaign=fathomfleet-webapp)

> **▶ [Open & edit in cenius.ai](https://cenius.ai/marketplace/p/fathomfleet?ref=gh&utm_campaign=fathomfleet-webapp)** — one click to an editable workspace: describe changes in plain English, get an instant preview, one-click deploy and host. Modifications made on the platform come with full rebrand & relicense rights.

_Local clone? See [Quick start](#quick-start) below. cenius.ai is the zero-setup path._

## Demo

![FathomFleet demo — command-line tool built with Full-stack app](.github/media/hero.gif)

▶ **[Watch the full demo video](https://cenius.ai/marketplace/p/fathomfleet?ref=gh&utm_campaign=fathomfleet-webapp)** — the complete walkthrough, playing on the project's cenius.ai page · [MP4 file](.github/media/demo.mp4)

## Screenshots

<img src=".github/media/shot-1.png" width="32%" alt="FathomFleet command-line tool screenshot 1"/> <img src=".github/media/shot-2.png" width="32%" alt="FathomFleet command-line tool screenshot 2"/>

## Features

- Draft survey worksheet for loaded and empty hulls
- Typed tank measurement table import
- Trim correction lookup over tank tables
- Copyable load-line statement
- Session save and reopen
- Metric input validation and safe prompts

## Quick start

```bash
./install.sh   # installs dependencies + seeds demo data
```

See [`INSTALL.md`](INSTALL.md) for full setup and usage instructions.

## Usage guide

Start the tool with `python3 fathomfleet.py`. It prints a banner, a one-line
session summary and the menu:

```
──────────────────────────────────────────────────────────────
  FATHOMFLEET  v1.0.0
  Draft survey worksheet · trim correction lookup · load-line statement
  Metric units only: drafts, measurements and trim in metres; weights in tonnes.
──────────────────────────────────────────────────────────────

  Session: no vessel set · no worksheet yet · 0 tank tables
──────────────────────────────────────────────────────────────
  1) Survey header (vessel, voyage, port, date, surveyor)
  2) Draft survey worksheet (loaded / empty hull)
  3) Import tank table (CSV path or paste)
  4) Trim correction lookup
  5) List tank tables
  6) Load-line statement
  7) Save session
  8) Open session
  0) Exit
──────────────────────────────────────────────────────────────
  Choice:
```

The session line is the populated state: it always tells you which vessel,
which hull condition and how many tank tables are on file. An invalid choice
prints one line (`Error: '9' is not a menu choice — enter 0-8`) and re-prompts
without leaving the tool. `Ctrl-C` or end of input prints
`Interrupted. Exiting FathomFleet.` / `End of input reached. Exiting FathomFleet.`
and returns status 0 with no traceback.

### 1) Survey header

Vessel, port, date and surveyor are required; voyage may be left blank. An
empty required field is refused at the field and re-prompted:

_Full guide: [`USAGE.md`](USAGE.md)_

## Architecture

Full-stack app project, delivered as a complete runnable codebase (18 files). Top-level layout: `examples/`, `samples/`, `tests/`. One command (`./install.sh`) covers dependency setup and demo-data seeding. For environment-specific setup, see [`INSTALL.md`](INSTALL.md).

## FAQ

### How do I get FathomFleet running locally?

Pull the repo, run `./install.sh`, and you are up — the script installs packages and pre-seeds the database. [`INSTALL.md`](INSTALL.md) covers any platform-specific tweaks.

### Can I use FathomFleet in a commercial project?

Yes — Apache-2.0-licensed, so commercial use, modification, and distribution are all permitted. Read the full terms in [LICENSE](LICENSE).

### Is white-labeling FathomFleet allowed?

Absolutely. [Open it on cenius.ai](https://cenius.ai/marketplace/p/fathomfleet?ref=gh&utm_campaign=fathomfleet-webapp) and remix it there — platform modifications come with full rebrand and relicense rights over your derivative, so the result is entirely yours.

### Can non-developers customise FathomFleet?

The easiest route: [visit the project on cenius.ai](https://cenius.ai/marketplace/p/fathomfleet?ref=gh&utm_campaign=fathomfleet-webapp), tell the platform what to change, and collect the updated build. No source-editing needed.

### What powers FathomFleet under the hood?

Powered by Full-stack app. This repo is the real thing — full source, seed data, and all — ready to clone and start up. Highlights include trim correction lookup over tank tables.

## License & rebranding

Released under the [Apache License 2.0](LICENSE) (© 2026 Cenius AI) — free for personal and commercial use. The Cenius name/logo are trademarks (see NOTICE).

**Need a customized version?** [Remix this app on cenius.ai](https://cenius.ai/marketplace/p/fathomfleet?ref=gh&utm_campaign=fathomfleet-webapp) — modifications made on the platform come with **full rebrand & relicense rights** over your derivative.

## Built with cenius.ai

This entire application — code, design, seeded demo data — was generated on **[cenius.ai](https://cenius.ai)** from a plain-English description.

- 🚀 [Build your own app on cenius.ai](https://cenius.ai)
- 🎛️ [Remix FathomFleet on the marketplace](https://cenius.ai/marketplace/p/fathomfleet?ref=gh&utm_campaign=fathomfleet-webapp) — open it in a workspace, prompt for changes, and ship your own version.

More open-source apps: [the Cenius-ai catalog](https://github.com/Cenius-ai) · [showcase index](https://github.com/Cenius-ai/showcase)
