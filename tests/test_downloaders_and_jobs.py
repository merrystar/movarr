"""Unit tests: TestDownloadersAndJobs."""

from __future__ import annotations

from tests._helpers import *  # noqa: F401,F403
from tests._helpers import _make_cfg


class TestDownloadersAndJobs(unittest.TestCase):
    def test_transmission_auth_and_similarity(self) -> None:
        self.assertEqual(TransmissionClient._basic_auth_header("user", "pass"), "Basic dXNlcjpwYXNz")
        self.assertGreaterEqual(title_similarity("Ghost in the Shell", "Ghost in the Shell:"), 0.95)
        self.assertEqual(title_similarity("Amélie", "Amélie!"), 1.0)
        self.assertEqual(title_similarity("ワンピース", "ワンピース"), 1.0)
        self.assertEqual(parse_titles("Movie (Amélie) (दंगल) (العربية)"), ["Movie", "Amélie", "दंगल", "العربية"])
        self.assertEqual(parse_titles("【Sub】Show (Eat, Pray, Love) (進撃の巨人・劇場版)"), ["Show", "Eat, Pray, Love", "進撃の巨人・劇場版"])
        self.assertEqual(parse_titles("【Sub】Eat, Pray, Love 2010 1080p.mkv"), ["Eat, Pray, Love"])
        self.assertEqual(parse_year("【Sub】Eat, Pray, Love 2010 1080p.mkv"), 2010)
        self.assertEqual(parse_titles("Mr. Robot (2015) [1080p].mkv"), ["Mr. Robot"])
        self.assertEqual(parse_year("Mr. Robot (2015) [1080p].mkv"), 2015)
        self.assertEqual(parse_titles("2.5.Dimensional.Seduction.S01E01.1080p.mkv"), ["2.5 Dimensional Seduction"])
        self.assertEqual(parse_titles("Evangelion 3.0+1.0 (2021) [BD 1080p].mkv"), ["Evangelion 3.0+1.0"])
        self.assertEqual(parse_year("Evangelion 3.0+1.0 (2021) [BD 1080p].mkv"), 2021)

    def test_stability_adult_keywords_and_jobs(self) -> None:
        from movarr.core.stability import ItemStabilityTracker
        from movarr.jobs import BaseJob, JobManager, JobRunContext

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            f = d / "movie.mkv"
            f.write_bytes(b"abc")
            tracker = ItemStabilityTracker()
            # Scan 1: new observation -> 0/2
            ok1, _ = tracker.check_ready(f, 2)
            self.assertFalse(ok1)
            # Scan 2: unchanged -> 1/2
            ok2, _ = tracker.check_ready(f, 2)
            self.assertFalse(ok2)
            # File grows -> resets to 0/2
            f.write_bytes(b"abcdef")
            ok3, _ = tracker.check_ready(f, 2)
            self.assertFalse(ok3)
            # Two consecutive unchanged scans -> ready
            self.assertFalse(tracker.check_ready(f, 2)[0])
            self.assertTrue(tracker.check_ready(f, 2)[0])

            # Custom editable adult keywords (plain + re:)
            self.assertTrue(is_adult_suspect("Sample.CUSTOM_TAG.mp4", ["custom_tag"]))
            self.assertFalse(is_adult_suspect("Sample.jav.mp4", ["custom_tag"]))
            self.assertTrue(is_adult_suspect("Sample.XYZ999.mp4", [r"/XYZ\d{3}/"]))

            # BaseJob ABC + JobManager structured progress & logs
            class DummyJob(BaseJob):
                supports_dry_run = True

                @property
                def id(self) -> str:
                    return "dummy"

                @property
                def name(self) -> str:
                    return "Dummy Job"

                @property
                def description(self) -> str:
                    return "Test job"

                async def run(self, ctx: JobRunContext, *, dry_run: bool = False) -> dict[str, object]:
                    ctx.set_progress(1, 1, stage="Done", detail="ok")
                    ctx.inc_metric("checked")
                    ctx.log("INFO", f"ran dry_run={dry_run}")
                    return {"dry_run": dry_run}

            async def _run_mgr() -> tuple[dict[str, object], dict[str, object]]:
                db_state = StateStore(d / "movarr.db")
                mgr = JobManager(state=db_state)
                mgr.register(DummyJob())
                ok, _ = mgr.start_job("dummy", dry_run=True)
                self.assertTrue(ok)
                await asyncio.sleep(0.05)
                snap = mgr.snapshot_job("dummy")
                assert snap is not None
                # Simulate service restart -> new JobManager reloads persisted state from SQLite
                mgr2 = JobManager(state=db_state)
                mgr2.register(DummyJob())
                reloaded = mgr2.snapshot_job("dummy")
                assert reloaded is not None
                return snap, reloaded

            snap, reloaded = asyncio.run(_run_mgr())
            self.assertEqual(snap["status"], "completed")
            self.assertEqual(snap["metrics"], {"checked": 1})
            self.assertEqual(snap["progress"]["percent"], 100)
            self.assertEqual(reloaded["status"], "completed")
            self.assertEqual(reloaded["metrics"], {"checked": 1})

            from movarr.bots import BaseInteractiveBot, DiscordInteractiveBot, NtfyInteractiveBot, SlackInteractiveBot, TelegramInteractiveBot
            for cls in (DiscordInteractiveBot, TelegramInteractiveBot, SlackInteractiveBot, NtfyInteractiveBot):
                self.assertTrue(issubclass(cls, BaseInteractiveBot))

    def test_downloaders_qbittorrent_router_and_bot_magnet_intake(self) -> None:
        from movarr.bots.base import extract_magnet_links
        from movarr.integrations.downloaders import (
            DownloadClientRouter,
            DownloadItem,
            QBittorrentClient,
            TransmissionClient,
        )
        from movarr.integrations.downloaders.qbittorrent import _map_qbit_state

        # Case 1: Magnet URI extraction handles plain text, Slack angle brackets, and deduplication
        raw_msg = (
            "Please grab <magnet:?xt=urn:btih:ABCDEF123456&amp;dn=Test+Show|Test Show> "
            "and magnet:?xt=urn:btih:ABCDEF123456&dn=Test+Show plus magnet:?xt=urn:btih:999999."
        )
        links = extract_magnet_links(raw_msg)
        self.assertEqual(
            links,
            [
                "magnet:?xt=urn:btih:ABCDEF123456&dn=Test+Show",
                "magnet:?xt=urn:btih:999999",
            ],
        )

        # Case 2: qBittorrent state mapping covers downloading, paused, checking, moving, seeding, error
        self.assertEqual(_map_qbit_state("downloading", 0.4), "downloading")
        self.assertEqual(_map_qbit_state("metaDL", 0.0), "retrieving_metadata")
        self.assertEqual(_map_qbit_state("pausedDL", 0.5), "paused")
        self.assertEqual(_map_qbit_state("stoppedUP", 1.0), "completed")
        self.assertEqual(_map_qbit_state("uploading", 1.0), "seeding")
        self.assertEqual(_map_qbit_state("checkingDL", 0.9), "checking")
        self.assertEqual(_map_qbit_state("checkingUP", 1.0), "checking")
        self.assertEqual(_map_qbit_state("moving", 1.0), "moving")
        self.assertEqual(_map_qbit_state("missingFiles", 0.0), "error")
        self.assertEqual(_map_qbit_state("unknown", 1.0), "checking")
        self.assertEqual(_map_qbit_state("futureMovingState", 1.0), "checking")
        moving_item = DownloadItem(id="m1", name="Loki.S02", backend="qbittorrent", status="moving", progress=1.0)
        self.assertTrue(moving_item.is_in_progress)
        self.assertFalse(moving_item.is_finished)
        checking_up_item = DownloadItem(id="c1", name="Loki.S02", backend="qbittorrent", status="checking", progress=1.0)
        self.assertTrue(checking_up_item.is_in_progress)
        self.assertFalse(checking_up_item.is_finished)

        # Case 3: DownloadClientRouter hybrid completion states (active / completed / unknown)
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            st = SettingsStore(d / "settings.json")
            st.data["integrations"]["transmission"] = {"enabled": True, "url": "http://127.0.0.1:9091/transmission/rpc"}
            st.data["integrations"]["qbittorrent"] = {"enabled": True, "url": "http://127.0.0.1:8080"}
            st.save()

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
                tmdb_api_key="",
                tmdb_read_token="",
                tmdb_language="en-US",
                gemini_api_key="",
                gemini_model="",
                transmission_url="http://127.0.0.1:9091/transmission/rpc",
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
                qbittorrent_url="http://127.0.0.1:8080",
            )
            st.apply_runtime_overrides(cfg)
            self.assertEqual(cfg.qbittorrent_url, "http://127.0.0.1:8080")

            router = DownloadClientRouter(cfg, st, None)  # type: ignore[arg-type]
            self.assertIsInstance(router.transmission, TransmissionClient)
            self.assertIsInstance(router.qbittorrent, QBittorrentClient)
            self.assertEqual(len(router.active_clients()), 2)

            async def _stub_tr_list():
                return [
                    DownloadItem(id="1", backend="transmission", name="Active.Movie.mkv", status="downloading", progress=0.42),
                    DownloadItem(id="2", backend="transmission", name="Done.Movie.mkv", status="seeding", progress=1.0),
                ]

            async def _stub_qb_list():
                return [
                    DownloadItem(id="abc", backend="qbittorrent", name="Qbit.Anime.S01", status="completed", progress=1.0),
                    DownloadItem(id="err1", backend="qbittorrent", name="Errored.Show.S01", status="error", progress=1.0),
                ]

            paused_ids: list[str] = []

            async def _stub_tr_pause(item_id: str) -> bool:
                paused_ids.append(f"tr:{item_id}")
                return True

            async def _stub_qb_pause(item_id: str) -> bool:
                paused_ids.append(f"qb:{item_id}")
                return True

            router.transmission.list_items = _stub_tr_list  # type: ignore[method-assign]
            router.qbittorrent.list_items = _stub_qb_list  # type: ignore[method-assign]
            router.transmission.pause = _stub_tr_pause  # type: ignore[method-assign]
            router.qbittorrent.pause = _stub_qb_pause  # type: ignore[method-assign]

            states, failed = asyncio.run(router.fetch_states_safe())
            self.assertFalse(failed)
            self.assertEqual(states.get("Active.Movie.mkv"), "active")
            self.assertEqual(states.get("Done.Movie.mkv"), "completed")
            self.assertEqual(states.get("Qbit.Anime.S01"), "completed")
            self.assertEqual(states.get("Errored.Show.S01"), "active")
            self.assertEqual(asyncio.run(router.download_state_for_name("ManualCopy.mkv")), "unknown")

            # pause_by_name pauses seeding torrents to release file handles, and skips already-completed items
            self.assertEqual(asyncio.run(router.pause_by_name("Done.Movie.mkv")), ["Transmission"])
            self.assertEqual(asyncio.run(router.pause_by_name("Qbit.Anime.S01")), [])
            self.assertEqual(paused_ids, ["tr:2"])

            # Case 4: Unreachable client flags any_failed=True so scan_once protects unknown items
            async def _stub_tr_fail():
                router.transmission.last_fetch_ok = False
                return []

            router.transmission.list_items = _stub_tr_fail  # type: ignore[method-assign]
            states2, failed2 = asyncio.run(router.fetch_states_safe())
            self.assertTrue(failed2)
            self.assertEqual(states2.get("Qbit.Anime.S01"), "completed")
            self.assertNotIn("Active.Movie.mkv", states2)

            # Case 5: restrict_to_inbox filters out non-inbox downloads and passes save_path on add_torrent
            from movarr.integrations.downloaders.base import path_matches_inbox

            self.assertTrue(path_matches_inbox("/downloads/inbox", "/downloads/inbox/"))
            self.assertTrue(path_matches_inbox("/downloads/inbox/sub", "/downloads/inbox"))
            self.assertFalse(path_matches_inbox("/downloads/inbox2", "/downloads/inbox"))
            self.assertTrue(path_matches_inbox(r"D:\Inbox\Movies", r"d:/inbox"))

            st.data["integrations"]["qbittorrent"]["restrict_to_inbox"] = True
            st.data["integrations"]["qbittorrent"]["inbox_root"] = "/downloads/inbox"
            st.data["integrations"]["transmission"]["enabled"] = False
            st.save()

            async def _stub_qb_mixed():
                router.qbittorrent.last_fetch_ok = True
                return [
                    DownloadItem(id="1", backend="qbittorrent", name="InInbox.mkv", status="downloading", progress=0.5, save_path="/downloads/inbox"),
                    DownloadItem(id="2", backend="qbittorrent", name="GameISO.iso", status="downloading", progress=0.2, save_path="/downloads/games"),
                ]

            captured_save_path: list[str] = []

            async def _stub_qb_add(*, magnet="", torrent_bytes=None, filename="", save_path=""):
                captured_save_path.append(save_path)
                return True, "ok"

            router.qbittorrent.list_items = _stub_qb_mixed  # type: ignore[method-assign]
            router.qbittorrent.add_torrent = _stub_qb_add  # type: ignore[method-assign]

            filtered = asyncio.run(router.list_all())
            self.assertEqual([it.name for it in filtered], ["InInbox.mkv"])
            f_states, f_failed = asyncio.run(router.fetch_states_safe())
            self.assertFalse(f_failed)
            self.assertEqual(f_states, {"InInbox.mkv": "active"})
            ok_add, _ = asyncio.run(router.add_torrent(magnet="magnet:?xt=urn:btih:111"))
            self.assertTrue(ok_add)
            self.assertEqual(captured_save_path, ["/downloads/inbox"])

            # Case 6: qBittorrent v5.2+ API key uses Bearer header and skips /api/v2/auth/login
            class _FakeResp:
                status = 200
                headers = {"Content-Type": "text/plain"}

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *args):
                    return False

                async def text(self) -> str:
                    return "v5.2.0"

            seen_calls: list[tuple[str, str, dict]] = []

            class _FakeSession:
                def get(self, url, **kwargs):
                    seen_calls.append(("GET", url, kwargs))
                    return _FakeResp()

                def post(self, url, **kwargs):
                    seen_calls.append(("POST", url, kwargs))
                    return _FakeResp()

            cfg.qbittorrent_api_key = "qbt_testapikey1234567890abcdef"
            cfg.qbittorrent_user = "admin"
            cfg.qbittorrent_pass = "secret"
            qb_api = QBittorrentClient(cfg, _FakeSession())  # type: ignore[arg-type]
            self.assertTrue(asyncio.run(qb_api.ping()))
            self.assertEqual(len(seen_calls), 1)
            self.assertEqual(seen_calls[0][0], "GET")
            self.assertTrue(seen_calls[0][1].endswith("/api/v2/app/version"))
            self.assertEqual(
                seen_calls[0][2].get("headers"),
                {"Authorization": "Bearer qbt_testapikey1234567890abcdef"},
            )

    def test_job_scheduling_cron_and_notification_policies(self) -> None:
        from datetime import datetime, timezone
        from movarr.engine import MovarrEngine
        from movarr.jobs.base import BaseJob, JobRunContext, next_cron_run, validate_cron_expr

        ok1, _ = validate_cron_expr("0 3 * * *")
        self.assertTrue(ok1)
        ok2, _ = validate_cron_expr("*/15 * * * *")
        self.assertTrue(ok2)
        bad, err = validate_cron_expr("not a cron")
        self.assertFalse(bad)
        self.assertTrue(bool(err))

        base_dt = datetime(2026, 12, 10, 2, 59, 0, tzinfo=timezone.utc)
        nxt = next_cron_run("0 3 * * *", base=base_dt)
        self.assertEqual(nxt, datetime(2026, 12, 10, 3, 0, 0, tzinfo=timezone.utc))

        with tempfile.TemporaryDirectory() as td:
            cfg = _make_cfg(td)
            eng = MovarrEngine(cfg, SettingsStore(cfg.settings_file), StateStore(cfg.db_file))

            class _DummyJob(BaseJob):
                id = "dummy_sched_job"
                name = "Dummy Scheduled Job"
                description = "Test job"

                def __init__(self) -> None:
                    self.runs: list[dict[str, Any]] = []

                async def run(self, ctx: JobRunContext, *, dry_run: bool = False, options: dict[str, Any] | None = None) -> dict[str, Any]:
                    self.runs.append({"dry_run": dry_run, "options": dict(options or {})})
                    ctx.inc_metric("repaired", 2)
                    return {"repaired": 2}

            dummy = _DummyJob()
            eng.jobs.register(dummy)

            # Configure schedule for 03:00 daily with on_changes_or_error
            eng.settings.set_job_schedule(
                dummy.id,
                {
                    "enabled": True,
                    "cron": "0 3 * * *",
                    "notify_policy": "on_changes_or_error",
                    "options": {"full_sync": True},
                },
            )
            snap = eng.jobs.snapshot_job(dummy.id)
            assert snap is not None
            self.assertTrue(snap["schedule"]["enabled"])
            self.assertIsNotNone(snap["next_run_at"])

            bot_msgs: list[str] = []
            notif_calls: list[tuple[str, str, str]] = []

            class _FakeBotHub:
                async def notify_text(self, text: str) -> None:
                    bot_msgs.append(text)

            class _FakeNotifier:
                async def notify(self, event: str, title: str, body: str, click_url: str = "") -> int:
                    notif_calls.append((event, title, body))
                    return 1

            eng.bot_hub = _FakeBotHub()  # type: ignore[assignment]
            eng.notifier = _FakeNotifier()  # type: ignore[assignment]

            async def _exercise() -> None:
                # Non-matching minute -> not triggered
                self.assertEqual(eng._run_due_scheduled_jobs(datetime(2026, 12, 10, 2, 59, tzinfo=timezone.utc)), [])
                # Matching minute -> triggered once, duplicate same minute skipped
                due_dt = datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc)
                self.assertEqual(eng._run_due_scheduled_jobs(due_dt), [dummy.id])
                self.assertEqual(eng._run_due_scheduled_jobs(due_dt), [])
                st = eng.jobs._states[dummy.id]
                assert st.task is not None
                await st.task

                # Manual trigger should not send scheduled notifications
                await eng._on_job_complete(dummy.id, {"id": dummy.id, "name": dummy.name, "status": "completed", "metrics": {"repaired": 1}, "summary": {}}, "manual")
                # on_changes_or_error with zero changes -> no notification
                await eng._on_job_complete(dummy.id, {"id": dummy.id, "name": dummy.name, "status": "completed", "metrics": {}, "summary": {}}, "schedule")

            asyncio.run(_exercise())
            self.assertEqual(len(dummy.runs), 1)
            self.assertEqual(dummy.runs[0]["options"], {"full_sync": True})
            self.assertEqual(len(bot_msgs), 1)
            self.assertIn("repaired=2", bot_msgs[0])
            self.assertEqual(len(notif_calls), 1)
            self.assertEqual(notif_calls[0][0], "auto_move")

    def test_sync_arr_job_registers_only_missing_known_tmdb_items(self) -> None:
        from unittest.mock import patch
        from movarr.jobs.base import JobRunContext
        from movarr.jobs.sync_arr import SyncArrJob

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            cfg = _make_cfg(td)
            cfg.radarr_url = "http://radarr.local:7878"
            cfg.radarr_api_key = "rk"
            st = SettingsStore(cfg.settings_file)
            payload = dict(st.data)
            payload["integrations"]["radarr"] = {
                "enabled": True,
                "url": "http://radarr.local:7878",
                "auto_register_enabled": True,
                "rules": [{"category_id": "c0000001", "countries": []}],
            }
            payload["integrations"]["sonarr"]["enabled"] = False
            st.update(payload)

            state = StateStore(d / "movarr.db")
            # 1) Already in Radarr (tmdb 100)
            p1 = cfg.media_dir / "Movies" / "United States" / "Existing (2020)"
            p1.mkdir(parents=True)
            state.set("Existing (2020)", status="moved", category="Movies/United States", locale="United States", matched_title="Existing", tmdb_id=100, dst_path=str(p1))
            # 2) Missing from Radarr (tmdb 244786)
            p2 = cfg.media_dir / "Movies" / "United States" / "Whiplash (2014)"
            p2.mkdir(parents=True)
            state.set("Whiplash (2014)", status="moved", category="Movies/United States", locale="United States", matched_title="Whiplash", tmdb_id=244786, dst_path=str(p2))
            # 3) No tmdb_id -> skipped without external search
            p3 = cfg.media_dir / "Movies" / "United States" / "Unknown (2022)"
            p3.mkdir(parents=True)
            state.set("Unknown (2022)", status="moved", category="Movies/United States", locale="United States", matched_title="Unknown", tmdb_id=None, dst_path=str(p3))
            # 4) Already in Radarr with stale en-US path -> updated in place
            p4 = cfg.media_dir / "Movies" / "United States" / "Forrest Gump (1994)"
            p4.mkdir(parents=True)
            state.set("Forrest Gump (1994)", status="moved", category="Movies/United States", locale="United States", matched_title="Forrest Gump", tmdb_id=13, dst_path=str(p4))

            registered_calls: list[int] = []
            updated_calls: list[tuple[int, str]] = []

            from movarr.integrations.clients import ArrClient

            class _FakeArr(ArrClient):
                def __init__(self, c, s):
                    self.cfg = c
                    self.session = s
                async def list_radarr_movies(self):
                    return {
                        100: {"id": 1, "tmdbId": 100, "path": "/media/Movies/United States/Existing (2020)"},
                        13: {"id": 5, "tmdbId": 13, "path": "/media/Movies/en-US/Forrest Gump (1994)"},
                    }
                async def list_sonarr_series(self):
                    return {}
                def should_register(self, cat, locale):
                    return True
                async def add_radarr_movie(self, tmdb_id, service_path):
                    registered_calls.append(int(tmdb_id))
                    return "added", ""
                async def update_radarr_movie_path(self, movie, new_path):
                    updated_calls.append((int(movie["tmdbId"]), new_path))
                    return True

            class _FakeSession:
                async def __aenter__(self):
                    return self
                async def __aexit__(self, *args):
                    return False

            job = SyncArrJob(cfg, st, state)
            ctx = JobRunContext(job.id, echo_to_logger=False)
            with patch("movarr.jobs.sync_arr.ArrClient", _FakeArr), \
                 patch("movarr.jobs.sync_arr.aiohttp.ClientSession", return_value=_FakeSession(), create=True):
                res = asyncio.run(job.run(ctx, dry_run=False))

            self.assertEqual(registered_calls, [244786])
            self.assertEqual(updated_calls, [(13, "/media/Movies/United States/Forrest Gump (1994)")])
            self.assertEqual(res["registered"], 1)
            self.assertEqual(res["updated"], 1)
            self.assertEqual(res["already_ok"], 1)
            self.assertEqual(res["skipped"], 1)

            # Verify _parse_arr_error distinguishes true duplicate movie vs path-already-used error
            from movarr.integrations.clients import _parse_arr_error

            is_exists, _ = _parse_arr_error(
                '[{"propertyName":"TmdbId","errorMessage":"This movie has already been added","errorCode":"MovieExistsValidator"}]',
                {"MovieExistsValidator"},
            )
            self.assertTrue(is_exists)
            is_exists_path, err_msg = _parse_arr_error(
                '[{"propertyName":"Path","errorMessage":"Path is already configured for another movie","errorCode":"MoviePathValidator"}]',
                {"MovieExistsValidator"},
            )
            self.assertFalse(is_exists_path)
            self.assertIn("already configured", err_msg)

    def test_import_existing_media_job_registers_matched_and_unmatched_separately(self) -> None:
        from unittest.mock import patch
        from movarr.classifiers import Classification
        from movarr.core.media_meta import read_meta
        from movarr.jobs.base import JobRunContext
        from movarr.jobs.import_existing import ImportExistingMediaJob

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            cfg = _make_cfg(td)
            st = SettingsStore(cfg.settings_file)
            state = StateStore(d / "movarr.db")

            # 1) Already managed folder -> skipped as already_managed
            p_managed = cfg.media_dir / "Movies" / "United States" / "Existing (2020)"
            p_managed.mkdir(parents=True)
            (p_managed / "existing.mkv").write_bytes(b"v")
            state.set("Existing (2020)", status="moved", category="Movies/United States", dst_path=str(p_managed))

            # 2) Unmanaged folder that matches metadata -> imported
            p_matched = cfg.media_dir / "Movies" / "United States" / "Forrest Gump (1994)"
            p_matched.mkdir(parents=True)
            (p_matched / "Forrest.Gump.1994.mp4").write_bytes(b"v")

            # 3) Unmanaged folder that fails metadata match -> still registered in DB, reported in unmatched_items
            p_unmatched = cfg.media_dir / "Movies" / "United States" / "Mystery Home Video"
            p_unmatched.mkdir(parents=True)
            (p_unmatched / "mystery.mkv").write_bytes(b"v")

            async def _fake_classify(path, c, s, tmdb, ai, **kw):
                if "Forrest Gump" in path.name:
                    return Classification(
                        "auto",
                        "Case 1",
                        category="c0000001",
                        locale="United States",
                        matched_title="Forrest Gump",
                        year=1994,
                        media_type="movie",
                        country="United States",
                        tmdb_id=13,
                        imdb_id="tt0109830",
                        reason="TMDB match",
                    )
                return Classification(
                    "manual",
                    "Case 6",
                    reason="No TMDB or AI match",
                )

            class _FakeSession:
                async def __aenter__(self):
                    return self
                async def __aexit__(self, *args):
                    return False

            job = ImportExistingMediaJob(cfg, st, state)
            ctx = JobRunContext(job.id, echo_to_logger=False)
            with patch("movarr.jobs.import_existing.classify_item", side_effect=_fake_classify), \
                 patch("movarr.jobs.import_existing.aiohttp.ClientSession", return_value=_FakeSession(), create=True):
                res = asyncio.run(job.run(ctx, dry_run=False))

            self.assertEqual(res["imported"], 1)
            self.assertEqual(res["unmatched"], 1)
            self.assertEqual(res["already_managed"], 1)
            self.assertEqual(len(res["moved_items"]), 1)
            self.assertEqual(len(res["unmatched_items"]), 1)
            self.assertIn("Mystery Home Video", res["unmatched_items"][0]["path"])

            # Both unmanaged folders were registered in DB & .movarr.json without moving files
            rec_m = state.get("Forrest Gump (1994)")
            assert rec_m is not None
            self.assertEqual(rec_m["status"], "moved")
            self.assertEqual(rec_m["tmdb_id"], 13)
            self.assertEqual(rec_m["dst_path"], str(p_matched))
            self.assertIsNotNone(read_meta(p_matched))

            rec_u = state.get("Mystery Home Video")
            assert rec_u is not None
            self.assertEqual(rec_u["status"], "moved")
            self.assertIsNone(rec_u["tmdb_id"])
            self.assertEqual(rec_u["dst_path"], str(p_unmatched))
            self.assertIsNotNone(read_meta(p_unmatched))

    def test_sync_plexmatch_job_only_touches_db_tracked_folders(self) -> None:
        from unittest.mock import patch
        from movarr.jobs.base import JobRunContext
        from movarr.jobs.sync_plexmatch import SyncPlexmatchJob

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            cfg = _make_cfg(td)
            st = SettingsStore(cfg.settings_file)
            payload = dict(st.data)
            for cat in payload["categories"]:
                if cat["id"] == "c0000001":
                    cat["write_plexmatch"] = True
            st.update(payload)

            state = StateStore(d / "movarr.db")
            p_tracked = cfg.media_dir / "Movies" / "United States" / "Tracked Movie (2020)"
            p_tracked.mkdir(parents=True)
            state.set(
                "Tracked Movie (2020)",
                status="moved",
                category="Movies/United States",
                matched_title="Tracked Movie",
                tmdb_id=555,
                dst_path=str(p_tracked),
            )

            p_unmanaged = cfg.media_dir / "Movies" / "United States" / "Unmanaged Movie (2021)"
            p_unmanaged.mkdir(parents=True)

            class _FakeSession:
                async def __aenter__(self):
                    return self
                async def __aexit__(self, *args):
                    return False

            job = SyncPlexmatchJob(cfg, st, state)
            ctx = JobRunContext(job.id, echo_to_logger=False)
            res = asyncio.run(job.run(ctx, dry_run=False))

            self.assertEqual(res["total"], 1)
            self.assertEqual(res["created"], 1)
            self.assertTrue((p_tracked / ".plexmatch").is_file())
            self.assertFalse((p_unmanaged / ".plexmatch").exists())

    def test_refresh_metadata_job_clears_incomplete_flag_without_moving(self) -> None:
        from unittest.mock import patch
        from movarr.classifiers import Classification
        from movarr.core.media_meta import is_meta_incomplete, read_meta, record_folder_source
        from movarr.jobs.base import JobRunContext
        from movarr.jobs.refresh_metadata import RefreshMetadataJob

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            cfg = _make_cfg(d)
            st = SettingsStore(d / "settings.json")
            state = StateStore(d / "movarr.db")
            st.data["categories"] = [
                {
                    "id": "cat_anime",
                    "name": "Animations",
                    "folder": "Animations/{country}",
                    "use_country_folder": True,
                    "tmdb_rule": {"enabled": True, "media_type": "tv", "include_genres": ["Animation"]},
                }
            ]
            st.save()

            item_dir = cfg.media_dir / "Animations" / "Japan" / "Cyberpunk.Edgerunners"
            item_dir.mkdir(parents=True)
            (item_dir / "ep01.mkv").write_bytes(b"video")
            record_folder_source(
                item_dir,
                source_name="Cyberpunk.Edgerunners",
                is_file=False,
                move_backend="local",
                category_id="cat_anime",
                title="Cyberpunk: Edgerunners",
                tmdb_id=105248,
                incomplete=True,
            )
            state.set(
                "Cyberpunk.Edgerunners",
                status="moved",
                category="Animations/Japan",
                locale="US",
                matched_title="Cyberpunk: Edgerunners",
                tmdb_id=105248,
                dst_path=str(item_dir),
            )
            self.assertTrue(is_meta_incomplete(state.get("Cyberpunk.Edgerunners") or {}, cfg.media_dir))

            class _FakeSession:
                async def __aenter__(self):
                    return self
                async def __aexit__(self, *args):
                    return False

            async def _fake_classify(*args, **kwargs) -> Classification:
                return Classification(
                    "auto",
                    "Case 2 (TMDB)",
                    category="cat_anime",
                    locale="JP",
                    matched_title="Cyberpunk: Edgerunners",
                    original_title="Cyberpunk: Edgerunners",
                    year=2022,
                    media_type="tv",
                    country="Japan",
                    origin_country=["JP"],
                    original_language="en",
                    primary_genre="Animation",
                    tmdb_id=105248,
                )

            job = RefreshMetadataJob(cfg, st, state)
            ctx = JobRunContext(job.id, echo_to_logger=False)
            with patch("movarr.jobs.refresh_metadata.aiohttp.ClientSession", return_value=_FakeSession(), create=True), \
                 patch("movarr.jobs.refresh_metadata.classify_item", side_effect=_fake_classify):
                res = asyncio.run(job.run(ctx, dry_run=False, options={"incomplete_only": True}))

            self.assertEqual(res["metrics"]["refreshed"], 1)
            self.assertEqual(res["metrics"]["unchanged"], 0)
            self.assertEqual(res["metrics"]["errors"], 0)
            self.assertIn("country: - → JP", res["moved_items"][0]["dst"])
            self.assertIn("meta: incomplete → complete", res["moved_items"][0]["dst"])
            self.assertFalse(is_meta_incomplete(state.get("Cyberpunk.Edgerunners") or {}, cfg.media_dir))
            meta = read_meta(item_dir) or {}
            self.assertEqual(meta.get("origin_country"), ["JP"])
            self.assertNotIn("incomplete", meta)
            self.assertEqual((state.get("Cyberpunk.Edgerunners") or {}).get("locale"), "JP")

            # Re-running with incomplete_only=False reports unchanged=1 and refreshed=0
            ctx2 = JobRunContext(job.id, echo_to_logger=False)
            with patch("movarr.jobs.refresh_metadata.aiohttp.ClientSession", return_value=_FakeSession(), create=True), \
                 patch("movarr.jobs.refresh_metadata.classify_item", side_effect=_fake_classify):
                res2 = asyncio.run(job.run(ctx2, dry_run=True, options={"incomplete_only": False}))
            self.assertEqual(res2["metrics"]["refreshed"], 0)
            self.assertEqual(res2["metrics"]["unchanged"], 1)
            self.assertEqual(res2["moved_items"], [])

    def test_retrieving_metadata_state_mapping(self) -> None:
        from movarr.integrations.downloaders.base import DownloadItem
        from movarr.integrations.downloaders.qbittorrent import _map_qbit_state
        from movarr.integrations.downloaders.transmission import _map_transmission_status

        self.assertEqual(_map_qbit_state("metaDL", 0.0), "retrieving_metadata")
        self.assertEqual(_map_qbit_state("forcedMetaDL", 0.0), "retrieving_metadata")
        self.assertEqual(_map_qbit_state("downloading", 0.25), "downloading")

        self.assertEqual(_map_transmission_status(4, 0.0, 0.45), "retrieving_metadata")
        self.assertEqual(_map_transmission_status(4, 0.25, 1.0), "downloading")

        item = DownloadItem(id="1", name="Magnet", backend="transmission", status="retrieving_metadata", progress=0.45)
        self.assertTrue(item.is_in_progress)
        self.assertFalse(item.is_finished)

    def test_import_existing_excludes_adult_and_handles_leading_token_templates(self) -> None:
        from unittest.mock import patch
        from movarr.classifiers import Classification
        from movarr.jobs.base import JobRunContext
        from movarr.jobs.import_existing import ImportExistingMediaJob
        from movarr.jobs.reorganize import iter_media_reorganize_targets

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            cfg = _make_cfg(td)
            st = SettingsStore(cfg.settings_file)
            payload = dict(st.data)
            # Configure Movies with a leading-token template '{country}/Movies'
            for cat in payload["categories"]:
                if cat["id"] == "c0000001":
                    cat["folder"] = "{country}/Movies"
            # Add an 'H' category with tmdb_rule.enabled=True AND set it as adult_guard.target_category
            payload["categories"].append({
                "id": "H",
                "name": "H",
                "folder": "H",
                "auto_move": False,
                "tmdb_rule": {"enabled": True, "media_type": "movie", "adult": "include"},
            })
            payload["adult_guard"]["enabled"] = True
            payload["adult_guard"]["target_category"] = "H"
            st.update(payload)

            # Create legitimate item under '{country}/Movies'
            p_movie = cfg.media_dir / "United States" / "Movies" / "Forrest Gump (1994)"
            p_movie.mkdir(parents=True)
            (p_movie / "Forrest.Gump.1994.mp4").write_bytes(b"v")

            # Create adult items under H (including a decoy H/Movies folder) and Others
            p_h = cfg.media_dir / "H" / "Secret Item"
            p_h.mkdir(parents=True)
            (p_h / "secret.mp4").write_bytes(b"v")
            p_h_decoy = cfg.media_dir / "H" / "Movies" / "Decoy Adult"
            p_h_decoy.mkdir(parents=True)
            (p_h_decoy / "decoy.mp4").write_bytes(b"v")
            p_others = cfg.media_dir / "Others" / "Random Clip"
            p_others.mkdir(parents=True)
            (p_others / "clip.mkv").write_bytes(b"v")

            classified_paths: list[str] = []

            async def _fake_classify(path, c, s, tmdb, ai, **kw):
                classified_paths.append(str(path))
                return Classification(
                    "auto",
                    "Case 1",
                    category="c0000001",
                    locale="United States",
                    matched_title="Forrest Gump",
                    year=1994,
                    media_type="movie",
                    country="United States",
                    tmdb_id=13,
                    reason="TMDB match",
                )

            class _FakeSession:
                async def __aenter__(self):
                    return self
                async def __aexit__(self, *args):
                    return False

            state = StateStore(d / "movarr.db")
            job = ImportExistingMediaJob(cfg, st, state)
            ctx = JobRunContext(job.id, echo_to_logger=False)
            with patch("movarr.jobs.import_existing.classify_item", side_effect=_fake_classify), \
                 patch("movarr.jobs.import_existing.aiohttp.ClientSession", return_value=_FakeSession(), create=True):
                res = asyncio.run(job.run(ctx, dry_run=False))

            # Only Forrest Gump was scanned and classified; H, H/Movies, and Others were never touched
            self.assertEqual(classified_paths, [str(p_movie)])
            self.assertEqual(res["imported"], 1)
            self.assertEqual(res["unmatched"], 0)
            self.assertIsNotNone(state.get("Forrest Gump (1994)"))
            self.assertIsNone(state.get("Secret Item"))
            self.assertIsNone(state.get("Decoy Adult"))
            self.assertIsNone(state.get("Random Clip"))

            # ReorganizeMediaJob target scanner also resolves '{country}/Movies' without entering H
            reorg_rels = [str(rel) for _, rel in iter_media_reorganize_targets(cfg.media_dir, st)]
            self.assertEqual(reorg_rels, ["United States/Movies/Forrest Gump (1994)"])

    def test_scan_once_redownload_missing_dst_vs_duplicate_vs_symlink(self) -> None:
        from unittest.mock import patch
        from movarr.classifiers import Classification
        from movarr.engine import MovarrEngine

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            cfg = _make_cfg(tmp)
            cfg.torrent_dir.mkdir(parents=True, exist_ok=True)
            cfg.media_dir.mkdir(parents=True, exist_ok=True)
            st = SettingsStore(cfg.settings_file)
            cfg.move_backend = "local"
            st.data["general"]["stable_scans_required"] = 1
            st.save()
            state = StateStore(d / "movarr.db")
            state.initialized = True

            # 1) Previously moved item whose dst_path no longer exists -> re-process automatically
            missing_name = "ReDownloaded.Movie.2024.1080p.mkv"
            (cfg.torrent_dir / missing_name).write_bytes(b"video")
            state.set(
                missing_name,
                status="moved",
                category="Movies",
                suggested="c0000001",
                locale="US",
                dst_path=str(cfg.media_dir / "Movies" / "United States" / "ReDownloaded Movie (2024)"),
            )

            # 2) Previously moved item whose dst_path still exists -> route to pending (no overwrite)
            dup_name = "Duplicate.Movie.2024.1080p.mkv"
            (cfg.torrent_dir / dup_name).write_bytes(b"video")
            existing_dst = cfg.media_dir / "Movies" / "United States" / "Duplicate Movie (2024)"
            existing_dst.mkdir(parents=True)
            (existing_dst / dup_name).write_bytes(b"existing")
            state.set(
                dup_name,
                status="moved",
                category="Movies",
                suggested="c0000001",
                locale="US",
                matched_title="Duplicate Movie",
                tmdb_id=999,
                dst_path=str(existing_dst),
            )

            class _FakeDownloader:
                async def fetch_states_safe(self):
                    return {missing_name: "completed", dup_name: "completed"}, False

            engine = MovarrEngine(cfg, st, state)
            engine.tmdb = object()  # type: ignore[assignment]
            engine.downloader = _FakeDownloader()  # type: ignore[assignment]

            moved_calls: list[str] = []
            prompted_calls: list[tuple[str, str]] = []

            async def _fake_classify(path, c, s, tmdb, ai, **kw):
                return Classification(
                    "auto",
                    "Case 1",
                    category="c0000001",
                    locale="US",
                    matched_title="ReDownloaded Movie",
                    year=2024,
                    media_type="movie",
                    origin_country=["US"],
                    tmdb_id=123,
                    reason="TMDB match",
                )

            async def _fake_move(name, *args, **kwargs):
                moved_calls.append(name)
                return True, "ok"

            async def _fake_prompt(name, res):
                prompted_calls.append((name, res.reason))
                state.set(name, status="pending", reason=res.reason)

            with patch("movarr.engine.classify_item", side_effect=_fake_classify), \
                 patch.object(engine, "execute_move", side_effect=_fake_move), \
                 patch.object(engine, "_prompt_manual", side_effect=_fake_prompt):
                asyncio.run(engine.scan_once())

            self.assertEqual(moved_calls, [missing_name])
            self.assertEqual(len(prompted_calls), 1)
            self.assertEqual(prompted_calls[0][0], dup_name)
            self.assertIn("Duplicate item detected", prompted_calls[0][1])
            self.assertEqual(state.get(dup_name)["status"], "pending")

            # 3) Symlinked destination keeps inbox original untouched without re-processing,
            #    while a real non-symlink folder left from previous local mode still flags as duplicate
            cfg.move_backend = "symlink"
            sym_name = "Seeding.Movie.2024.1080p.mkv"
            sym_src = cfg.torrent_dir / sym_name
            sym_src.write_bytes(b"seed")
            sym_dst_dir = cfg.media_dir / "Movies" / "United States" / "Seeding Movie (2024)"
            sym_dst_dir.mkdir(parents=True)
            (sym_dst_dir / sym_name).symlink_to(sym_src)
            state.set(sym_name, status="moved", category="Movies", dst_path=str(sym_dst_dir))

            local_prev_name = "LegacyLocal.Movie.2024.1080p.mkv"
            (cfg.torrent_dir / local_prev_name).write_bytes(b"dup")
            local_prev_dst = cfg.media_dir / "Movies" / "United States" / "LegacyLocal Movie (2024)"
            local_prev_dst.mkdir(parents=True)
            (local_prev_dst / local_prev_name).write_bytes(b"real-file")
            state.set(local_prev_name, status="moved", category="Movies", dst_path=str(local_prev_dst))

            class _FakeDownloaderSym:
                async def fetch_states_safe(self):
                    return {sym_name: "completed", local_prev_name: "completed"}, False

            engine.downloader = _FakeDownloaderSym()  # type: ignore[assignment]
            moved_calls.clear()
            prompted_calls.clear()
            with patch("movarr.engine.classify_item", side_effect=_fake_classify), \
                 patch.object(engine, "execute_move", side_effect=_fake_move), \
                 patch.object(engine, "_prompt_manual", side_effect=_fake_prompt):
                asyncio.run(engine.scan_once())
            self.assertEqual(moved_calls, [])
            self.assertEqual([p[0] for p in prompted_calls], [local_prev_name])

    def test_duplicate_pending_preserves_moved_row_and_queue_remove_closes_discord(self):
        from movarr.core.media_meta import record_folder_source, read_meta
        from movarr.web.server import remove_item_record

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            cfg = _make_cfg(td)
            cfg.torrent_dir.mkdir(parents=True, exist_ok=True)
            cfg.media_dir.mkdir(parents=True, exist_ok=True)
            settings = SettingsStore(cfg.settings_file)
            state = StateStore(cfg.db_file)
            state.initialized = True

            # Existing moved folder with .movarr.json
            item_name = "Duplicate.Show.S01.1080p"
            moved_dir = cfg.media_dir / "TV Shows" / "United States" / "Duplicate Show"
            moved_dir.mkdir(parents=True)
            (moved_dir / "ep01.mkv").write_bytes(b"video")
            record_folder_source(
                moved_dir,
                source_name=item_name,
                is_file=False,
                move_backend="local",
                category_id="tv",
                media_type="tv",
                title="Duplicate Show",
                tmdb_id=555,
            )
            moved_id = state.set(
                item_name,
                status="moved",
                category="TV Shows/United States",
                dst_path=str(moved_dir),
                matched_title="Duplicate Show",
                tmdb_id=555,
            )
            self.assertEqual(len(moved_id), 32)

            # Re-downloaded duplicate creates a separate pending row with its own 32-char UUID
            pending_id = state.set(
                item_name,
                status="pending",
                reason="Duplicate item detected in Inbox",
                message_id=987654321,
            )
            self.assertEqual(len(pending_id), 32)
            self.assertNotEqual(pending_id, moved_id)
            self.assertEqual(len(state.list_items("moved")), 1)
            self.assertEqual(len(state.list_items("pending")), 1)
            self.assertEqual(state.get_by_id(moved_id)["dst_path"], str(moved_dir))
            self.assertEqual(state.get_by_id(pending_id)["dst_path"], "")

            closed_prompts: list[tuple[int, str]] = []

            class _FakeDiscord:
                async def edit_prompt(self, message_id, content):
                    closed_prompts.append((int(message_id), str(content)))

            class _FakeBotHub:
                discord = _FakeDiscord()

            # 1) Removing pending row closes Discord prompt and preserves moved row + .movarr.json
            deleted = asyncio.run(remove_item_record(cfg, settings, state, _FakeBotHub(), pending_id))  # type: ignore[arg-type]
            self.assertTrue(deleted)
            self.assertIsNone(state.get_by_id(pending_id))
            self.assertIsNotNone(state.get_by_id(moved_id))
            meta_after = read_meta(moved_dir)
            self.assertIsNotNone(meta_after)
            self.assertTrue(any(s.get("original_name") == item_name for s in (meta_after or {}).get("sources", [])))
            self.assertEqual(len(closed_prompts), 1)
            self.assertEqual(closed_prompts[0][0], 987654321)
            self.assertIn(item_name, closed_prompts[0][1])

            # 2) Removing the moved row cleans up its .movarr.json entry without touching Discord
            deleted_moved = asyncio.run(remove_item_record(cfg, settings, state, _FakeBotHub(), moved_id))  # type: ignore[arg-type]
            self.assertTrue(deleted_moved)
            self.assertIsNone(state.get_by_id(moved_id))
            meta_after_moved = read_meta(moved_dir)
            self.assertFalse(any(s.get("original_name") == item_name for s in (meta_after_moved or {}).get("sources", [])))
            self.assertEqual(len(closed_prompts), 1)

    def test_read_meta_ttl_cache_and_invalidation(self):
        from movarr.core.media_meta import invalidate_meta_cache, read_meta, record_folder_source

        with tempfile.TemporaryDirectory() as td:
            folder = Path(td) / "Cached Movie (2024)"
            folder.mkdir(parents=True)
            invalidate_meta_cache()

            record_folder_source(
                folder,
                source_name="Cached.Movie.2024.mkv",
                is_file=False,
                move_backend="local",
                category_id="movies",
                media_type="movie",
                title="Cached Movie",
                tmdb_id=101,
            )
            first = read_meta(folder)
            self.assertIsNotNone(first)
            self.assertEqual((first or {}).get("title"), "Cached Movie")

            # Mutate returned dict must not poison the in-memory cache
            (first or {})["title"] = "Tampered"
            second = read_meta(folder)
            self.assertEqual((second or {}).get("title"), "Cached Movie")

            # Writing via record_folder_source invalidates cache immediately
            record_folder_source(
                folder,
                source_name="Cached.Movie.2024.mkv",
                is_file=False,
                move_backend="local",
                category_id="movies",
                media_type="movie",
                title="Updated Movie",
                tmdb_id=202,
            )
            third = read_meta(folder)
            self.assertEqual((third or {}).get("title"), "Updated Movie")


if __name__ == "__main__":
    unittest.main()
