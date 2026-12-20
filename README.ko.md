<div align="center">
  <h1>Movarr</h1>
  <p><strong>셀프호스팅 미디어 Inbox, 이제 자동으로 정리하세요.</strong><br />완료된 영화·드라마·애니메이션을 TMDB · IMDb · AI로 자동 분류해 Plex · Radarr · Sonarr 라이브러리로 안전하게 이동하며, 모호한 항목은 봇과 WebUI에서 원클릭으로 검토할 수 있습니다.</p>

  <p>
    <a href="https://github.com/merrystar/movarr/releases"><img src="https://img.shields.io/github/v/release/merrystar/movarr?style=flat-square&color=0284c7" alt="Release" /></a>
    <a href="https://github.com/merrystar/movarr/pkgs/container/movarr"><img src="https://img.shields.io/badge/GHCR-ghcr.io%2Fmerrystar%2Fmovarr-0f172a?style=flat-square&logo=docker&logoColor=38bdf8" alt="Docker GHCR" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-16a34a?style=flat-square" alt="License: MIT" /></a>
    <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
    <img src="https://img.shields.io/badge/Svelte-5-ff3e00?style=flat-square&logo=svelte&logoColor=white" alt="Svelte 5" />
  </p>

  <p>
    <a href="README.md">English</a> | <strong>한국어</strong>
    &nbsp;&bull;&nbsp;
    <a href="docs/QUICKSTART.ko.md">빠른 시작 가이드</a>
    &nbsp;&bull;&nbsp;
    <a href="#스크린샷">스크린샷</a>
    &nbsp;&bull;&nbsp;
    <a href="#빠른-시작">Docker 설치</a>
  </p>
</div>

---

### 왜 Movarr인가요?

- **정확한 자동 분류, 무리한 추측 금지** — 다국어·복합 제목 파서, **TMDB & IMDb**, 순서형 **AI 폴백 체인**을 결합합니다. 신뢰도가 높은 항목은 자동으로 이동하고, 모호한 항목은 **WebUI · Discord · Telegram · Slack · ntfy**에서 원클릭으로 검토·승인할 수 있습니다.
- **실전 토렌트·NAS 환경에 최적화** — 진행 중인 Transmission / qBittorrent 다운로드를 보호하고, 시딩 유지를 위한 `symlink`, 원격 NAS 즉시 이동용 `ssh_linux` / `ssh_windows`, 그리고 잘못 이동된 항목을 즉시 복구하는 **이동 되돌리기**(Undo)를 제공합니다.
- **미디어 스택 원스톱 연동** — `.plexmatch` 힌트 자동 생성, Plex TV 국가/연도 하위 폴더 등록 및 부분 스캔, **Radarr / Sonarr** 자동 등록까지 일괄 처리합니다.

> **Movarr가 처음이신가요?** Docker Compose 설치, IMDb(OMDb) 등록, 전용 Decision AI 및 무료 티어 제공자 안내, Plex 팁, SSH/Discord 문제 해결이 담긴 [**빠른 시작 및 설정 가이드**](docs/QUICKSTART.ko.md)를 읽어 보세요.

### 홈 서버에서 Movarr의 위치

Movarr는 다운로드 클라이언트와 미디어 라이브러리 사이에 놓입니다. 릴리스를 검색하거나 받아 오지는 않으며, Inbox에 들어온 파일이 무엇인지 알아내 나머지 미디어 스택이 기대하는 위치로 정리합니다.

```mermaid
flowchart LR
    You(["사용자<br/>마그넷 · .torrent"]) --> DL["다운로드 클라이언트<br/>Transmission · qBittorrent"]
    DL --> Inbox[("Inbox 폴더")]
    Inbox --> Movarr["<b>Movarr</b><br/>분류 · 이동 · 태그"]
    Movarr --> Media[("미디어 폴더")]
    Media --> Plex["Plex<br/>감상"]
    Movarr -. "부분 스캔" .-> Plex
    Movarr -. "등록" .-> Arr["Radarr · Sonarr<br/>라이브러리 관리"]
    Arr -.-> Bazarr["Bazarr<br/>자막"]
    style Movarr fill:#0284c7,stroke:#0369a1,color:#ffffff
```

## 스크린샷

### 대기열 및 실시간 다운로드
진행 중인 Transmission / qBittorrent 다운로드를 모니터링하고, 마그넷이나 `.torrent` 파일을 바로 추가하며, 수동 분류가 필요한 항목을 검토할 수 있습니다.

