"""Unit tests: TestParser."""

from __future__ import annotations

from tests._helpers import *  # noqa: F401,F403


class TestParser(unittest.TestCase):
    def test_parser_and_paren_titles(self) -> None:
        self.assertEqual(parse_titles("Bocchi the Rock - 01-12 [1080p]"), ["Bocchi the Rock"])
        self.assertEqual(parse_titles("[Moozzi2] Onegai My Melody - TV + SP"), ["Onegai My Melody"])
        self.assertEqual(parse_titles("Toradora + OVA [1080p]"), ["Toradora"])
        self.assertEqual(parse_titles("K-On! TV + OVA + Movie"), ["K-On!"])
        self.assertEqual(parse_titles("이니셜D 3기"), ["이니셜D"])
        self.assertEqual(parse_titles("스폰지밥 시즌 6 더빙"), ["스폰지밥"])
        self.assertEqual(
            parse_titles("[Arid] 5 Centimeters per Second (BDRip 1920x1080 Hi10 FLAC).mkv"),
            ["5 Centimeters per Second"],
        )
        self.assertEqual(
            parse_titles("[Thonk] Ookami to Koushinryou (Spice and Wolf) S1+S2 [BD 1080p]"),
            ["Ookami to Koushinryou", "Spice and Wolf"],
        )
        self.assertEqual(parse_titles("Show (DVD) (2012) (1920x1080)"), ["Show"])
        self.assertEqual(parse_year("Show (DVD) (2012) (1920x1080)"), 2012)

    def test_tv_and_adult_patterns(self) -> None:
        self.assertTrue(has_tv_pattern("Some_Show_S01E05_1080p.mkv"))
        self.assertTrue(has_tv_pattern("アニメ 第12話.mkv"))
        self.assertTrue(has_tv_pattern("드라마 시즌2 05화.mkv"))
        self.assertTrue(has_tv_pattern("드라마 제1화.mkv"))
        self.assertTrue(has_tv_pattern("드라마 제 12회.mkv"))
        self.assertTrue(has_tv_pattern("이니셜D 3기"))
        self.assertTrue(is_adult_suspect("【同人】_RJ000001_sample.mp4"))
        self.assertFalse(is_adult_suspect("High School DxD S01 [BD 1080p Uncensored]"))
        self.assertFalse(is_adult_suspect("Avatar (2009) (3D) [1080p].mkv"))

    def test_country_and_locale_resolution(self) -> None:
        self.assertEqual(resolve_country_folder("ja", ["JP"], "english_name"), "Japan")
        self.assertEqual(resolve_country_folder("ja", ["JP"], "locale_code"), "ja-JP")
        self.assertEqual(resolve_country_folder("en", ["GB"], "english_name"), "United Kingdom")
        self.assertEqual(resolve_folder_to_country("ja-JP", "english_name"), "Japan")
        self.assertEqual(resolve_folder_to_country("Japan", "locale_code"), "ja-JP")
        self.assertTrue(is_country_or_locale_folder("en-US"))
        self.assertTrue(is_country_or_locale_folder("en_US"))
        self.assertTrue(is_country_or_locale_folder("Japan"))
        self.assertFalse(is_country_or_locale_folder("Up"))
        self.assertFalse(is_country_or_locale_folder("It"))

    def test_title_parser_adapters_and_custom_plugin(self) -> None:
        from movarr.core.title_parsers import (
            AniparseTitleParser,
            AnitopyTitleParser,
            GuessitTitleParser,
            PtnTitleParser,
            PttTitleParser,
            resolve_title_parser,
        )

        # Case 1: GuessIt standalone adapter returns only its own parsed results (no built-in hybrid merge)
        g = GuessitTitleParser(lambda _name: {"title": "Frieren", "alternative_title": "Sousou no Frieren", "year": 2023, "type": "episode"})
        self.assertEqual(g.parse_titles("Frieren.2023.S01E01.mkv"), ["Frieren", "Sousou no Frieren"])
        self.assertEqual(g.parse_year("Frieren.2023.S01E01.mkv"), 2023)
        self.assertTrue(g.has_tv_pattern("Frieren.mkv"))
        g_empty = GuessitTitleParser(lambda _name: {})
        self.assertEqual(g_empty.parse_titles("Whiplash.2014.S01E01.mkv"), [])
        self.assertIsNone(g_empty.parse_year("Whiplash.2014.S01E01.mkv"))
        self.assertFalse(g_empty.has_tv_pattern("Whiplash.2014.S01E01.mkv"))

        # Case 2: Aniparse standalone adapter (nested series schema + SequenceRange year)
        ap = AniparseTitleParser(lambda _name: {"series": [{"title": "Dungeon Meshi", "year": [{"number": 2024}], "episode": [{"number": 1}]}]})
        self.assertEqual(ap.parse_titles("[SubsPlease] Dungeon Meshi - 01.mkv"), ["Dungeon Meshi"])
        self.assertEqual(ap.parse_year("[SubsPlease] Dungeon Meshi - 01.mkv"), 2024)
        self.assertTrue(ap.has_tv_pattern("[SubsPlease] Dungeon Meshi - 01.mkv"))
        ap_range = AniparseTitleParser(lambda _name: {"series": [{"title": "Attack on Titan", "year": [{"start": {"number": 2013}, "end": {"number": 2023}}]}]})
        self.assertEqual(ap_range.parse_year("Attack on Titan (2013-2023).mkv"), 2013)
        # Path-context ("folder/inner_file") support in GuessIt & Aniparse
        seen_inputs: list[str] = []
        g_ctx = GuessitTitleParser(lambda s: (seen_inputs.append(s), {"title": "Up" if "/" in s else "BD_BOX"})[1])
        self.assertEqual(g_ctx.parse_titles("BD_BOX", inner_name="Up (2009).mkv"), ["Up", "BD_BOX"])
        self.assertEqual(seen_inputs[0], "BD_BOX/Up (2009).mkv")

        # Case 3: Anitopy standalone adapter
        a = AnitopyTitleParser(lambda _name: {"anime_title": "Bocchi the Rock!", "anime_year": "2022", "episode_number": "01"})
        self.assertEqual(a.parse_titles("[SubsPlease] Bocchi - 01.mkv"), ["Bocchi the Rock!"])
        self.assertEqual(a.parse_year("[SubsPlease] Bocchi - 01.mkv"), 2022)
        self.assertTrue(a.has_tv_pattern("[SubsPlease] Bocchi - 01.mkv"))

        # Case 4: PTT standalone adapter (including PTT built-in adult flag + Adult Keyword Guard)
        p = PttTitleParser(lambda name: {"title": "The Simpsons", "year": 1989, "seasons": [1], "episodes": [1], "adult": "adultsite" in name})
        self.assertEqual(p.parse_titles("The.Simpsons.S01E01.mkv"), ["The Simpsons"])
        self.assertEqual(p.parse_year("The.Simpsons.S01E01.mkv"), 1989)
        self.assertTrue(p.has_tv_pattern("The.Simpsons.S01E01.mkv"))
        self.assertTrue(p.is_adult_suspect("Sample.adultsite.mp4", []))

        # Case 5: PTN standalone adapter
        ptn = PtnTitleParser(lambda _name: {"title": "Breaking Bad", "year": 2008, "season": 1, "episode": 1})
        self.assertEqual(ptn.parse_titles("Breaking.Bad.S01E01.2008.mkv"), ["Breaking Bad"])
        self.assertEqual(ptn.parse_year("Breaking.Bad.S01E01.2008.mkv"), 2008)
        self.assertTrue(ptn.has_tv_pattern("Breaking.Bad.S01E01.2008.mkv"))

        # Case 4: Custom Python file plugin with partial override + built-in fallback
        with tempfile.TemporaryDirectory() as td:
            plugin = Path(td) / "my_parser.py"
            plugin.write_text(
                "def parse_titles(name, video_exts=None):\n"
                "    return ['CustomOverride']\n",
                encoding="utf-8",
            )
            custom = resolve_title_parser("custom", str(plugin))
            self.assertEqual(custom.parse_titles("Anything.2024.mkv"), ["CustomOverride"])
            # Unoverridden hook falls back cleanly to built-in
            self.assertEqual(custom.parse_year("Anything.2024.mkv"), 2024)
            self.assertTrue(custom.has_tv_pattern("Show S01E01.mkv"))

        # Case 6: Self-install guard rejects unknown parser IDs and blocks non-venv/non-Docker global Python
        from movarr.core.title_parsers import registry as tpa

        ok_unknown, _, status_unknown = asyncio.run(tpa.install_title_parser_package("evil_pkg"))
        self.assertFalse(ok_unknown)
        self.assertEqual(status_unknown, 404)

        orig_guard = tpa.can_self_install_packages
        try:
            tpa.can_self_install_packages = lambda: False  # type: ignore[assignment]
            ok_global, _, status_global = asyncio.run(tpa.install_title_parser_package("guessit"))
            self.assertFalse(ok_global)
            self.assertEqual(status_global, 403)
        finally:
            tpa.can_self_install_packages = orig_guard  # type: ignore[assignment]

        # Case 7: SQLite recorded parser state prunes missing packages on non-Docker startup
        with tempfile.TemporaryDirectory() as td:
            st = StateStore(Path(td) / "state.db")
            tpa.record_installed_title_parser(st, "guessit")
            self.assertEqual(tpa.get_recorded_title_parsers(st), ["guessit"])
            orig_docker = tpa.is_docker_env
            orig_avail = tpa.is_package_available
            try:
                tpa.is_docker_env = lambda: False  # type: ignore[assignment]
                tpa.is_package_available = lambda _m: False  # type: ignore[assignment]
                asyncio.run(tpa.sync_installed_title_parsers(st))
                self.assertEqual(tpa.get_recorded_title_parsers(st), [])
            finally:
                tpa.is_docker_env = orig_docker  # type: ignore[assignment]
                tpa.is_package_available = orig_avail  # type: ignore[assignment]

        # Case 8: Directory representative video picker skips sample/bonus clips and sorts by size
        from movarr.core.title_parser import collect_representative_video_names

        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "BD_BOX_01"
            d.mkdir()
            (d / "Sample.mkv").write_bytes(b"x" * 1000)
            (d / "NCOP01.mkv").write_bytes(b"x" * 900)
            (d / "Parasite.2019.1080p.BluRay.mkv").write_bytes(b"x" * 500)
            (d / "Bonus_Feature.mkv").write_bytes(b"x" * 800)
            reps = collect_representative_video_names(d)
            self.assertEqual(reps, ["Parasite.2019.1080p.BluRay.mkv"])

    def test_builtin_parser_multilingual_tv_patterns(self) -> None:
        from movarr.core.title_parser import has_tv_pattern, parse_titles

        cases = [
            # Japanese
            ("葬送のフリーレン 第2期 (1080p)", "葬送のフリーレン"),
            ("鬼滅の刃 シーズン2 第01話.mkv", "鬼滅の刃"),
            ("進撃の巨人 全28話 BD", "進撃の巨人"),
            # Chinese (Simplified & Traditional)
            ("进击的巨人 第一季 1080p", "进击的巨人"),
            ("間諜家家酒 第2季 第03集.mkv", "間諜家家酒"),
            ("三体 全30话 4K", "三体"),
            # European (French, German, Spanish, Italian)
            ("Lupin Saison 2 1080p", "Lupin"),
            ("Dark Staffel 3 Folge 01.mkv", "Dark"),
            ("La Casa de Papel Temporada 4 Capítulo 02.mkv", "La Casa de Papel"),
            ("Gomorra Stagione 1 Episodio 05.mkv", "Gomorra"),
            # Russian (Cyrillic)
            ("Мастер и Маргарита Сезон 1 Серия 02.mkv", "Мастер и Маргарита"),
            # Year range + Complete Series (e.g. Friends 1994–2004 Complete Series)
            ("Friends 1994–2004 Complete Series BDRip 720p multisub-HighCode", "Friends"),
        ]
        from movarr.core.title_parser import parse_year
        self.assertEqual(parse_year("Friends 1994–2004 Complete Series BDRip 720p multisub-HighCode"), 1994)
        for raw, expected_title in cases:
            self.assertTrue(has_tv_pattern(raw), f"Expected TV pattern for: {raw}")
            titles = parse_titles(raw)
            self.assertEqual(titles[0], expected_title, f"Unexpected title for: {raw} -> {titles}")


        # Case 12: Extended Latin word-boundary helpers (_WB_L / _WB_R) do not split accented words
        self.assertFalse(has_tv_pattern("Café01 Movie (2024).mkv"))
        self.assertTrue(has_tv_pattern("Épisode 04 - Amélie.mkv"))
        self.assertTrue(has_tv_pattern("Capítulo 12 - La Casa.mkv"))
        self.assertFalse(has_tv_pattern("ÜberS01Test.mkv"))

        # Case 13: Optional title parsers expose official GitHub repo_url metadata & BaseTitleParser.parse_titles works
        from movarr.core.title_parsers import list_title_parser_options, resolve_title_parser
        by_id = {opt["id"]: opt for opt in list_title_parser_options()}
        self.assertTrue(by_id["guessit"]["repo_url"].startswith("https://github.com/"))
        self.assertTrue(by_id["aniparse"]["repo_url"].startswith("https://github.com/"))
        self.assertEqual(by_id["builtin"]["repo_url"], "")
        builtin = resolve_title_parser("builtin")
        self.assertTrue(builtin.parse_titles("[SubsPlease] Frieren - 01 (1080p).mkv"))

        # Case 14: Destination Path Template blocks '.' and '..' path traversal segments
        from movarr.core.config import has_dot_path_segments, sanitize_folder_template
        from movarr.core.parser import render_destination_path
        self.assertTrue(has_dot_path_segments("../Movies/{country}"))
        self.assertTrue(has_dot_path_segments("Movies/./{country}"))
        self.assertFalse(has_dot_path_segments("Movies/{country}"))
        self.assertEqual(sanitize_folder_template("../Movies/./{country}/.."), "Movies/{country}")
        self.assertEqual(
            render_destination_path("../Movies/./{country}/..", origin_country=["JP"]),
            "Movies/Japan",
        )

    def test_pipe_delimited_multilingual_titles_and_custom_validator(self) -> None:
        from movarr.core.title_parsers.custom import validate_custom_title_parser

        raw = (
            "Tsuihou Sareta Tensei Juu Kishi wa Game Chishiki de Musou Suru | "
            "Jukishi | "
            "Изгнанный реинкарнированный тяжёлый рыцарь не имеет себе равных в знаниях игры "
            "[TV-1] [2026] [24 of 26] [WEBRip] [1080p] [RUS + JAP]"
        )
        titles = parse_titles(raw)
        self.assertEqual(
            titles,
            [
                "Tsuihou Sareta Tensei Juu Kishi wa Game Chishiki de Musou Suru",
                "Jukishi",
                "Изгнанный реинкарнированный тяжёлый рыцарь не имеет себе равных в знаниях игры",
            ],
        )
        self.assertEqual(parse_year(raw), 2026)
        self.assertTrue(has_tv_pattern(raw))

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            # Missing file
            r_missing = validate_custom_title_parser(str(d / "missing.py"))
            self.assertFalse(r_missing["ok"])

            # File with no supported hooks
            no_hooks = d / "empty.py"
            no_hooks.write_text("X = 1\n", encoding="utf-8")
            r_empty = validate_custom_title_parser(str(no_hooks))
            self.assertFalse(r_empty["ok"])

            # File with runtime error in hook
            broken = d / "broken.py"
            broken.write_text("def parse_titles(name): raise RuntimeError('boom')\n", encoding="utf-8")
            r_broken = validate_custom_title_parser(str(broken))
            self.assertFalse(r_broken["ok"])

            # Valid executable hook
            valid = d / "good.py"
            valid.write_text("def parse_titles(name): return ['Whiplash']\n", encoding="utf-8")
            r_ok = validate_custom_title_parser(str(valid))
            self.assertTrue(r_ok["ok"])
            self.assertEqual(r_ok["hooks"], ["parse_titles"])
            self.assertEqual(r_ok["sample_queries"], ["Whiplash"])

    def test_multilingual_compound_title_patterns(self) -> None:
        # Case 1: Cross-script '/' split (preserves same-script 'Fate/Grand Order')
        self.assertEqual(
            parse_titles("[Mira] Fate/Grand Order Memorial Movie 2023 (BD Remux 1080p FLAC AVC)"),
            ["Fate/Grand Order Memorial Movie"],
        )
        self.assertEqual(
            parse_titles(
                "[4K][DBD-Raws][名侦探柯南剧场版29 高速公路的堕天使/Detective Conan Movie 29 Fallen Angel of the Highway]"
                "[2160P][BDRip][HEVC-10bit][简繁外挂][FLACx3][MKV](名探偵コナン ハイウェイの堕天使)"
            ),
            [
                "名侦探柯南剧场版29 高速公路的堕天使",
                "Detective Conan Movie 29 Fallen Angel of the Highway",
                "名探偵コナン ハイウェイの堕天使",
            ],
        )

        # Case 2: Bracket-structured multi-language releases ([Group][国漫][Title1][Title2]...)
        self.assertEqual(
            parse_titles(
                "[GM-Team][国漫][斗破苍穹剧场版 双帝之战]"
                "[Battle Through The Heavens Battle Of The Two Emperors][Movie][2026][HEVC][GB][4K]"
            ),
            [
                "斗破苍穹剧场版 双帝之战",
                "Battle Through The Heavens Battle Of The Two Emperors",
            ],
        )
        self.assertEqual(
            parse_titles(
                "[SweetSub][着魔男][Toritsukare Otoko][Movie][WebRip][1080P][AVC 8bit][简日双语][v2]（检索用：偏要喜欢你）"
            ),
            ["着魔男", "Toritsukare Otoko", "偏要喜欢你"],
        )

        # Case 3: Cross-script '_' boundary split inside bracketed title
        self.assertEqual(
            parse_titles(
                "[晚街与灯][名侦探柯南剧场版 M29 高速公路的堕天使_Detective Conan The Movie: Fallen Angel of the Highway]"
                "[BDRip][1080P_HEVC-10bit_FLAC][简繁日双语内封PGS]"
            ),
            [
                "名侦探柯南剧场版 M29 高速公路的堕天使",
                "Detective Conan The Movie: Fallen Angel of the Highway",
            ],
        )

        # Case 4: Parenthesized alternate titles strip trailing release metadata & ignore non-title tags
        self.assertEqual(
            parse_titles(
                "Gintama.the.Movie.Yoshiwara.in.Flames.2026.1080p.AMZN.WEB-DL.DDP2.0.H.264-YMrPro "
                "(新劇場版 銀魂 -吉原大炎上-, Multi-Subs)"
            ),
            ["Gintama the Movie Yoshiwara in Flames", "新劇場版 銀魂 -吉原大炎上"],
        )
        self.assertEqual(
            parse_titles("Detective Conan - Movie 29 - Fallen Angel of the Highway (BD 1080p) (English subtitles)"),
            ["Detective Conan - Movie 29 - Fallen Angel of the Highway"],
        )
        self.assertEqual(
            parse_titles("[Anime-AV1] Princess Principal - Crown Handler (Movies + Specials) (BD 1080p AV1 OPUS)[Dual Audio] (Ongoing)"),
            ["Princess Principal - Crown Handler"],
        )

        # Case 5: Corner-quoted titles (「...」/『...』) and space-separated Latin + CJK runs
        self.assertEqual(
            parse_titles(
                "[Prejudice-Studio] 剧场版「BanG Dream! Ave Mujica prima aurora」 "
                "劇場版「BANG DREAM! AVE MUJICA PRIMA AURORA」 [Movie][Bilibili 1080P WEB-DL AVC 8Bit AAC MP4][简体内嵌]"
            ),
            ["BanG Dream! Ave Mujica prima aurora"],
        )
        self.assertEqual(
            parse_titles("『最終楽章 響け! ユーフォニアム』前編 (Hibike! Euphonium: The Final Movie Part 1) [ENG SUB]"),
            ["最終楽章 響け! ユーフォニアム", "Hibike! Euphonium: The Final Part 1"],
        )
        self.assertEqual(
            parse_titles("[7³ACG] Seitokai Yakuindomo Movie 2 劇場版 生徒会役員共 2021 [BDRip 1080p x265 OPUS]"),
            [
                "Seitokai Yakuindomo Movie 2 劇場版 生徒会役員共",
                "Seitokai Yakuindomo Movie 2",
                "劇場版 生徒会役員共",
            ],
        )

    def test_later_season_year_omission_and_korean_vod_tags(self) -> None:
        # Season >= 2 single year should be omitted so TMDB first_air_date_year does not filter out Season 1
        self.assertIsNone(parse_year("Kodoku no Gurume Season 3 (2013)"))
        self.assertIsNone(parse_year("Show Name S04 (2021)"))
        self.assertIsNone(parse_year("스폰지밥 시즌 6 (2008)"))
        self.assertIsNone(parse_year("アニメ 第2期 (2021)"))
        self.assertIsNone(parse_year("动画 第二季 (2022)"))
        self.assertIsNone(parse_year("动画 第十二期 (2025)"))
        self.assertIsNone(parse_year("Сериал Сезон 2 (2021)"))
        # Season 1 (Arabic & CJK) and multi-season ranges starting at Season 1 still keep their year
        self.assertEqual(parse_year("Kodoku no Gurume Season 1 (2012)"), 2012)
        self.assertEqual(parse_year("动画 第一季 (2020)"), 2020)
        self.assertEqual(parse_year("Friends S01-S10 (1994-2004)"), 1994)
        self.assertEqual(parse_year("Show Seasons 1-2 (2019)"), 2019)
        self.assertTrue(has_tv_pattern("[Judas] Mushishi (Seasons 1-3 + Movie)"))
        # Korean VOD tags like (소장), (자막판), (더빙판) are stripped from paren title candidates
        self.assertEqual(
            parse_titles("날씨의아이_(자막판)_NonDRM_[FHD].mp4"),
            ["날씨의아이"],
        )
        self.assertEqual(
            parse_titles("시간을달리는소녀_(소장)_(더빙판)_NonDRM_[FHD].mp4"),
            ["시간을달리는소녀"],
        )

    def test_origin_country_priority_and_meta_storage(self) -> None:
        from movarr.core.media_meta import read_meta, record_folder_source, resolve_meta_country
        from movarr.core.parser import render_destination_path

        # origin_country beats original_language fallback (e.g. Cyberpunk: Edgerunners)
        self.assertEqual(
            render_destination_path("Animations/{country}", original_language="en", origin_country=["JP"]),
            "Animations/Japan",
        )
        self.assertEqual(
            render_destination_path("Movies/{country}", original_language="en"),
            "Movies/United States",
        )

        # .movarr.json persists raw origin_country + original_language only; DB locale is used only when both are absent
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td) / "Edgerunners"
            folder.mkdir()
            record_folder_source(
                folder,
                source_name="Edgerunners",
                is_file=False,
                move_backend="local",
                category_id="Animations",
                title="Cyberpunk: Edgerunners",
                origin_country=["JP"],
                original_language="en",
            )
            meta = read_meta(folder) or {}
            self.assertEqual(meta.get("origin_country"), ["JP"])
            self.assertEqual(meta.get("original_language"), "en")
            self.assertNotIn("country", meta)
            codes, primary_iso = resolve_meta_country(meta)
            self.assertEqual(codes, ["JP"])
            self.assertEqual(primary_iso, "JP")

            # Empty raw fields fall back to DB locale (ISO code or legacy English name)
            db_codes, db_iso = resolve_meta_country({}, fallback_locale="GB")
            self.assertEqual(db_codes, ["GB"])
            self.assertEqual(db_iso, "GB")
            legacy_codes, legacy_iso = resolve_meta_country({}, fallback_locale="United Kingdom")
            self.assertEqual(legacy_codes, ["GB"])
            self.assertEqual(legacy_iso, "GB")

            # TmdbRule & ArrClient normalize English country names to ISO codes and match multi-country origin lists
            from movarr.core.config import CategoryRule, TmdbRule
            from movarr.integrations.clients import ArrClient

            rule = TmdbRule.from_any({"enabled": True, "media_type": "tv", "countries": ["United States", "GB"]})
            self.assertEqual(rule.countries, ["US", "GB"])
            self.assertTrue(rule.matches("tv", ["Drama"], ["JP", "GB"], False))
            self.assertFalse(rule.matches("tv", ["Drama"], ["JP", "KR"], False))

            cat = CategoryRule.from_dict({"id": "c1", "name": "Movies", "folder": "Movies/{country}", "arr_type": "radarr", "arr_countries": ["United States", "United Kingdom"], "tmdb_rule": {"enabled": True, "media_type": "movie"}})
            self.assertEqual(cat.arr_countries, ["US", "GB"])
            self.assertTrue(ArrClient.should_register(cat, ["JP", "US"]))
            self.assertFalse(ArrClient.should_register(cat, ["JP"]))

            # Incomplete metadata flag set on DB backfill and cleared on full metadata refresh
            from movarr.core.media_meta import is_meta_incomplete

            backfill_dir = Path(td) / "Backfilled"
            backfill_dir.mkdir()
            record_folder_source(
                backfill_dir,
                source_name="Backfilled",
                is_file=False,
                move_backend="local",
                title="Backfilled Show",
                tmdb_id=12345,
                incomplete=True,
            )
            self.assertTrue(is_meta_incomplete({"name": "Backfilled", "dst_path": str(backfill_dir)}, Path(td)))
            record_folder_source(
                backfill_dir,
                source_name="Backfilled",
                is_file=False,
                move_backend="local",
                title="Backfilled Show",
                origin_country=["JP"],
                original_language="ja",
                tmdb_id=12345,
                incomplete=False,
            )
            self.assertFalse(is_meta_incomplete({"name": "Backfilled", "dst_path": str(backfill_dir)}, Path(td)))

            # Missing TMDB/IMDb IDs mark normal metadata categories unmatched (not incomplete), while adult/non-metadata are exempt
            from movarr.core.media_meta import is_meta_unmatched

            unmatched_dir = Path(td) / "Unmatched"
            unmatched_dir.mkdir()
            record_folder_source(
                unmatched_dir,
                source_name="Unmatched",
                is_file=False,
                move_backend="local",
                title="",
                origin_country=["US"],
            )
            self.assertFalse(is_meta_incomplete({"name": "Unmatched", "dst_path": str(unmatched_dir)}, Path(td), cat=cat))
            self.assertTrue(is_meta_unmatched({"name": "Unmatched", "dst_path": str(unmatched_dir)}, Path(td), cat=cat))
            adult_cat = CategoryRule.from_dict({"id": "h", "name": "H", "folder": "H", "tmdb_rule": {"enabled": True, "adult": "only"}})
            self.assertFalse(is_meta_unmatched({"name": "Unmatched", "dst_path": str(unmatched_dir)}, Path(td), cat=adult_cat))

    def test_vostfr_10bits_oad_and_subtitle_lang_tags(self) -> None:
        from movarr.core.parser import find_sidecar_subtitles

        self.assertEqual(
            parse_titles("[Onii-ChanSub] Himouto! Umaru-chan - OAD 02 Vostfr (FHD 1080p 10bits).mkv"),
            ["Himouto! Umaru-chan"],
        )
        self.assertTrue(
            has_tv_pattern("[Onii-ChanSub] Himouto! Umaru-chan - OAD 02 Vostfr (FHD 1080p 10bits).mkv")
        )
        self.assertEqual(
            parse_titles("[DBD-Raws][干物妹！小埋][第一季+第二季(R)+OAD][1080P][BDRip][HEVC-10bit][简繁外挂][FLAC][MKV]"),
            ["干物妹！小埋"],
        )
        self.assertEqual(
            parse_titles("[DBD-Raws][Himouto! Umaru-chan][12][1080P][BDRip][HEVC-10bit][FLAC+AC3].scjp.ass"),
            ["Himouto! Umaru-chan"],
        )
        self.assertTrue(
            has_tv_pattern("[DBD-Raws][Himouto! Umaru-chan][12][1080P][BDRip][HEVC-10bit][FLAC+AC3].scjp.ass")
        )
        self.assertFalse(
            has_tv_pattern("[MovarrLab] Spirited Away [2001] [1080p].mkv")
        )
        self.assertEqual(
            parse_titles("[DBD-Raws][Himouto! Umaru-chan][12][1080P][BDRip][HEVC-10bit][FLAC+AC3].tcjp.ass"),
            ["Himouto! Umaru-chan"],
        )

        # Sidecar subtitle matcher recognizes .sc.ass, .tc.ass, .scjp.ass, .tcjp.ass
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stem = "[DBD-Raws][Himouto! Umaru-chan][12][1080P][BDRip][HEVC-10bit][FLAC+AC3]"
            vid = root / f"{stem}.mkv"
            vid.write_bytes(b"v")
            expected = []
            for suf in (".sc.ass", ".tc.ass", ".scjp.ass", ".tcjp.ass"):
                sub = root / f"{stem}{suf}"
                sub.write_bytes(b"s")
                expected.append(sub.name)
            found = sorted(p.name for p in find_sidecar_subtitles(vid))
            self.assertEqual(found, sorted(expected))


if __name__ == "__main__":
    unittest.main()
