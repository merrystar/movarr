<div align="center">
  <h1>Movarr</h1>
  <p><strong>Your self-hosted media inbox, automatically organized.</strong><br />Classify Movies, TV Shows, and Anime from your download folder and route them cleanly into Plex, Radarr, and Sonarr — with interactive bot approval whenever a title is ambiguous.</p>

  <p>
    <a href="https://github.com/merrystar/movarr/releases"><img src="https://img.shields.io/github/v/release/merrystar/movarr?style=flat-square&color=0284c7" alt="Release" /></a>
    <a href="https://github.com/merrystar/movarr/pkgs/container/movarr"><img src="https://img.shields.io/badge/GHCR-ghcr.io%2Fmerrystar%2Fmovarr-0f172a?style=flat-square&logo=docker&logoColor=38bdf8" alt="Docker GHCR" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-16a34a?style=flat-square" alt="License: MIT" /></a>
    <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
    <img src="https://img.shields.io/badge/Svelte-5-ff3e00?style=flat-square&logo=svelte&logoColor=white" alt="Svelte 5" />
  </p>

  <p>
    <strong>English</strong> | <a href="README.ko.md">한국어</a>
    &nbsp;&bull;&nbsp;
    <a href="docs/QUICKSTART.md">Quickstart Guide</a>
    &nbsp;&bull;&nbsp;
    <a href="#screenshots">Screenshots</a>
    &nbsp;&bull;&nbsp;
    <a href="#quick-start">Docker Setup</a>
  </p>
</div>

---

### Why Movarr?

- **Hands-free accuracy, zero blind guesses** — Combines pluggable multilingual title parsers, **TMDB & IMDb**, and an ordered **AI fallback chain**. High-confidence matches move automatically; ambiguous ones wait for one-tap approval in **WebUI, Discord, Telegram, Slack, or ntfy**.
- **Built for real-world torrent libraries** — Protects active Transmission / qBittorrent downloads, keeps originals for seeding via `symlink`, runs instant server-side moves over `ssh_linux` / `ssh_windows`, and lets you **Undo** any move back to Inbox with one click.
- **Drop-in media stack sync** — Writes `.plexmatch` hints, registers country/year TV subfolders directly in Plex, triggers targeted partial scans, and auto-registers moved titles in **Radarr / Sonarr**.

> **New to Movarr?** Read the **[Quickstart & Setup Guide](docs/QUICKSTART.md)** for Docker Compose setup, IMDb (OMDb) registration, Dedicated Decision AI & free-tier providers, Plex tips, and SSH/Discord troubleshooting.

### Where Movarr Fits

Movarr sits between your download client and your media library. It does not search for or grab releases — it takes whatever lands in your Inbox, works out what it is, and files it where the rest of your stack expects it.

```mermaid
flowchart LR
    You(["You<br/>magnet · .torrent"]) --> DL["Download Client<br/>Transmission · qBittorrent"]
    DL --> Inbox[("Inbox Folder")]
    Inbox --> Movarr["<b>Movarr</b><br/>Classify · Move · Tag"]
    Movarr --> Media[("Media Folder")]
    Media --> Plex["Plex<br/>Watch"]
    Movarr -. "partial scan" .-> Plex
    Movarr -. "register" .-> Arr["Radarr · Sonarr<br/>Library Tracking"]
    Arr -.-> Bazarr["Bazarr<br/>Subtitles"]
    style Movarr fill:#0284c7,stroke:#0369a1,color:#ffffff
```

## Screenshots

### Queue & Live Downloads
Monitor active Transmission / qBittorrent downloads, add magnets or `.torrent` files directly, and review items waiting for manual classification.

![Queue and Downloads](docs/images/screenshot-queue.png)

### Classification History
Inspect moved items with TMDB/IMDb match details, filter by status, or click **Undo** to restore any move back to Inbox.

![Classification History](docs/images/screenshot-history.png)

### Maintenance Jobs & Cron Scheduling
Run on-demand batch jobs with **Dry Run** previews or schedule recurring cron jobs for inbox scans, reorganization, Plex sync, `.plexmatch`, and Radarr/Sonarr registration.

![Maintenance Jobs](docs/images/screenshot-jobs.png)

### Interactive Bot (Discord)
Receive instant move confirmations and classify ambiguous releases with one-tap buttons right from Discord, Telegram, Slack, or ntfy.

![Discord Interactive Bot](docs/images/screenshot-discord.png)

## Installation

