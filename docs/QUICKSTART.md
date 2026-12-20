# Movarr Quickstart & Setup Guide

**English** | [한국어](QUICKSTART.ko.md)

Set up and run Movarr, configure free metadata & AI classifiers, and troubleshoot the most common self-hosted setups.

---

## 1. Installation

### Option A: Docker Compose (Recommended)

> **Important (Single Shared Mount):** Mount `INBOX_DIR` and `MEDIA_DIR` under the **same parent volume / filesystem** (e.g. `/data:/data` with `/data/inbox` and `/data/media`). Separate mounts (e.g. `/inbox` + `/media`) force slow cross-filesystem copies instead of instant atomic renames and can break relative `symlink` paths.

```yaml
services:
  movarr:
    image: ghcr.io/merrystar/movarr:latest
    container_name: movarr
    restart: unless-stopped
    ports:
      - "8787:8787"
    environment:
      - PUID=1000
      - PGID=1000
      - UMASK=002
      - TZ=Asia/Seoul
      - INBOX_DIR=/data/inbox
      - MEDIA_DIR=/data/media
      - MOVE_BACKEND=local
      - WEB_UI_PUBLIC_URL=http://localhost:8787
    volumes:
      - ./config:/config
      - /mnt/storage:/data   # Single parent mount containing both inbox/ and media/
```

Start with `docker compose up -d`.

