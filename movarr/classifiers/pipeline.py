"""Media classification orchestration pipeline: Title Parser -> Primary Metadata Provider -> AI Router -> Manual."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from pathlib import Path
from typing import Any

from ..core.config import Config, SettingsStore, matches_ignore_pattern
from ..core.mixed_pack import MixedPackPlan, MoviePiece, plan_mixed_pack
from ..core.parser import (
    count_video_files,
    render_destination_path_with_missing,
    resolve_country_folder,
)
from ..core.title_parser import (
    collect_representative_video_names,
    count_main_video_files,
    has_unicode_letters,
    is_split_movie_files,
)
from ..core.title_parsers import (
    OPTIONAL_PARSER_PACKAGES,
    is_package_available,
    resolve_title_parser,
)
from .ai import AIDecisionRouter, BaseDecisionProvider
from .base import (
    BaseMetadataProvider,
    expand_genre_tokens,
    normalize_genre_list,
    title_similarity,
)

log = logging.getLogger("movarr")


def _extract_parser_hints(
    tp: Any,
    name: str,
    video_exts: set[str] | frozenset[str],
    video_count: int,
    inner_files: list[str],
    *,
    is_split_movie: bool = False,
) -> tuple[list[str], int | None, bool]:
    """Extract (search_queries, year, tv_hint) from an item name and representative inner files."""
    primary_inner = inner_files[0] if inner_files else None
    parsed = tp.parse(name, video_exts, inner_name=primary_inner)
    titles = list(parsed.titles)
    year = parsed.year
    tv_hint = parsed.is_tv or (
        video_count >= 2 and not is_split_movie
    )

    if inner_files:
        title_counts: dict[str, int] = {}
        title_casing: dict[str, str] = {}
        for fn in inner_files:
            inner = tp.parse(fn, video_exts)
            if year is None:
                year = inner.year
            if not tv_hint and inner.is_tv:
                tv_hint = True
            for cand in inner.titles:
                # Allow short real primary titles like "Up"/"It"/"Her"; skip pure-number names like "01"
                if not has_unicode_letters(cand):
                    continue
                k = cand.lower()
                title_counts[k] = title_counts.get(k, 0) + 1
                title_casing.setdefault(k, cand)
        ranked_inner = sorted(title_counts.keys(), key=lambda k: -title_counts[k])
        existing_lower = {t.lower() for t in titles}
        added_inner = 0
        for k in ranked_inner:
            if k not in existing_lower:
                existing_lower.add(k)
                titles.append(title_casing[k])
                added_inner += 1
                if added_inner >= 2:
                    break
    return titles, year, tv_hint


@dataclass
class Classification:
    action: str  # "skip" | "auto" | "ask"
    case_label: str
    category: str | None = None
    locale: str | None = None
    confidence: float = 0.0
    reason: str = ""
    reason_code: str = ""
    reason_params: dict[str, Any] = field(default_factory=dict)
    matched_title: str = ""
    original_title: str = ""
    year: int | None = None
    media_type: str = ""
    country: str = ""
    origin_country: list[str] = field(default_factory=list)
    original_language: str = ""
    primary_genre: str = ""
    tmdb_id: int | None = None
    imdb_id: str = ""
    dest_rel_dir: str = ""
    # Movies to detach before moving (set only when a mixed pack should be split)
    split_pieces: list[tuple[MoviePiece, "Classification"]] = field(default_factory=list)


async def classify_item(
    path: Path,
    cfg: Config,
    settings: SettingsStore,
    tmdb: BaseMetadataProvider,
    gemini: BaseDecisionProvider | AIDecisionRouter | None = None,
    *,
    allow_split: bool = False,
) -> Classification:
    """Classify an item; with allow_split, also plan the split of folders mixing TV episodes and movies."""
    plan = _plan_mixed_pack(path, cfg, settings) if path.is_dir() else None
    if plan is None:
        return await _classify_single(path, cfg, settings, tmdb, gemini)

    # The TV part is classified without the movies so a movie's year or title never leaks into the TV search
    res = await _classify_single(path, cfg, settings, tmdb, gemini, exclude=plan.excluded_videos)
    if not (allow_split and settings.split_mixed_packs and tmdb.enabled) or res.action != "auto":
        return res

    detached: list[tuple[MoviePiece, Classification]] = []
    for piece in plan.pieces:
        # Metadata only (no AI): an uncertain movie sends the whole pack to Queue instead
        p_res = await _classify_single(path / piece.main_video, cfg, settings, tmdb, None, force_movie=True)
        if p_res.action != "auto" or p_res.media_type != "movie" or res.media_type == "movie":
            res.action = "ask"
            res.reason = f"{res.reason} [mixed pack: could not confirm movie {piece.main_video}: {p_res.reason}]"
            return res
        if p_res.category != res.category:
            detached.append((piece, p_res))
    res.split_pieces = detached
    return res


def _plan_mixed_pack(path: Path, cfg: Config, settings: SettingsStore) -> MixedPackPlan | None:
    """Plan a mixed-pack split, leaving ignored and adult-flagged folders to the regular pipeline."""
    if path.name.startswith(".") or matches_ignore_pattern(path.name, cfg.ignore_names):
        return None
    exts = settings.video_extensions
    plan = plan_mixed_pack(path, exts)
    if plan is None or not settings.adult_guard_enabled:
        return plan
    parsers = list(settings.title_parsers)
    if parsers == ["builtin"] and cfg.title_parser != "builtin":
        parsers = [cfg.title_parser]
    tp = resolve_title_parser(
        parsers[0] if parsers else "builtin",
        settings.custom_title_parser or cfg.custom_title_parser,
        adult_keywords=settings.adult_keywords,
    )
    names = [path.name, *(Path(v).name for v in plan.excluded_videos)]
    return None if any(tp.parse(n, exts).adult_suspect for n in names) else plan


async def _classify_single(
    path: Path,
    cfg: Config,
    settings: SettingsStore,
    tmdb: BaseMetadataProvider,
    gemini: BaseDecisionProvider | AIDecisionRouter | None = None,
    *,
    exclude: frozenset[str] = frozenset(),
    force_movie: bool = False,
) -> Classification:
    """Run the 3-stage classification pipeline with a shared exit guard for missing path tokens."""
    res = await _classify_item_core(
        path, cfg, settings, tmdb, gemini, exclude=exclude, force_movie=force_movie
    )
    cat = settings.get_category(res.category) if res.category else None
    if cat:
        eff_lang = cat.effective_tmdb_language(cfg.tmdb_language)
        if (
            res.tmdb_id
            and res.media_type in ("movie", "tv")
            and eff_lang.lower() != (cfg.tmdb_language or "").strip().lower()
        ):
            fetch_loc = getattr(tmdb, "fetch_localized_title", None)
            if callable(fetch_loc):
                localized_title = await fetch_loc(res.media_type, int(res.tmdb_id), eff_lang)
                if localized_title:
                    res.matched_title = localized_title
        if res.action == "auto" and not cat.is_adult_category:
            dest_path, missing_toks = render_destination_path_with_missing(
                cat.folder,
                original_language=res.original_language or None,
                origin_country=res.origin_country or None,
                year=res.year,
                primary_genre=res.primary_genre or None,
                tmdb_language=eff_lang,
                home_country=settings.home_country,
            )
            res.dest_rel_dir = dest_path
            if missing_toks and not settings.allow_unknown_token_fallback:
                res.action = "ask"
                res.reason = f"{res.reason} [missing token: {', '.join(missing_toks)}]"
    return res


async def _classify_item_core(
    path: Path,
    cfg: Config,
    settings: SettingsStore,
    tmdb: BaseMetadataProvider,
    gemini: BaseDecisionProvider | AIDecisionRouter | None = None,
    *,
    exclude: frozenset[str] = frozenset(),
    force_movie: bool = False,
) -> Classification:
    name = path.name
    video_exts = settings.video_extensions

    # Case 1: Excluded items (hidden files, ignore list, non-video files/folders)
    if name.startswith(".") or matches_ignore_pattern(name, cfg.ignore_names):
        return Classification("skip", "Case 1 (Excluded)", reason="Hidden or ignored name", reason_code="hidden_or_ignored")

    video_count = count_video_files(path, video_exts, exclude=exclude)
    if video_count == 0:
        return Classification("skip", "Case 1 (Excluded)", reason="No video files found", reason_code="no_video_files")

    tp_chain = list(settings.title_parsers)
    if tp_chain == ["builtin"] and cfg.title_parser != "builtin":
        tp_chain = [cfg.title_parser]
    tp_custom = settings.custom_title_parser or cfg.custom_title_parser
    primary_tp_id = tp_chain[0] if tp_chain else "builtin"
    tp = resolve_title_parser(primary_tp_id, tp_custom, adult_keywords=settings.adult_keywords)

    # For directory items, inspect up to 5 largest non-bonus inner video files to enrich hints & privacy checks
    inner_files = collect_representative_video_names(path, video_exts, exclude=exclude) if path.is_dir() else []
    inner_hint_suffix = f" | inner file: {inner_files[0]}" if inner_files else ""

    adult_cat_id = settings.adult_target_category
    # Case 4a: Adult keyword guard -> check folder/file name AND representative inner video filenames
    adult_flagged = False
    if settings.adult_guard_enabled:
        adult_flagged = tp.parse(name, video_exts).adult_suspect
        if not adult_flagged:
            for fn in inner_files:
                if tp.parse(fn, video_exts).adult_suspect:
                    adult_flagged = True
                    break
    if adult_flagged:
        if settings.adult_auto_move and adult_cat_id:
            return Classification(
                "auto",
                "Case 4a (Adult keyword — auto-move)",
                category=adult_cat_id,
                confidence=1.0,
                reason="Adult keyword detected (auto-move enabled)",
                reason_code="adult_keyword_auto",
            )
        if settings.adult_skip_external:
            return Classification(
                "ask",
                "Case 4a (Adult keyword — external APIs skipped)",
                category=adult_cat_id,
                confidence=0.0,
                reason="Adult keyword detected (skipped external APIs)",
                reason_code="adult_keyword_skipped_api",
            )
        return await _fallback_or_ask(
            name=name,
            video_count=video_count,
            settings=settings,
            gemini=gemini,
            fallback=Classification(
                "ask",
                "Case 4a (Adult keyword suspected)",
                category=adult_cat_id,
                confidence=0.0,
                reason="Adult keyword detected",
                reason_code="adult_keyword",
            ),
            tmdb_hint=f"adult keyword suspected{inner_hint_suffix}",
        )

    main_video_count = count_main_video_files(path, video_exts, exclude=exclude) if (path.is_dir() and video_count > 1) else video_count
    split_movie = is_split_movie_files(inner_files) and not tp.parse(name, video_exts).is_tv
    effective_single_movie = (main_video_count == 1) or split_movie
    titles, year, tv_hint = _extract_parser_hints(
        tp, name, video_exts, main_video_count, inner_files, is_split_movie=split_movie
    )
    # Callers that already know the file is a movie override TV-looking names such as '극장판 2기'
    tv_hint = tv_hint and not force_movie

    tv_cat = settings.find_by_media_type("tv")
    movie_cat = settings.find_by_media_type("movie")
    default_tv_id = tv_cat.id if tv_cat else (settings.categories[0].id if settings.categories else None)
    default_movie_id = movie_cat.id if movie_cat else default_tv_id

    provider_label = getattr(tmdb, "provider_name", "TMDB")

    # Case 4b (fallback): Primary metadata provider disabled -> route to AI or ask user
    if not tmdb.enabled:
        return await _fallback_or_ask(
            name=name,
            video_count=video_count,
            settings=settings,
            gemini=gemini,
            fallback=Classification(
                "ask",
                f"Case 4b ({provider_label} disabled)",
                category=default_tv_id if tv_hint else default_movie_id,
                confidence=0.5,
                reason=f"{provider_label} not configured (parsed title: {titles[0]})",
                reason_code="provider_not_configured",
                reason_params={"provider": provider_label, "query": titles[0]},
            ),
            tmdb_hint=f"tmdb disabled{inner_hint_suffix}",
        )

    # Provider-first lookup across ordered Title Parser pipeline:
    # For each enabled metadata provider (e.g. TMDB -> IMDb), try Parser #1 -> #2 -> ... until confident.
    providers_to_try: list[Any] = (
        list(tmdb.enabled_providers)
        if hasattr(tmdb, "enabled_providers")
        else [tmdb]
    )

    # Pre-compute parsed hints per available parser in the configured pipeline
    parsed_chain: list[tuple[str, list[str], int | None, bool]] = [
        (primary_tp_id, titles, year, tv_hint)
    ]
    for fallback_pid in tp_chain[1:]:
        opt_spec = OPTIONAL_PARSER_PACKAGES.get(fallback_pid)
        if opt_spec and not is_package_available(opt_spec[0]):
            log.debug("[classifier] Skipping uninstalled fallback title parser: %s", fallback_pid)
            continue
        try:
            fb_tp = resolve_title_parser(fallback_pid, tp_custom, adult_keywords=settings.adult_keywords)
            fb_titles, fb_year, fb_tv_hint = _extract_parser_hints(
                fb_tp, name, video_exts, video_count, inner_files, is_split_movie=split_movie
            )
            if fb_titles:
                parsed_chain.append((fallback_pid, fb_titles, fb_year, fb_tv_hint and not force_movie))
        except Exception as exc:
            log.warning("[classifier] Fallback title parser '%s' failed: %s", fallback_pid, exc)

    top: dict[str, Any] | None = None
    top_kind = "movie"
    other_score = 0.0
    matched_parser_id = primary_tp_id
    confident_found = False

    for prov in providers_to_try:
        prov_name = str(getattr(prov, "provider_name", provider_label))
        prov_threshold = float(
            getattr(
                prov,
                "auto_confidence",
                settings.imdb_auto_confidence if prov_name.lower() == "imdb" else settings.tmdb_auto_confidence,
            )
        )
        tried_queries: set[tuple[str, int | None]] = set()

        for p_idx, (pid, p_titles, p_year, p_tv_hint) in enumerate(parsed_chain):
            fresh_titles: list[str] = []
            for q in p_titles:
                q_key = (q.strip().lower(), p_year)
                if q_key[0] and q_key not in tried_queries:
                    tried_queries.add(q_key)
                    fresh_titles.append(q)
            if not fresh_titles:
                continue

            if p_idx > 0:
                log.info(
                    "[classifier:%s] Fallback title parser #%d (%s): queries=%r year=%s",
                    prov_name,
                    p_idx + 1,
                    pid,
                    fresh_titles,
                    p_year,
                )

            m_hit, t_hit = await prov.lookup(fresh_titles, p_year)
            m_score = m_hit["score"] if m_hit else 0.0
            t_score = t_hit["score"] if t_hit else 0.0

            # Prefer TV when TV signals are present and the TV candidate is already confident
            if t_hit and p_tv_hint and t_score >= prov_threshold:
                cand_kind, cand_top, cand_other = "tv", t_hit, m_score
            elif t_score > m_score or (t_score == m_score and p_tv_hint):
                cand_kind, cand_top, cand_other = "tv", t_hit, m_score
            else:
                cand_kind, cand_top, cand_other = "movie", m_hit, t_score

            if not cand_top:
                continue

            if top is None or cand_top["score"] > top["score"]:
                top = cand_top
                top_kind = cand_kind
                other_score = cand_other
                year = p_year
                tv_hint = p_tv_hint
                matched_parser_id = pid

            # Check if this candidate already achieves a confident, unambiguous category match
            if not cand_top.get("adult"):
                cand_genres = normalize_genre_list(
                    cand_top["genres"] if isinstance(cand_top.get("genres"), list) else cand_top.get("genre_ids", [])
                )
                cand_country = resolve_country_folder(
                    cand_top.get("original_language"),
                    cand_top.get("origin_country"),
                    country_format="english_name",
                )
                cand_ambiguous = (
                    abs(cand_top["score"] - cand_other) < 0.08
                    and cand_other >= prov_threshold
                    and not (cand_kind == "tv" and p_tv_hint)
                    and not (cand_kind == "movie" and not p_tv_hint and effective_single_movie)
                )
                cand_cat = settings.match_metadata_category(
                    cand_kind, cand_genres, cand_country, False
                )
                if (
                    cand_cat is not None
                    and not cand_ambiguous
                    and not (cand_kind == "movie" and p_tv_hint)
                    and cand_top["score"] >= prov_threshold
                ):
                    top = cand_top
                    top_kind = cand_kind
                    other_score = cand_other
                    year = p_year
                    tv_hint = p_tv_hint
                    matched_parser_id = pid
                    confident_found = True
                    break

        if confident_found:
            break

    parser_via_suffix = f" [via {matched_parser_id}]" if matched_parser_id != primary_tp_id else ""

    # Case 4c (fallback): No primary metadata match -> route to AI or ask user
    if not top:
        return await _fallback_or_ask(
            name=name,
            video_count=video_count,
            settings=settings,
            gemini=gemini,
            fallback=Classification(
                "ask",
                f"Case 4c ({provider_label} no match)",
                category=default_tv_id if tv_hint else default_movie_id,
                confidence=0.0,
                reason=f"No {provider_label} results (query: {titles[0]})",
                reason_code="no_results",
                reason_params={"provider": provider_label, "query": titles[0]},
            ),
            tmdb_hint=f"no match{inner_hint_suffix}",
        )

    hit_provider = str(top.get("provider") or provider_label)
    top_tmdb_id = top.get("tmdb_id") if "tmdb_id" in top else top.get("id")
    hit_genres = normalize_genre_list(
        top["genres"] if isinstance(top.get("genres"), list) else top.get("genre_ids", [])
    )

    # Case 4d (fallback): Metadata adult=true -> route to AI or ask user
    if top["adult"]:
        return await _fallback_or_ask(
            name=name,
            video_count=video_count,
            settings=settings,
            gemini=gemini,
            fallback=Classification(
                "ask",
                f"Case 4d ({hit_provider} adult=true)",
                category=adult_cat_id,
                confidence=top["score"],
                reason=f"{hit_provider} adult=true ({top['title']})",
                reason_code="adult_metadata",
                reason_params={"provider": hit_provider, "title": top["title"]},
                matched_title=top["title"],
                tmdb_id=top_tmdb_id,
                imdb_id=str(top.get("imdb_id") or ""),
            ),
            tmdb_hint=f"{top['title']} ({hit_provider} adult=true)",
        )

    is_animation = "animation" in expand_genre_tokens(hit_genres)
    primary_genre = hit_genres[0] if hit_genres else ""
    country_en = resolve_country_folder(
        top.get("original_language"),
        top.get("origin_country"),
        country_format="english_name",
    )

    def _locale_for(cat_obj: Any) -> str | None:
        if not cat_obj or not cat_obj.use_country_folder:
            return None
        return resolve_country_folder(
            top.get("original_language"),
            top.get("origin_country"),
            country_format="iso_code",
            tmdb_language=cat_obj.effective_tmdb_language(cfg.tmdb_language),
            home_country=settings.home_country,
        ) or None

    locale = resolve_country_folder(
        top.get("original_language"),
        top.get("origin_country"),
        country_format="iso_code",
        tmdb_language=cfg.tmdb_language,
        home_country=settings.home_country,
    ) or None
    threshold = (
        settings.imdb_auto_confidence
        if hit_provider.lower() == "imdb"
        else settings.tmdb_auto_confidence
    )
    ambiguous_kind = (
        abs(top["score"] - other_score) < 0.08
        and other_score >= threshold
        and not (top_kind == "tv" and tv_hint)
        and not (top_kind == "movie" and not tv_hint and effective_single_movie)
    )

    matched_cat = settings.match_metadata_category(
        top_kind, hit_genres, top.get("origin_country") or country_en, bool(top.get("adult", False))
    )

    # Case 2: Confident primary metadata rule match across user-defined category rules
    if (
        matched_cat
        and not ambiguous_kind
        and not (top_kind == "movie" and tv_hint)
        and top["score"] >= threshold
    ):
        action = "auto" if matched_cat.auto_move else "ask"
        if top_kind == "tv" and is_animation:
            kind_lbl = f"{hit_provider} TV Animation"
        elif top_kind == "tv":
            kind_lbl = f"{hit_provider} TV"
        else:
            kind_lbl = f"{hit_provider} Animation Movie" if is_animation else f"{hit_provider} Movie"
        raw_date = str(top.get("release_date") or top.get("first_air_date") or "")
        item_year = int(raw_date[:4]) if len(raw_date) >= 4 and raw_date[:4].isdigit() else (top.get("year") or year)
        return Classification(
            action,
            f"Case 2 ({hit_provider} — {matched_cat.name})",
            category=matched_cat.id,
            locale=_locale_for(matched_cat),
            confidence=top["score"],
            reason=f"{kind_lbl} ({top['title']}, {top['score']:.2f}){parser_via_suffix}",
            reason_code="metadata_match",
            reason_params={
                "kind": kind_lbl,
                "title": top["title"],
                "score": f"{top['score']:.2f}",
                "via": parser_via_suffix,
            },
            matched_title=top["title"],
            original_title=str(top.get("original_title") or top.get("original_name") or ""),
            year=int(item_year) if item_year else None,
            media_type=top_kind,
            country=country_en,
            origin_country=[str(c).strip().upper() for c in (top.get("origin_country") or []) if str(c).strip()],
            original_language=str(top.get("original_language") or ""),
            primary_genre=primary_genre,
            tmdb_id=top_tmdb_id,
            imdb_id=str(top.get("imdb_id") or ""),
        )

    # Case 4e (fallback): Primary metadata low confidence, tie, or no matching rule -> route to AI or ask user
    suggested = matched_cat.id if matched_cat else (default_movie_id if top_kind == "movie" else default_tv_id)
    return await _fallback_or_ask(
        name=name,
        video_count=video_count,
        settings=settings,
        gemini=gemini,
        fallback=Classification(
            "ask",
            f"Case 4e ({hit_provider} low confidence/tie)",
            category=suggested,
            locale=locale,
            confidence=top["score"],
            reason=f"{hit_provider}: {top['title']} ({top['score']:.2f} < {threshold:.2f} or tie)",
            reason_code="low_confidence",
            reason_params={
                "provider": hit_provider,
                "title": top["title"],
                "score": f"{top['score']:.2f}",
                "threshold": f"{threshold:.2f}",
            },
            matched_title=top["title"],
            original_title=str(top.get("original_title") or top.get("original_name") or ""),
            year=top.get("year") or year,
            media_type=top_kind,
            country=country_en,
            origin_country=[str(c).strip().upper() for c in (top.get("origin_country") or []) if str(c).strip()],
            original_language=str(top.get("original_language") or ""),
            primary_genre=primary_genre,
            tmdb_id=top_tmdb_id,
            imdb_id=str(top.get("imdb_id") or ""),
        ),
        tmdb_hint=f"{top['title']} ({top_kind}, score={top['score']:.2f}){inner_hint_suffix}",
    )


async def _fallback_or_ask(
    name: str,
    video_count: int,
    settings: SettingsStore,
    gemini: BaseDecisionProvider | AIDecisionRouter | None,
    fallback: Classification,
    tmdb_hint: str,
) -> Classification:
    """Use the configured AI decision provider as a secondary classifier across dynamic categories."""
    if not gemini or not gemini.enabled:
        return fallback

    g = await gemini.classify(name, video_count, tmdb_hint)
    if not g:
        return fallback

    provider_label = str(g.get("provider") or getattr(gemini, "provider_name", "AI"))

    g_cat_id = g["category"]
    g_conf = g["confidence"]
    g_reason = g["reason"] or g_cat_id
    threshold = settings.ai_auto_confidence

    cat_rule = settings.get_category(g_cat_id)

    # Case 3: Confident match for any configured category via AI
    if cat_rule and g_conf >= threshold:
        action = "auto" if cat_rule.auto_move else "ask"
        if cat_rule.is_adult_category:
            return Classification(
                action,
                f"Case 3 ({provider_label} — {cat_rule.name})",
                category=cat_rule.id,
                locale=None,
                confidence=g_conf,
                reason=f"{provider_label} ({g_reason}, {g_conf:.2f})",
                reason_code="ai_match",
                reason_params={"provider": provider_label, "detail": g_reason, "score": f"{g_conf:.2f}"},
            )
        resolved_locale = fallback.locale or g.get("country")
        final_country = None
        if resolved_locale:
            from ..core.parser import resolve_folder_to_country

            final_country = resolve_folder_to_country(resolved_locale, "english_name") or resolved_locale
        ai_origin_country = list(fallback.origin_country)
        if not ai_origin_country and final_country:
            from ..core.parser import resolve_folder_to_country

            iso = resolve_folder_to_country(final_country, "iso_code")
            if iso:
                ai_origin_country = [iso.upper()]
        return Classification(
            action,
            f"Case 3 ({provider_label} — {cat_rule.name})",
            category=cat_rule.id,
            locale=ai_origin_country[0] if (cat_rule.use_country_folder and ai_origin_country) else None,
            country=final_country or "",
            origin_country=ai_origin_country,
            confidence=g_conf,
            reason=f"{provider_label} ({g_reason}, {g_conf:.2f})",
            reason_code="ai_match",
            reason_params={"provider": provider_label, "detail": g_reason, "score": f"{g_conf:.2f}"},
        )

    resolved_locale = fallback.locale or g.get("country")

    # Case 4f: AI low confidence or Unknown -> ask user
    rec_cat = cat_rule.id if cat_rule else fallback.category
    rec_name = cat_rule.name if cat_rule else (rec_cat or "Unknown")
    return Classification(
        "ask",
        f"Case 4f ({provider_label} low confidence)",
        category=rec_cat,
        locale=resolved_locale,
        confidence=g_conf,
        reason=f"{provider_label} suggestion: {rec_name} ({g_reason}, {g_conf:.2f} < {threshold:.2f})",
        reason_code="ai_low_confidence",
        reason_params={
            "provider": provider_label,
            "suggested": rec_name,
            "detail": g_reason,
            "score": f"{g_conf:.2f}",
            "threshold": f"{threshold:.2f}",
        },
    )


__all__ = [
    "Classification",
    "classify_item",
    "title_similarity",
]