See the **[Quickstart & Setup Guide](docs/QUICKSTART.md#1-installation)** for full installation instructions:

- **Docker Compose (Recommended)** — multi-arch `ghcr.io/merrystar/movarr:latest` image (`linux/amd64`, `linux/arm64`)
- **Python Virtual Environment** — Linux / macOS / Windows (with prebuilt `movarr-static.tar.gz` release bundle or self-build)
- **Linux `systemd` Service** — ready-to-use [`movarr.service`](movarr.service) unit file

Once running, open **`http://localhost:8787`** for the first-launch **Setup Wizard** and **`http://localhost:8787/api/docs`** for OpenAPI documentation.

## Key Features

| Area | Highlights |
|---|---|
| **3-Stage Classification** | Pluggable title parser fallback pipeline (`Built-in`, `GuessIt`, `Aniparse`, `Anitopy`, `PTT`, `PTN`, custom `.py`) → independent **TMDB & IMDb (OMDb)** providers with priority ordering → ordered **Multi-AI Fallback Chain** (`Gemini Decisions`, `Jev`, `OpenAI Decisions`, `OpenAI-Compatible`, `Anthropic Claude`) → manual review. |
| **Safe Moves & Undo** | Open write-handle checks (Linux `/proc`), consecutive unchanged stability scans, active torrent protection, `local` / `symlink` / `ssh_linux` / `ssh_windows` backends, cross-device copy verification, `.plexmatch` preservation, self-contained `.movarr.json` recovery, and one-click **Undo Move**. |
| **Flexible Folder Builder** | Combine `{country}`, `{country_local}`, `{country_code}`, `{region}`, `{year}`, `{genre}`, `{title}`, `{tmdb_id}`, and `{imdb_id}` tokens for multi-level destination paths and Plex/Jellyfin-ready title folders. |
| **Maintenance Jobs** | `Scan Inbox Now`, `Process Existing Inbox`, `Import Existing Media`, `Refresh Metadata`, `Reorganize Media`, `Sync Plex Libraries`, `Sync .plexmatch Files`, `Sync Radarr & Sonarr`, and `Sync DB & File System` — all with `Dry Run`, live progress, and 5-field **Cron Scheduling**. |
| **Bots & Notifications** | Interactive classification & magnet/`.torrent` ingestion via **Discord**, **Telegram**, **Slack**, and **ntfy**; plus one-way push alerts via **Bark**, **Discord Webhook**, **Gotify**, **Pushover**, **Telegram**, **ntfy**, and **Slack**. |
| **Media Stack** | **Transmission & qBittorrent** (including v5.2+ stateless API key auth), **Plex** partial scans & TV subfolder location sync, and **Radarr / Sonarr** v3 auto-registration (which also lets **Bazarr** fetch subtitles — Movarr has no direct Bazarr integration). |
| **Modern WebUI** | FastAPI + Svelte 5 + Tailwind CSS v4, Setup Wizard, session cookie auth, Auto/Light/Dark theme, **English & Korean** i18n, and OpenAPI docs at `/api/docs`. |

## Move Backends

Different self-hosted storage topologies need different move mechanics. Movarr abstracts file movement behind pluggable **Move Backends** (`MOVE_BACKEND`) so scanning, classification, `.movarr.json` tracking, and one-click Undo work identically regardless of how your storage is wired:

| `MOVE_BACKEND` | How It Moves | Best For |
|---|---|---|
| **`local`** | Atomic same-volume rename (`os.replace`), with verified copy-then-delete across filesystems | Single server or Docker single parent mount |
| **`symlink`** | Keeps Inbox originals untouched and creates per-file relative symlinks in `MEDIA_DIR` | Private tracker seeding alongside a clean Plex library |
| **`ssh_linux`** | Executes remote `mv` over SSH directly on the NAS (zero network copy overhead) | Linux NAS + separate Linux media server |
| **`ssh_windows`** | Runs remote PowerShell `Move-Item` + NTFS inherited ACL repair over SSH (instant moves even for 50 GB remuxes) | Windows SMB/NFS NAS + Linux LXC / Docker media server |

## Plex Match Hinting (`.plexmatch`)

Movarr generates Plex [`.plexmatch`](https://support.plex.tv/articles/plexmatch/) hint files so you can keep original release names and subfolder structures intact (including for `symlink` seeding or multi-season anime packs) without Plex misidentifying titles or dropping specials.

- **Metadata Headers Without Renaming**: Automatically writes `title`, `tmdbid`, and `imdbid` into each media or series folder on move and via **Jobs → Sync .plexmatch Files**.
- **Per-File Episode Mapping (`S01E01`, `S01E01-E02`, `S00E01` / `SP01`)**: Automatically maps unambiguous regular episodes while leaving OVAs, shorts, and specials unguessed so nothing is silently mis-assigned.
- **Interactive WebUI Editor (**History → `.plexmatch`**)**: Toggle per-file episode mappings on/off per show, auto-fill sequences per subfolder (e.g. `S00E01`–`S00E12` for shorts and `S00E13`–`S00E14` for OVAs), get instant duplicate-slot warnings (`SP01` = `S00E01`), preview the exact file output live, and trigger a targeted Plex library refresh on save.
- **Safe Custom Rule Preservation**: Movarr writes its managed block *before* any custom lines you add manually, so your overrides below the block always take precedence in Plex (last-one-wins) and survive future syncs.

```text
title: Himouto! Umaru-chan
tmdbid: 67126

# --- movarr:episodes:start ---
# Managed by Movarr — do not edit inside this block.
# Edit episode mappings in Movarr WebUI (History -> .plexmatch).
ep: S01E01: Season 1/[Group] Himouto! Umaru-chan - S01E01.mkv
ep: S00E01: Specials/[Group] Himouto! Umaru-chan S - 01.mkv
ep: S00E13: OVA/[Group] Himouto! Umaru-chan - OVA01.mkv
# --- movarr:episodes:end ---
# Add custom rules below this line to override Movarr entries.
```

## Real-World Use Cases

<details>
<summary><strong>1. Keep seeding on private trackers while maintaining a clean Plex library (<code>symlink</code>)</strong></summary>

- **Scenario**: You must keep original torrent folder/file names untouched in Inbox for long-term seeding.
- **Setup**:
  1. Set `MOVE_BACKEND=symlink`.
  2. Enable **Rename & Wrap in Title Folder** with `{title} ({year}) {tmdb-{tmdb_id}}`.
  3. Movarr creates clean title folders, `.plexmatch` hints, and per-file relative symlinks in `MEDIA_DIR` while leaving Inbox originals and torrent seeding untouched.
  4. If you ever manually move folders later and break relative links, run **Jobs → Sync DB & File System** to recalculate and repair them automatically.

</details>

<details>
<summary><strong>2. Windows NAS storage + Linux LXC / Docker media server (<code>ssh_windows</code>)</strong></summary>

- **Scenario**: Bulk storage lives on a Windows Server (shared via NFS/SMB), while Plex, Movarr, and your downloader run in a Linux container/VM.
- **Setup**:
  1. Set `MOVE_BACKEND=ssh_windows` with `MOVE_SSH_HOST`, `MOVE_SSH_USER`, and `MOVE_SSH_KEY`.
  2. Movarr scans, classifies, and writes `.plexmatch` / `.movarr.json` through the local mount, then executes instant same-volume moves remotely over SSH (`Move-Item` + inherited ACL reset).
  3. Even a 50 GB Blu-ray remux moves in milliseconds with zero network copy overhead.

</details>

<details>
<summary><strong>3. Multi-country & year-based TV / Anime hierarchies synced automatically to Plex</strong></summary>

- **Scenario**: Korean dramas, US series, and Japanese anime arrive together and you want clean folders like `Animations/{country}` or `TV Shows/{country}/{year}`.
- **Setup**:
  1. Configure each category's **Destination Path Template** using drag-and-drop tokens (`{country}`, `{region}`, `{year}`, `{genre}`).
  2. Map your TV/Anime categories to Plex TV libraries in **Settings → Integrations → Plex** so Movarr automatically registers newly created country/year subfolders as Plex library locations and triggers partial scans.
  3. Change your layout anytime — run **Jobs → Reorganize Media** with **Dry Run** first to preview and safely reorganize your entire existing library.

</details>

<details>
<summary><strong>4. Manual torrent downloads + automated Bazarr subtitles via Radarr / Sonarr</strong></summary>

- **Scenario**: You download torrents yourself, but still want automatic subtitle fetching through Bazarr without Radarr/Sonarr grabbing extra releases.
- **Setup**:
  1. Configure category/country rules under **Settings → Integrations → Radarr / Sonarr**.
  2. Whenever Movarr moves a matching movie or series, it automatically registers it in Radarr/Sonarr as `monitored=false` and triggers a rescan — Bazarr immediately picks it up and downloads subtitles.
  3. Movarr never talks to Bazarr directly: just connect Bazarr to the same Radarr/Sonarr instances as usual.

</details>

<details>
<summary><strong>5. One-tap mobile approval for ambiguous releases</strong></summary>

- **Scenario**: An unusual release name or low-confidence match arrives while you are away from your PC.
- **Setup**:
  1. Connect any interactive bot (**Discord**, **Telegram**, **Slack**, or **ntfy**).
  2. Movarr holds ambiguous items in the Queue and sends your phone a suggested category with one-tap action buttons — tap once to move immediately.
  3. Made a mistake? Use **Undo** or **Reclassify** anytime in the WebUI History.

</details>

## CLI Options

```bash
./venv/bin/python movarr.py --env-file ./.env     # Custom .env path (default: ./.env)
./venv/bin/python movarr.py --dry-run             # Preview inbox classifications without moving
./venv/bin/python movarr.py --include-existing    # Process pre-existing inbox items on first launch
./venv/bin/python movarr.py --reorganize-media    # Retroactively organize media folders (supports --dry-run)
./venv/bin/python movarr.py --once                # Run a single scan cycle and exit
```

## How It Works

```mermaid
%%{init: {'flowchart': {'padding': 10, 'nodeSpacing': 28, 'rankSpacing': 26}, 'themeVariables': {'fontSize': '12px'}}}%%
flowchart TD
    subgraph Intake["1. Scan & Classify"]
        direction LR
        Inbox(["Inbox Folder<br/>Completed Downloads"]) --> Parser["Title Parser<br/>Built-in · Third-Party"]
        Parser --> Meta["Metadata Lookup<br/>TMDB · IMDb (OMDb)"]
    end

    Intake --- c1(["High Confidence"]) --> Move
    Intake --- c2(["Ambiguous"]) --> AI["2. AI Fallback Chain<br/>Gemini · Jev · OpenAI · Ollama"]
    AI --- c3(["High Confidence"]) --> Move
    AI --- c4(["Needs Review"]) --> Manual["3. Manual Review<br/>WebUI · Discord · Telegram · Slack · ntfy"]
    Manual --> Move

    Move["4. Organize & Tag<br/>Safe Move · Symlink · SSH + .plexmatch"]

    Move --> Plex["Plex<br/>Partial Library Scan"]
    Move --> Arr["Radarr & Sonarr<br/>Path Sync & Rescan"]
    Move --> DL["Transmission & qBittorrent<br/>Relocate & Cleanup"]
```

> **Design Philosophy (Safe Routing over Blind Guessing):** Movarr is built as a reliable inbox router rather than a forced bulk scraper. Standard single-title movie, TV, and anime releases are matched automatically via TMDB/IMDb, while ambiguous items (such as multi-title packs, spaceless VOD filenames, or obscure release names) safely fall back to AI classification or one-tap manual approval — keeping your Plex, Radarr, and Sonarr libraries free of misidentified entries.

## Project Structure

```text
movarr/
├── movarr.py                  # Top-level executable script
├── Dockerfile                 # Multi-stage Docker build (Node frontend + Python runtime)
├── docs/
│   ├── QUICKSTART.md          # Quickstart & Setup Guide (EN)
│   ├── QUICKSTART.ko.md       # Quickstart & Setup Guide (KR)
│   └── images/                # WebUI & bot screenshots
├── movarr/
│   ├── cli.py                 # CLI entrypoint
│   ├── engine.py              # Core MovarrEngine (scanning, moves, undo, cron scheduler)
│   ├── core/                  # config, state, auth, i18n, title_parser(s), media_meta, stability, mover
│   ├── classifiers/           # pipeline, tmdb, imdb, metadata_router, ai/
│   ├── jobs/                  # scan_inbox, process_existing, reorganize, sync_plex, sync_plexmatch, sync_arr, sync_repair
│   ├── bots/                  # discord, telegram, slack, ntfy, hub
│   ├── integrations/          # clients, downloaders/, notifications
│   ├── locales/               # Backend JSON translations (en.json, ko.json)
│   ├── web/                   # FastAPI server + SSE LogBroadcaster
│   └── static/                # Prebuilt Svelte 5 SPA bundle
├── frontend/                  # Vite + Svelte 5 + Tailwind CSS v4 + paraglide-js
├── tests/                     # Unit test suite
├── .env.example               # Infrastructure & optional secrets template
├── movarr.service             # systemd unit template
└── requirements.txt           # Python dependencies
```

## Tech Stack & Development

Built with **Python 3.10+**, **FastAPI**, **SQLite**, **Svelte 5**, **Tailwind CSS v4**, and **paraglide-js**.

```bash
# Frontend check & production build (outputs directly into movarr/static)
cd frontend && npm install && npm run check && npm run build

# Backend unit tests
python3 -m unittest discover -s tests -v
```

## License

Released under the [MIT License](LICENSE).