![대기열 및 다운로드](docs/images/screenshot-queue-ko.png)

### 분류 기록
이동 완료된 항목의 TMDB/IMDb 매칭 내역을 확인하고, 상태별로 필터링하거나 **되돌리기**(Undo)로 언제든 Inbox로 복구할 수 있습니다.

![분류 기록](docs/images/screenshot-history-ko.png)

### 유지보수 작업 및 크론 스케줄링
Inbox 스캔, 미디어 재정리, Plex 동기화, `.plexmatch`, Radarr/Sonarr 등록을 **미리 보기**(Dry Run)로 먼저 확인하거나 크론 스케줄로 자동화할 수 있습니다.

![유지보수 작업](docs/images/screenshot-jobs-ko.png)

### 인터랙티브 봇 (Discord)
이동 완료 알림을 바로 받아 보고, 모호한 항목은 Discord · Telegram · Slack · ntfy에서 원클릭 버튼으로 즉시 분류할 수 있습니다.

![Discord 인터랙티브 봇](docs/images/screenshot-discord-ko.png)

## 설치

자세한 설치 방법은 [**빠른 시작 및 설정 가이드**](docs/QUICKSTART.ko.md#1-%EC%84%A4%EC%B9%98)를 참고하세요.

- **Docker Compose (추천)** — 멀티아키텍처 `ghcr.io/merrystar/movarr:latest` 이미지 (`linux/amd64`, `linux/arm64`)
- **Python 가상환경** — Linux / macOS / Windows (릴리스 첨부 `movarr-static.tar.gz` 번들 또는 직접 빌드)
- **Linux `systemd` 서비스** — 바로 사용할 수 있는 [`movarr.service`](movarr.service) 유닛 파일 포함

실행 후 브라우저에서 **`http://localhost:8787`**을 열면 첫 실행 **초기 설정 마법사**가 시작되며, API 문서는 **`http://localhost:8787/api/docs`**에서 확인할 수 있습니다.

## 주요 기능

| 영역 | 핵심 기능 |
|---|---|
| **3단계 분류 파이프라인** | 플러그형 제목 파서 폴백(`내장`, `GuessIt`, `Aniparse`, `Anitopy`, `PTT`, `PTN`, 커스텀 `.py`) → 우선순위를 지정할 수 있는 독립 **TMDB & IMDb(OMDb)** 제공자 → 순서형 **멀티 AI 폴백 체인**(`Gemini Decisions`, `Jev`, `OpenAI Decisions`, `OpenAI-Compatible`, `Anthropic Claude`) → 수동 검토 |
| **안전 이동 및 되돌리기** | 열려 있는 쓰기 핸들 감지(Linux `/proc`), 연속 무변화 안정성 스캔, 진행 중 토렌트 보호, `local` / `symlink` / `ssh_linux` / `ssh_windows` 백엔드, 다른 디스크 간 복사 무결성 검증, `.plexmatch` 보존, 자립형 `.movarr.json` 복구, 원클릭 **이동 되돌리기** |
| **자유로운 폴더 템플릿 빌더** | `{country}`, `{country_local}`, `{country_code}`, `{region}`, `{year}`, `{genre}`, `{title}`, `{tmdb_id}`, `{imdb_id}` 토큰을 조합해 다중 계층 경로와 Plex/Jellyfin 표준 폴더명 자동 생성 |
| **유지보수 작업** | `Inbox 지금 스캔`, `기존 Inbox 항목 처리`, `기존 미디어 가져오기`, `메타데이터 새로고침`, `미디어 재정리`, `Plex 라이브러리 동기화`, `.plexmatch 파일 동기화`, `Radarr & Sonarr 동기화`, `DB · 파일 시스템 동기화` — 모두 `미리 보기`, 실시간 진행률, 5필드 **크론 스케줄링** 지원 |
| **봇 및 알림** | **Discord**, **Telegram**, **Slack**, **ntfy** 인터랙티브 분류 버튼 및 마그넷/`.torrent` 추가; **Bark**, **Discord Webhook**, **Gotify**, **Pushover**, **Telegram**, **ntfy**, **Slack** 단방향 푸시 알림 |
| **미디어 스택 연동** | **Transmission & qBittorrent**(v5.2+ 무상태 API 키 인증 지원), **Plex** 부분 스캔 및 TV 하위 폴더 위치 동기화, **Radarr / Sonarr** v3 자동 등록(이를 통해 **Bazarr** 자막 연동 — Bazarr와 직접 연동하지는 않음) |
| **모던 WebUI** | FastAPI + Svelte 5 + Tailwind CSS v4, 초기 설정 마법사, 세션 쿠키 인증, 자동/라이트/다크 테마, **영어 & 한국어** 다국어, `/api/docs` OpenAPI 문서 |

## 이동 백엔드 (Move Backends)

셀프호스팅 저장소 구성은 환경마다 다릅니다. Movarr는 파일 이동 방식을 플러그형 **Move Backend**(`MOVE_BACKEND`)로 분리해, 저장소가 어떻게 연결되어 있든 스캔·분류·`.movarr.json` 추적·원클릭 되돌리기가 동일하게 동작합니다.

| `MOVE_BACKEND` | 이동 방식 | 추천 환경 |
|---|---|---|
| **`local`** | 동일 볼륨 즉시 원자적 이동(`os.replace`), 다른 파일시스템 간 무결성 검증 복사 후 삭제 | 단일 서버 · Docker 단일 상위 마운트 |
| **`symlink`** | Inbox 원본은 그대로 두고 `MEDIA_DIR`에 파일별 상대 심볼릭 링크 생성 | 프라이빗 트래커 시딩 유지 + 깔끔한 Plex 라이브러리 |
| **`ssh_linux`** | NAS에 SSH로 접속해 원격 볼륨 내 즉시 `mv` 실행 (네트워크 복사 트래픽 0) | Linux NAS + 별도 Linux 미디어 서버 |
| **`ssh_windows`** | SSH + PowerShell `Move-Item` 즉시 이동 + NTFS 상속 권한(ACL) 자동 복구 (50GB 리먹스도 즉시 이동) | Windows SMB/NFS NAS + Linux LXC / Docker 미디어 서버 |

## Plex 매칭 힌트 (`.plexmatch`)

Movarr는 Plex [`.plexmatch`](https://support.plex.tv/articles/plexmatch/) 힌트 파일을 자동 생성하여, `symlink` 시딩이나 다중 시즌·OVA 합본 애니메이션처럼 **원본 파일명과 폴더 구조를 전혀 건드리지 않고도** Plex가 작품과 스페셜 회차를 정확히 인식하도록 돕습니다.

- **파일명 변경 없는 정확한 작품 매칭**: 항목 이동 시 및 **작업 → `.plexmatch` 파일 동기화**로 각 미디어·시리즈 폴더에 `title`, `tmdbid`, `imdbid`를 자동 기록합니다.
- **파일별 에피소드 매핑 (`S01E01`, `S01E01-E02`, `S00E01` / `SP01`)**: 정규 회차는 자동 감지하고, OVA·단편·스페셜처럼 순서가 애매한 파일은 임의로 추측하지 않아 오매핑을 방지합니다.
- **WebUI 편집 모달 (**기록 → `.plexmatch`**)**: 작품별로 파일별 에피소드 매핑을 켜고 끌 수 있으며, 하위 폴더별 순번 일괄 채우기(예: 단편 `S00E01`–`S00E12`, OVA `S00E13`–`S00E14`), 중복 슬롯 경고(`SP01` = `S00E01`), 실시간 미리보기, 저장 시 Plex 부분 새로고침까지 한 번에 지원합니다.
- **사용자 커스텀 규칙 보존**: Movarr 관리 블록을 항상 위쪽에 두고 사용자가 그 아래에 직접 작성한 규칙을 보존하므로, Plex의 뒤쪽 우선(last-one-wins) 규칙에 따라 사용자 지정 항목이 항상 우선하며 재동기화 후에도 유지됩니다.

```text
title: 건어물 여동생! 우마루짱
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

## 실전 활용법

<details>
<summary><strong>1. 프라이빗 트래커 시딩을 유지하면서 깔끔한 Plex 라이브러리 만들기 (<code>symlink</code>)</strong></summary>

- **상황**: 토렌트 시딩을 유지해야 해서 Inbox 원본 파일명과 폴더 구조를 바꿀 수 없는 경우
- **활용**:
  1. `MOVE_BACKEND=symlink`로 설정합니다.
  2. 카테고리별 **작품 폴더로 감싸기 및 이름 변경**을 켜고 템플릿을 `{title} ({year}) {tmdb-{tmdb_id}}`로 지정합니다.
  3. Movarr가 `MEDIA_DIR`에 깔끔한 작품 폴더 + `.plexmatch` + 파일별 상대 심볼릭 링크를 생성하고, Inbox 원본과 시딩은 그대로 유지합니다.
  4. 나중에 탐색기에서 수동 이동해 링크가 깨져도 **작업 → DB · 파일 시스템 동기화** 한 번으로 자동 복구할 수 있습니다.

</details>

<details>
<summary><strong>2. Windows NAS 저장소 + Linux LXC / Docker 미디어 서버 구성 (<code>ssh_windows</code>)</strong></summary>

- **상황**: 대용량 저장소는 Windows Server(NFS/SMB 공유)에 있고, Plex · Movarr · 다운로더는 Linux 컨테이너/VM에서 구동하는 경우
- **활용**:
  1. `MOVE_BACKEND=ssh_windows`와 `MOVE_SSH_HOST` · `MOVE_SSH_USER` · `MOVE_SSH_KEY`를 설정합니다.
  2. 스캔·분류·`.plexmatch`/`.movarr.json` 작성은 로컬 마운트에서 빠르게 처리하고, 대용량 이동만 SSH로 Windows 볼륨 내 즉시 이동(`Move-Item` + 상속 권한 복구)을 실행합니다.
  3. 50GB 블루레이 립도 네트워크 복사 트래픽 없이 즉시 정리됩니다.

</details>

<details>
<summary><strong>3. 국가 · 연도별 다국적 드라마 / 애니메이션 계층화 및 Plex 자동 동기화</strong></summary>

- **상황**: 한국 드라마, 미국 드라마, 일본 애니메이션이 함께 유입될 때 `Animations/{country}`, `TV Shows/{country}/{year}` 형식으로 정리하려는 경우
- **활용**:
  1. 카테고리별 **대상 경로 템플릿**에 `{country}`, `{region}`, `{year}`, `{genre}` 토큰을 조합합니다.
  2. **설정 → 연동 → Plex**에서 TV/애니 카테고리를 Plex TV 라이브러리에 매핑하면, 새 국가·연도 하위 폴더가 생길 때마다 Plex 라이브러리 위치에 자동 등록하고 부분 스캔까지 실행합니다.
  3. 나중에 폴더 구조를 바꿔도 **작업 → 미디어 재정리**에서 **미리 보기**로 확인한 뒤 기존 라이브러리 전체를 안전하게 재정리할 수 있습니다.

</details>

<details>
<summary><strong>4. 수동 토렌트 다운로드 + Radarr · Sonarr · Bazarr 자동 자막 파이프라인</strong></summary>

- **상황**: 토렌트는 수동으로 다운로드하되, Bazarr 자막 다운로드와 메타데이터 관리는 자동화하려는 경우
- **활용**:
  1. **설정 → 연동 → Radarr / Sonarr**에 원하는 카테고리·국가 규칙(예: 해외 영화/드라마)을 등록합니다.
  2. Movarr가 미디어를 분류·이동할 때 Radarr/Sonarr에 `monitored=false`로 자동 등록하고 즉시 스캔을 트리거하므로, Bazarr가 곧바로 한국어/영어 자막을 내려받습니다.
  3. Movarr는 Bazarr와 직접 통신하지 않습니다. Bazarr는 평소처럼 같은 Radarr/Sonarr에 연결해 두기만 하면 됩니다.

</details>

<details>
<summary><strong>5. 모호한 항목을 모바일에서 원터치로 분류</strong></summary>

- **상황**: 릴리즈명이 특이하거나 신뢰도가 낮은 항목이 유입되었을 때 PC에 직접 접속하기 어려운 경우
- **활용**:
  1. **Discord**, **Telegram**, **Slack**, **ntfy** 중 원하는 인터랙티브 봇을 연동합니다.
  2. 모호한 항목은 대기열에 보류되면서 휴대폰으로 추천 카테고리와 승인 버튼이 전송되며, 버튼 클릭 한 번으로 즉시 이동됩니다.
  3. 잘못 분류했더라도 WebUI 기록 탭에서 언제든 **되돌리기**(Undo)하거나 **재분류**할 수 있습니다.

</details>

## CLI 옵션

```bash
./venv/bin/python movarr.py --env-file ./.env     # 사용자 지정 .env 경로 (기본값: ./.env)
./venv/bin/python movarr.py --dry-run             # 실제 이동 없이 Inbox 분류 결과 미리 보기
./venv/bin/python movarr.py --include-existing    # 첫 실행 시 기존 Inbox 항목까지 함께 처리
./venv/bin/python movarr.py --reorganize-media    # 기존 미디어 폴더 재정리 (--dry-run 지원)
./venv/bin/python movarr.py --once                # 스캔 1회만 실행하고 종료
```

## 동작 흐름

```mermaid
%%{init: {'flowchart': {'padding': 10, 'nodeSpacing': 28, 'rankSpacing': 26}, 'themeVariables': {'fontSize': '12px'}}}%%
flowchart TD
    subgraph Intake["1. 스캔 및 분류"]
        direction LR
        Inbox(["Inbox 폴더<br/>완료된 다운로드"]) --> Parser["제목 파서<br/>내장 · 서드파티"]
        Parser --> Meta["메타데이터 조회<br/>TMDB · IMDb (OMDb)"]
    end

    Intake --- c1(["높은 신뢰도"]) --> Move
    Intake --- c2(["모호함"]) --> AI["2. AI 폴백 체인<br/>Gemini · Jev · OpenAI · Ollama"]
    AI --- c3(["높은 신뢰도"]) --> Move
    AI --- c4(["확인 필요"]) --> Manual["3. 수동 검토<br/>WebUI · Discord · Telegram · Slack · ntfy"]
    Manual --> Move

    Move["4. 파일 정리 및 태깅<br/>안전 이동 · Symlink · SSH + .plexmatch"]

    Move --> Plex["Plex<br/>부분 라이브러리 스캔"]
    Move --> Arr["Radarr & Sonarr<br/>경로 동기화 · 재스캔"]
    Move --> DL["Transmission & qBittorrent<br/>경로 이동 · 정리"]
```

> **설계 철학 (무리한 추측보다 안전한 분류):** Movarr는 모든 파일을 억지로 자동 매칭하는 스크래퍼가 아니라 **안전한 Inbox 라우터**로 설계되었습니다. 일반적인 단일 작품 영화·드라마·애니메이션은 TMDB/IMDb로 자동 매칭해 이동하고, 다작품 합본 팩이나 띄어쓰기 없는 VOD 파일명처럼 모호한 항목은 Plex · Radarr · Sonarr 오탐을 막기 위해 AI 분류 또는 원터치 수동 승인으로 안전하게 넘깁니다.

## 프로젝트 구조

```text
movarr/
├── movarr.py                  # 최상위 실행 스크립트
├── Dockerfile                 # 멀티스테이지 Docker 빌드 (Node 프론트엔드 + Python 런타임)
├── docs/
│   ├── QUICKSTART.md          # 빠른 시작 및 설정 가이드 (영문)
│   ├── QUICKSTART.ko.md       # 빠른 시작 및 설정 가이드 (한국어)
│   └── images/                # WebUI 및 봇 스크린샷
├── movarr/
│   ├── cli.py                 # CLI 진입점
│   ├── engine.py              # 핵심 MovarrEngine (스캔, 이동, 되돌리기, 크론 스케줄러)
│   ├── core/                  # config, state, auth, i18n, title_parser(s), media_meta, stability, mover
│   ├── classifiers/           # pipeline, tmdb, imdb, metadata_router, ai/
│   ├── jobs/                  # scan_inbox, process_existing, reorganize, sync_plex, sync_plexmatch, sync_arr, sync_repair
│   ├── bots/                  # discord, telegram, slack, ntfy, hub
│   ├── integrations/          # clients, downloaders/, notifications
│   ├── locales/               # 백엔드 JSON 번역 (en.json, ko.json)
│   ├── web/                   # FastAPI 서버 + SSE LogBroadcaster
│   └── static/                # 사전 빌드된 Svelte 5 SPA 번들
├── frontend/                  # Vite + Svelte 5 + Tailwind CSS v4 + paraglide-js
├── tests/                     # 단위 테스트 스위트
├── .env.example               # 인프라 및 선택 시크릿 템플릿
├── movarr.service             # systemd 유닛 템플릿
└── requirements.txt           # Python 의존성 목록
```

## 기술 스택 및 개발

**Python 3.10+**, **FastAPI**, **SQLite**, **Svelte 5**, **Tailwind CSS v4**, **paraglide-js**로 구축되었습니다.

```bash
# 프론트엔드 진단 및 프로덕션 빌드 (movarr/static으로 바로 출력)
cd frontend && npm install && npm run check && npm run build

# 백엔드 단위 테스트
python3 -m unittest discover -s tests -v
```

## 라이선스

[MIT License](LICENSE)로 배포됩니다.
