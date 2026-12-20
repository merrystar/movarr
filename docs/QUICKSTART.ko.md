# Movarr 빠른 시작 및 설정 가이드

[English](QUICKSTART.md) | **한국어**

Movarr를 설치·실행하고, 무료 메타데이터·AI 분류기를 설정하며, 셀프호스팅 환경에서 자주 발생하는 문제를 해결하는 가이드입니다.

---

## 1. 설치

### 방법 A: Docker Compose (추천)

> **중요 (단일 상위 볼륨 마운트):** `INBOX_DIR`와 `MEDIA_DIR`는 반드시 **같은 상위 볼륨 / 파일시스템** 아래에 마운트하세요 (예: `/data:/data` 안에 `/data/inbox`와 `/data/media`). 서로 다른 볼륨(예: `/inbox` + `/media`)으로 나누면 즉시 원자적 이동(`rename`) 대신 느린 복사 후 삭제가 발생하며, 상대 경로 `symlink`도 손상될 수 있습니다.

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
      - /mnt/storage:/data   # inbox/와 media/를 함께 담는 단일 상위 마운트
```

`docker compose up -d`로 바로 실행할 수 있습니다.

> **풀스택 예시:** **Movarr + Transmission(또는 qBittorrent) + Radarr + Sonarr + Bazarr + Plex**를 단일 저장소 마운트와 통일된 `PUID`/`PGID`/`UMASK`로 묶은 통합 예시는 [`examples/docker-compose.full-stack.yml`](../examples/docker-compose.full-stack.yml)과 [`examples/.env.full-stack.example`](../examples/.env.full-stack.example)을 참고하세요. `.env.full-stack.example`을 `.env`로 복사해 값만 맞추면 기본적으로 `docker-compose.full-stack.yml` 파일은 직접 수정할 필요가 없습니다.
>
> <details>
> <summary><strong>풀스택 실행 후 초기 설정 5단계</strong></summary>
>
> 서비스 URL과 경로 매핑(`TRANSMISSION_URL`, `RADARR_URL`, `SONARR_URL`, `PLEX_URL`, `*_ROOT`)은 이미 `From env`로 자동 채워지므로 아래 인증·API 키만 입력하면 됩니다.
>
> 1. **Movarr (`:8787`)**: 초기 설정 마법사를 완료한 뒤 **설정 → 분류기**에 **TMDB** 키를 입력합니다.
> 2. **Transmission (`:9091`) 또는 qBittorrent (`:8080`)**:
>    - **Transmission (기본)**: 별도 계정을 설정하지 않았다면 비밀번호 없이 바로 동작하므로 Movarr의 **설정 → 연동 → Transmission**을 활성화하기만 하면 됩니다.
>    - **qBittorrent (선택)**: `docker-compose.full-stack.yml`에서 `qbittorrent` 서비스와 `QBITTORRENT_*` 줄의 주석을 해제(`transmission`은 주석 처리)한 뒤, `docker logs qbittorrent`로 최초 임시 비밀번호를 확인(qBittorrent 4.6+ 기본 보안 정책)해 로그인 후 비밀번호를 변경(또는 API Key 발급)하고 Movarr의 **설정 → 연동 → qBittorrent**에 입력합니다.
> 3. **Radarr (`:7878`) & Sonarr (`:8989`)**: 각 앱의 **Settings → General**에서 API Key를 복사해 Movarr의 **설정 → 연동 → Radarr / Sonarr**에 입력하고 자동 등록 카테고리를 지정합니다.
> 4. **Bazarr (`:6767`)**: `http://radarr:7878` · `http://sonarr:8989`와 각 API Key를 연결하고 자막 공급자 및 언어 프로필을 설정합니다.
> 5. **Plex (`:32400`)**: 처음 실행하기 직전에 [plex.tv/claim](https://www.plex.tv/claim)에서 받은 토큰을 `.env`의 `PLEX_CLAIM`에 넣습니다(4분 뒤 만료). `http://<서버 IP>:32400/web`에서 `/data/media/...` 폴더로 라이브러리를 추가한 뒤, Movarr의 **설정 → 연동 → Plex**에서 연결합니다.
>
> </details>

### 방법 B: Python 가상환경 (Linux / macOS / Windows)

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
# 웹 UI: 최신 릴리스의 빌드된 번들을 받아 풉니다 (movarr/static에 풀림)
curl -fsSL https://github.com/merrystar/movarr/releases/latest/download/movarr-static.tar.gz | tar -xz
# ...또는 Node.js 22+로 직접 빌드: (cd frontend && npm ci && npm run build)
cp .env.example .env
chmod 600 .env
# .env에서 INBOX_DIR와 MEDIA_DIR를 설정한 뒤 실행:
./venv/bin/python movarr.py
```

#### systemd 서비스로 실행 (Linux)

저장소에 포함된 예시 유닛 파일([`movarr.service`](../movarr.service))로 Linux 백그라운드 서비스를 등록할 수 있습니다.

```bash
sudo cp movarr.service /etc/systemd/system/movarr.service
# 설치 경로에 맞게 WorkingDirectory, EnvironmentFile, ExecStart(필요 시 User)를 수정:
sudo nano /etc/systemd/system/movarr.service
sudo systemctl daemon-reload
sudo systemctl enable --now movarr
sudo systemctl status movarr
```

브라우저에서 `http://localhost:8787`을 열면 첫 실행 **초기 설정 마법사**가 UI 언어, 홈 국가, 관리자 계정 생성을 안내합니다.

---

## 2. 설정 한눈에 보기: 필수 vs 선택

모든 API 키와 연동 URL은 WebUI에서 직접 입력하거나 `.env`에 미리 지정할 수 있습니다(`.env`에서 불러온 값은 `From env` 배지로 표시됩니다).

| 구분 | 항목 | 역할 |
|---|---|---|
| **필수** | `INBOX_DIR`, `MEDIA_DIR` | 다운로드 원본 폴더와 정리된 미디어 라이브러리 루트 |
| **추천** | **TMDB** (`TMDB_READ_TOKEN` 또는 `TMDB_API_KEY`) | 영화/TV/애니메이션 기본 메타데이터, 장르, 제작 국가, `.plexmatch` ID |
| **추천** | **IMDb (OMDb API)** (`OMDB_API_KEY`) | TMDB에서 놓친 작품을 보완하는 독립 폴백(또는 기본) 메타데이터 조회 |
| **추천** | **무료 티어 Decision AI** (Gemini / Mistral / Groq / OpenRouter / Ollama) | 메타데이터 조회 결과가 모호하거나 실패했을 때 동작하는 2차 분류기 |
| **선택** | **Transmission / qBittorrent** | 진행 중 다운로드 보호, 이동 완료 토렌트 제거, 앱 내 `다운로드` 패널 |
| **선택** | **Plex** | 이동/되돌리기 시 대상 폴더 부분 스캔, TV 국가/연도 하위 폴더 위치 동기화 |
| **선택** | **Radarr / Sonarr** | 이동된 영화/시리즈 자동 등록(`monitored=false`, Bazarr 자막 연동용) |
| **선택** | **인터랙티브 봇 및 알림** | Discord / Telegram / Slack / ntfy 승인 버튼 및 푸시 알림 |

---

## 3. 이동 백엔드 요약

`.env`의 `MOVE_BACKEND` 또는 **설정 → 일반 → 이동 백엔드**에서 선택합니다:

| 백엔드 | 동작 방식 | 적합한 환경 |
|---|---|---|
| **`local`** *(기본값)* | 같은 파일시스템에서는 즉시 `os.replace()`; 다른 디스크 간에는 복사 무결성 검증 후 원본 삭제 | 단일 호스트 또는 단일 `/data` 마운트 Docker |
| **`symlink`** | 시딩을 위해 `INBOX_DIR`에 원본 유지, `MEDIA_DIR`에는 상대 심볼릭 링크 생성 (다운로더 자동 제거 건너뜀) | 프라이빗 트래커 / 장기 토렌트 시딩 |
| **`ssh_linux`** / **`ssh_windows`** | SSH를 통해 원격 Linux(ZFS/EXT4) 또는 Windows NAS 내부에서 즉시 서버 측 이동 실행 | NFS/SMB로 NAS를 마운트하여 사용하는 별도 VM/LXC |

---

## 4. IMDb(OMDb API) 설정 방법

Movarr는 TMDB와 별개로 **IMDb**를 독립 메타데이터 제공자로 지원합니다 (**설정 → 분류기 → 메타데이터 제공자 우선순위**에서 `TMDB 우선` 또는 `IMDb 우선` 선택 가능).

1. [**omdbapi.com/apikey.aspx**](https://www.omdbapi.com/apikey.aspx)에서 **FREE (일 1,000회)** 티어를 선택합니다.
2. 이메일을 입력해 제출한 뒤, 메일로 도착한 활성화 링크를 클릭합니다.
3. Movarr WebUI의 **설정 → 분류기 → IMDb 분류** (OMDb API)에서:
   - **IMDb 분류 (OMDb API) 사용** 선택
   - **OMDb API 키**에 키 입력 (또는 `.env`에 `OMDB_API_KEY` 설정)
   - 필요 시 **IMDb 자동 신뢰도** 조정 (기본값 `0.80`)
4. **설정 저장**을 클릭합니다.

> **참고:** OMDb는 항상 영어/국제 제목만 반환하며 별도 `language` 파라미터를 지원하지 않습니다. 한국어·일본어 전용 파일명이 많다면 **TMDB**를 `ko-KR` / `ja-JP`로 유지하고 IMDb를 폴백으로 두는 구성을 권장합니다.

---

## 5. AI Decision 제공자 (전용 Decision API · 무료 티어)

TMDB와 IMDb 모두 자동 신뢰도에 도달하지 못하면, 수동 확인을 요청하기 전에 순서대로 구성된 **AI 폴백 체인**에 질의할 수 있습니다. 각 제공자는 **전용 Decision API를 직접 제공하는지**, 아니면 **일반 Chat / LLM API로 JSON 구조화 분류를 수행하는지**에 따라 나뉩니다.

### A. 전용 Decision API 제공사

전용 `/decisions` 또는 `/systemone` 엔드포인트로 후보 선택지와 신뢰도를 직접 계산해 반환하는 제공자입니다:

| 제공사 | Movarr 제공자 유형 | 요금 / 특징 | 엔드포인트 / 추천 모델 |
|---|---|---|---|
| **Google Gemini Decisions** *(무료 티어 · 추천)* | `Gemini Decisions` | 신용카드 없이 [Google AI Studio](https://aistudio.google.com/apikey)에서 넉넉한 무료 티어 발급 — 전용 Decision API 중 무료 티어 제공 | `POST /v1beta/decisions`<br>모델: `gemini-2.5-flash` / `gemini-2.0-flash` |
| **Jev (TypeSafe AI System One)** | `Jev` *(Movarr 기본값)* | 구조화 분류를 위해 설계된 전용 Decision API 제공자 | `POST https://api.typesafe.ai/v1/systemone` |
| **OpenAI Decisions** | `OpenAI Decisions` | 전용 Decision 엔드포인트 (선불 OpenAI API 크레딧 필요) | `POST https://api.openai.com/v1/decisions` |

### B. 일반 Chat / LLM API (Decision API 미제공)

전용 Decision API는 없지만 일반 채팅 완성 API로 JSON 구조화 분류를 수행합니다 (무료 폴백이나 로컬 실행에 적합):

| 제공사 | Movarr 제공자 유형 | 무료 티어 / 특징 | 추천 모델 / Base URL |
|---|---|---|---|
| **Mistral AI** | `OpenAI-Compatible` | [console.mistral.ai](https://console.mistral.ai/api-keys)에서 무료 Experiment 티어 제공 | Base URL: `https://api.mistral.ai/v1`<br>모델: `mistral-small-latest` |
| **Groq** | `OpenAI-Compatible` | 전용 LPU 칩에서 Llama 무료 티어 초고속 추론 ([console.groq.com](https://console.groq.com/keys)) | Base URL: `https://api.groq.com/openai/v1`<br>모델: `llama-3.3-70b-versatile` |
| **OpenRouter (Free)** | `OpenAI-Compatible` | 커뮤니티 무료 모델 라우팅 ([openrouter.ai/keys](https://openrouter.ai/keys)) | Base URL: `https://openrouter.ai/api/v1`<br>모델: `:free` 모델 선택 (예: `meta-llama/llama-3.3-70b-instruct:free`) |
| **로컬 Ollama** | `OpenAI-Compatible` | 100% 로컬 실행, API 비용 0원, 완전한 프라이버시 | Base URL: `http://127.0.0.1:11434/v1`<br>API 키: `ollama` (임의의 비공백 문자열)<br>모델: `qwen2.5:7b` 또는 `llama3.1:8b` |

> **참고:** **Anthropic Claude**(`Anthropic Claude`) 같은 유료 일반 LLM API도 기본 지원합니다.

### 추천 무료 폴백 체인

**설정 → 분류기 → AI 판단 제공자**에서:
1. **1순위**: `Gemini Decisions` (Google AI Studio 무료 키 — 전용 Decision API)
2. **2순위 폴백**: `OpenAI-Compatible` → Mistral, Groq, OpenRouter `:free`, 또는 로컬 Ollama

1순위가 요청 제한(HTTP 429)에 도달하면 Movarr가 자동으로 재시도한 뒤 2순위로 폴백합니다.

---

## 6. 첫 테스트 워크플로우

전체 라이브러리를 연결하기 전에 안전하게 종단 간 동작을 검증해 보세요:

1. `INBOX_DIR` 안에 테스트용 빈 파일을 하나 만듭니다:
   ```bash
   touch "/path/to/inbox/Whiplash.2014.1080p.BluRay.x264.mkv"
   ```
   *(Transmission/qBittorrent를 활성화했다면 **대기열 → 다운로드**에 마그넷 링크를 추가하여 테스트할 수도 있습니다.)*
2. **작업 → Inbox 지금 스캔**에서 먼저 **미리 보기**를 눌러 Movarr가 어떻게 파싱·매칭하는지 확인합니다.
3. **지금 실행**을 누르거나 자동 스캔 주기를 기다립니다.
4. **기록** 탭에서 파일이 `Movies/United States/Whiplash (2014)/` 경로로 이동되고 `.plexmatch` 파일이 생성되었는지 확인합니다.
5. 테스트 이동을 되돌리고 싶다면 **기록** 탭의 **되돌리기** 버튼을 눌러 `INBOX_DIR`로 복구(`대기 중` 상태)할 수 있습니다.

---

## 7. 기존 Inbox 파일 처리

Movarr는 첫 실행 시 `INBOX_DIR`에 이미 존재하던 파일을 자동으로 **`existing_skipped`** 상태로 스냅샷하므로, 기존 다운로드 폴더가 한꺼번에 이동되는 사고를 방지합니다.

준비가 되면 아래 순서로 처리하세요:
1. **작업 → 기존 Inbox 항목 처리**로 이동합니다.
2. **미리 보기**를 눌러 각 항목의 예정 카테고리와 이동 경로를 확인합니다.
3. 결과를 검토한 뒤 **지금 실행**을 눌러 이동합니다.

---

## 8. Plex 팁

- **자동 `.plexmatch` 생성**: 각 카테고리의 **고급 옵션**에서 **`.plexmatch` 파일 작성**을 활성화하면 Plex가 즉시 정확한 `title`, `year`, `tmdbid`, `imdbid` 힌트를 읽습니다. 기존 폴더에는 **작업 → `.plexmatch` 파일 동기화**(`미리 보기` 및 `덮어쓰기` 지원)를 실행하세요.
- **Plex TV 라이브러리의 국가/연도 하위 폴더**: Plex TV 라이브러리는 기본적으로 라이브러리 폴더 바로 아래에 `작품명/Season 01/` 구조를 기대합니다. TV나 애니메이션 카테고리에 `TV Shows/{country}` 같은 하위 폴더 토큰을 사용하는 경우 **설정 → 연동 → Plex → Plex TV 라이브러리 위치 동기화**를 활성화하고 해당 카테고리와 Plex TV 라이브러리를 매핑하세요. Movarr가 생성된 국가/연도 하위 폴더를 Plex 라이브러리 위치에 자동 등록하고 부분 스캔까지 실행합니다.

---

## 9. 문제 해결

### 파일이 Inbox에 있는데 바로 이동되지 않습니다
- **안정성 검사**: Movarr는 쓰기 중인 파일을 옮기지 않기 위해 `필요한 안정 스캔 횟수`(기본 `2`회) 연속 무변화와 Linux `/proc` 쓰기 핸들을 확인합니다.
- **진행 중 다운로드 보호**: Transmission 또는 qBittorrent가 활성화되어 있으면 현재 다운로드·검사·대기 중인 항목은 건너뜁니다.
- **기존 파일 스냅샷**: Movarr 첫 실행 전부터 있던 파일은 `existing_skipped`로 표시됩니다. **작업 → 기존 Inbox 항목 처리**를 실행하세요.

### Discord 봇이 마그넷 링크나 `.torrent` 업로드에 반응하지 않습니다
1. **DM(다이렉트 메시지)으로 보내지 마세요**: 보안상 봇에게 보낸 DM은 무시됩니다. 반드시 **설정 → 알림 → 인터랙티브 봇 — Discord**에 지정한 **`Discord 채널 ID`** 채널에 전송해야 합니다.
2. **Message Content Intent 활성화**: [Discord Developer Portal](https://discord.com/developers/applications) → 내 앱 → **Bot** → **Privileged Gateway Intents**에서 **Message Content Intent**를 활성화한 뒤 Movarr를 재시작하세요.

### Plex / Radarr / Sonarr / 다운로더가 인식하는 컨테이너 경로가 다릅니다 (Docker)
Movarr는 `/mnt/Media`로 인식하는데 Radarr/Sonarr/Plex는 `/media`로 인식하거나, Transmission이 `INBOX_DIR` 대신 `/downloads/complete`로 인식하는 경우 `.env`(또는 WebUI의 다운로더 Inbox 경로 설정)에 경로 매핑을 지정하세요:

```env
PLEX_MEDIA_ROOT=/data/media
RADARR_MEDIA_ROOT=/media
SONARR_MEDIA_ROOT=/media
TRANSMISSION_INBOX_ROOT=/downloads/complete
QBITTORRENT_INBOX_ROOT=/downloads/complete
```

### SSH 이동 백엔드(`ssh_linux` / `ssh_windows`) 연결이 실패합니다
1. **최초 호스트 키(`known_hosts`)**: Movarr는 비대화형(`-o BatchMode=yes`)으로 `ssh`를 실행하므로 호스트 키 확인 질문에 답할 수 없습니다. Movarr를 실행하는 계정으로 수동 `ssh user@host` 접속을 1회 수행해 `~/.ssh/known_hosts`에 등록하세요.
2. **원격 Windows OpenSSH 서버(`Administrators` 그룹)**: 대상 SSH 계정이 Windows `Administrators` 그룹에 속하면 OpenSSH는 기본적으로 `~/.ssh/authorized_keys`를 무시합니다. 공개 키를 `C:\ProgramData\ssh\administrators_authorized_keys`에 넣고, `SYSTEM`과 `Administrators`만 읽을 수 있도록 권한을 제한하세요:
   ```powershell
   icacls.exe "C:\ProgramData\ssh\administrators_authorized_keys" /inheritance:r /grant "Administrators:F" /grant "SYSTEM:F"
   ```
3. **Windows 서비스(`SYSTEM` 계정)로 Movarr 실행 시**: `SYSTEM` 서비스 프로필은 개인 계정의 `%USERPROFILE%\.ssh\` 폴더를 공유하지 않습니다. 반드시 `MOVE_SSH_KEY`에 절대 경로(예: `C:\Users\you\.ssh\id_ed25519`)를 명시하고 서비스 계정에 읽기 권한을 부여하세요.
4. **`ssh_windows` 이동 후 Radarr / Sonarr에서 파일이 `Missing`으로 표시될 때 (NTFS ACL)**: Windows에서 같은 드라이브 간 `Move-Item`은 원본 폴더의 ACL을 그대로 유지합니다. Movarr는 이동 직후 `icacls <dst> /reset /T /C /Q`를 자동 실행해 목적지 `MEDIA_DIR` 부모 폴더의 상속 권한을 따르도록 합니다. Windows의 `Media` 루트 폴더에 SMB/NFS 공유가 읽을 수 있는 상속 권한(`(OI)(CI)`)이 적용되어 있는지 확인하세요 (예: 공개 공유라면 `icacls "D:\Shares\Media" /grant "*S-1-1-0:(OI)(CI)F" /T /C /Q`).
