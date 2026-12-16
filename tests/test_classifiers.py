"""Unit tests: TestClassifiers."""

from __future__ import annotations

from tests._helpers import *  # noqa: F401,F403
from tests._helpers import (
    _build_json_classification_prompt,
    _extract_json_object,
    _make_cfg,
    _normalize_json_decision,
)


class TestClassifiers(unittest.TestCase):
    def test_classify_dynamic_tmdb_gemini_and_privacy_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = _make_cfg(td)
            settings = SettingsStore(cfg.settings_file)

            class FakeTMDB:
                enabled = True

                def __init__(self, m, t):
                    self._m, self._t = m, t

                async def lookup(self, queries, y):
                    return self._m, self._t

            class FakeGemini:
                enabled = True

                def __init__(self, res):
                    self._res = res

                async def classify(self, name, vc, hint=""):
                    return self._res

            # 1) Standalone anime movie -> Movies/<Country> + tmdb_id
            film = Path(td) / "Your Name (2016).mkv"
            film.write_bytes(b"0")
            r1 = asyncio.run(
                classify_item(
                    film,
                    cfg,
                    settings,
                    FakeTMDB(
                        {"id": 372058, "title": "Your Name.", "genre_ids": [16, 18], "adult": False, "original_language": "ja", "origin_country": ["JP"], "score": 0.96},
                        None,
                    ),
                )
            )
            self.assertEqual((r1.action, r1.category, r1.locale, r1.tmdb_id), ("auto", "c0000001", "JP", 372058))

            # 2) Multi-episode TV anime tie with Movie -> Animations
            dn = Path(td) / "Death Note"
            dn.mkdir()
            (dn / "01.mkv").write_bytes(b"0")
            (dn / "02.mkv").write_bytes(b"0")
            r2 = asyncio.run(
                classify_item(
                    dn,
                    cfg,
                    settings,
                    FakeTMDB(
                        {"id": 100, "title": "Death Note", "genre_ids": [18], "adult": False, "original_language": "ja", "origin_country": ["JP"], "score": 1.0},
                        {"id": 13916, "title": "Death Note", "genre_ids": [16], "adult": False, "original_language": "ja", "origin_country": ["JP"], "score": 1.0},
                    ),
                )
            )
            self.assertEqual((r2.action, r2.category, r2.tmdb_id), ("auto", "c0000003", 13916))

            # 3) AI Others classification (name or GUID both resolve)
            concert = Path(td) / "Kouhaku.mp4"
            concert.write_bytes(b"0")
            r3 = asyncio.run(
                classify_item(
                    concert,
                    cfg,
                    settings,
                    FakeTMDB(None, None),
                    FakeGemini({"category": "c0000004", "confidence": 0.94, "is_adult": False, "country": "Japan", "reason": "Others"}),
                )
            )
            # Others defaults to auto_move=False so confident matches ask for confirmation
            self.assertEqual((r3.action, r3.category, r3.locale), ("ask", "c0000004", None))

            # 4) Adult keyword privacy guard (never calls TMDB or AI)
            class FailIfCalled:
                enabled = True

                async def lookup(self, *a, **kw):
                    raise AssertionError("TMDB must not be called")

                async def classify(self, *a, **kw):
                    raise AssertionError("AI must not be called")

            af = Path(td) / "【同人】_RJ000002_.mkv"
            af.write_bytes(b"0")
            r4 = asyncio.run(classify_item(af, cfg, settings, FailIfCalled(), FailIfCalled()))
            self.assertEqual((r4.action, r4.category), ("ask", "c0000004"))

            # 5) Custom TMDB rule specificity (Movie + Animation beats generic Movie)
            payload = dict(settings.data)
            payload["categories"] = list(payload["categories"]) + [
                {
                    "id": "anime_movies",
                    "name": "Anime Movies",
                    "emoji": "🎞️",
                    "folder": "Anime Movies",
                    "tmdb_rule": {
                        "enabled": True,
                        "media_type": "movie",
                        "include_genres": [16],
                        "exclude_genres": [],
                        "countries": ["Japan"],
                        "adult": "exclude",
                    },
                    "country_folder_format": "none",
                    "auto_move": True,
                }
            ]
            settings.update(payload)
            r5 = asyncio.run(
                classify_item(
                    film,
                    cfg,
                    settings,
                    FakeTMDB(
                        {"id": 372058, "title": "Your Name.", "genre_ids": [16, 18], "adult": False, "original_language": "ja", "origin_country": ["JP"], "score": 0.96},
                        None,
                    ),
                )
            )
            self.assertEqual((r5.action, r5.category, r5.locale), ("auto", "anime_movies", None))

            # Verify legacy string preset & numeric genre IDs convert cleanly to canonical names
            legacy = TmdbRule.from_any("tv_live")
            self.assertTrue(legacy.enabled)
            self.assertEqual(legacy.media_type, "tv")
            self.assertEqual(legacy.exclude_genres, ["Animation"])

            migrated = TmdbRule.from_any({"enabled": True, "media_type": "tv", "include_genres": [16, 10764], "exclude_genres": ["10767"]})
            self.assertEqual(migrated.include_genres, ["Animation", "Reality"])
            self.assertEqual(migrated.exclude_genres, ["Talk"])

            # Compound TMDB genre ("Sci-Fi & Fantasy") auto-splits to match "Science Fiction" / "Fantasy" rules,
            # while an explicit "Sci-Fi & Fantasy" rule does not falsely match plain "Fantasy"
            scifi_rule = TmdbRule(enabled=True, media_type="tv", include_genres=["Science Fiction"])
            self.assertTrue(scifi_rule.matches("tv", ["Sci-Fi & Fantasy"], "United States", False))
            compound_rule = TmdbRule(enabled=True, media_type="tv", include_genres=["Sci-Fi & Fantasy"])
            self.assertTrue(compound_rule.matches("tv", ["Sci-Fi & Fantasy"], "United States", False))
            self.assertFalse(compound_rule.matches("tv", ["Fantasy"], "United States", False))

            payload["general"]["tmdb_enabled"] = False
            settings.update(payload)
            real_tmdb = TMDBClient(cfg, settings, None)  # type: ignore[arg-type]
            self.assertFalse(real_tmdb.enabled)
            r6 = asyncio.run(classify_item(film, cfg, settings, real_tmdb, None))
            self.assertEqual(r6.action, "ask")

    def test_ai_decision_router_and_json_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = _make_cfg(td)
            cfg.jev_api_key = "jev-key"
            settings = SettingsStore(cfg.settings_file)
            router = AIDecisionRouter(cfg, settings, None)  # type: ignore[arg-type]

            # Default provider is Jev (TypeSafe AI)
            self.assertEqual(router.provider_name, "Jev")
            self.assertTrue(router.enabled)

            jev_payload = JevDecisionProvider.build_payload("jev-latest", settings, "Test.mkv", 1, "none")
            self.assertIn("state", jev_payload)
            self.assertIn("Movies", jev_payload["questions"]["category"]["criteria"])
            _, key_to_id = build_category_choice_map(settings)
            jev_res = JevDecisionProvider.parse_response(
                {
                    "answers": {
                        "category": {"selected": "Movies", "probability": 0.93},
                        "is_adult": {"probability": 0.02},
                        "country": {"selected": "Japan", "probability": 0.89},
                    }
                },
                country_format="english_name",
                key_to_id=key_to_id,
            )
            self.assertIsNotNone(jev_res)
            assert jev_res is not None
            self.assertEqual(jev_res["category"], "c0000001")
            self.assertEqual(jev_res["country"], "Japan")

            # Switch to Gemini Decisions API
            payload = dict(settings.data)
            payload["ai"] = {
                "provider": "gemini_decisions",
                "model": "",
                "base_url": "",
                "auto_confidence": 0.80,
            }
            settings.update(payload)
            self.assertEqual(router.provider_name, "Gemini")
            self.assertTrue(router.enabled)

            # Switch to local Ollama OpenAI-compatible endpoint (works without API key)
            payload["ai"] = {
                "provider": "openai_compatible",
                "model": "qwen2.5:7b",
                "base_url": "http://127.0.0.1:11434/v1",
                "auto_confidence": 0.85,
            }
            settings.update(payload)
            self.assertEqual(router.provider_name, "OpenAI-Compatible")
            self.assertTrue(router.enabled)

            # Switch to disabled via ai.enabled checkbox
            payload["ai"]["enabled"] = False
            settings.update(payload)
            self.assertFalse(router.enabled)

            # Verify custom prompt template substitution & multi-provider fallback chain
            payload["ai"]["enabled"] = True
            payload["ai"]["request_delay_sec"] = 0.0
            payload["ai"]["retry_delay_sec"] = 0.0
            payload["ai"]["max_retries"] = 1
            payload["ai"]["providers"] = [
                {
                    "id": "p1",
                    "provider": "jev",
                    "enabled": True,
                    "model": "jev-latest",
                    "base_url": "",
                    "prompt_template": "Custom header\n{categories}\n--\n{countries}",
                },
                {
                    "id": "p2",
                    "provider": "gemini_decisions",
                    "enabled": True,
                    "model": "gemini-decision-1",
                    "base_url": "",
                    "prompt_template": "",
                },
            ]
            settings.update(payload)
            self.assertEqual(len(router.active_chain()), 2)

            sys_p, _, _ = _build_json_classification_prompt(settings, "Test.mkv", 1, "none")
            self.assertTrue(sys_p.startswith("Custom header"))
            self.assertIn("Animations", sys_p)
            self.assertIn("Japan", sys_p)

            # Verify JSON extraction & GUID mapping
            raw = '```json\n{"category": "Animations", "confidence": 0.92, "is_adult": false, "country": "Japan", "reason": "TV anime"}\n```'
            obj = _extract_json_object(raw)
            self.assertIsNotNone(obj)
            assert obj is not None
            norm = _normalize_json_decision(obj, key_to_id, "english_name")
            self.assertEqual(norm["category"], "c0000003")
            self.assertEqual(norm["country"], "Japan")
            self.assertAlmostEqual(norm["confidence"], 0.92)

    def test_imdb_client_metadata_router_and_plexmatch_imdbid(self) -> None:
        from movarr.classifiers.imdb import (
            _parse_omdb_countries,
            _parse_omdb_genres,
            _parse_omdb_language,
        )
        from movarr.classifiers import BaseMetadataProvider, MetadataRouter

        self.assertEqual(_parse_omdb_countries("Japan, United States"), ["JP", "US"])
        self.assertEqual(_parse_omdb_language("Japanese, English"), "ja")
        genres, adult = _parse_omdb_genres("Animation, Adventure, Biography, Sci-Fi, Reality-TV")
        self.assertEqual(genres, ["Animation", "Adventure", "Biography", "Science Fiction", "Reality"])
        self.assertFalse(adult)
        _, adult2 = _parse_omdb_genres("Adult, Drama")
        self.assertTrue(adult2)

        # MetadataRouter falls back from low-confidence TMDB to high-confidence IMDb, and respects provider order + per-provider threshold
        class StubProv(BaseMetadataProvider):
            def __init__(self, pid: str, name: str, m_hit, t_hit, threshold: float = 0.80) -> None:
                self.provider_id = pid
                self.provider_name = name
                self._m = m_hit
                self._t = t_hit
                self._threshold = threshold

            @property
            def enabled(self) -> bool:
                return True

            @property
            def auto_confidence(self) -> float:
                return self._threshold

            async def lookup(self, queries, year):
                return self._m, self._t

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            st = SettingsStore(d / "settings.json")
            router = MetadataRouter(
                st,
                [
                    StubProv("tmdb", "TMDB", {"title": "Wrong", "score": 0.40}, None),
                    StubProv("imdb", "IMDb", {"title": "Parasite", "imdb_id": "tt6751668", "provider": "IMDb", "genres": ["Biography", "Drama"], "score": 0.96}, None),
                ],
            )
            m_hit, _ = asyncio.run(router.lookup(["Parasite"], 2019))
            self.assertIsNotNone(m_hit)
            assert m_hit is not None
            self.assertEqual(m_hit["imdb_id"], "tt6751668")
            self.assertEqual(m_hit["genres"], ["Biography", "Drama"])

            # Verify imdb_first order queries IMDb first and stops once IMDb meets its own threshold
            payload = dict(st.data)
            payload["general"]["metadata_provider_order"] = "imdb_first"
            payload["general"]["imdb_auto_confidence"] = 0.70
            st.update(payload)
            called: list[str] = []

            class OrderProv(StubProv):
                async def lookup(self, queries, year):
                    called.append(self.provider_id)
                    return await super().lookup(queries, year)

            router2 = MetadataRouter(
                st,
                [
                    OrderProv("tmdb", "TMDB", {"title": "TMDB Hit", "score": 0.95}, None, threshold=0.80),
                    OrderProv("imdb", "IMDb", {"title": "IMDb Hit", "imdb_id": "tt0000001", "provider": "IMDb", "genres": ["Sport"], "score": 0.75}, None, threshold=0.70),
                ],
            )
            m_hit2, _ = asyncio.run(router2.lookup(["Test"], 2024))
            self.assertEqual(called, ["imdb"])
            assert m_hit2 is not None
            self.assertEqual(m_hit2["provider"], "IMDb")

            # IMDb standalone classification preserves IMDb-native genre ("Biography") in primary_genre
            cfg = _make_cfg(td)
            bio_file = d / "Oppenheimer (2023).mkv"
            bio_file.write_bytes(b"0")
            imdb_only = StubProv(
                "imdb",
                "IMDb",
                {
                    "tmdb_id": None,
                    "imdb_id": "tt15398776",
                    "provider": "IMDb",
                    "title": "Oppenheimer",
                    "original_title": "Oppenheimer",
                    "year": 2023,
                    "genres": ["Biography", "Drama", "History"],
                    "adult": False,
                    "original_language": "en",
                    "origin_country": ["US"],
                    "score": 0.95,
                },
                None,
                threshold=0.70,
            )
            r_imdb = asyncio.run(classify_item(bio_file, cfg, st, imdb_only, None))
            self.assertEqual(r_imdb.action, "auto")
            self.assertEqual(r_imdb.primary_genre, "Biography")
            self.assertEqual(r_imdb.imdb_id, "tt15398776")
            self.assertIsNone(r_imdb.tmdb_id)

            # .plexmatch supports imdbid when tmdb_id is None
            media_dir = d / "Parasite (2019)"
            media_dir.mkdir()
            wrote = write_plexmatch_if_needed(media_dir, "Parasite", None, imdb_id="tt6751668")
            self.assertTrue(wrote)
            self.assertEqual((media_dir / ".plexmatch").read_text(encoding="utf-8"), "title: Parasite\nimdbid: tt6751668\n")

    def test_tmdb_boost_preserves_localized_title_and_scores_translations(self) -> None:
        from movarr.classifiers.tmdb import TMDBClient

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            st = SettingsStore(d / "settings.json")
            cfg = Config(
                torrent_dir=d / "inbox",
                media_dir=d / "media",
                db_file=d / "movarr.db",
                settings_file=d / "settings.json",
                move_backend="local",
                move_ssh_host="",
                move_ssh_user="",
                move_ssh_port=22,
                move_ssh_key="",
                remote_torrent_root="",
                remote_media_root="",
                discord_bot_token="",
                discord_channel_id=0,
                tmdb_api_key="dummy",
                tmdb_read_token="",
                tmdb_language="ko-KR",
                gemini_api_key="",
                gemini_model="",
                transmission_url="",
                transmission_user="",
                transmission_pass="",
                plex_url="",
                plex_token="",
                plex_media_root="",
                radarr_url="",
                radarr_api_key="",
                radarr_media_root="",
                sonarr_url="",
                sonarr_api_key="",
                sonarr_media_root="",
                web_ui_enabled=False,
                web_ui_host="127.0.0.1",
                web_ui_port=8787,
                web_ui_public_url="",
            )
            client = TMDBClient(cfg, st, None)  # type: ignore[arg-type]

            async def _stub_alts(_kind: str, _tid: int) -> list[str]:
                return [
                    "Chiikawa the Movie: The Secret of Mermaid Island",
                    "映画 ちいかわ 人魚の島のひみつ",
                    "극장판 치이카와: 인어 섬의 비밀",
                ]

            client._fetch_alt_titles = _stub_alts  # type: ignore[method-assign]
            initial_hit = {
                "id": 999,
                "title": "극장판 치이카와: 인어 섬의 비밀",
                "original_title": "映画 ちいかわ 人魚の島のひみつ",
                "year": 2026,
                "score": 0.53,
            }
            boosted = asyncio.run(
                client._boost_with_alt_titles(
                    "movie", initial_hit, "Chiikawa the Movie - The Secret of Mermaid Island", 2026
                )
            )
            assert boosted is not None
            # Localized title from tmdb_language stays intact while score is boosted by English translation
            self.assertEqual(boosted["title"], "극장판 치이카와: 인어 섬의 비밀")
            self.assertGreaterEqual(boosted["score"], 0.90)

    def test_title_parser_fallback_pipeline_provider_first_and_dedup(self) -> None:
        from movarr.classifiers import BaseMetadataProvider, MetadataRouter

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            # Create a custom fallback parser plugin that emits a clean title + one duplicate
            plugin = d / "fb_parser.py"
            plugin.write_text(
                "def parse_titles(name, video_exts=None, inner_name=None):\n"
                "    return ['Weird Release Name', 'Spirited Away']\n"
                "def parse_year(name, video_exts=None, inner_name=None):\n"
                "    return 2001\n",
                encoding="utf-8",
            )
            cfg = _make_cfg(td)
            st = SettingsStore(cfg.settings_file)
            payload = dict(st.data)
            payload["general"]["title_parsers"] = ["builtin", "custom"]
            payload["general"]["custom_title_parser"] = str(plugin)
            st.update(payload)
            self.assertEqual(st.title_parsers, ["builtin", "custom"])
            self.assertEqual(st.title_parser, "builtin")

            tmdb_calls: list[list[str]] = []
            imdb_calls: list[list[str]] = []

            class _Prov(BaseMetadataProvider):
                def __init__(self, pid: str, name: str, log_calls: list[list[str]]) -> None:
                    self.provider_id = pid
                    self.provider_name = name
                    self._calls = log_calls

                @property
                def enabled(self) -> bool:
                    return True

                async def lookup(self, queries, year):
                    self._calls.append(list(queries))
                    if "Spirited Away" in queries:
                        return (
                            {
                                "tmdb_id": 129,
                                "imdb_id": "",
                                "provider": self.provider_name,
                                "title": "Spirited Away",
                                "original_title": "千と千尋の神隠し",
                                "year": 2001,
                                "genres": ["Animation", "Family"],
                                "adult": False,
                                "original_language": "ja",
                                "origin_country": ["JP"],
                                "score": 0.98,
                            },
                            None,
                        )
                    return None, None

            router = MetadataRouter(
                st,
                [
                    _Prov("tmdb", "TMDB", tmdb_calls),
                    _Prov("imdb", "IMDb", imdb_calls),
                ],
            )
            sample = d / "Weird.Release.Name.2001.1080p.mkv"
            sample.write_bytes(b"0")

            res = asyncio.run(classify_item(sample, cfg, st, router, None))
            self.assertEqual(res.action, "auto")
            self.assertEqual(res.matched_title, "Spirited Away")
            self.assertIn("[via custom]", res.reason)
            # Provider-first: TMDB solved it via fallback parser #2, so IMDb was never called
            self.assertEqual(len(imdb_calls), 0)
            # Duplicate query ('Weird Release Name') from custom parser was deduplicated before calling TMDB
            self.assertEqual(len(tmdb_calls), 2)
            self.assertEqual(tmdb_calls[1], ["Spirited Away"])

    def test_tmdb_tie_breaker_uses_secondary_query(self) -> None:
        from movarr.classifiers.tmdb import TMDBClient

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            cfg = _make_cfg(td)
            cfg.tmdb_api_key = "dummy"
            st = SettingsStore(cfg.settings_file)
            client = TMDBClient(cfg, st, None)  # type: ignore[arg-type]

            jp_movie = {
                "id": 317505,
                "tmdb_id": 317505,
                "imdb_id": "",
                "provider": "TMDB",
                "title": "심야식당",
                "original_title": "深夜食堂",
                "year": 2015,
                "genres": ["Drama"],
                "adult": False,
                "original_language": "ja",
                "origin_country": ["JP"],
                "score": 1.0,
            }
            kr_tv = {
                "id": 63522,
                "tmdb_id": 63522,
                "imdb_id": "",
                "provider": "TMDB",
                "title": "심야식당",
                "original_title": "심야식당",
                "year": 2015,
                "genres": ["Drama"],
                "adult": False,
                "original_language": "ko",
                "origin_country": ["KR"],
                "score": 1.0,
            }

            async def _stub_single(query: str, year: int | None):
                if query in ("심야식당", "Midnight Diner"):
                    return dict(jp_movie), dict(kr_tv)
                return None, None

            client._lookup_single = _stub_single  # type: ignore[method-assign]

            sample = d / "심야식당 (Midnight Diner 2015)"
            sample.mkdir()
            (sample / "Midnight.Diner.2015.1080p.mkv").write_bytes(b"0")

            class _FailAI:
                enabled = True
                async def classify(self, *args, **kwargs):
                    raise AssertionError("AI fallback should not be called when secondary query breaks tie")

            res = asyncio.run(classify_item(sample, cfg, st, client, _FailAI()))
            self.assertEqual(res.action, "auto")
            self.assertEqual(res.category, "c0000001")
            self.assertEqual(res.tmdb_id, 317505)
            self.assertEqual(res.locale, "JP")

            # Multi-part split movie (CD1 / CD2) is also treated as a single movie, not TV
            split_sample = d / "심야식당 (Midnight Diner 2015) Split"
            split_sample.mkdir()
            (split_sample / "Midnight.Diner.2015.CD1.avi").write_bytes(b"0")
            (split_sample / "Midnight.Diner.2015.CD2.avi").write_bytes(b"0")
            res_split = asyncio.run(classify_item(split_sample, cfg, st, client, _FailAI()))
            self.assertEqual(res_split.action, "auto")
            self.assertEqual(res_split.category, "c0000001")
            self.assertEqual(res_split.tmdb_id, 317505)

            # Movie folder with RARBG.COM.mp4 / tiny promo bumper clip is still treated as a single movie
            from movarr.core.title_parser import count_main_video_files

            rarbg_dir = d / "Fight.Club.1999.REMASTERED.1080p.BluRay.H264.AAC-RARBG"
            rarbg_dir.mkdir()
            (rarbg_dir / "Fight.Club.1999.REMASTERED.1080p.BluRay.H264.AAC-RARBG.mp4").write_bytes(b"0" * 10000)
            (rarbg_dir / "RARBG.COM.mp4").write_bytes(b"0" * 100)
            self.assertEqual(count_main_video_files(rarbg_dir), 1)

            tiny_promo_dir = d / "Some.Movie.2020"
            tiny_promo_dir.mkdir()
            (tiny_promo_dir / "Some.Movie.2020.mkv").write_bytes(b"0" * 10000)
            (tiny_promo_dir / "intro.mp4").write_bytes(b"0" * 100)  # < 5% & < 50MB
            self.assertEqual(count_main_video_files(tiny_promo_dir), 1)

            tv_dir = d / "Some.Show.2020"
            tv_dir.mkdir()
            (tv_dir / "ep01.mkv").write_bytes(b"0" * 10000)
            (tv_dir / "ep02.mkv").write_bytes(b"0" * 9500)
            self.assertEqual(count_main_video_files(tv_dir), 2)

    def test_tv_hint_prefers_confident_tv_over_slightly_higher_movie_and_zero_sim_alt_boost(self) -> None:
        from movarr.classifiers.tmdb import TMDBClient

        # Case 1: TMDBClient._best keeps top result even at 0.0 cross-script similarity so alt_titles boost can run
        hit = TMDBClient._best(
            [{"id": 65329, "name": "빙과", "original_name": "氷菓", "first_air_date": "2012-04-23", "genre_ids": [16]}],
            "Hyouka",
            None,
            is_tv=True,
        )
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit["id"], 65329)
        self.assertEqual(hit["score"], 0.0)

        # Case 2: TV hint with confident TV candidate (0.95) wins over slightly higher Movie candidate (0.98)
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            cfg = _make_cfg(td)
            st = SettingsStore(cfg.settings_file)
            show_dir = d / "The Simpsons S01-31 BluRay 1080p"
            show_dir.mkdir()
            (show_dir / "S01E01.mkv").write_bytes(b"0" * 1000)
            (show_dir / "S01E02.mkv").write_bytes(b"0" * 1000)

            class _FakeTMDB:
                enabled = True
                provider_name = "TMDB"
                auto_confidence = 0.80

                async def lookup(self, queries, year):
                    m = {
                        "id": 35,
                        "tmdb_id": 35,
                        "imdb_id": "",
                        "provider": "TMDB",
                        "title": "심슨 가족: 더 무비",
                        "original_title": "The Simpsons Movie",
                        "year": 2007,
                        "genres": ["Animation"],
                        "genre_ids": [16],
                        "adult": False,
                        "original_language": "en",
                        "origin_country": ["US"],
                        "score": 0.98,
                    }
                    t = {
                        "id": 456,
                        "tmdb_id": 456,
                        "imdb_id": "",
                        "provider": "TMDB",
                        "title": "심슨 가족",
                        "original_title": "The Simpsons",
                        "year": 1989,
                        "genres": ["Animation"],
                        "genre_ids": [16],
                        "adult": False,
                        "original_language": "en",
                        "origin_country": ["US"],
                        "score": 0.95,
                    }
                    return m, t

            res = asyncio.run(classify_item(show_dir, cfg, st, _FakeTMDB(), None))  # type: ignore[arg-type]
            self.assertEqual(res.action, "auto")
            self.assertEqual(res.tmdb_id, 456)
            self.assertEqual(res.media_type, "tv")

            # Case 3: Cross-script #1 TMDB result (e.g. '나루토'/'ナルト' with 0.0 sim against 'Naruto') beats Latin spin-off after alt-title boost
            client = TMDBClient(cfg, st, None)  # type: ignore[arg-type]
            raw_tvs = [
                {"id": 46260, "name": "나루토", "original_name": "ナルト", "first_air_date": "2002-10-03", "genre_ids": [16]},
                {"id": 317342, "name": "Rebuild of Naruto", "original_name": "Rebuild of Naruto", "first_air_date": "2020-01-01", "genre_ids": [16]},
            ]
            initial_best = TMDBClient._best(raw_tvs, "Naruto", None, is_tv=True)
            assert initial_best is not None
            self.assertEqual(initial_best["id"], 317342)

            async def _fake_alts(kind: str, item_id: int) -> list[str]:
                if item_id == 46260:
                    return ["Naruto", "ナルト"]
                return ["Rebuild of Naruto"]

            client._fetch_alt_titles = _fake_alts  # type: ignore[method-assign]
            boosted = asyncio.run(
                client._boost_best_and_top_cross_script("tv", raw_tvs, initial_best, "Naruto", None)
            )
            assert boosted is not None
            self.assertEqual(boosted["id"], 46260)
            self.assertEqual(boosted["score"], 1.0)

            # Case 4: Cross-script #2 TMDB result (e.g. '고독한 미식가' behind 'Kodoku no Gurume New Year SP') also wins after boost
            raw_kodoku = [
                {"id": 154776, "name": "Kodoku no Gurume New Year SP", "original_name": "Kodoku no Gurume New Year SP", "first_air_date": "2017-12-31", "genre_ids": [18]},
                {"id": 55582, "name": "고독한 미식가", "original_name": "孤独のグルメ", "first_air_date": "2012-01-05", "genre_ids": [18]},
            ]
            k_best = TMDBClient._best(raw_kodoku, "Kodoku no Gurume", None, is_tv=True)
            assert k_best is not None and k_best["id"] == 154776

            async def _fake_kodoku_alts(kind: str, item_id: int) -> list[str]:
                return ["Kodoku no Gurume", "Solitary Gourmet"] if item_id == 55582 else []

            client._fetch_alt_titles = _fake_kodoku_alts  # type: ignore[method-assign]
            k_boosted = asyncio.run(
                client._boost_best_and_top_cross_script("tv", raw_kodoku, k_best, "Kodoku no Gurume", None)
            )
            assert k_boosted is not None
            self.assertEqual(k_boosted["id"], 55582)
            self.assertEqual(k_boosted["score"], 1.0)

            # Case 5: Space-stripped similarity matches spacing variants ('Odd Taxi' vs 'ODDTAXI', '날씨의아이' vs '날씨의 아이')
            from movarr.classifiers.base import title_similarity

            self.assertEqual(title_similarity("Odd Taxi", "ODDTAXI"), 1.0)
            self.assertEqual(title_similarity("날씨의아이", "날씨의 아이"), 1.0)
            self.assertEqual(title_similarity("시간을달리는소녀", "시간을 달리는 소녀"), 1.0)

    def test_classify_item_shared_exit_enforces_missing_token_guard_for_ai(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            cfg = _make_cfg(td)
            st = SettingsStore(cfg.settings_file)
            st.data["general"]["allow_unknown_token_fallback"] = False
            # Ensure Movies category requires {country}
            st.data["categories"][0]["folder"] = "Movies/{country}"
            st.save()

            sample = d / "Mystery.Release.1080p.mkv"
            sample.write_bytes(b"video")

            class _EmptyMeta:
                enabled = True
                provider_name = "TMDB"
                auto_confidence = 0.85

                async def lookup(self, queries, year):
                    return None, None

            class _ConfidentAINoCountry:
                enabled = True
                provider_name = "Gemini"

                async def classify(self, name, video_count, settings):
                    return {
                        "category": st.categories[0].id,
                        "confidence": 0.95,
                        "country": "",
                        "reason": "Movie release",
                        "provider": "Gemini",
                    }

            res = asyncio.run(classify_item(sample, cfg, st, _EmptyMeta(), _ConfidentAINoCountry()))
            self.assertEqual(res.action, "ask")
            self.assertIn("[missing token: {country}]", res.reason)

            # When fallback is allowed, AI result remains auto with Other fallback
            st.data["general"]["allow_unknown_token_fallback"] = True
            st.save()
            res_ok = asyncio.run(classify_item(sample, cfg, st, _EmptyMeta(), _ConfidentAINoCountry()))
            self.assertEqual(res_ok.action, "auto")
            self.assertEqual(res_ok.dest_rel_dir, "Movies/Other")


if __name__ == "__main__":
    unittest.main()
