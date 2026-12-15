"""Abstract metadata provider contract and shared title similarity / genre reference tables."""

from __future__ import annotations

import difflib
import re
from abc import ABC, abstractmethod
from typing import Any

_NON_WORD_CHARS_RE = re.compile(r"[^\w\u0300-\u036f\u0900-\u097f\u064b-\u065f\u30fc]+|_")

# Common TMDB genre ID -> English display name (used for legacy ID migration and API fallback)
TMDB_GENRE_NAMES: dict[int, str] = {
    12: "Adventure", 14: "Fantasy", 16: "Animation", 18: "Drama", 27: "Horror",
    28: "Action", 35: "Comedy", 36: "History", 37: "Western", 53: "Thriller",
    80: "Crime", 99: "Documentary", 878: "Science Fiction", 9648: "Mystery",
    10402: "Music", 10749: "Romance", 10751: "Family", 10752: "War",
    10759: "Action & Adventure", 10762: "Kids", 10763: "News", 10764: "Reality",
    10765: "Sci-Fi & Fantasy", 10766: "Soap", 10767: "Talk", 10768: "War & Politics",
}

# Standard IMDb/OMDb genre list (OMDb API has no master genre list endpoint)
IMDB_GENRE_NAMES: tuple[str, ...] = (
    "Action", "Adventure", "Animation", "Biography", "Comedy", "Crime",
    "Documentary", "Drama", "Family", "Fantasy", "Film-Noir", "Game-Show",
    "History", "Horror", "Music", "Musical", "Mystery", "News", "Reality",
    "Romance", "Science Fiction", "Short", "Sport", "Talk", "Thriller",
    "War", "Western",
)

# Normalize pure spelling synonyms across providers without collapsing distinct genres
GENRE_SYNONYM_MAP: dict[str, str] = {
    "sci-fi": "Science Fiction",
    "science fiction": "Science Fiction",
    "reality-tv": "Reality",
    "reality": "Reality",
    "talk-show": "Talk",
    "talk": "Talk",
}


def normalize_genre_name(raw: str | int) -> str:
    """Normalize a genre name or legacy TMDB numeric ID into a canonical display name."""
    if isinstance(raw, int):
        name = TMDB_GENRE_NAMES.get(raw, "")
    else:
        s = str(raw or "").strip()
        if not s:
            return ""
        if s.isdigit():
            name = TMDB_GENRE_NAMES.get(int(s), "")
        else:
            name = s
    if not name:
        return ""
    return GENRE_SYNONYM_MAP.get(name.lower(), name)


def normalize_genre_list(raw_genres: list[Any] | tuple[Any, ...] | None) -> list[str]:
    """Normalize a list of genre names or legacy TMDB IDs into unique canonical names."""
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_genres or []:
        norm = normalize_genre_name(item)
        if not norm:
            continue
        key = norm.lower()
        if key not in seen:
            seen.add(key)
            out.append(norm)
    return out


def expand_genre_tokens(raw_genres: list[Any] | tuple[Any, ...] | None) -> set[str]:
    """Return lowercase canonical genre names, automatically splitting compound 'A & B' genres."""
    tokens: set[str] = set()
    for norm in normalize_genre_list(raw_genres):
        tokens.add(norm.lower())
        if " & " in norm:
            for part in norm.split(" & "):
                part_norm = normalize_genre_name(part)
                if part_norm:
                    tokens.add(part_norm.lower())
    return tokens


def title_similarity(query: str, candidate: str) -> float:
    """Score normalized similarity (0.0 - 1.0) between a parsed query and a metadata candidate title."""
    q = _NON_WORD_CHARS_RE.sub(" ", query.lower()).strip()
    c = _NON_WORD_CHARS_RE.sub(" ", candidate.lower()).strip()
    if not q or not c:
        return 0.0
    ratio = difflib.SequenceMatcher(None, q, c).ratio()
    # Compare space-stripped forms for spacing differences (e.g. 'Odd Taxi' vs 'ODDTAXI', '날씨의아이' vs '날씨의 아이')
    qc = q.replace(" ", "")
    cc = c.replace(" ", "")
    if len(qc) >= 4 and len(cc) >= 4:
        ratio = max(ratio, difflib.SequenceMatcher(None, qc, cc).ratio())
    if len(q) >= 6 and len(c) >= 6 and (c in q or q in c):
        shorter, longer = (q, c) if len(q) <= len(c) else (c, q)
        if len(shorter) / len(longer) >= 0.55:
            ratio = max(ratio, 0.86)
    return ratio


class BaseMetadataProvider(ABC):
    """Abstract primary metadata lookup provider (TMDB, IMDb/OMDb, etc.)."""

    provider_id: str = "metadata"
    provider_name: str = "Metadata"

    @property
    @abstractmethod
    def enabled(self) -> bool:
        ...

    @property
    def auto_confidence(self) -> float:
        return 0.80

    @abstractmethod
    async def lookup(
        self, queries: list[str], year: int | None
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Search for candidate matches and return (best_movie_hit, best_tv_hit)."""
        ...
