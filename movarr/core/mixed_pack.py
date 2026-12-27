"""Detect release folders that mix TV episodes with movies and describe how to split them."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from .parser import is_sample_video, sanitize_path_segment
from .title_parser import _BONUS_VIDEO_RE, _SPLIT_MOVIE_PART_RE, TitleParseResult, parse_folder

_MOVIE_MARKER_RE = re.compile(
    r"(?<![A-Za-z])(?:movies?|gekijou?ban)(?![A-Za-z])|劇場版|剧场版|극장판",
    re.IGNORECASE,
)
# "Movie 2" / "劇場版 3": the number belongs to the movie, not to an episode
_NUMBERED_MOVIE_RE = re.compile(rf"(?:{_MOVIE_MARKER_RE.pattern})[\s._\-]*\d{{1,3}}(?!\d)", re.IGNORECASE)
_EXPLICIT_EPISODE_RE = re.compile(r"(?<![A-Za-z0-9])S\d{1,2}[\s._\-]*E\d{1,3}", re.IGNORECASE)
MIN_EPISODES = 2


@dataclass
class MoviePiece:
    """One movie inside a mixed pack: a whole subfolder, or loose files that share its name."""

    kind: str  # "folder" | "files"
    path: str  # Folder to detach ("folder") or parent folder of the files ("files"), relative to the pack
    files: list[str]  # File names under `path` ("files" only)
    main_video: str  # Relative path of the video used for classification
    videos: list[str]  # Every video that leaves the pack with this piece
    inbox_name: str  # Top-level Inbox folder name for the detached piece


@dataclass
class MixedPackPlan:
    pieces: list[MoviePiece] = field(default_factory=list)

    @property
    def excluded_videos(self) -> frozenset[str]:
        return frozenset(v for p in self.pieces for v in p.videos)


def _has_movie_marker(rel: str) -> bool:
    """Check the filename and its direct parent folder (never the pack folder itself)."""
    p = PurePosixPath(rel)
    parent = p.parent.name
    return bool(_MOVIE_MARKER_RE.search(p.stem) or (parent and _MOVIE_MARKER_RE.search(parent)))


def _video_kind(rel: str, parsed: TitleParseResult, *, is_sample: bool) -> str:
    """Return "extra", "episode", "movie", or "unknown" for one video."""
    # Case 1: Specials, OVAs, samples, and other bonus clips
    if is_sample or parsed.is_special or _BONUS_VIDEO_RE.search(rel):
        return "extra"
    marker = _has_movie_marker(rel)
    stem = PurePosixPath(rel).stem
    if _NUMBERED_MOVIE_RE.search(stem) and not _EXPLICIT_EPISODE_RE.search(stem):
        return "movie"
    # Case 2: TV episode (episode number, or a TV marker without any movie marker)
    if parsed.episode_hint or (parsed.is_tv and not marker):
        return "episode"
    # Case 3: Movie candidate
    if marker or parsed.year:
        return "movie"
    # Case 4: Unknown -> stays with the TV part
    return "unknown"


def _is_under(rel: str, folder: str) -> bool:
    return rel.startswith(folder + "/")


def _piece_inbox_name(folder_name: str, main_stem: str) -> str:
    """Prefer the original folder name unless it is only a generic marker such as "Movie 2"."""
    rest = _MOVIE_MARKER_RE.sub("", folder_name)
    generic = not any(ch.isalpha() for ch in rest)
    return sanitize_path_segment(main_stem if generic else folder_name)


def plan_mixed_pack(path: Path, video_exts: set[str] | frozenset[str]) -> MixedPackPlan | None:
    """Return the movies to detach when `path` holds 2+ TV episodes and at least one movie candidate."""
    if not path.is_dir():
        return None
    all_files: list[str] = []
    for root, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "_MovarrLinks")
        for fn in sorted(files):
            if not fn.startswith("."):
                all_files.append((Path(root) / fn).relative_to(path).as_posix())
    videos = [r for r in all_files if PurePosixPath(r).suffix.lower() in video_exts]
    if len(videos) <= MIN_EPISODES:
        return None

    parsed = parse_folder(videos, video_exts=video_exts)
    kinds = {r: _video_kind(r, parsed[r], is_sample=is_sample_video(path / r)) for r in videos}
    if sum(k == "episode" for k in kinds.values()) < MIN_EPISODES:
        return None

    # Multi-part movies (CD1/CD2) in the same folder form a single group
    groups: dict[tuple[str, str], list[str]] = {}
    for rel in videos:
        if kinds[rel] == "movie":
            p = PurePosixPath(rel)
            key = _SPLIT_MOVIE_PART_RE.sub("", p.stem).strip(" .-_") or p.stem
            groups.setdefault((p.parent.as_posix(), key.lower()), []).append(rel)
    if not groups:
        return None

    main_videos = [r for r in videos if kinds[r] != "extra"]
    plan = MixedPackPlan()
    for (parent, _), members in groups.items():
        main = PurePosixPath(members[0])
        main_stem = main.stem
        if len(members) > 1:
            main_stem = _SPLIT_MOVIE_PART_RE.sub("", main_stem).strip(" .-_") or main_stem

        # Highest subfolder whose main videos all belong to this movie
        folder = ""
        cur = main.parent
        while cur.as_posix() != ".":
            if any(_is_under(r, cur.as_posix()) and r not in members for r in main_videos):
                break
            folder = cur.as_posix()
            cur = cur.parent

        if folder:
            plan.pieces.append(
                MoviePiece(
                    kind="folder",
                    path=folder,
                    files=[],
                    main_video=members[0],
                    videos=[r for r in videos if _is_under(r, folder)],
                    inbox_name=_piece_inbox_name(PurePosixPath(folder).name, main_stem),
                )
            )
            continue

        # Shared folder: take the video plus same-named companions (.ass, .mka, ...)
        prefixes = tuple(PurePosixPath(m).stem + "." for m in members)
        names = [
            PurePosixPath(r).name
            for r in all_files
            if PurePosixPath(r).parent.as_posix() == parent and PurePosixPath(r).name.startswith(prefixes)
        ]
        plan.pieces.append(
            MoviePiece(
                kind="files",
                path="" if parent == "." else parent,
                files=names,
                main_video=members[0],
                videos=list(members),
                inbox_name=sanitize_path_segment(main_stem),
            )
        )
    if any(not p.inbox_name for p in plan.pieces):
        return None
    return plan


def split_link_plans(pack: Path, splits: list[dict[str, Any]]) -> list[list[tuple[str, str]]]:
    """Assign every file of `pack` to one split record, as (path in pack, path in the linked folder) pairs."""
    plans: list[list[tuple[str, str]]] = [[] for _ in splits]
    rest_idx = next(i for i, s in enumerate(splits) if s.get("kind") == "rest")
    for root, dirs, files in os.walk(pack):
        dirs.sort()
        for fn in sorted(files):
            rel = (Path(root) / fn).relative_to(pack).as_posix()
            target, dst = rest_idx, rel
            for i, s in enumerate(splits):
                base = str(s.get("path") or "")
                if s.get("kind") == "folder" and _is_under(rel, base):
                    target, dst = i, rel[len(base) + 1 :]
                    break
                if s.get("kind") == "files" and rel in {f"{base}/{f}" if base else f for f in s.get("files") or []}:
                    target, dst = i, fn
                    break
            plans[target].append((rel, dst))
    return plans


def load_split(raw: Any) -> dict[str, Any]:
    """Decode the split record stored in the DB or .movarr.json ({} when the item was never split)."""
    if isinstance(raw, dict):
        return dict(raw)
    try:
        val = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    return val if isinstance(val, dict) else {}


def dump_split(split: dict[str, Any] | None) -> str:
    return json.dumps(split, ensure_ascii=False) if split else ""