> **Full Media Stack Example:** Need a ready-to-use Compose file combining **Movarr + Transmission (or qBittorrent) + Radarr + Sonarr + Bazarr + Plex** with unified storage mounts and `PUID`/`PGID`/`UMASK`? Copy [`examples/.env.full-stack.example`](../examples/.env.full-stack.example) to `.env` alongside [`examples/docker-compose.full-stack.yml`](../examples/docker-compose.full-stack.yml) — you normally do not need to edit the Compose file directly.
>
> <details>
> <summary><strong>Post-launch setup steps for the Full Media Stack (5 steps)</strong></summary>
>
> Service URLs and path mappings (`TRANSMISSION_URL`, `RADARR_URL`, `SONARR_URL`, `PLEX_URL`, `*_ROOT`) are already pre-filled via `From env` — you only need to add credentials/API keys:
>
> 1. **Movarr (`:8787`)**: Complete the Setup Wizard, then enter your **TMDB** key under **Settings → Classifiers**.
> 2. **Transmission (`:9091`) or qBittorrent (`:8080`)**:
>    - **Transmission (default)**: Ready out of the box with no login required (unless you set `USER`/`PASS`) — simply enable **Transmission** under **Settings → Integrations** in Movarr.
>    - **qBittorrent (optional)**: Uncomment the `qbittorrent` service and `QBITTORRENT_*` lines in `docker-compose.full-stack.yml` (comment out `transmission`), check the one-time temporary password via `docker logs qbittorrent` (required by qBittorrent 4.6+), sign in to change it (or generate an API Key), and enter it in Movarr under **Settings → Integrations → qBittorrent**.
> 3. **Radarr (`:7878`) & Sonarr (`:8989`)**: Copy each API Key from **Settings → General**, and paste them into Movarr under **Settings → Integrations → Radarr / Sonarr** along with your category rules.
> 4. **Bazarr (`:6767`)**: Connect Bazarr to `http://radarr:7878` and `http://sonarr:8989` with their API Keys, then configure your subtitle providers and language profiles.
> 5. **Plex (`:32400`)**: Put a token from [plex.tv/claim](https://www.plex.tv/claim) into `PLEX_CLAIM` in `.env` right before the first launch (it expires after 4 minutes). Open `http://<server-ip>:32400/web`, add your libraries from `/data/media/...`, then connect Plex in Movarr under **Settings → Integrations → Plex**.
>
> </details>

### Option B: Python Virtual Environment (Linux / macOS / Windows)

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
# Web UI: fetch the prebuilt bundle from the latest release (extracts into movarr/static)
curl -fsSL https://github.com/merrystar/movarr/releases/latest/download/movarr-static.tar.gz | tar -xz
# ...or build it yourself with Node.js 22+: (cd frontend && npm ci && npm run build)
cp .env.example .env
chmod 600 .env
# Edit INBOX_DIR and MEDIA_DIR in .env, then start:
./venv/bin/python movarr.py
```

#### Run as a systemd Service (Linux)

The repository includes an example unit file ([`movarr.service`](../movarr.service)) for running Movarr in the background:

```bash
sudo cp movarr.service /etc/systemd/system/movarr.service
# Edit WorkingDirectory, EnvironmentFile, ExecStart (and optional User) to match your install path:
sudo nano /etc/systemd/system/movarr.service
sudo systemctl daemon-reload
sudo systemctl enable --now movarr
sudo systemctl status movarr
```

Open **`http://localhost:8787`** — the **Setup Wizard** will guide you through UI language, Home Country, and admin account creation on first launch.

---

## 2. Configuration Overview: Required vs. Optional

All API keys and integration URLs can be entered directly in the WebUI or pre-populated via `.env` (badged as `From env`).

| Tier | Setting | Purpose |
|---|---|---|
| **Required** | `INBOX_DIR`, `MEDIA_DIR` | Source download folder and destination media library root |
| **Recommended** | **TMDB** (`TMDB_READ_TOKEN` or `TMDB_API_KEY`) | Primary movie/TV/anime metadata, genres, origin country, `.plexmatch` IDs |
| **Recommended** | **IMDb via OMDb** (`OMDB_API_KEY`) | Independent fallback (or primary) metadata lookup for titles TMDB misses |
| **Recommended** | **Free Tier Decision AI** (Gemini / Mistral / Groq / OpenRouter / Ollama) | Secondary classifier when metadata lookup is ambiguous or missing |
| **Optional** | **Transmission / qBittorrent** | Active download protection, completed torrent cleanup, in-app `Downloads` panel |
| **Optional** | **Plex** | Targeted partial library scans, TV country/year subfolder location sync |
| **Optional** | **Radarr / Sonarr** | Auto-register moved movies/series (`monitored=false`) for Bazarr subtitles |
| **Optional** | **Interactive Bots & Notifications** | Discord / Telegram / Slack / ntfy approval buttons & push alerts |

---

## 3. Move Backend Cheat Sheet

Choose `MOVE_BACKEND` in `.env` or **Settings → General → Move Backend**:

| Backend | How It Works | Best For |
|---|---|---|
| **`local`** *(default)* | Instant atomic `os.replace()` on same filesystem; verified copy + delete across disks | Single host or Docker with shared `/data` mount |
| **`symlink`** | Keeps original files in `INBOX_DIR` for seeding; creates relative symlinks in `MEDIA_DIR` (skips downloader auto-remove) | Private trackers / long-term torrent seeding |
| **`ssh_linux`** / **`ssh_windows`** | Executes instant server-side moves on a remote Linux (ZFS/EXT4) or Windows NAS over SSH | Movarr running on a separate VM/LXC mounting NAS shares via NFS/SMB |

---

## 4. Setting Up IMDb (OMDb API)

Movarr supports **IMDb** as an independent metadata provider alongside TMDB (you can choose `TMDB first` or `IMDb first` in **Settings → Classifiers → Metadata Provider Priority**).

1. Go to **[omdbapi.com/apikey.aspx](https://www.omdbapi.com/apikey.aspx)** and select the **FREE (1,000 daily limit)** tier.
2. Enter your email, submit, and click the activation link sent to your inbox.
3. In Movarr WebUI, open **Settings → Classifiers → IMDb Classification (OMDb API)**:
   - Check **Enable IMDb Classification (OMDb API)**.
   - Paste your key into **OMDb API Key** (or set `OMDB_API_KEY` in `.env`).
   - Adjust **IMDb Auto Confidence** if desired (default `0.80`).
4. Click **Save Changes**.

> **Note:** OMDb always returns English/international titles and does not support a `language` parameter. For Korean/Japanese-only filenames, keep **TMDB** enabled with `TMDB Language` set to `ko-KR` / `ja-JP` and use IMDb as fallback.

---

## 5. AI Decision Providers (Dedicated Decision APIs & Free Tier)

When neither TMDB nor IMDb reaches Auto Confidence, Movarr can query an ordered **AI Fallback Chain** before asking you manually. Providers are grouped by whether they expose a **dedicated Decision API** or fall back to a **general Chat / LLM API** with structured JSON classification:

### A. Dedicated Decision APIs

Dedicated `/decisions` or `/systemone` endpoints that natively score candidate choices and return confidence values:

| Provider | Movarr Provider Type | Pricing / Highlights | Endpoint / Recommended Model |
|---|---|---|---|
| **Google Gemini Decisions** *(Free Tier · Recommended)* | `Gemini Decisions` | Generous free tier without a credit card via [Google AI Studio](https://aistudio.google.com/apikey) — the only dedicated Decision API with a free tier | `POST /v1beta/decisions`<br>Model: `gemini-2.5-flash` / `gemini-2.0-flash` |
| **Jev (TypeSafe AI System One)** | `Jev` *(Movarr default)* | Original dedicated Decision API designed specifically for structured classification | `POST https://api.typesafe.ai/v1/systemone` |
| **OpenAI Decisions** | `OpenAI Decisions` | Dedicated Decision endpoint (requires prepaid OpenAI API credits) | `POST https://api.openai.com/v1/decisions` |

### B. General Chat / LLM APIs (No Dedicated Decision API)

Standard Chat Completion / Messages APIs used for structured JSON classification (great as free-tier or local fallbacks):

| Provider | Movarr Provider Type | Free Tier / Highlights | Recommended Model / Base URL |
|---|---|---|---|
| **Mistral AI** | `OpenAI-Compatible` | Free Experiment tier via [console.mistral.ai](https://console.mistral.ai/api-keys) | Base URL: `https://api.mistral.ai/v1`<br>Model: `mistral-small-latest` |
| **Groq** | `OpenAI-Compatible` | Fast free-tier open-model inference via [console.groq.com](https://console.groq.com/keys) | Base URL: `https://api.groq.com/openai/v1`<br>Model: `llama-3.3-70b-versatile` |
| **OpenRouter (Free)** | `OpenAI-Compatible` | Free community-routed models via [openrouter.ai/keys](https://openrouter.ai/keys) | Base URL: `https://openrouter.ai/api/v1`<br>Model: any `:free` model (e.g. `meta-llama/llama-3.3-70b-instruct:free`) |
| **Local Ollama** | `OpenAI-Compatible` | 100% local, zero API cost, full privacy | Base URL: `http://127.0.0.1:11434/v1`<br>API Key: `ollama` (any non-empty value)<br>Model: `qwen2.5:7b` or `llama3.1:8b` |

> **Note:** Paid general LLM APIs such as **Anthropic Claude** (`Anthropic Claude`) are also natively supported.

### Recommended Free Fallback Chain

In **Settings → Classifiers → AI Decision Providers**:
1. **#1 Primary**: `Gemini Decisions` (Google AI Studio free key — dedicated Decision API)
2. **#2 Fallback**: `OpenAI-Compatible` → Mistral, Groq, OpenRouter `:free`, or local Ollama

If #1 hits a rate limit (HTTP 429), Movarr automatically retries and falls back to #2.

---

## 6. First Test Workflow

Verify everything end-to-end safely before connecting your full library:

1. Create a small dummy test file inside `INBOX_DIR`, e.g.:
   ```bash
   touch "/path/to/inbox/Whiplash.2014.1080p.BluRay.x264.mkv"
   ```
   *(Or paste a magnet link into **Queue → Downloads** if Transmission/qBittorrent is enabled.)*
2. Open **Jobs → Scan Inbox Now** and click **Dry Run** first to preview how Movarr parses and matches it.
3. Click **Run Now** (or wait for the automatic scan interval).
4. Check **History** to confirm the file moved to `Movies/United States/Whiplash (2014)/` with a `.plexmatch` file.
5. Want to revert a test move? Click **Undo** on any moved item in **History** to restore it to `INBOX_DIR` as `Pending`.

---

## 7. Handling Pre-Existing Inbox Files

On first launch, Movarr safely snapshots all files already in `INBOX_DIR` as **`existing_skipped`** so it never unexpectedly moves an entire existing download folder.

To process them whenever you are ready:
1. Open **Jobs → Process Existing Inbox**.
2. Click **Dry Run** to preview the planned category and destination for every existing item.
3. Review the structured results, then click **Run Now** to move them.

---

## 8. Plex Tips

- **Automatic `.plexmatch`**: Enable **Write `.plexmatch`** in each category's **Advanced Options** so Plex immediately receives exact `title`, `year`, `tmdbid`, and `imdbid` hints. For older folders, run **Jobs → Sync .plexmatch Files** (supports `Dry Run` and `Overwrite`).
- **Country / Year Subfolders in Plex TV Libraries**: Plex TV libraries normally expect `Show/Season 01/` directly under each library folder. If your TV or Animation category uses subfolder tokens like `TV Shows/{country}`, enable **Settings → Integrations → Plex → Sync Plex TV Library Locations** and map your category to the matching Plex TV library. Movarr will automatically register each generated country/year subfolder as a Plex library location and trigger partial scans.

---

## 9. Troubleshooting

### Files are sitting in Inbox and not moving immediately
- **Stability Checks**: Movarr waits for `Stable Scans Required` consecutive unchanged scans (default: `2` scans) and checks Linux `/proc` open write handles so in-progress downloads are never moved mid-write.
- **Active Download Protection**: If Transmission or qBittorrent is enabled, Movarr skips any item currently downloading, verifying, or queued in the client.
- **Pre-existing Snapshot**: Files present before Movarr's first launch are marked `existing_skipped` — run **Jobs → Process Existing Inbox** to process them.

### Discord Bot does not respond to magnet links or `.torrent` uploads
1. **Do not send Direct Messages (DMs)**: For security, Movarr ignores DMs to the bot. Always post magnets or `.torrent` files in the configured **`Discord Channel ID`** from **Settings → Notifications → Interactive Bot — Discord**.
2. **Enable Message Content Intent**: In the [Discord Developer Portal](https://discord.com/developers/applications) → your application → **Bot** → **Privileged Gateway Intents**, enable **Message Content Intent** and restart Movarr.

### Plex / Radarr / Sonarr / Downloader sees different container paths (Docker)
If Movarr sees `/mnt/Media` while Radarr/Sonarr/Plex sees `/media`, or Transmission sees `/downloads/complete` instead of `INBOX_DIR`, set the path mapping overrides in `.env` (or in the WebUI for downloader Inbox paths):

```env
PLEX_MEDIA_ROOT=/data/media
RADARR_MEDIA_ROOT=/media
SONARR_MEDIA_ROOT=/media
TRANSMISSION_INBOX_ROOT=/downloads/complete
QBITTORRENT_INBOX_ROOT=/downloads/complete
```

### SSH Move Backend (`ssh_linux` / `ssh_windows`) fails to connect
1. **First-time host key (`known_hosts`)**: Movarr invokes `ssh` with `-o BatchMode=yes` (non-interactive), so it cannot answer host-key confirmation prompts. Connect once manually as the exact user running Movarr (`ssh user@host`) to record the server in `~/.ssh/known_hosts`.
2. **Remote Windows OpenSSH Server (`Administrators` group)**: If the target SSH account is in the Windows `Administrators` group, OpenSSH ignores `~/.ssh/authorized_keys` by default. Place your public key in **`C:\ProgramData\ssh\administrators_authorized_keys`** and restrict its ACL so only `SYSTEM` and `Administrators` have read access:
   ```powershell
   icacls.exe "C:\ProgramData\ssh\administrators_authorized_keys" /inheritance:r /grant "Administrators:F" /grant "SYSTEM:F"
   ```
3. **Running Movarr as a Windows Service (`SYSTEM` account)**: The `SYSTEM` service profile does not share your personal `%USERPROFILE%\.ssh\` folder. Always set an explicit absolute path in `MOVE_SSH_KEY` (e.g. `C:\Users\you\.ssh\id_ed25519`) and ensure the service account has read permission on the key file.
4. **Files show as `Missing` in Radarr / Sonarr after `ssh_windows` moves (NTFS ACLs)**: Same-volume `Move-Item` on Windows preserves the source folder's ACL by default. Movarr automatically runs `icacls <dst> /reset /T /C /Q` after each move so moved items inherit the destination `MEDIA_DIR` parent ACL instead. Make sure your Windows `Media` root folder has an inheritable `(OI)(CI)` permission entry for the account or group used by your SMB/NFS share (e.g. `icacls "D:\Shares\Media" /grant "*S-1-1-0:(OI)(CI)F" /T /C /Q` for public `Everyone` access).
