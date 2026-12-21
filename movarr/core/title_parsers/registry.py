"""Title parser registry, venv/Docker-guarded package installer, and SQLite Docker auto-restore."""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import json
import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .aniparse import AniparseTitleParser
from .anitopy import AnitopyTitleParser
from .base import BaseTitleParser
from .builtin import BuiltinTitleParser
from .custom import CustomModuleTitleParser
from .guessit import GuessitTitleParser
from .ptn import PtnTitleParser
from .ptt import PttTitleParser

if TYPE_CHECKING:
    from ..state import StateStore

log = logging.getLogger("movarr.title_parser")

# Cache key is the injected adult keyword tuple, or None for built-in default patterns.
_KeywordsKey = tuple[str, ...] | None
_BUILTIN_SINGLETONS: dict[_KeywordsKey, BuiltinTitleParser] = {}
_ADAPTER_SINGLETONS: dict[tuple[str, _KeywordsKey], BaseTitleParser] = {}


def _adult_keywords_key(adult_keywords: list[str] | None) -> _KeywordsKey:
    if adult_keywords is None:
        return None
    return tuple(str(x) for x in adult_keywords)


def _builtin_parser(adult_keywords: list[str] | None) -> BuiltinTitleParser:
    key = _adult_keywords_key(adult_keywords)
    cached = _BUILTIN_SINGLETONS.get(key)
    if cached is None:
        cached = BuiltinTitleParser(adult_keywords=adult_keywords)
        _BUILTIN_SINGLETONS[key] = cached
    return cached

# Strict whitelist of optional parser IDs -> (python_import_name, pip_package_name)
OPTIONAL_PARSER_PACKAGES: dict[str, tuple[str, str]] = {
    "guessit": ("guessit", "guessit"),
    "aniparse": ("aniparse", "aniparse"),
    "anitopy": ("anitopy", "anitopy"),
    "ptt": ("PTT", "parsett"),
    "ptn": ("PTN", "parse-torrent-name"),
}


def is_package_available(module_name: str) -> bool:
    return importlib.util.find_spec(module_name) is not None


def is_docker_env() -> bool:
    """Return True when running inside a Docker container."""
    return Path("/.dockerenv").exists()


def can_self_install_packages() -> bool:
    """Allow in-app pip install only inside a Python venv or Docker container (never global system Python)."""
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    return in_venv or is_docker_env()


# Official source repository URLs for optional title parsers (shown as icon links in WebUI)
PARSER_REPO_URLS: dict[str, str] = {
    "guessit": "https://github.com/guessit-io/guessit",
    "aniparse": "https://github.com/MeGaNeKoS/Aniparse",
    "anitopy": "https://github.com/igorcmoura/anitopy",
    "ptt": "https://github.com/dreulavelle/PTT",
    "ptn": "https://github.com/divijbindlish/parse-torrent-name",
}


def list_title_parser_options() -> list[dict[str, Any]]:
    """Return metadata for all title parser backends, including whether optional packages are installed."""
    allow_install = can_self_install_packages()

    def _opt(pid: str, label: str) -> dict[str, Any]:
        spec = OPTIONAL_PARSER_PACKAGES.get(pid)
        repo_url = PARSER_REPO_URLS.get(pid, "")
        if not spec:
            return {
                "id": pid,
                "label": label,
                "available": True,
                "install_hint": "",
                "can_install": False,
                "repo_url": repo_url,
            }
        mod_name, pip_pkg = spec
        avail = is_package_available(mod_name)
        return {
            "id": pid,
            "label": label,
            "available": avail,
            "install_hint": f"pip install {pip_pkg}",
            "can_install": bool(not avail and allow_install),
            "repo_url": repo_url,
        }

    return [
        _opt("builtin", "Built-in (Default)"),
        _opt("guessit", "GuessIt"),
        _opt("aniparse", "Aniparse"),
        _opt("anitopy", "Anitopy"),
        _opt("ptt", "PTT / Parsett"),
        _opt("ptn", "PTN"),
        _opt("custom", "Custom Python Module"),
    ]


async def install_title_parser_package(parser_id: str) -> tuple[bool, str, int]:
    """Install a whitelisted optional title parser package into the active venv/Docker environment.

    Returns (ok, detail, http_status_code).
    """
    pid = str(parser_id or "").strip().lower()
    spec = OPTIONAL_PARSER_PACKAGES.get(pid)
    # Case 1: Unknown or non-installable parser ID
    if not spec:
        return False, f"Unknown or non-installable title parser: {pid}", 404
    # Case 2: Refuse installation in global system Python to avoid polluting host environment
    if not can_self_install_packages():
        return (
            False,
            "In-app package installation is disabled outside a Python venv or Docker container.",
            403,
        )

    mod_name, pip_pkg = spec
    if is_package_available(mod_name):
        return True, f"{pip_pkg} is already installed.", 200

    log.info("Installing optional title parser package '%s' via %s -m pip ...", pip_pkg, sys.executable)
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-input",
            pip_pkg,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        raw_out, _ = await asyncio.wait_for(proc.communicate(), timeout=180)
    except asyncio.TimeoutError:
        return False, f"Timed out while installing {pip_pkg}.", 504
    except Exception as exc:
        return False, f"Failed to run pip: {exc}", 500

    output = (raw_out or b"").decode("utf-8", errors="replace").strip()
    if proc.returncode != 0:
        tail = output.splitlines()[-1] if output else f"pip exited with code {proc.returncode}"
        log.warning("pip install %s failed (rc=%s): %s", pip_pkg, proc.returncode, tail)
        return False, f"pip install {pip_pkg} failed: {tail}", 400

    importlib.invalidate_caches()
    for cache_key in [key for key in _ADAPTER_SINGLETONS if key[0] == pid]:
        _ADAPTER_SINGLETONS.pop(cache_key, None)
    if not is_package_available(mod_name):
        return False, f"Installed {pip_pkg}, but module '{mod_name}' was not found. Restart may be required.", 500
    log.info("Successfully installed optional title parser package '%s'.", pip_pkg)
    return True, f"Installed {pip_pkg} successfully!", 200


