"""Unit tests: TestConfigAndIntegrations."""

from __future__ import annotations

from tests._helpers import *  # noqa: F401,F403
from tests._helpers import _make_cfg


class TestConfigAndIntegrations(unittest.TestCase):
    def test_settings_store_dynamic_categories(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / "settings.json"
            store = SettingsStore(sp)
            self.assertFalse(store.configured)
            self.assertIsNotNone(store.get_category("Movies"))
            self.assertIsNotNone(store.get_category("Others"))

            payload = dict(store.data)
            payload["categories"] = list(payload["categories"]) + [
                {
                    "id": "",
                    "name": "Documentaries",
                    "emoji": "🎥",
                    "folder": "Docs",
                    "tmdb_rule": "none",
                    "use_country_folder": False,
                    "auto_move": True,
                    "ai_criteria": "Documentary films or series.",
                }
            ]
            store.update(payload)
            self.assertTrue(store.configured)
            doc_cat = store.get_category("Documentaries")
            self.assertIsNotNone(doc_cat)
            assert doc_cat is not None
            self.assertEqual(len(doc_cat.id), 8)  # Auto-generated short GUID

            # Verify Gemini payload dynamically includes the custom category name and maps back to GUID
            g_payload = GeminiClassifier.build_decisions_payload(
                "gemini-decision-1", store, "Planet Earth.mkv", 1, "none"
            )
            self.assertIn("Documentaries", g_payload["questions"]["category"]["criteria"])
            _, key_to_id = build_category_choice_map(store)
            parsed = GeminiClassifier.parse_decisions_response(
                {
                    "answers": {
                        "category": {"choice": "Documentaries", "confidence": 0.91},
                        "is_adult": {"noul": 0.01},
                        "country": {"choice": "United Kingdom", "confidence": 0.88},
                    }
                },
                country_format="english_name",
                key_to_id=key_to_id,
            )
            self.assertIsNotNone(parsed)
            assert parsed is not None
            self.assertEqual(parsed["category"], doc_cat.id)
            self.assertEqual(parsed["country"], "United Kingdom")

    def test_log_broadcaster_buffer_and_fanout(self) -> None:
        import logging

        broadcaster = LogBroadcaster(maxlen=5)
        rec = logging.LogRecord("movarr", logging.INFO, __file__, 1, "Hello %s", ("Movarr",), None)
        broadcaster.emit(rec)
        snap = broadcaster.snapshot()
        self.assertEqual(len(snap), 1)
        self.assertEqual(snap[0]["message"], "Hello Movarr")
        self.assertEqual(snap[0]["level"], "INFO")

    def test_secret_store_and_openai_decisions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = _make_cfg(td)
            cfg.gemini_api_key = "env-secret-123456"
            sec_path = Path(td) / "secrets.json"
            store = SecretStore(sec_path, cfg)

            # Env key is returned with source="env" for password-masked display & eye reveal
            summary = {s["key"]: s for s in store.masked_summary()}
            self.assertEqual(summary["gemini_api_key"]["source"], "env")
            self.assertEqual(summary["gemini_api_key"]["value"], "env-secret-123456")

            # Update via WebUI -> applied to Config and persisted with 0600
            store.update({"ai_api_key": "sk-proj-abcdef9999"})
            self.assertEqual(cfg.ai_api_key, "sk-proj-abcdef9999")
            self.assertEqual(os.stat(sec_path).st_mode & 0o777, 0o600)

            # Clear WebUI override -> reverts to empty env default
            store.update({}, clear_fields=["ai_api_key"])
            self.assertEqual(cfg.ai_api_key, "")

            # OpenAI Decisions payload & response parsing (2-question schema: category + country)
            settings = SettingsStore(cfg.settings_file)
            oad_payload = OpenAIDecisionsProvider.build_payload("gpt-6-luna", settings, "Matrix.mkv", 1, "none")
            self.assertEqual(oad_payload["model"], "gpt-6-luna")
            self.assertEqual([q["id"] for q in oad_payload["questions"]], ["category", "country"])
            self.assertNotIn("torrent", oad_payload["input"].lower())
            _, key_to_id = build_category_choice_map(settings)
            oad_res = OpenAIDecisionsProvider.parse_response(
                {
                    "answers": [
                        {"id": "category", "choice": "Movies", "confidence": 0.96},
                        {"id": "country", "choice": "United States", "confidence": 0.95},
                    ]
                },
                country_format="english_name",
                key_to_id=key_to_id,
            )
            self.assertIsNotNone(oad_res)
            assert oad_res is not None
            self.assertEqual(oad_res["category"], "c0000001")
            self.assertEqual(oad_res["country"], "United States")

    def test_arr_country_filter_and_service_path_mapping(self) -> None:
        cat = CategoryRule(
            id="c0000001", name="Movies", emoji="🎬", folder="Movies",
            arr_type="radarr", arr_countries=["United States", "United Kingdom"],
        )
        self.assertTrue(ArrClient.should_register(cat, "United States"))
        self.assertTrue(ArrClient.should_register(cat, "United Kingdom"))
        self.assertFalse(ArrClient.should_register(cat, "Japan"))
        self.assertFalse(ArrClient.should_register(cat, None))
        self.assertEqual(
            map_to_service_path(Path("/mnt/Media"), "/media", "Movies/United States/Top Gun"),
            "/media/Movies/United States/Top Gun",
        )

    def test_state_plexmatch_sidecars_and_empty_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            # SQLite StateStore + moved history preserved on prune
            st_path = d / "movarr.db"
            store = StateStore(st_path)
            self.assertFalse(store.initialized)
            store.initialized = True
            self.assertTrue(store.initialized)
            self.assertTrue(st_path.is_file())
            store.set("legacy.mkv", status="moved", category="Movies")
            self.assertIsNotNone(store.get("legacy.mkv"))

            store.set("a.mkv", status="ignored")
            store.set("b.mkv", status="pending")
            self.assertEqual(store.prune_missing(set()), [])
            pruned = store.prune_missing({"a.mkv"})
            self.assertEqual([x["name"] for x in pruned], ["b.mkv"])
            # Moved history must never be pruned
            self.assertIsNotNone(store.get("legacy.mkv"))
            self.assertEqual(store.counts()["moved"], 1)

            # .plexmatch + sidecars + empty dir
            show = d / "Cowboy Bebop"
            show.mkdir()
            self.assertTrue(write_plexmatch_if_needed(show, "Cowboy Bebop", 30991))
            self.assertFalse(write_plexmatch_if_needed(show, "Cowboy Bebop", 30991))

            vid = d / "Movie.mkv"
            vid.write_bytes(b"0")
            (d / "Movie.ko.srt").write_bytes(b"0")
            self.assertEqual([p.name for p in find_sidecar_subtitles(vid)], ["Movie.ko.srt"])

            empty_d = d / "en-US"
            empty_d.mkdir()
            (empty_d / ".DS_Store").write_bytes(b"0")
            self.assertTrue(is_effectively_empty_dir(empty_d))

    def test_bespoke_notification_builders(self) -> None:
        # Bark
        bark = NotificationProviderRule.from_dict({
            "type": "bark",
            "name": "iPhone",
            "config": {"server_url": "https://api.day.app", "device_key": "DEVKEY", "group": "Movarr"},
        })
        url, _, body = NotificationManager.build_request(bark, "Moved", "File.mkv", click_url="http://movarr.local:8787")
        self.assertEqual(url, "https://api.day.app/push")
        assert isinstance(body, dict)
        self.assertEqual(body["device_key"], "DEVKEY")
        self.assertEqual(body["url"], "http://movarr.local:8787")

        # Discord Webhook
        dc = NotificationProviderRule.from_dict({
            "type": "discord_webhook",
            "name": "Discord",
            "config": {"webhook_url": "https://discord.com/api/webhooks/1/tok"},
        })
        url, _, body = NotificationManager.build_request(dc, "Pending", "Test.mkv", event="pending")
        self.assertEqual(url, "https://discord.com/api/webhooks/1/tok")
        assert isinstance(body, dict)
        self.assertEqual(body["embeds"][0]["title"], "Pending")

        # Telegram
        tg = NotificationProviderRule.from_dict({
            "type": "telegram",
            "name": "TG",
            "config": {"bot_token": "123:abc", "chat_id": "999"},
        })
        url, _, body = NotificationManager.build_request(tg, "Moved", "Show.mkv")
        self.assertIn("/bot123:abc/sendMessage", url)
        assert isinstance(body, dict)
        self.assertEqual(body["chat_id"], "999")

        # ntfy
        nt = NotificationProviderRule.from_dict({
            "type": "ntfy",
            "name": "ntfy",
            "config": {"server_url": "https://ntfy.sh", "topic": "movarr-test", "token": "tk_1"},
        })
        url, headers, body = NotificationManager.build_request(nt, "이동 완료", "Body", click_url="http://movarr.local")
        self.assertEqual(url, "https://ntfy.sh")
        self.assertEqual(headers["Authorization"], "Bearer tk_1")
        self.assertEqual(body["topic"], "movarr-test")
        self.assertEqual(body["title"], "이동 완료")
        self.assertEqual(body["message"], "Body")
        self.assertEqual(body["actions"][0]["label"], "Open Movarr")

        # Gotify / Pushover / Slack
        for ptype, cfg_map in (
            ("gotify", {"server_url": "https://g.local", "app_token": "tok", "priority": 7}),
            ("pushover", {"user_key": "u1", "app_token": "a1"}),
            ("slack", {"webhook_url": "https://hooks.slack.com/services/a/b/c"}),
        ):
            rule = NotificationProviderRule.from_dict({"type": ptype, "name": ptype, "config": cfg_map})
            u, _, b = NotificationManager.build_request(rule, "T", "B")
            self.assertTrue(u.startswith("https://"))
            self.assertIsInstance(b, dict)

        # Interactive bot hub: ntfy actions & enablement flags
        with tempfile.TemporaryDirectory() as td:
            cfg = _make_cfg(td)
            cfg.telegram_bot_token = "tg-tok"
            settings = SettingsStore(cfg.settings_file)
            payload = dict(settings.data)
            payload["interactive_bots"]["telegram"] = {"enabled": True, "chat_id": "12345"}
            payload["interactive_bots"]["ntfy"] = {"enabled": True, "server_url": "https://ntfy.sh", "topic": "mv"}
            settings.update(payload)

            async def _noop(iid: str, act: str, cid: str) -> tuple[bool, str]:
                return True, "ok"

            hub = InteractiveBotHub(cfg, settings, StateStore(cfg.db_file), None, _noop)  # type: ignore[arg-type]
            self.assertTrue(hub.telegram.enabled)
            self.assertFalse(hub.slack.enabled)
            self.assertTrue(hub.ntfy.enabled)
            actions = hub.ntfy.build_prompt_actions("abc123", "c0000001")
            self.assertEqual(len(actions), 3)
            self.assertIn("/api/items/abc123/action", actions[0]["url"])

    def test_sync_plex_libraries_hierarchy_transitions_and_edge_cases(self) -> None:
        import urllib.parse
        from movarr.core.config import Config, SettingsStore
        from movarr.integrations.clients import sync_plex_locations

        class _FakeResp:
            def __init__(self, status: int = 200, text: str = "") -> None:
                self.status = status
                self._text = text

            async def __aenter__(self) -> "_FakeResp":
                return self

            async def __aexit__(self, *args) -> None:
                return None

            async def text(self) -> str:
                return self._text

        class _FakePlexSession:
            def __init__(self, sections: list[dict]) -> None:
                self.sections = sections
                self.puts: list[tuple[str, list[str]]] = []
                self.refreshes: list[str] = []

            def _render_sections_xml(self) -> str:
                dirs = []
                for s in self.sections:
                    locs = "".join(f'<Location path="{p}"/>' for p in s["locations"])
                    dirs.append(
                        f'<Directory key="{s["key"]}" type="{s["type"]}" title="{s["title"]}" '
                        f'agent="tv.plex.agents.series" scanner="Plex TV Series" language="en-US">'
                        f"{locs}</Directory>"
                    )
                return f"<MediaContainer>{''.join(dirs)}</MediaContainer>"

            def get(self, url: str, **kwargs) -> _FakeResp:
                if url.endswith("/library/sections"):
                    return _FakeResp(200, self._render_sections_xml())
                if "/refresh" in url:
                    self.refreshes.append(url)
                    return _FakeResp(200, "")
                return _FakeResp(404, "")

            def put(self, url: str, **kwargs) -> _FakeResp:
                parsed = urllib.parse.urlparse(url)
                sec_key = parsed.path.rstrip("/").split("/")[-1]
                locs = urllib.parse.parse_qs(parsed.query).get("location", [])
                self.puts.append((sec_key, locs))
                for s in self.sections:
                    if s["key"] == sec_key:
                        s["locations"] = list(locs)
                return _FakeResp(200, "")

        def _make_cfg(base: Path) -> Config:
            return Config(
                torrent_dir=base / "inbox",
                media_dir=base / "media",
                db_file=base / "movarr.db",
                settings_file=base / "settings.json",
                move_backend="local",
                move_ssh_host="",
                move_ssh_user="",
                move_ssh_port=22,
                move_ssh_key="",
                remote_torrent_root="",
                remote_media_root="",
                discord_bot_token="",
                discord_channel_id=0,
                tmdb_api_key="",
                tmdb_read_token="",
                tmdb_language="en-US",
                gemini_api_key="",
                gemini_model="",
                transmission_url="",
                transmission_user="",
                transmission_pass="",
                plex_url="http://plex.local:32400",
                plex_token="test-token",
                plex_media_root="/plex",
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

        def _make_settings(base: Path, folder_template: str, *, tv_sync_enabled: bool = True, sec_key: str = "2") -> SettingsStore:
            st = SettingsStore(base / "settings.json")
            st.data["categories"] = [
                {
                    "id": "cat_tv",
                    "name": "TV Shows",
                    "emoji": "📺",
                    "folder": folder_template,
                    "write_plexmatch": True,
                }
            ]
            st.data["integrations"]["plex"]["enabled"] = True
            st.data["integrations"]["plex"]["tv_sync_enabled"] = tv_sync_enabled
            st.data["integrations"]["plex"]["tv_sync_mappings"] = [
                {"category_id": "cat_tv", "section_key": sec_key, "section_title": "TV Shows"}
            ]
            return st

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            media = base / "media"
            cfg = _make_cfg(base)

            # Build 2-level tree + empty ghost bucket + leftover 0-level show with .plexmatch
            for rel_file in (
                "TV Shows/Japan/2024/Frieren/ep01.mkv",
                "TV Shows/Japan/2025/Dandadan/ep01.mkv",
                "TV Shows/United States/2023/The Last of Us/ep01.mkv",
                "TV Shows/Korea/2022/.DS_Store",
                "TV Shows/OldShow/.plexmatch",
                "TV Shows/OldShow/Season 1/ep01.mkv",
            ):
                p = media / rel_file
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("x", encoding="utf-8")

            # Case 1: 0-level -> 2-level expansion (ignores empty Korea/2022 and OldShow/Season 1)
            plex = _FakePlexSession([{"key": "2", "type": "show", "title": "TV Shows", "locations": ["/plex/TV Shows"]}])
            st = _make_settings(base, "TV Shows/{country}/{year}")
            asyncio.run(sync_plex_locations(cfg, st, plex))
            self.assertEqual(len(plex.puts), 1)
            self.assertEqual(
                sorted(plex.puts[0][1]),
                ["/plex/TV Shows/Japan/2024", "/plex/TV Shows/Japan/2025", "/plex/TV Shows/United States/2023"],
            )
            self.assertEqual(len(plex.refreshes), 1)

            # Case 2: No-op when already in sync (no redundant PUT or refresh)
            plex.puts.clear()
            plex.refreshes.clear()
            asyncio.run(sync_plex_locations(cfg, st, plex))
            self.assertEqual(plex.puts, [])
            self.assertEqual(plex.refreshes, [])

            # Case 3: 2-level -> 1-level collapse (ignores empty Korea/ tree with only .DS_Store)
            st = _make_settings(base, "TV Shows/{country}")
            asyncio.run(sync_plex_locations(cfg, st, plex))
            self.assertEqual(len(plex.puts), 1)
            self.assertEqual(sorted(plex.puts[0][1]), ["/plex/TV Shows/Japan", "/plex/TV Shows/United States"])

            # Case 4: 1-level -> 0-level collapse (back to category root)
            plex.puts.clear()
            st = _make_settings(base, "TV Shows")
            asyncio.run(sync_plex_locations(cfg, st, plex))
            self.assertEqual(len(plex.puts), 1)
            self.assertEqual(plex.puts[0][1], ["/plex/TV Shows"])

            # Case 5: 0-level -> 1-level expansion
            plex.puts.clear()
            st = _make_settings(base, "TV Shows/{country}")
            asyncio.run(sync_plex_locations(cfg, st, plex))
            self.assertEqual(len(plex.puts), 1)
            self.assertEqual(sorted(plex.puts[0][1]), ["/plex/TV Shows/Japan", "/plex/TV Shows/United States"])

            # Case 6: 1-level -> 2-level expansion
            plex.puts.clear()
            st = _make_settings(base, "TV Shows/{country}/{year}")
            asyncio.run(sync_plex_locations(cfg, st, plex))
            self.assertEqual(len(plex.puts), 1)
            self.assertEqual(
                sorted(plex.puts[0][1]),
                ["/plex/TV Shows/Japan/2024", "/plex/TV Shows/Japan/2025", "/plex/TV Shows/United States/2023"],
            )

            # Case 7: 2-level -> 0-level direct collapse (skips 1-level)
            plex.puts.clear()
            st = _make_settings(base, "TV Shows")
            asyncio.run(sync_plex_locations(cfg, st, plex))
            self.assertEqual(len(plex.puts), 1)
            self.assertEqual(plex.puts[0][1], ["/plex/TV Shows"])

            # Case 8: 3-level <-> 1-level <-> 0-level round-trip
            p3 = media / "TV Shows/Foreign/Japan/2024/Frieren/ep01.mkv"
            p3.parent.mkdir(parents=True, exist_ok=True)
            p3.write_text("x", encoding="utf-8")
            plex.puts.clear()
            st = _make_settings(base, "TV Shows/{region}/{country}/{year}")
            asyncio.run(sync_plex_locations(cfg, st, plex))
            self.assertEqual(len(plex.puts), 1)
            self.assertIn("/plex/TV Shows/Foreign/Japan/2024", plex.puts[0][1])

            plex.puts.clear()
            st = _make_settings(base, "TV Shows")
            asyncio.run(sync_plex_locations(cfg, st, plex))
            self.assertEqual(plex.puts[0][1], ["/plex/TV Shows"])

            # Case 9: Safety guards (empty desired target / tv_sync_enabled=False / movie section)
            empty_cat_dir = media / "EmptyTV"
            empty_cat_dir.mkdir(parents=True, exist_ok=True)
            plex_guard = _FakePlexSession([
                {"key": "2", "type": "show", "title": "EmptyTV", "locations": ["/plex/EmptyTV"]},
                {"key": "1", "type": "movie", "title": "Movies", "locations": ["/plex/Movies"]},
            ])
            st_empty = _make_settings(base, "EmptyTV/{country}/{year}", sec_key="2")
            asyncio.run(sync_plex_locations(cfg, st_empty, plex_guard))
            self.assertEqual(plex_guard.puts, [])  # Never wipe existing Plex locations when desired is empty

            st_off = _make_settings(base, "TV Shows/{country}", tv_sync_enabled=False, sec_key="2")
            asyncio.run(sync_plex_locations(cfg, st_off, plex_guard))
            self.assertEqual(plex_guard.puts, [])  # Respects tv_sync_enabled=False

            st_movie = _make_settings(base, "TV Shows/{country}", sec_key="1")
            asyncio.run(sync_plex_locations(cfg, st_movie, plex_guard))
            self.assertEqual(plex_guard.puts, [])  # Never overwrites type="movie" sections

    def test_ntfy_hmac_action_token_scoping_and_password_invalidation(self) -> None:
        from movarr.bots.ntfy import NtfyInteractiveBot
        from movarr.core.auth import ACTION_TOKEN_HEADER, AuthStore

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            cfg = _make_cfg(td)
            cfg.web_ui_public_url = "https://movarr.example.com"
            st = SettingsStore(cfg.settings_file)
            state = StateStore(d / "movarr.db")
            auth = AuthStore(state)
            auth.complete_setup("admin", "InitialPass123!")

            bot = NtfyInteractiveBot(cfg, st, None, state=state)  # type: ignore[arg-type]
            actions = bot.build_prompt_actions("abc12345", "c0000001")
            self.assertEqual(len(actions), 3)

            first_hdr = actions[0]["headers"].get(ACTION_TOKEN_HEADER, "")
            self.assertTrue(first_hdr)
            # Valid for exact (item_id, action, category_id)
            self.assertTrue(auth.verify_action_token(first_hdr, "abc12345", "move", "c0000001"))
            # Rejected if tampered with different item_id, action, or category_id
            self.assertFalse(auth.verify_action_token(first_hdr, "other999", "move", "c0000001"))
            self.assertFalse(auth.verify_action_token(first_hdr, "abc12345", "ignore", "c0000001"))
            self.assertFalse(auth.verify_action_token(first_hdr, "abc12345", "move", "c0000002"))

            # Ignore button has its own distinct valid token
            ign_hdr = actions[2]["headers"].get(ACTION_TOKEN_HEADER, "")
            self.assertNotEqual(first_hdr, ign_hdr)
            self.assertTrue(auth.verify_action_token(ign_hdr, "abc12345", "ignore", ""))

            # Changing password immediately invalidates previously issued ntfy action tokens
            auth.update_credentials("InitialPass123!", new_password="ChangedPass456!")
            self.assertFalse(auth.verify_action_token(first_hdr, "abc12345", "move", "c0000001"))
            self.assertFalse(auth.verify_action_token(ign_hdr, "abc12345", "ignore", ""))

    def test_numeric_settings_clamping_and_extreme_values(self) -> None:
        from movarr.core.config import (
            AI_MAX_RETRIES_DEFAULT,
            AI_MAX_RETRIES_MAX,
            AI_REQUEST_DELAY_DEFAULT,
            AI_REQUEST_DELAY_MAX,
            AI_RETRY_DELAY_DEFAULT,
            AI_RETRY_DELAY_MAX,
            CONFIDENCE_DEFAULT,
            SCAN_INTERVAL_DEFAULT,
            SCAN_INTERVAL_MAX,
            SCAN_INTERVAL_MIN,
            STABLE_SCANS_DEFAULT,
            STABLE_SCANS_MAX,
            SettingsStore,
        )

        hundred_nines_str = "9" * 100
        hundred_nines_int = int(hundred_nines_str)
        hundred_nines_float = float(hundred_nines_str)

        with tempfile.TemporaryDirectory() as td:
            cfg = _make_cfg(td)
            st = SettingsStore(cfg.settings_file)

            # Case 1: 100-digit 99999...99999 (int, float, and string forms) + 1e+195
            for extreme in (hundred_nines_int, hundred_nines_float, hundred_nines_str, 1e195):
                payload = json.loads(json.dumps(st.data))
                payload["general"]["scan_interval_sec"] = extreme
                payload["general"]["stable_scans_required"] = extreme
                payload["general"]["tmdb_auto_confidence"] = extreme
                payload["general"]["imdb_auto_confidence"] = extreme
                payload["ai"]["auto_confidence"] = extreme
                payload["ai"]["request_delay_sec"] = extreme
                payload["ai"]["retry_delay_sec"] = extreme
                payload["ai"]["max_retries"] = extreme
                updated = st.update(payload)

                self.assertEqual(updated["general"]["scan_interval_sec"], SCAN_INTERVAL_MAX)
                self.assertEqual(updated["general"]["stable_scans_required"], STABLE_SCANS_MAX)
                self.assertEqual(updated["general"]["tmdb_auto_confidence"], 1.0)
                self.assertEqual(updated["general"]["imdb_auto_confidence"], 1.0)
                self.assertEqual(updated["ai"]["auto_confidence"], 1.0)
                self.assertEqual(updated["ai"]["request_delay_sec"], AI_REQUEST_DELAY_MAX)
                self.assertEqual(updated["ai"]["retry_delay_sec"], AI_RETRY_DELAY_MAX)
                self.assertEqual(updated["ai"]["max_retries"], AI_MAX_RETRIES_MAX)

                self.assertEqual(st.scan_interval_sec, SCAN_INTERVAL_MAX)
                self.assertEqual(st.stable_scans_required, STABLE_SCANS_MAX)
                self.assertEqual(st.tmdb_auto_confidence, 1.0)
                self.assertEqual(st.imdb_auto_confidence, 1.0)
                self.assertEqual(st.ai_auto_confidence, 1.0)
                self.assertEqual(st.ai_request_delay_sec, AI_REQUEST_DELAY_MAX)
                self.assertEqual(st.ai_retry_delay_sec, AI_RETRY_DELAY_MAX)
                self.assertEqual(st.ai_max_retries, AI_MAX_RETRIES_MAX)

            # Case 2: Negative values clamp to lower bounds
            payload = json.loads(json.dumps(st.data))
            payload["general"]["scan_interval_sec"] = -100
            payload["general"]["stable_scans_required"] = -5
            payload["general"]["tmdb_auto_confidence"] = -0.5
            payload["general"]["imdb_auto_confidence"] = -999
            payload["ai"]["auto_confidence"] = -1.0
            payload["ai"]["request_delay_sec"] = -2.5
            payload["ai"]["retry_delay_sec"] = -10.0
            payload["ai"]["max_retries"] = -3
            st.update(payload)
            self.assertEqual(st.scan_interval_sec, SCAN_INTERVAL_MIN)
            self.assertEqual(st.stable_scans_required, 0)
            self.assertEqual(st.tmdb_auto_confidence, 0.0)
            self.assertEqual(st.imdb_auto_confidence, 0.0)
            self.assertEqual(st.ai_auto_confidence, 0.0)
            self.assertEqual(st.ai_request_delay_sec, 0.0)
            self.assertEqual(st.ai_retry_delay_sec, 0.0)
            self.assertEqual(st.ai_max_retries, 0)

            # Case 3: None, booleans, non-numeric strings, NaN, and Infinity fall back to defaults
            for invalid in (None, True, False, "", "abc", float("inf"), float("-inf"), float("nan")):
                payload = json.loads(json.dumps(st.data))
                payload["general"]["scan_interval_sec"] = invalid
                payload["general"]["stable_scans_required"] = invalid
                payload["general"]["tmdb_auto_confidence"] = invalid
                payload["general"]["imdb_auto_confidence"] = invalid
                payload["ai"]["auto_confidence"] = invalid
                payload["ai"]["request_delay_sec"] = invalid
                payload["ai"]["retry_delay_sec"] = invalid
                payload["ai"]["max_retries"] = invalid
                st.update(payload)
                self.assertEqual(st.scan_interval_sec, SCAN_INTERVAL_DEFAULT)
                self.assertEqual(st.stable_scans_required, STABLE_SCANS_DEFAULT)
                self.assertEqual(st.tmdb_auto_confidence, CONFIDENCE_DEFAULT)
                self.assertEqual(st.imdb_auto_confidence, CONFIDENCE_DEFAULT)
                self.assertEqual(st.ai_auto_confidence, CONFIDENCE_DEFAULT)
                self.assertEqual(st.ai_request_delay_sec, AI_REQUEST_DELAY_DEFAULT)
                self.assertEqual(st.ai_retry_delay_sec, AI_RETRY_DELAY_DEFAULT)
                self.assertEqual(st.ai_max_retries, AI_MAX_RETRIES_DEFAULT)

    def test_plexmatch_natural_sort_space_episodes_and_plexignore(self) -> None:
        from movarr.core.media_meta import read_meta, record_folder_source, set_plexmatch_episodes
        from movarr.core.plexmatch import (
            build_episode_mapping_entries,
            build_plexmatch_content,
            scan_folder_video_files,
            sync_plexignore_file,
        )
        from movarr.core.title_parser import parse

        # Case 1: Space-separated episode numbers (with bracketed tag or end of stem)
        self.assertEqual(
            parse("[Beatrice-Raws] Kemono Friends 01 [BDRip 1920x1080 x264 FLAC].mkv").episode_hint,
            "S01E01",
        )
        self.assertEqual(parse("Kemono Friends 12.mkv").episode_hint, "S01E12")
        self.assertEqual(parse("Season 2/Kemono Friends 03 [1080p].mkv").episode_hint, "S02E03")
        # Specials / extras must still NOT be auto-guessed as regular episodes
        self.assertEqual(parse("[Beatrice-Raws] Kemono Friends SP1 [BDRip].mkv").episode_hint, "")
        self.assertEqual(parse("Kemono Friends 2017 [BDRip].mkv").episode_hint, "")

        with tempfile.TemporaryDirectory() as td:
            show_dir = Path(td) / "Kemono Friends"
            show_dir.mkdir()
            # Create files that test natural sort (SP1, SP2, SP10, SP11) + space-num + trailing subtitle context
            files = [
                "[Beatrice-Raws] Kemono Friends 01 [BDRip 1920x1080 x264 FLAC].mkv",
                "[Beatrice-Raws] Kemono Friends 02 [BDRip 1920x1080 x264 FLAC].mkv",
                "Kemono Friends 03 Savanna.mkv",
                "Kemono Friends 04 Jungle.mkv",
                "SP/SP1.mkv",
                "SP/SP2.mkv",
                "SP/SP10.mkv",
                "SP/SP11.mkv",
            ]
            for rel in files:
                fp = show_dir / rel
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_bytes(b"0")

            # Case 2: Natural sort orders SP1, SP2, SP10, SP11 properly
            scanned = scan_folder_video_files(show_dir)
            sp_only = [p for p in scanned if p.startswith("SP/")]
            self.assertEqual(sp_only, ["SP/SP1.mkv", "SP/SP2.mkv", "SP/SP10.mkv", "SP/SP11.mkv"])

            # Case 3: Folder-context detection picks up trailing-subtitle space-delimited episodes
            entries = build_episode_mapping_entries(show_dir)
            by_rel = {e["rel_path"]: e for e in entries}
            self.assertEqual(by_rel[files[0]]["effective_hint"], "S01E01")
            self.assertEqual(by_rel[files[1]]["effective_hint"], "S01E02")
            self.assertEqual(by_rel["Kemono Friends 03 Savanna.mkv"]["effective_hint"], "S01E03")
            self.assertEqual(by_rel["Kemono Friends 04 Jungle.mkv"]["effective_hint"], "S01E04")
            self.assertEqual(by_rel["SP/SP1.mkv"]["effective_hint"], "")

            # Case 4: .plexignore persistence, exclusion from .plexmatch, custom line preservation, and cleanup
            (show_dir / ".plexignore").write_text("# user rule\n*Sample*\n", encoding="utf-8")
            set_plexmatch_episodes(show_dir, {}, include_episodes=True, ignored_files=["SP/SP1.mkv", "SP/SP10.mkv"])
            self.assertEqual((read_meta(show_dir) or {}).get("plexignore_files"), ["SP/SP1.mkv", "SP/SP10.mkv"])
            # record_folder_source must preserve plexignore_files
            record_folder_source(
                show_dir,
                source_name="Kemono Friends",
                is_file=False,
                move_backend="local",
                title="Kemono Friends",
                tmdb_id=69288,
            )
            self.assertEqual((read_meta(show_dir) or {}).get("plexignore_files"), ["SP/SP1.mkv", "SP/SP10.mkv"])

            status = sync_plexignore_file(show_dir, ["SP/SP1.mkv", "SP/SP10.mkv"])
            self.assertEqual(status, "written")
            pi_text = (show_dir / ".plexignore").read_text(encoding="utf-8")
            self.assertIn("SP/SP1.mkv", pi_text)
            self.assertIn("SP/SP10.mkv", pi_text)
            self.assertIn("*Sample*", pi_text)

            entries_after = build_episode_mapping_entries(show_dir)
            by_rel_after = {e["rel_path"]: e for e in entries_after}
            self.assertTrue(by_rel_after["SP/SP1.mkv"]["ignored"])
            self.assertEqual(by_rel_after["SP/SP1.mkv"]["source"], "ignored")
            pm_content = build_plexmatch_content(title="Kemono Friends", tmdb_id=69288, episode_entries=entries_after)
            self.assertNotIn("SP/SP1.mkv", pm_content)
            self.assertIn("ep: S01E01: [Beatrice-Raws] Kemono Friends 01", pm_content)

            # Clearing ignored files keeps custom lines; removing custom lines deletes .plexignore
            self.assertEqual(sync_plexignore_file(show_dir, []), "written")
            pi_text_only_custom = (show_dir / ".plexignore").read_text(encoding="utf-8")
            self.assertNotIn("SP/SP1.mkv", pi_text_only_custom)
            self.assertIn("*Sample*", pi_text_only_custom)

            (show_dir / ".plexignore").write_text("", encoding="utf-8")
            self.assertEqual(sync_plexignore_file(show_dir, []), "removed")
            self.assertFalse((show_dir / ".plexignore").exists())

    def test_media_meta_original_name_write_and_legacy_name_compat(self) -> None:
        from movarr.core.media_meta import (
            MOVARR_META_FILENAME,
            get_source_original_name,
            read_item_meta,
            read_meta,
            record_folder_source,
            remove_folder_source,
        )

        self.assertEqual(get_source_original_name({"original_name": "New.Release"}), "New.Release")
        self.assertEqual(get_source_original_name({"name": "Legacy.Release"}), "Legacy.Release")
        self.assertEqual(get_source_original_name({"original_name": "New", "name": "Old"}), "New")
        self.assertEqual(get_source_original_name({}), "")

        with tempfile.TemporaryDirectory() as td:
            show_dir = Path(td) / "Show (2020)"
            show_dir.mkdir()
            # Legacy .movarr.json using 'name' key
            (show_dir / MOVARR_META_FILENAME).write_text(
                json.dumps(
                    {
                        "version": 1,
                        "title": "Show",
                        "sources": [{"name": "Legacy.Show.S01", "is_file": False, "move_backend": "local"}],
                    }
                ),
                encoding="utf-8",
            )
            child = show_dir / "Legacy.Show.S01"
            child.mkdir()
            meta, meta_dir, in_parent = read_item_meta(child, "Legacy.Show.S01", is_dir=True)
            self.assertTrue(in_parent)
            self.assertEqual(meta_dir, show_dir)
            self.assertEqual((meta or {}).get("title"), "Show")

            # Re-recording updates the same source entry and writes 'original_name'
            record_folder_source(
                show_dir,
                source_name="Legacy.Show.S01",
                is_file=False,
                move_backend="local",
                title="Show",
                year=2020,
            )
            updated = read_meta(show_dir) or {}
            self.assertEqual(len(updated["sources"]), 1)
            self.assertEqual(updated["sources"][0].get("original_name"), "Legacy.Show.S01")
            self.assertNotIn("name", updated["sources"][0])

            removed, remaining = remove_folder_source(show_dir, "Legacy.Show.S01")
            self.assertIsNotNone(removed)
            self.assertEqual(remaining, 0)

    def test_restore_original_name_action(self) -> None:
        from movarr.core.media_meta import record_folder_source
        from movarr.engine import MovarrEngine

        with tempfile.TemporaryDirectory() as td:
            cfg = _make_cfg(td)
            cfg.move_backend = "local"
            st = SettingsStore(cfg.settings_file)
            state = StateStore(cfg.db_file)
            eng = MovarrEngine(cfg, st, state)

            # Create a moved folder renamed to Title Folder with original_name in .movarr.json
            cat_dir = cfg.media_dir / "Animations" / "Japan"
            cat_dir.mkdir(parents=True)
            renamed_dir = cat_dir / "Kemono Friends (2017)"
            renamed_dir.mkdir()
            (renamed_dir / "ep01.mkv").write_bytes(b"video")
            orig_name = "[Beatrice-Raws] Kemono Friends [BDRip]"
            record_folder_source(
                renamed_dir,
                source_name=orig_name,
                is_file=False,
                move_backend="local",
                title="Kemono Friends",
                year=2017,
                tmdb_id=69288,
            )
            state.set(orig_name, status="moved", category="Animations/Japan", dst_path=str(renamed_dir))
            rec = state.get_moved(orig_name)
            assert rec is not None

            ok, msg = asyncio.run(eng.restore_original_name(rec))
            self.assertTrue(ok, msg)
            restored_dir = cat_dir / orig_name
            self.assertTrue(restored_dir.is_dir())
            self.assertFalse(renamed_dir.exists())
            self.assertTrue((restored_dir / "ep01.mkv").is_file())
            updated_rec = state.get_by_id(rec["id"])
            assert updated_rec is not None
            self.assertEqual(updated_rec["dst_path"], str(restored_dir))

            # Calling again when already at original name must safely refuse
            ok2, _ = asyncio.run(eng.restore_original_name(updated_rec))
            self.assertFalse(ok2)

    def test_bulk_action_schema_accepts_restore_original_name(self) -> None:
        from typing import get_args

        from movarr.web.schemas import BulkItemActionType

        self.assertIn("restore_original_name", get_args(BulkItemActionType))

    def test_remove_item_from_disk_full_cleanup_and_guards(self) -> None:
        from movarr.core.media_meta import record_folder_source
        from movarr.web.server import remove_item_from_disk

        with tempfile.TemporaryDirectory() as td:
            cfg = _make_cfg(td)
            st = SettingsStore(cfg.settings_file)
            state = StateStore(cfg.db_file)

            # Case 1: Wrapped single file + sidecar -> removes file, sidecar, empty wrapper dir, and DB record
            movies_dir = cfg.media_dir / "Movies"
            wrapper = movies_dir / "Matrix (1999)"
            wrapper.mkdir(parents=True)
            vid = wrapper / "Matrix.mkv"
            sub = wrapper / "Matrix.srt"
            vid.write_bytes(b"movie")
            sub.write_text("sub", encoding="utf-8")
            record_folder_source(
                wrapper,
                source_name="Matrix.mkv",
                is_file=True,
                move_backend="local",
                sidecars=["Matrix.srt"],
                title="Matrix",
                year=1999,
            )
            state.set("Matrix.mkv", status="moved", category="Movies", dst_path=str(vid))
            rec = state.get_moved("Matrix.mkv")
            assert rec is not None

            ok, detail, plex_rel = asyncio.run(remove_item_from_disk(cfg, st, state, None, rec["id"]))
            self.assertTrue(ok, detail)
            self.assertFalse(vid.exists())
            self.assertFalse(sub.exists())
            self.assertFalse(wrapper.exists())
            self.assertTrue(movies_dir.is_dir())
            self.assertIsNone(state.get_by_id(rec["id"]))
            self.assertEqual(plex_rel, "Movies")

            # Case 2: Pending item in Inbox -> removes file from Inbox and closes Discord prompt
            cfg.torrent_dir.mkdir(parents=True, exist_ok=True)
            inbox_file = cfg.torrent_dir / "Pending.Show.mkv"
            inbox_file.write_bytes(b"data")
            state.set("Pending.Show.mkv", status="pending", message_id=98765)
            p_rec = state.get_active("Pending.Show.mkv")
            assert p_rec is not None

            closed_prompts: list[tuple[int, str]] = []

            class _FakeDiscord:
                async def edit_prompt(self, msg_id: int, text: str) -> None:
                    closed_prompts.append((msg_id, text))

            class _FakeHub:
                discord = _FakeDiscord()

            ok_p, detail_p, _ = asyncio.run(
                remove_item_from_disk(cfg, st, state, _FakeHub(), p_rec["id"])  # type: ignore[arg-type]
            )
            self.assertTrue(ok_p, detail_p)
            self.assertFalse(inbox_file.exists())
            self.assertIsNone(state.get_by_id(p_rec["id"]))
            self.assertEqual(len(closed_prompts), 1)
            self.assertEqual(closed_prompts[0][0], 98765)

            # Case 3: Safety guard refuses deleting outside MEDIA_DIR
            outside = Path(td) / "outside_secret.mkv"
            outside.write_bytes(b"keep")
            state.set("outside_secret.mkv", status="moved", category="Movies", dst_path=str(outside))
            bad_rec = state.get_moved("outside_secret.mkv")
            assert bad_rec is not None
            ok_bad, _, _ = asyncio.run(remove_item_from_disk(cfg, st, state, None, bad_rec["id"]))
            self.assertFalse(ok_bad)
            self.assertTrue(outside.exists())

    def test_plex_scanner_filters_ignore_patterns_samples_zero_bytes_and_ignored_dirs(self) -> None:
        from movarr.core.config import DEFAULT_IGNORE_NAMES, matches_ignore_pattern
        from movarr.core.parser import count_video_files, is_sample_video, is_valid_video_file
        from movarr.core.plexmatch import build_episode_mapping_entries, plex_ignored_dir_segment

        # 1. Ignore patterns: exact (case-insensitive), safe '*'/'?' glob (literal brackets), and /regex/
        from movarr.core.config import normalize_ignore_names
        from movarr.core.title_parser import is_adult_suspect

        self.assertTrue(matches_ignore_pattern("thumbs.db", DEFAULT_IGNORE_NAMES))
        self.assertTrue(matches_ignore_pattern("$RECYCLE.BIN", DEFAULT_IGNORE_NAMES))
        self.assertTrue(matches_ignore_pattern("foo_UNPACK_bar", DEFAULT_IGNORE_NAMES))
        self.assertTrue(matches_ignore_pattern("job_FAILED_123", DEFAULT_IGNORE_NAMES))
        self.assertTrue(matches_ignore_pattern("temp_99.part", ["*.part"]))
        self.assertTrue(matches_ignore_pattern("[ReinForce] Ep01.mkv", ["[ReinForce]*"]))
        self.assertTrue(matches_ignore_pattern("MyBackup2026", [r"/^mybackup\d+$/"]))
        self.assertFalse(matches_ignore_pattern("Normal.Movie.2024.mkv", DEFAULT_IGNORE_NAMES))
        # Invalid regex must not raise
        self.assertFalse(matches_ignore_pattern("test.mkv", ["/[unclosed/"]))
        # Legacy comma string -> list normalization
        self.assertEqual(normalize_ignore_names("Sample, *_TEMP_* , Sample"), ["Sample", "*_TEMP_*"])
        # Adult keyword guard supports '*'/'?' globs with literal brackets
        self.assertTrue(is_adult_suspect("[18+] My.Special.Video.mkv", ["[18+]*"]))
        self.assertTrue(is_adult_suspect("FC2-PPV-1234567.mp4", ["fc2*ppv*"]))
        self.assertFalse(is_adult_suspect("Regular.Anime.01.mkv", ["[18+]*", "fc2*ppv*"]))

        # 2. Plex-ignored directory detection
        self.assertEqual(plex_ignored_dir_segment("Extra/Umaru-chanS/SP01.mkv"), "Extra")
        self.assertEqual(plex_ignored_dir_segment("Season 01/Extras/clip.mkv"), "Extras")
        self.assertEqual(plex_ignored_dir_segment("Bonus/ova.mkv"), "Bonus")
        self.assertEqual(plex_ignored_dir_segment("Featurettes/making.mkv"), "Featurettes")
        self.assertEqual(plex_ignored_dir_segment("Specials/SP01.mkv"), "")
        self.assertEqual(plex_ignored_dir_segment("SPs/01.mkv"), "")
        self.assertEqual(plex_ignored_dir_segment("Extra.mkv"), "")

        # 3. 0-byte files, broken symlinks, and sample filtering
        with tempfile.TemporaryDirectory() as td:
            show_dir = Path(td) / "Show"
            show_dir.mkdir()
            valid = show_dir / "Show - 01.mkv"
            valid.write_bytes(b"real video bytes")
            zero = show_dir / "Show - 02.mkv"
            zero.write_bytes(b"")
            broken = show_dir / "Show - 03.mkv"
            broken.symlink_to(show_dir / "missing_target.mkv")
            sample = show_dir / "Show.S01E01-sample.mkv"
            sample.write_bytes(b"small sample")
            extra_dir = show_dir / "Extra"
            extra_dir.mkdir()
            extra_sp = extra_dir / "Show - SP01.mkv"
            extra_sp.write_bytes(b"special bytes")

            self.assertTrue(is_valid_video_file(valid))
            self.assertFalse(is_valid_video_file(zero))
            self.assertFalse(is_valid_video_file(broken))
            self.assertTrue(is_sample_video(sample))
            self.assertFalse(is_sample_video(valid))
            # count_video_files excludes zero-byte, broken symlink, and sample
            self.assertEqual(count_video_files(show_dir), 2)

            entries = build_episode_mapping_entries(
                show_dir,
                manual_overrides={"Extra/Show - SP01.mkv": "SP01"},
            )
            by_rel = {e["rel_path"]: e for e in entries}
            self.assertIn("Show - 01.mkv", by_rel)
            self.assertNotIn("Show - 02.mkv", by_rel)
            self.assertNotIn("Show - 03.mkv", by_rel)
            self.assertTrue(by_rel["Show.S01E01-sample.mkv"]["is_sample"])
            self.assertEqual(by_rel["Show.S01E01-sample.mkv"]["auto_hint"], "")
            self.assertEqual(by_rel["Extra/Show - SP01.mkv"]["plex_ignored_dir"], "Extra")
            self.assertEqual(by_rel["Extra/Show - SP01.mkv"]["bridge_rel_path"], "_MovarrLinks/Show - SP01.mkv")

            # 4. _MovarrLinks relative symlink bridge creation, .plexmatch rendering, and cleanup
            from movarr.core.plexmatch import build_plexmatch_content, sync_plexmatch_bridges

            (extra_dir / "Show - SP01.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHi\n", encoding="utf-8")
            stats = sync_plexmatch_bridges(show_dir, entries)
            self.assertGreaterEqual(stats["created"], 2)
            bridge_mkv = show_dir / "_MovarrLinks" / "Show - SP01.mkv"
            bridge_srt = show_dir / "_MovarrLinks" / "Show - SP01.srt"
            self.assertTrue(bridge_mkv.is_symlink())
            self.assertTrue(bridge_srt.is_symlink())
            self.assertEqual(os.readlink(bridge_mkv), "../Extra/Show - SP01.mkv")
            self.assertTrue(bridge_mkv.is_file())
            # _MovarrLinks must not be double-counted or re-listed in entries, and bridged=True is reported
            self.assertEqual(count_video_files(show_dir), 2)
            entries_after = build_episode_mapping_entries(show_dir, manual_overrides={"Extra/Show - SP01.mkv": "SP01"})
            by_rel_after = {e["rel_path"]: e for e in entries_after}
            self.assertNotIn("_MovarrLinks/Show - SP01.mkv", by_rel_after)
            self.assertTrue(by_rel_after["Extra/Show - SP01.mkv"]["bridged"])
            self.assertFalse(by_rel_after["Show - 01.mkv"]["bridged"])

            rendered = build_plexmatch_content(title="Show", tmdb_id=1234, episode_entries=entries)
            self.assertIn("ep: SP01: _MovarrLinks/Show - SP01.mkv", rendered)

            # Removing mapping cleans up symlinks and empty _MovarrLinks directory
            unmapped_entries = [{**e, "effective_hint": ""} for e in entries]
            clean_stats = sync_plexmatch_bridges(show_dir, unmapped_entries)
            self.assertGreaterEqual(clean_stats["removed"], 2)
            self.assertFalse((show_dir / "_MovarrLinks").exists())

            # 5. Clearing general WebUI override restores original .env/default value instead of keeping previous override
            cfg_env = _make_cfg(td)
            orig_inbox = cfg_env.torrent_dir
            st_env = SettingsStore(cfg_env.settings_file)
            st_env.data["general"]["torrent_dir"] = str(Path(td) / "custom_inbox")
            st_env.apply_runtime_overrides(cfg_env)
            self.assertEqual(cfg_env.torrent_dir, Path(td) / "custom_inbox")
            st_env.data["general"]["torrent_dir"] = ""
            st_env.apply_runtime_overrides(cfg_env)
            self.assertEqual(cfg_env.torrent_dir, orig_inbox)

    def test_category_tmdb_language_override(self) -> None:
        from movarr.classifiers.pipeline import classify_item
        from movarr.core.config import CategoryRule, TmdbRule

        # 1. CategoryRule round-trip and effective_tmdb_language helper
        cat = CategoryRule.from_dict({
            "id": "anime_jp",
            "name": "Animations",
            "folder": "Animations/{country}",
            "tmdb_language": "ja-JP",
            "tmdb_rule": {
                "enabled": True,
                "media_type": "tv",
                "include_genres": ["Animation"],
            },
        })
        self.assertEqual(cat.tmdb_language, "ja-JP")
        self.assertEqual(cat.to_dict()["tmdb_language"], "ja-JP")
        self.assertEqual(cat.effective_tmdb_language("ko-KR"), "ja-JP")

        cat_default = CategoryRule.from_dict({"id": "movies", "name": "Movies", "folder": "Movies"})
        self.assertEqual(cat_default.tmdb_language, "")
        self.assertEqual(cat_default.effective_tmdb_language("ko-KR"), "ko-KR")

        # 2. classify_item fetches localized title when category tmdb_language differs from global cfg.tmdb_language
        with tempfile.TemporaryDirectory() as td:
            cfg = _make_cfg(td)
            cfg.tmdb_language = "ko-KR"
            st = SettingsStore(cfg.settings_file)
            st.data["categories"] = [cat.to_dict()]
            st.save()

            sample_file = cfg.torrent_dir / "Loki.S01E01.1080p.mkv"
            sample_file.parent.mkdir(parents=True, exist_ok=True)
            sample_file.write_bytes(b"video" * 100)

            localized_calls: list[tuple[str, int, str]] = []

            class _FakeTMDB:
                enabled = True
                provider_name = "TMDB"
                auto_confidence = 0.72

                async def lookup(self, queries, year):
                    return (
                        None,
                        {
                            "id": 99999,
                            "title": "우마루짱",
                            "original_name": "干物妹！うまるちゃん",
                            "first_air_date": "2015-07-09",
                            "genre_ids": [16],
                            "genres": ["Animation"],
                            "origin_country": ["JP"],
                            "original_language": "ja",
                            "adult": False,
                            "score": 0.95,
                            "provider": "TMDB",
                        },
                    )

                async def fetch_localized_title(self, media_type: str, tmdb_id: int, language: str) -> str:
                    localized_calls.append((media_type, tmdb_id, language))
                    return "干物妹！うまるちゃん" if language == "ja-JP" else "Himouto! Umaru-chan"

            res = asyncio.run(classify_item(sample_file, cfg, st, _FakeTMDB(), None))  # type: ignore[arg-type]
            self.assertEqual(res.category, "anime_jp")
            self.assertEqual(res.matched_title, "干物妹！うまるちゃん")
            self.assertEqual(localized_calls, [("tv", 99999, "ja-JP")])

            # Same language as global -> no extra localized lookup call
            localized_calls.clear()
            cfg.tmdb_language = "ja-JP"
            res_same = asyncio.run(classify_item(sample_file, cfg, st, _FakeTMDB(), None))  # type: ignore[arg-type]
            self.assertEqual(res_same.matched_title, "우마루짱")
            self.assertEqual(localized_calls, [])

            # 3. JobScheduleRule preserves list[str] options (e.g. category_ids) alongside booleans
            from movarr.core.config import JobScheduleRule

            sched = JobScheduleRule.from_dict({
                "enabled": True,
                "cron": "0 3 * * *",
                "options": {"incomplete_only": False, "category_ids": ["anime_jp", "movies"]},
            })
            self.assertEqual(sched.options["incomplete_only"], False)
            self.assertEqual(sched.options["category_ids"], ["anime_jp", "movies"])
            self.assertEqual(sched.to_dict()["options"]["category_ids"], ["anime_jp", "movies"])

            # 4. DryRunClassificationCache stores per-settings results, consumes on pop, and invalidates on settings change
            from movarr.jobs.base import DryRunClassificationCache, make_path_cache_key, make_settings_fingerprint

            cache = DryRunClassificationCache(ttl_sec=60.0)
            fp1 = make_settings_fingerprint(st)
            k1 = make_path_cache_key(sample_file, fp1, extra="anime_jp")
            cache.put(k1, res)
            st_info = cache.status(fp1)
            self.assertIsNotNone(st_info)
            assert st_info is not None
            self.assertEqual(st_info["count"], 1)

            # Changing settings produces a different fingerprint -> old cache not reported as active
            st.data["general"]["tmdb_language"] = "en-US"
            fp2 = make_settings_fingerprint(st)
            self.assertNotEqual(fp1, fp2)
            self.assertIsNone(cache.status(fp2))

            # Popping consumes the cached entry once
            self.assertIs(cache.pop(k1), res)
            self.assertIsNone(cache.pop(k1))
            self.assertIsNone(cache.status(fp1))

    def test_wrap_mode_title_folder_resolution_and_plexmatch_targets(self) -> None:
        from movarr.core.config import CategoryRule
        from movarr.core.media_meta import resolve_title_folder_path
        from movarr.jobs.sync_plexmatch import SyncPlexmatchJob

        with tempfile.TemporaryDirectory() as td:
            cfg = _make_cfg(td)
            st = SettingsStore(cfg.settings_file)
            tv_cat = CategoryRule.from_dict({
                "id": "tv_shows",
                "name": "TV Shows",
                "folder": "TV Shows/{country}",
                "folder_mode": "wrap",
                "write_plexmatch": True,
                "tmdb_rule": {"enabled": True, "media_type": "tv"},
            })
            keep_cat = CategoryRule.from_dict({
                "id": "movies",
                "name": "Movies",
                "folder": "Movies/{country}",
                "folder_mode": "keep",
                "write_plexmatch": True,
                "tmdb_rule": {"enabled": True, "media_type": "movie"},
            })
            st.data["categories"] = [tv_cat.to_dict(), keep_cat.to_dict()]
            st.save()

            series_root = cfg.media_dir / "TV Shows" / "United States" / "Loki (2021)"
            s01 = series_root / "Loki.S01.1080p"
            s02 = series_root / "Loki.S02.1080p"
            s01.mkdir(parents=True)
            s02.mkdir(parents=True)

            # Wrap mode resolves both season folders to the series root
            self.assertEqual(resolve_title_folder_path(s01, cfg.media_dir, tv_cat), series_root)
            self.assertEqual(resolve_title_folder_path(s02, cfg.media_dir, tv_cat), series_root)
            # Passing the series root itself stays at the series root (never climbs to country bucket)
            self.assertEqual(resolve_title_folder_path(series_root, cfg.media_dir, tv_cat), series_root)

            # Keep mode keeps the item folder as-is
            movie_dir = cfg.media_dir / "Movies" / "United States" / "Matrix.1999"
            movie_dir.mkdir(parents=True)
            self.assertEqual(resolve_title_folder_path(movie_dir, cfg.media_dir, keep_cat), movie_dir)

            # SyncPlexmatchJob deduplicates both wrapped seasons to the single series root
            state = StateStore(cfg.db_file)
            state.set("Loki.S01.1080p", status="moved", category="TV Shows/United States", dst_path=str(s01), matched_title="Loki", tmdb_id=84958)
            state.set("Loki.S02.1080p", status="moved", category="TV Shows/United States", dst_path=str(s02), matched_title="Loki", tmdb_id=84958)
            job = SyncPlexmatchJob(cfg, st, state)
            targets = job._collect_tracked_targets()
            self.assertEqual([t[0] for t in targets], [series_root])

    def test_structured_reason_storage_and_multiline_error_summary(self) -> None:
        from movarr.engine import _summarize_error_detail

        with tempfile.TemporaryDirectory() as td:
            cfg = _make_cfg(td)
            state = StateStore(cfg.db_file)
            iid = state.set(
                "Sample.Show",
                status="skipped",
                reason="No video files found",
                reason_code="no_video_files",
                reason_params={"count": 0},
            )
            rec = state.get_by_id(iid)
            assert rec is not None
            self.assertEqual(rec["reason_code"], "no_video_files")
            self.assertEqual(json.loads(rec["reason_params"]), {"count": 0})

            # Updating plain reason without reason_code clears stale structured code
            state.set("Sample.Show", item_id=iid, status="pending", reason="Legacy custom note")
            rec2 = state.get_by_id(iid)
            assert rec2 is not None
            self.assertEqual(rec2["reason_code"], "")
            self.assertEqual(rec2["reason_params"], "{}")

        summary, detail = _summarize_error_detail("Windows SSH move failed (rc=255)\n@@@ WARNING @@@\nHost key changed")
        self.assertEqual(summary, "Windows SSH move failed (rc=255)")
        self.assertIn("Host key changed", detail)
        short_s, short_d = _summarize_error_detail("Simple single-line error")
        self.assertEqual(short_s, "Simple single-line error")
        self.assertEqual(short_d, "")


if __name__ == "__main__":
    unittest.main()