_INSTALLED_PARSERS_META_KEY = "installed_title_parsers"


def get_recorded_title_parsers(state: "StateStore") -> list[str]:
    """Read the list of user-installed optional title parser IDs persisted in SQLite meta."""
    raw = state.get_meta(_INSTALLED_PARSERS_META_KEY, "[]")
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x).strip().lower() for x in parsed if str(x).strip().lower() in OPTIONAL_PARSER_PACKAGES]
    except Exception:
        pass
    return []


def record_installed_title_parser(state: "StateStore", parser_id: str) -> None:
    """Persist an installed optional title parser ID into SQLite meta (deduplicated)."""
    pid = str(parser_id or "").strip().lower()
    if pid not in OPTIONAL_PARSER_PACKAGES:
        return
    current = get_recorded_title_parsers(state)
    if pid not in current:
        current.append(pid)
        state.set_meta(_INSTALLED_PARSERS_META_KEY, json.dumps(current))


async def sync_installed_title_parsers(state: "StateStore") -> None:
    """Reconcile SQLite-recorded optional title parsers on startup.

    - Case 1 (Docker): Automatically reinstall any missing recorded parser packages so container recreation preserves them.
    - Case 2 (Non-Docker): Do NOT auto-install; prune missing entries from SQLite so WebUI accurately shows Not Installed.
    """
    recorded = get_recorded_title_parsers(state)
    if not recorded:
        return

    # Case 1: Docker container -> auto-restore missing recorded packages
    if is_docker_env():
        for pid in recorded:
            mod_name, _ = OPTIONAL_PARSER_PACKAGES[pid]
            if not is_package_available(mod_name):
                ok, detail, _ = await install_title_parser_package(pid)
                if ok:
                    log.info("[Docker restore] %s", detail)
                else:
                    log.warning("[Docker restore] Failed to restore %s: %s", pid, detail)
        return

    # Case 2: Non-Docker host/venv -> prune entries that are no longer installed
    still_installed = [
        pid for pid in recorded if is_package_available(OPTIONAL_PARSER_PACKAGES[pid][0])
    ]
    if still_installed != recorded:
        state.set_meta(_INSTALLED_PARSERS_META_KEY, json.dumps(still_installed))


def resolve_title_parser(
    mode: str = "builtin",
    custom_path: str = "",
    *,
    adult_keywords: list[str] | None = None,
) -> BaseTitleParser:
    """Resolve the active title parser backend, falling back safely to Built-in if unavailable.

    `adult_keywords` is injected at construction so parsers stay independent of Movarr settings.
    Omit it (None) to use built-in adult patterns only.
    """
    selected = str(mode or "builtin").strip().lower()
    keywords_key = _adult_keywords_key(adult_keywords)
    # Case 1: Custom Python file plugin (reloads automatically when file mtime changes)
    if selected == "custom":
        if custom_path.strip():
            return CustomModuleTitleParser(custom_path, adult_keywords=adult_keywords)
        return _builtin_parser(adult_keywords)

    # Case 2: Optional external adapter (cached singleton if package is installed)
    if selected in ("guessit", "aniparse", "anitopy", "ptt", "ptn"):
        cache_key = (selected, keywords_key)
        if cache_key in _ADAPTER_SINGLETONS:
            return _ADAPTER_SINGLETONS[cache_key]
        try:
            adapter: BaseTitleParser
            if selected == "guessit":
                adapter = GuessitTitleParser(adult_keywords=adult_keywords)
            elif selected == "aniparse":
                adapter = AniparseTitleParser(adult_keywords=adult_keywords)
            elif selected == "anitopy":
                adapter = AnitopyTitleParser(adult_keywords=adult_keywords)
            elif selected == "ptt":
                adapter = PttTitleParser(adult_keywords=adult_keywords)
            else:
                adapter = PtnTitleParser(adult_keywords=adult_keywords)
            _ADAPTER_SINGLETONS[cache_key] = adapter
            return adapter
        except ImportError:
            log.warning("Optional title parser %r is not installed; falling back to built-in parser.", selected)
            return _builtin_parser(adult_keywords)

    # Case 3: Built-in default parser
    return _builtin_parser(adult_keywords)
