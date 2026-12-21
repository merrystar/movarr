"""Unit tests: TestMoverAndReorganize."""

from __future__ import annotations

from tests._helpers import *  # noqa: F401,F403
from tests._helpers import _make_cfg


class TestMoverAndReorganize(unittest.TestCase):
    def test_symlink_backend_and_reorganize_relink(self) -> None:
        from movarr.core.mover import move_item, move_media_relative

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inbox = root / "torrents"
            media = root / "media"
            inbox.mkdir()
            media.mkdir()

            show_dir = inbox / "Frieren S01"
            show_dir.mkdir()
            ep = show_dir / "Frieren - 01.mkv"
            ep.write_bytes(b"video-data")

            cfg = Config(
                torrent_dir=inbox,
                media_dir=media,
                db_file=root / "movarr.db",
                settings_file=root / "settings.json",
                move_backend="symlink",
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
            cat = CategoryRule(id="c1", name="Animations", folder="Animations", emoji="🎬")
            rel = asyncio.run(move_item(cfg, "Frieren S01", cat))
            self.assertEqual(rel, "Animations")
            linked_dir = media / "Animations" / "Frieren S01"
            linked_ep = linked_dir / "Frieren - 01.mkv"
            # Folder is a real dir (keeps seeding dir clean), file inside is a valid relative symlink
            self.assertTrue(linked_dir.is_dir() and not linked_dir.is_symlink())
            self.assertTrue(linked_ep.is_symlink())
            self.assertEqual(linked_ep.read_bytes(), b"video-data")
            self.assertTrue(ep.exists())

            # Reorganize Media moves folder to deeper subfolder and recomputes relative symlink cleanly
            asyncio.run(move_media_relative(cfg, Path("Animations/Frieren S01"), Path("Animations/Japan")))
            moved_ep = media / "Animations" / "Japan" / "Frieren S01" / "Frieren - 01.mkv"
            self.assertTrue(moved_ep.is_symlink())
            self.assertEqual(moved_ep.read_bytes(), b"video-data")

    def test_title_folder_rename_wrap_merge_sync_repair_and_relocate(self) -> None:
        from movarr.core.config import CategoryRule, Config, SettingsStore
        from movarr.core.media_meta import read_meta, record_folder_source, record_loose_file_meta
        from movarr.core.mover import move_item_detailed
        from movarr.core.parser import render_title_folder_name
        from movarr.core.state import StateStore
        from movarr.engine import MovarrEngine
        from movarr.jobs import JobManager, SyncRepairJob

        # 1. Template rendering + empty optional wrapper & orphan dash cleanup + forbidden char sanitization
        self.assertEqual(
            render_title_folder_name("{title} ({year})", title="Dune: Part Two", year=2024),
            "Dune - Part Two (2024)",
        )
        self.assertEqual(
            render_title_folder_name("{title} ({year}) {tmdb-{tmdb_id}}", title="Dune: Part Two", year=None, tmdb_id=None),
            "Dune - Part Two",
        )
        self.assertEqual(
            render_title_folder_name("{title} ({year}) {tmdb-{tmdb_id}}", title="Dune: Part Two", year=2024, tmdb_id=693134),
            "Dune - Part Two (2024) {tmdb-693134}",
        )
        self.assertEqual(
            render_title_folder_name("{country} - {title} - {year}", title="Dune", country="", year=None),
            "Dune",
        )
        self.assertEqual(
            render_title_folder_name("{title} - {country} ({year})", title="Dune", country="", year=2024),
            "Dune (2024)",
        )

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            inbox = d / "inbox"
            media = d / "media"
            inbox.mkdir()
            media.mkdir()

            # Create Inbox items: 2 single-file episodes (+ sidecar sub), 1 folder pack, 1 loose movie file
            (inbox / "Show.S01E01.mkv").write_bytes(b"ep1-data")
            (inbox / "Show.S01E01.ko.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHi\n", encoding="utf-8")
            (inbox / "Show.S01E02.mkv").write_bytes(b"ep2-data")
            pack_dir = inbox / "Show.S01.COMPLETE"
            pack_dir.mkdir()
            (pack_dir / "ep01.mkv").write_bytes(b"pack-ep1")
            (inbox / "Loose.Movie.2024.mkv").write_bytes(b"loose-movie")

            cfg = Config(
                torrent_dir=inbox,
                media_dir=media,
                db_file=d / "movarr.db",
                settings_file=d / "settings.json",
                move_backend="symlink",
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
            st = SettingsStore(d / "settings.json")
            st.data["categories"] = [
                {
                    "id": "cat_tv",
                    "name": "TV Shows",
                    "emoji": "📺",
                    "folder": "TV Shows",
                    "rename_title_folder": True,
                    "title_folder_template": "{title} ({year})",
                },
                {
                    "id": "cat_alt",
                    "name": "Archive",
                    "emoji": "📦",
                    "folder": "Archive/Sub",
                    "rename_title_folder": True,
                    "title_folder_template": "{title} ({year})",
                },
                {
                    "id": "cat_movies",
                    "name": "Movies",
                    "emoji": "🎬",
                    "folder": "Movies",
                    "rename_title_folder": False,
                },
            ]
            cat_tv = st.get_category("cat_tv")
            cat_movies = st.get_category("cat_movies")
            assert cat_tv is not None and cat_movies is not None

            # 2. Wrap single file #1 (+ sidecar) and record .movarr.json
            r1 = asyncio.run(
                move_item_detailed(
                    cfg,
                    "Show.S01E01.mkv",
                    cat_tv,
                    title_folder_name="My Show (2024)",
                    tmdb_id=999,
                    matched_title="My Show",
                    year=2024,
                    subtitle_exts={".srt"},
                )
            )
            self.assertTrue(r1.wrapped_file and r1.is_file)
            self.assertEqual(r1.dest_name, "My Show (2024)")
            self.assertEqual(r1.sidecars, ["Show.S01E01.ko.srt"])
            show_folder = media / "TV Shows" / "My Show (2024)"
            record_folder_source(
                show_folder,
                source_name="Show.S01E01.mkv",
                is_file=True,
                move_backend="symlink",
                sidecars=r1.sidecars,
                category_id="cat_tv",
                title="My Show",
                year=2024,
                tmdb_id=999,
            )

            # 3. Single file #2 of SAME media merges into existing single-file folder
            r2 = asyncio.run(
                move_item_detailed(
                    cfg,
                    "Show.S01E02.mkv",
                    cat_tv,
                    title_folder_name="My Show (2024)",
                    tmdb_id=999,
                    matched_title="My Show",
                    year=2024,
                )
            )
            self.assertEqual(r2.dest_name, "My Show (2024)")
            record_folder_source(
                show_folder,
                source_name="Show.S01E02.mkv",
                is_file=True,
                move_backend="symlink",
                category_id="cat_tv",
                title="My Show",
                year=2024,
                tmdb_id=999,
            )
            self.assertEqual(len(read_meta(show_folder)["sources"]), 2)

            # 4. Folder pack colliding with existing folder NEVER merges:
            #    - auto_number_duplicates=False raises FileExistsError
            with self.assertRaises(FileExistsError):
                asyncio.run(
                    move_item_detailed(
                        cfg,
                        "Show.S01.COMPLETE",
                        cat_tv,
                        title_folder_name="My Show (2024)",
                        auto_number_duplicates=False,
                        tmdb_id=999,
                        matched_title="My Show",
                        year=2024,
                    )
                )
            #    - auto_number_duplicates=True creates "My Show (2024) (2)"
            r_pack = asyncio.run(
                move_item_detailed(
                    cfg,
                    "Show.S01.COMPLETE",
                    cat_tv,
                    title_folder_name="My Show (2024)",
                    auto_number_duplicates=True,
                    tmdb_id=999,
                    matched_title="My Show",
                    year=2024,
                )
            )
            self.assertEqual(r_pack.dest_name, "My Show (2024) (2)")
            pack_dst = media / "TV Shows" / "My Show (2024) (2)"
            record_folder_source(
                pack_dst,
                source_name="Show.S01.COMPLETE",
                is_file=False,
                move_backend="symlink",
                category_id="cat_tv",
                title="My Show",
                year=2024,
                tmdb_id=999,
            )

            # Also move unwrapped loose movie file + record bucket-level .movarr.json['files']
            r_loose = asyncio.run(move_item_detailed(cfg, "Loose.Movie.2024.mkv", cat_movies))
            self.assertFalse(r_loose.wrapped_file)
            record_loose_file_meta(
                media / "Movies",
                "Loose.Movie.2024.mkv",
                move_backend="symlink",
                category_id="cat_movies",
                title="Loose Movie",
                year=2024,
                tmdb_id=777,
            )

            # 5. Simulate manual Finder moves to DIFFERENT depths (breaks relative symlinks!) + fresh wiped DB
            deeper = media / "TV Shows" / "Manual" / "Deep"
            deeper.mkdir(parents=True)
            os.replace(show_folder, deeper / "My Show (2024)")
            moved_show = deeper / "My Show (2024)"
            self.assertFalse((moved_show / "Show.S01E01.mkv").exists())  # Broken after manual depth change!

            loose_new_dir = media / "Movies" / "ManualSub"
            loose_new_dir.mkdir(parents=True)
            os.replace(media / "Movies" / "Loose.Movie.2024.mkv", loose_new_dir / "Loose.Movie.2024.mkv")
            self.assertFalse((loose_new_dir / "Loose.Movie.2024.mkv").exists())  # Broken!

            state = StateStore(d / "movarr.db")
            jm = JobManager(state=state)
            jm.register(SyncRepairJob(cfg, st, state))

            async def _run_sync() -> dict:
                ok_s, _ = jm.start_job("sync_repair")
                self.assertTrue(ok_s)
                for _ in range(50):
                    await asyncio.sleep(0.05)
                    snap = jm.snapshot_job("sync_repair")
                    if snap and snap.get("status") != "running":
                        return snap
                snap = jm.snapshot_job("sync_repair")
                assert snap is not None
                return snap

            run_rec = asyncio.run(_run_sync())
            self.assertEqual(run_rec["status"], "completed")
            # Symlinks repaired & readable again!
            self.assertEqual((moved_show / "Show.S01E01.mkv").read_bytes(), b"ep1-data")
            self.assertEqual((moved_show / "Show.S01E02.mkv").read_bytes(), b"ep2-data")
            self.assertEqual((loose_new_dir / "Loose.Movie.2024.mkv").read_bytes(), b"loose-movie")
            # DB restored from .movarr.json + loose-file meta migrated!
            self.assertEqual(state.get("Show.S01E01.mkv")["dst_path"], str(moved_show / "Show.S01E01.mkv"))
            self.assertIn("Loose.Movie.2024.mkv", (read_meta(loose_new_dir) or {}).get("files", {}))

            # 6. History re-move separates ONLY Show.S01E01.mkv (+ sidecar) from merged folder into Archive/Sub
            engine = MovarrEngine(cfg, st, state)
            ep1_rec = state.get("Show.S01E01.mkv")
            ok, msg = asyncio.run(engine.relocate_moved_item(ep1_rec, "cat_alt"))
            self.assertTrue(ok, msg)
            relocated_ep1 = media / "Archive" / "Sub" / "My Show (2024)" / "Show.S01E01.mkv"
            self.assertEqual(relocated_ep1.read_bytes(), b"ep1-data")
            self.assertTrue((media / "Archive" / "Sub" / "My Show (2024)" / "Show.S01E01.ko.srt").exists())
            # Show.S01E02.mkv remains untouched in the original folder!
            self.assertEqual((moved_show / "Show.S01E02.mkv").read_bytes(), b"ep2-data")
            self.assertEqual(len(read_meta(moved_show)["sources"]), 1)

    def test_reorganize_and_relocate_destination_and_folder_template_changes(self) -> None:
        from unittest.mock import patch
        from movarr.classifiers.pipeline import Classification
        from movarr.core.config import Config, SettingsStore
        from movarr.core.media_meta import read_meta, record_folder_source
        from movarr.core.state import StateStore
        from movarr.engine import MovarrEngine
        from movarr.jobs import JobManager, ReorganizeMediaJob

        class _FakeSession:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            inbox = d / "inbox"
            media = d / "media"
            inbox.mkdir()
            media.mkdir()

            cfg = Config(
                torrent_dir=inbox,
                media_dir=media,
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

            # 1. Reorganize Media handles BOTH Destination Path change ({country} -> {country}/{year})
            #    AND Media Folder Name Template change ({title} ({year}) -> {title} ({year}) {tmdb-{tmdb_id}})
            #    AND wrapping a loose single file into a media folder!
            st = SettingsStore(d / "settings.json")
            st.data["categories"] = [
                {
                    "id": "cat_movies",
                    "name": "Movies",
                    "emoji": "🎬",
                    "folder": "Movies/{country}/{year}",
                    "rename_title_folder": True,
                    "title_folder_template": "{title} ({year}) {tmdb-{tmdb_id}}",
                    "write_plexmatch": True,
                    "tmdb_rule": {"enabled": True, "media_type": "movie"},
                },
                {
                    "id": "cat_archive",
                    "name": "Archive",
                    "emoji": "📦",
                    "folder": "Archive/{country}",
                    "rename_title_folder": True,
                    "title_folder_template": "{title} [{year}]",
                    "write_plexmatch": False,
                },
            ]
            st.save()

            # Existing folder at old 1-level path with old folder name, plus loose movie file
            old_movie_dir = media / "Movies" / "United States" / "Dune - Part Two (2024)"
            old_movie_dir.mkdir(parents=True)
            (old_movie_dir / "dune.mkv").write_bytes(b"dune-video")
            record_folder_source(
                old_movie_dir,
                source_name="Dune.Part.Two.2024.1080p",
                is_file=False,
                move_backend="local",
                category_id="cat_movies",
                title="Dune: Part Two",
                year=2024,
                origin_country=["US"],
                tmdb_id=693134,
            )

            loose_movie = media / "Movies" / "United States" / "Inception.2010.mkv"
            loose_movie.write_bytes(b"inception-video")

            async def _fake_classify(path: Path, *args, **kwargs) -> Classification:
                if "dune" in path.name.lower():
                    return Classification(
                        "auto",
                        "Case 4",
                        category="cat_movies",
                        locale="United States",
                        matched_title="Dune: Part Two",
                        year=2024,
                        media_type="movie",
                        origin_country=["US"],
                        tmdb_id=693134,
                        dest_rel_dir="Movies/United States/2024",
                    )
                return Classification(
                    "auto",
                    "Case 4",
                    category="cat_movies",
                    locale="United States",
                    matched_title="Inception",
                    year=2010,
                    media_type="movie",
                    origin_country=["US"],
                    tmdb_id=27205,
                    dest_rel_dir="Movies/United States/2010",
                )

            from movarr.jobs import ImportExistingMediaJob

            state = StateStore(d / "movarr.db")
            jm = JobManager(state=state)
            jm.register(ImportExistingMediaJob(cfg, st, state))
            jm.register(ReorganizeMediaJob(cfg, st, state=state))

            async def _run_import_and_reorg() -> dict:
                with patch("movarr.jobs.import_existing.classify_item", side_effect=_fake_classify), \
                     patch("movarr.jobs.import_existing.aiohttp.ClientSession", return_value=_FakeSession(), create=True), \
                     patch("movarr.jobs.reorganize.aiohttp.ClientSession", return_value=_FakeSession(), create=True):
                    ok_i, _ = jm.start_job("import_existing_media")
                    self.assertTrue(ok_i)
                    for _ in range(50):
                        await asyncio.sleep(0.05)
                        isnap = jm.snapshot_job("import_existing_media")
                        if isnap and isnap.get("status") != "running":
                            break
                    ok_r, _ = jm.start_job("reorganize_media")
                    self.assertTrue(ok_r)
                    for _ in range(50):
                        await asyncio.sleep(0.05)
                        snap = jm.snapshot_job("reorganize_media")
                        if snap and snap.get("status") != "running":
                            return snap
                    snap = jm.snapshot_job("reorganize_media")
                    assert snap is not None
                    return snap

            snap = asyncio.run(_run_import_and_reorg())
            self.assertEqual(snap["status"], "completed")

            # Verify folder moved to 2-level path AND renamed with new template!
            new_dune_dir = media / "Movies" / "United States" / "2024" / "Dune - Part Two (2024) {tmdb-693134}"
            self.assertTrue((new_dune_dir / "dune.mkv").is_file())
            self.assertFalse((new_dune_dir / ".plexmatch").is_file())
            self.assertFalse(old_movie_dir.exists())

            # Verify loose file moved to 2-level path AND wrapped in new template folder!
            new_inc_dir = media / "Movies" / "United States" / "2010" / "Inception (2010) {tmdb-27205}"
            self.assertTrue((new_inc_dir / "Inception.2010.mkv").is_file())
            self.assertIsNotNone(read_meta(new_inc_dir))

            # 2. History Re-move (whole folder Case 2) applies BOTH new category's Destination Path AND Folder Template!
            state.set(
                "Dune.Part.Two.2024.1080p",
                status="moved",
                category="Movies/United States/2024",
                locale="United States",
                matched_title="Dune: Part Two",
                tmdb_id=693134,
                dst_path=str(new_dune_dir),
            )
            engine = MovarrEngine(cfg, st, state)
            ok_rel, msg_rel = asyncio.run(engine.relocate_moved_item(state.get("Dune.Part.Two.2024.1080p"), "cat_archive"))
            self.assertTrue(ok_rel, msg_rel)
            archived_dune = media / "Archive" / "United States" / "Dune - Part Two [2024]"
            self.assertTrue((archived_dune / "dune.mkv").is_file())
            self.assertEqual(state.get("Dune.Part.Two.2024.1080p")["dst_path"], str(archived_dune))

    def test_expected_dst_single_reorganize_and_record_meta_cleanup(self) -> None:
        from movarr.core.config import Config, SettingsStore
        from movarr.core.media_meta import (
            MOVARR_META_FILENAME,
            cleanup_meta_for_record,
            compute_expected_dst,
            read_meta,
            record_folder_source,
            record_loose_file_meta,
        )
        from movarr.core.state import StateStore
        from movarr.engine import MovarrEngine

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            inbox = d / "inbox"
            media = d / "media"
            inbox.mkdir()
            media.mkdir()

            cfg = Config(
                torrent_dir=inbox,
                media_dir=media,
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
            st = SettingsStore(d / "settings.json")
            st.data["categories"] = [
                {
                    "id": "cat_movies",
                    "name": "Movies",
                    "emoji": "🎬",
                    "folder": "Movies/{country}",
                    "rename_title_folder": True,
                    "title_folder_template": "{title} ({year})",
                }
            ]
            st.save()

            movie_dir = media / "Movies" / "United States" / "Dune - Part Two (2024)"
            movie_dir.mkdir(parents=True)
            (movie_dir / "dune.mkv").write_bytes(b"dune")
            record_folder_source(
                movie_dir,
                source_name="Dune.Part.Two.2024.1080p",
                is_file=False,
                move_backend="local",
                category_id="cat_movies",
                title="Dune: Part Two",
                year=2024,
                origin_country=["US"],
                tmdb_id=693134,
            )

            state = StateStore(d / "movarr.db")
            state.set(
                "Dune.Part.Two.2024.1080p",
                status="moved",
                category="Movies/United States",
                locale="United States",
                matched_title="Dune: Part Two",
                tmdb_id=693134,
                dst_path=str(movie_dir),
            )
            rec = state.get("Dune.Part.Two.2024.1080p")
            cat = st.get_category("cat_movies")
            assert rec is not None and cat is not None

            # 1. Already matches current Destination Path & Template -> needs_reorganize = False
            needs, _ = compute_expected_dst(rec, cat, media)
            self.assertFalse(needs)

            # 2. Change BOTH Destination Path & Folder Template -> needs_reorganize = True
            st.data["categories"][0]["folder"] = "Movies/{country}/{year}"
            st.data["categories"][0]["title_folder_template"] = "{title} ({year}) {tmdb-{tmdb_id}}"
            st.save()
            cat_updated = st.get_category("cat_movies")
            assert cat_updated is not None
            needs, expected = compute_expected_dst(rec, cat_updated, media)
            self.assertTrue(needs)
            self.assertEqual(
                expected,
                media / "Movies" / "United States" / "2024" / "Dune - Part Two (2024) {tmdb-693134}",
            )

            # 3. Single-item action="reorganize" moves & renames it cleanly
            engine = MovarrEngine(cfg, st, state)
            ok, detail = asyncio.run(engine.handle_item_action(rec["id"], "reorganize", ""))
            self.assertTrue(ok, detail)
            self.assertTrue((expected / "dune.mkv").is_file())
            rec_after = state.get("Dune.Part.Two.2024.1080p")
            assert rec_after is not None
            needs_after, _ = compute_expected_dst(rec_after, cat_updated, media)
            self.assertFalse(needs_after)

            # 4. Record removal cleans .movarr.json entry without deleting real media files
            self.assertTrue(cleanup_meta_for_record(media, rec_after))
            self.assertFalse((expected / MOVARR_META_FILENAME).exists())
            self.assertTrue((expected / "dune.mkv").is_file())  # Real media untouched!

            # 5. Loose-file record cleanup pops only its own key from bucket .movarr.json['files']
            bucket = media / "Movies" / "Loose"
            bucket.mkdir(parents=True)
            (bucket / "a.mkv").write_bytes(b"a")
            (bucket / "b.mkv").write_bytes(b"b")
            record_loose_file_meta(bucket, "a.mkv", move_backend="local", category_id="cat_movies")
            record_loose_file_meta(bucket, "b.mkv", move_backend="local", category_id="cat_movies")
            self.assertTrue(cleanup_meta_for_record(media, {"name": "a.mkv", "dst_path": str(bucket / "a.mkv")}))
            meta_left = read_meta(bucket) or {}
            self.assertNotIn("a.mkv", meta_left.get("files", {}))
            self.assertIn("b.mkv", meta_left.get("files", {}))
            self.assertTrue((bucket / "a.mkv").is_file())

    def test_reorganize_never_downgrades_to_other_and_single_reclassify(self) -> None:
        from unittest.mock import patch
        from movarr.classifiers.pipeline import Classification
        from movarr.core.config import Config, SettingsStore
        from movarr.core.media_meta import compute_expected_dst, read_meta
        from movarr.core.state import StateStore
        from movarr.engine import MovarrEngine

        class _FakeSession:
            async def close(self):
                return None

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            inbox = d / "inbox"
            media = d / "media"
            inbox.mkdir()
            media.mkdir()

            cfg = Config(
                torrent_dir=inbox,
                media_dir=media,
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
            st = SettingsStore(d / "settings.json")
            st.data["categories"] = [
                {
                    "id": "cat_anim",
                    "name": "Animations",
                    "emoji": "🎬",
                    "folder": "Animations/{country}",
                    "rename_title_folder": False,
                }
            ]
            st.save()
            cat_anim = st.get_category("cat_anim")
            assert cat_anim is not None

            # Case 1: Item with missing locale & no .movarr.json must NOT suggest moving to Animations/Other!
            jp_dir = media / "Animations" / "Japan" / "[Judas] Yani Neko (Season 01)"
            jp_dir.mkdir(parents=True)
            (jp_dir / "ep01.mkv").write_bytes(b"vid")
            state = StateStore(d / "movarr.db")
            state.set(
                "[Judas] Yani Neko (Season 01)",
                status="moved",
                category="Animations/Japan",
                locale="",
                dst_path=str(jp_dir),
            )
            rec_jp = state.get("[Judas] Yani Neko (Season 01)")
            assert rec_jp is not None
            needs, _ = compute_expected_dst(rec_jp, cat_anim, media)
            self.assertFalse(needs)

            # Case 2: Item stuck in Animations/Other -> single-item Reclassify fixes metadata & moves back to Japan!
            other_dir = media / "Animations" / "Other" / "[Judas] Yani Neko (Season 01)"
            other_dir.parent.mkdir(parents=True, exist_ok=True)
            os.replace(jp_dir, other_dir)
            state.set(
                "[Judas] Yani Neko (Season 01)",
                status="moved",
                category="Animations/Other",
                locale="",
                dst_path=str(other_dir),
            )

            async def _fake_classify(*args, **kwargs) -> Classification:
                return Classification(
                    "auto",
                    "Case 2",
                    category="cat_anim",
                    locale="Japan",
                    matched_title="Yani Neko",
                    original_title="ヤニねこ",
                    year=2026,
                    media_type="tv",
                    country="Japan",
                    original_language="ja",
                    primary_genre="Animation",
                    tmdb_id=255001,
                    dest_rel_dir="Animations/Japan",
                )

            engine = MovarrEngine(cfg, st, state)
            engine.http_session = _FakeSession()
            rec_other = state.get("[Judas] Yani Neko (Season 01)")
            assert rec_other is not None
            with patch("movarr.engine.classify_item", side_effect=_fake_classify):
                ok, detail = asyncio.run(engine.handle_item_action(rec_other["id"], "reclassify", ""))
            self.assertTrue(ok, detail)
            restored_dir = media / "Animations" / "Japan" / "[Judas] Yani Neko (Season 01)"
            self.assertTrue((restored_dir / "ep01.mkv").is_file())
            meta = read_meta(restored_dir) or {}
            self.assertEqual(meta.get("origin_country"), ["JP"])
            self.assertEqual(meta.get("original_language"), "ja")
            self.assertEqual(meta.get("primary_genre"), "Animation")
            self.assertEqual(meta.get("original_title"), "ヤニねこ")

            # Case 3: origin_country normalization -> NEVER "en-US" for {country}!
            from movarr.core.media_meta import normalize_origin_country
            from movarr.core.parser import render_destination_path
            self.assertEqual(
                render_destination_path("TV Shows/{country}", origin_country=normalize_origin_country(fallback_country="en-US")),
                "TV Shows/United States",
            )
            self.assertEqual(
                render_destination_path("TV Shows/{country}", origin_country=normalize_origin_country(fallback_country="United States")),
                "TV Shows/United States",
            )


    def test_mover_file_loss_safety_guards(self) -> None:
        from movarr.core.mover import move_media_relative, remove_empty_media_dir

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inbox = root / "inbox"
            media = root / "media"
            inbox.mkdir()
            media.mkdir()
            cfg = _make_cfg(td)
            cfg.torrent_dir = inbox
            cfg.media_dir = media
            cfg.move_backend = "symlink"

            # Case 1: remove_empty_media_dir works in symlink mode, cleans .movarr.json/.DS_Store, and preserves .plexmatch
            empty_dir = media / "Movies" / "Old"
            empty_dir.mkdir(parents=True)
            (empty_dir / ".movarr.json").write_text("{}", encoding="utf-8")
            (empty_dir / ".DS_Store").write_text("", encoding="utf-8")
            asyncio.run(remove_empty_media_dir(cfg, Path("Movies/Old")))
            self.assertFalse(empty_dir.exists())

            plex_dir = media / "Movies" / "KeepPlexmatch"
            plex_dir.mkdir(parents=True)
            (plex_dir / ".plexmatch").write_text("title: x\n", encoding="utf-8")
            asyncio.run(remove_empty_media_dir(cfg, Path("Movies/KeepPlexmatch")))
            self.assertTrue(plex_dir.exists())

            # Case 2: remove_empty_media_dir NEVER removes MEDIA_DIR root or paths with '..'
            asyncio.run(remove_empty_media_dir(cfg, Path(".")))
            asyncio.run(remove_empty_media_dir(cfg, Path("..")))
            self.assertTrue(media.exists())

            # Case 3: move_media_relative blocks moving a directory into itself and blocks '..' traversal
            src_dir = media / "Movies" / "ShowA"
            src_dir.mkdir(parents=True)
            (src_dir / "ep1.mkv").write_bytes(b"abc")
            with self.assertRaises(ValueError):
                asyncio.run(move_media_relative(cfg, Path("Movies/ShowA"), Path("Movies/ShowA/Sub")))
            with self.assertRaises(ValueError):
                asyncio.run(move_media_relative(cfg, Path("../outside"), Path("Movies")))
            self.assertTrue((src_dir / "ep1.mkv").exists())

            # Case 4: Broken symlink at destination is treated as collision (never silently overwritten)
            cfg.move_backend = "local"
            target_dir = media / "Movies" / "Dest"
            target_dir.mkdir(parents=True)
            broken = target_dir / "ep1.mkv"
            os.symlink("/nonexistent/target/file.mkv", broken)
            with self.assertRaises(FileExistsError):
                asyncio.run(move_media_relative(cfg, Path("Movies/ShowA/ep1.mkv"), Path("Movies/Dest")))
            self.assertTrue((src_dir / "ep1.mkv").exists())

            # Case 5: Absolute paths in move_media_relative are rejected
            with self.assertRaises(ValueError):
                asyncio.run(move_media_relative(cfg, Path("/etc/passwd"), Path("Movies")))

            # Case 6: record_folder_source(..., sidecars=None) preserves previously recorded sidecars
            from movarr.core.media_meta import read_meta, record_folder_source
            record_folder_source(
                src_dir, source_name="ep1.mkv", is_file=True, move_backend="local", sidecars=["ep1.srt"]
            )
            record_folder_source(
                src_dir, source_name="ep1.mkv", is_file=True, move_backend="local", title="ShowA"
            )
            meta = read_meta(src_dir)
            assert meta is not None
            self.assertEqual(meta["sources"][0].get("sidecars"), ["ep1.srt"])

    def test_reorganize_skips_unmanaged_and_uses_cached_meta_fast_path(self) -> None:
        from unittest.mock import patch
        from movarr.core.media_meta import record_folder_source
        from movarr.jobs import JobManager, ReorganizeMediaJob

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            cfg = _make_cfg(td)
            st = SettingsStore(cfg.settings_file)
            payload = dict(st.data)
            payload["categories"] = [
                {
                    "id": "cat_movies",
                    "name": "Movies",
                    "emoji": "🎬",
                    "folder": "Movies/{country}/{year}",
                    "tmdb_rule": {"enabled": True, "media_type": "movie", "include_genres": [], "exclude_genres": [], "countries": [], "adult": "exclude"},
                    "country_folder_format": "english_name",
                    "use_country_folder": True,
                    "write_plexmatch": True,
                    "rename_title_folder": True,
                    "title_folder_template": "{title} ({year})",
                    "auto_move": True,
                }
            ]
            st.update(payload)
            state = StateStore(d / "movarr.db")

            # 1) Managed folder with complete .movarr.json (located at old bucket Movies/United States/...)
            managed_dir = cfg.media_dir / "Movies" / "United States" / "Whiplash.2014.1080p"
            managed_dir.mkdir(parents=True)
            (managed_dir / "whiplash.mkv").write_bytes(b"video")
            record_folder_source(
                managed_dir,
                source_name="Whiplash.2014.1080p",
                is_file=False,
                move_backend="local",
                category_id="cat_movies",
                media_type="movie",
                title="Whiplash",
                original_title="Whiplash",
                year=2014,
                origin_country=["US"],
                original_language="en",
                primary_genre="Drama",
                tmdb_id=244786,
                imdb_id="tt2582802",
            )
            state.set(
                "Whiplash.2014.1080p",
                status="moved",
                category="Movies/United States",
                locale="United States",
                matched_title="Whiplash",
                tmdb_id=244786,
                dst_path=str(managed_dir),
            )

            # 2) Unmanaged loose file (neither in DB nor .movarr.json)
            unmanaged = cfg.media_dir / "Movies" / "United States" / "ManualHomeVideo.mkv"
            unmanaged.write_bytes(b"home")

            classify_calls: list[str] = []

            async def _fail_if_called(path: Path, *args, **kwargs):
                classify_calls.append(path.name)
                raise AssertionError(f"classify_item should not be called in fast path: {path}")

            class _FakeSession:
                async def __aenter__(self):
                    return self
                async def __aexit__(self, *args):
                    return False

            jm = JobManager(state=state)
            jm.register(ReorganizeMediaJob(cfg, st, state=state))

            async def _run() -> dict:
                with patch("movarr.jobs.reorganize.aiohttp.ClientSession", return_value=_FakeSession(), create=True):
                    ok, _ = jm.start_job("reorganize_media")
                    self.assertTrue(ok)
                    for _ in range(50):
                        await asyncio.sleep(0.05)
                        snap = jm.snapshot_job("reorganize_media")
                        if snap and snap.get("status") != "running":
                            return snap
                    raise AssertionError("ReorganizeMediaJob timed out")

            snap = asyncio.run(_run())
            self.assertEqual(snap["status"], "completed")
            # Zero external API calls!
            self.assertEqual(classify_calls, [])
            # Managed item relocated via cached .movarr.json & DB updated
            expected_dir = cfg.media_dir / "Movies" / "United States" / "2014" / "Whiplash (2014)"
            self.assertTrue((expected_dir / "whiplash.mkv").is_file())
            self.assertFalse(managed_dir.exists())
            row = state.get("Whiplash.2014.1080p")
            assert row is not None
            self.assertEqual(row["dst_path"], str(expected_dir))
            # Unmanaged item remained untouched
            self.assertTrue(unmanaged.is_file())

    def test_move_copy_verification_plexmatch_preservation_and_sync_prune(self) -> None:
        from unittest.mock import patch
        from movarr.core.config import Config, SettingsStore
        from movarr.core.mover import (
            _cross_device_move,
            _verify_copied_tree,
            dir_has_only_plexmatch_and_junk,
            is_effectively_empty_dir,
        )
        from movarr.core.state import StateStore
        from movarr.jobs import JobManager, SyncRepairJob

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)

            # Case 1: _cross_device_move verifies file count & per-file sizes before removing source
            src_dir = d / "src_show"
            src_dir.mkdir()
            (src_dir / "ep01.mkv").write_bytes(b"a" * 128)
            (src_dir / "ep02.mkv").write_bytes(b"b" * 256)
            dst_dir = d / "dst_show"
            _cross_device_move(src_dir, dst_dir)
            self.assertFalse(src_dir.exists())
            self.assertEqual((dst_dir / "ep01.mkv").stat().st_size, 128)
            self.assertEqual((dst_dir / "ep02.mkv").stat().st_size, 256)

            # Case 2: Verification failure aborts move and preserves original source intact
            bad_src = d / "bad_src.mkv"
            bad_src.write_bytes(b"x" * 100)
            bad_dst = d / "bad_dst.mkv"

            def _corrupt_copy(src: Path, dst: Path, *args, **kwargs):
                Path(dst).write_bytes(b"x" * 50)  # truncated copy!
                return dst

            with patch("movarr.core.mover.shutil.copy2", side_effect=_corrupt_copy):
                with self.assertRaises(RuntimeError):
                    _cross_device_move(bad_src, bad_dst)
            self.assertTrue(bad_src.is_file())
            self.assertEqual(bad_src.stat().st_size, 100)
            self.assertFalse(bad_dst.exists())

            # Case 3: Empty folder containing .plexmatch is preserved (not treated as empty junk)
            plex_dir = d / "empty_with_plexmatch"
            plex_dir.mkdir()
            (plex_dir / ".DS_Store").write_text("", encoding="utf-8")
            (plex_dir / ".plexmatch").write_text("title: Whiplash\n", encoding="utf-8")
            self.assertFalse(is_effectively_empty_dir(plex_dir))
            self.assertTrue(dir_has_only_plexmatch_and_junk(plex_dir))

            junk_dir = d / "empty_junk_only"
            junk_dir.mkdir()
            (junk_dir / ".DS_Store").write_text("", encoding="utf-8")
            (junk_dir / ".movarr.json").write_text("{}", encoding="utf-8")
            self.assertTrue(is_effectively_empty_dir(junk_dir))
            self.assertFalse(dir_has_only_plexmatch_and_junk(junk_dir))

            # Case 4: SyncRepairJob prune_missing option (off by default, previews on dry_run, deletes on live run)
            inbox = d / "inbox"
            media = d / "media"
            (media / "Movies").mkdir(parents=True)
            inbox.mkdir()
            existing_movie = media / "Movies" / "Whiplash (2014)"
            existing_movie.mkdir()
            (existing_movie / "whiplash.mkv").write_bytes(b"video")

            cfg = Config(
                torrent_dir=inbox,
                media_dir=media,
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
            st = SettingsStore(d / "settings.json")
            st.data["categories"] = [{"id": "cat_movies", "name": "Movies", "emoji": "🎬", "folder": "Movies"}]
            state = StateStore(d / "movarr.db")
            state.set("Whiplash.2014", status="moved", category="Movies", dst_path=str(existing_movie))
            state.set("Deleted.Movie.2020", status="moved", category="Movies", dst_path=str(media / "Movies" / "Deleted Movie (2020)"))

            jm = JobManager(state=state)
            jm.register(SyncRepairJob(cfg, st, state))

            async def _run_sync(*, dry_run: bool, options: dict) -> dict:
                ok, _ = jm.start_job("sync_repair", dry_run=dry_run, options=options)
                self.assertTrue(ok)
                for _ in range(50):
                    await asyncio.sleep(0.05)
                    snap = jm.snapshot_job("sync_repair")
                    if snap and snap.get("status") != "running":
                        return snap
                raise AssertionError("SyncRepairJob timed out")

            # 4a: Dry run previews 1 missing record without deleting (always-on Pass 4)
            snap_dry = asyncio.run(_run_sync(dry_run=True, options={}))
            self.assertEqual(snap_dry["summary"]["pruned_records"], 1)
            self.assertIsNotNone(state.get("Deleted.Movie.2020"))

            # 4b: Live run deletes only missing record while keeping existing record
            snap_live = asyncio.run(_run_sync(dry_run=False, options={}))
            self.assertEqual(snap_live["summary"]["pruned_records"], 1)
            self.assertIsNone(state.get("Deleted.Movie.2020"))
            self.assertIsNotNone(state.get("Whiplash.2014"))

            # 4c: Mass-prune safety guard skips pruning when >=5 moved rows exist yet zero are confirmed on disk
            for i in range(5):
                state.set(
                    f"Ghost.Movie.{i}.2024",
                    status="moved",
                    category="Movies/United States",
                    dst_path=str(media / "Movies" / "United States" / f"Ghost Movie {i} (2024)"),
                )
            # Remove the only surviving folder temporarily to simulate an unmounted/empty share
            import shutil
            shutil.rmtree(existing_movie)
            snap_guard = asyncio.run(_run_sync(dry_run=False, options={}))
            self.assertEqual(snap_guard["summary"]["pruned_records"], 0)
            self.assertIsNotNone(state.get("Ghost.Movie.0.2024"))

    def test_undo_moved_item_local_and_symlink(self) -> None:
        from movarr.core.config import Config, SettingsStore
        from movarr.core.media_meta import record_folder_source
        from movarr.core.mover import _create_relative_symlink
        from movarr.core.state import StateStore
        from movarr.engine import MovarrEngine

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            inbox = d / "inbox"
            media = d / "media"
            inbox.mkdir()
            (media / "Movies" / "Whiplash (2014)").mkdir(parents=True)

            cfg = Config(
                torrent_dir=inbox,
                media_dir=media,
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
            st = SettingsStore(d / "settings.json")
            st.data["categories"] = [{"id": "cat_movies", "name": "Movies", "emoji": "🎬", "folder": "Movies"}]
            st.save()

            # Case 1: Local backend wrapped file + sidecar restored to Inbox and set to pending
            wrapped_dir = media / "Movies" / "Whiplash (2014)"
            moved_file = wrapped_dir / "Whiplash.2014.mkv"
            moved_sub = wrapped_dir / "Whiplash.2014.srt"
            moved_file.write_bytes(b"video-data")
            moved_sub.write_text("sub", encoding="utf-8")
            record_folder_source(
                wrapped_dir,
                source_name="Whiplash.2014.mkv",
                is_file=True,
                move_backend="local",
                sidecars=["Whiplash.2014.srt"],
                category_id="cat_movies",
                title="Whiplash",
                year=2014,
                tmdb_id=244786,
            )

            engine = MovarrEngine(cfg, st, StateStore(d / "movarr.db"))
            engine.state.set(
                "Whiplash.2014.mkv",
                status="moved",
                category="Movies",
                matched_title="Whiplash",
                tmdb_id=244786,
                dst_path=str(moved_file),
            )
            rec = engine.state.get("Whiplash.2014.mkv")
            assert rec is not None
            ok, detail = asyncio.run(engine.handle_item_action(rec["id"], "undo"))
            self.assertTrue(ok, detail)
            self.assertTrue((inbox / "Whiplash.2014.mkv").is_file())
            self.assertTrue((inbox / "Whiplash.2014.srt").is_file())
            self.assertFalse(wrapped_dir.exists())
            updated = engine.state.get("Whiplash.2014.mkv")
            assert updated is not None
            self.assertEqual(updated["status"], "pending")
            self.assertEqual(updated["dst_path"], "")

            # Case 2: Symlink backend removes only symlink in MEDIA_DIR and keeps Inbox original intact
            cfg.move_backend = "symlink"
            orig_sym = inbox / "Parasite.2019.mkv"
            orig_sym.write_bytes(b"orig-video")
            sym_dir = media / "Movies" / "Parasite (2019)"
            sym_dir.mkdir(parents=True)
            sym_file = sym_dir / "Parasite.2019.mkv"
            _create_relative_symlink(orig_sym, sym_file)
            record_folder_source(
                sym_dir,
                source_name="Parasite.2019.mkv",
                is_file=True,
                move_backend="symlink",
                category_id="cat_movies",
                title="Parasite",
                year=2019,
            )
            engine.state.set(
                "Parasite.2019.mkv",
                status="moved",
                category="Movies",
                matched_title="Parasite",
                dst_path=str(sym_file),
            )
            rec2 = engine.state.get("Parasite.2019.mkv")
            assert rec2 is not None
            ok2, detail2 = asyncio.run(engine.handle_item_action(rec2["id"], "undo"))
            self.assertTrue(ok2, detail2)
            self.assertTrue(orig_sym.is_file())
            self.assertFalse(sym_file.exists())
            self.assertFalse(sym_dir.exists())
            updated2 = engine.state.get("Parasite.2019.mkv")
            assert updated2 is not None
            self.assertEqual(updated2["status"], "pending")

    def test_series_folder_grouping_and_wrap_single_files_split(self) -> None:
        from movarr.core.config import CategoryRule, SettingsStore
        from movarr.core.media_meta import compute_expected_dst, read_item_meta, read_meta
        from movarr.core.state import StateStore
        from movarr.engine import MovarrEngine

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            cfg = _make_cfg(td)
            cfg.torrent_dir.mkdir(parents=True, exist_ok=True)
            cfg.media_dir.mkdir(parents=True, exist_ok=True)
            cfg.move_backend = "local"

            st = SettingsStore(cfg.settings_file)
            st.data["categories"] = [
                {
                    "id": "cat_tv_wrap",
                    "name": "TV Shows",
                    "emoji": "📺",
                    "folder": "TV Shows/{country}",
                    "tmdb_rule": {"enabled": True, "media_type": "tv", "adult": "exclude"},
                    "wrap_single_files": True,
                    "folder_mode": "wrap",
                    "title_folder_template": "{title} ({year})",
                    "auto_move": True,
                },
                {
                    "id": "cat_movie_wrap_only",
                    "name": "Movies",
                    "emoji": "🎬",
                    "folder": "Movies/{country}",
                    "tmdb_rule": {"enabled": True, "media_type": "movie", "adult": "exclude"},
                    "wrap_single_files": True,
                    "folder_mode": "keep",
                    "title_folder_template": "{title} ({year})",
                    "auto_move": True,
                },
            ]
            st.save()
            state = StateStore(cfg.db_file)
            engine = MovarrEngine(cfg, st, state)
            engine.tr = object()  # type: ignore[assignment]
            engine.arr = object()  # type: ignore[assignment]
            engine.tmdb = object()  # type: ignore[assignment]

            # 1) Two seasons of the same series group under one series folder
            s01 = cfg.torrent_dir / "Black.Mirror.S01.1080p"
            s01.mkdir()
            (s01 / "Black.Mirror.S01E01.mkv").write_bytes(b"s1")
            s02 = cfg.torrent_dir / "Black.Mirror.S02.1080p"
            s02.mkdir()
            (s02 / "Black.Mirror.S02E01.mkv").write_bytes(b"s2")

            ok1, d1 = asyncio.run(
                engine.execute_move(
                    "Black.Mirror.S01.1080p",
                    "cat_tv_wrap",
                    "TMDB",
                    auto=True,
                    locale="GB",
                    matched_title="Black Mirror",
                    year=2011,
                    media_type="tv",
                    origin_country=["GB"],
                    tmdb_id=42009,
                    dest_rel_dir="TV Shows/United Kingdom",
                )
            )
            self.assertTrue(ok1, d1)
            ok2, d2 = asyncio.run(
                engine.execute_move(
                    "Black.Mirror.S02.1080p",
                    "cat_tv_wrap",
                    "TMDB",
                    auto=True,
                    locale="GB",
                    matched_title="Black Mirror",
                    year=2011,
                    media_type="tv",
                    origin_country=["GB"],
                    tmdb_id=42009,
                    dest_rel_dir="TV Shows/United Kingdom",
                )
            )
            self.assertTrue(ok2, d2)

            series_dir = cfg.media_dir / "TV Shows" / "United Kingdom" / "Black Mirror (2011)"
            self.assertTrue((series_dir / "Black.Mirror.S01.1080p" / "Black.Mirror.S01E01.mkv").is_file())
            self.assertTrue((series_dir / "Black.Mirror.S02.1080p" / "Black.Mirror.S02E01.mkv").is_file())
            meta = read_meta(series_dir) or {}
            src_names = {s.get("original_name") for s in meta.get("sources", [])}
            self.assertEqual(src_names, {"Black.Mirror.S01.1080p", "Black.Mirror.S02.1080p"})

            # Both seasons resolve parent series metadata & require no reorganize
            rec_s1 = state.get("Black.Mirror.S01.1080p")
            assert rec_s1 is not None
            tv_cat = st.get_category("cat_tv_wrap")
            assert tv_cat is not None
            item_meta, meta_dir, in_parent = read_item_meta(Path(rec_s1["dst_path"]), rec_s1["name"], is_dir=True)
            self.assertTrue(in_parent)
            self.assertEqual(meta_dir, series_dir)
            self.assertEqual((item_meta or {}).get("tmdb_id"), 42009)
            needs_reorg, _ = compute_expected_dst(rec_s1, tv_cat, cfg.media_dir)
            self.assertFalse(needs_reorg)

            # Undo S01 restores only S01 and keeps series folder + S02 intact
            ok_undo, detail_undo = asyncio.run(engine.handle_item_action(rec_s1["id"], "undo"))
            self.assertTrue(ok_undo, detail_undo)
            self.assertTrue((cfg.torrent_dir / "Black.Mirror.S01.1080p" / "Black.Mirror.S01E01.mkv").is_file())
            self.assertTrue((series_dir / "Black.Mirror.S02.1080p" / "Black.Mirror.S02E01.mkv").is_file())
            meta_after = read_meta(series_dir) or {}
            self.assertEqual([s.get("original_name") for s in meta_after.get("sources", [])], ["Black.Mirror.S02.1080p"])

            # 2) wrap_single_files=True + folder_mode='keep': loose file wraps, release folder keeps original name
            (cfg.torrent_dir / "Whiplash.2014.mkv").write_bytes(b"movie")
            rel_dir_src = cfg.torrent_dir / "Dune.2021.1080p.BluRay"
            rel_dir_src.mkdir()
            (rel_dir_src / "Dune.2021.mkv").write_bytes(b"dune")

            ok_m1, dm1 = asyncio.run(
                engine.execute_move(
                    "Whiplash.2014.mkv",
                    "cat_movie_wrap_only",
                    "TMDB",
                    auto=True,
                    locale="US",
                    matched_title="Whiplash",
                    year=2014,
                    media_type="movie",
                    origin_country=["US"],
                    tmdb_id=244786,
                    dest_rel_dir="Movies/United States",
                )
            )
            self.assertTrue(ok_m1, dm1)
            self.assertTrue((cfg.media_dir / "Movies" / "United States" / "Whiplash (2014)" / "Whiplash.2014.mkv").is_file())

            ok_m2, dm2 = asyncio.run(
                engine.execute_move(
                    "Dune.2021.1080p.BluRay",
                    "cat_movie_wrap_only",
                    "TMDB",
                    auto=True,
                    locale="US",
                    matched_title="Dune",
                    year=2021,
                    media_type="movie",
                    origin_country=["US"],
                    tmdb_id=438631,
                    dest_rel_dir="Movies/United States",
                )
            )
            self.assertTrue(ok_m2, dm2)
            self.assertTrue((cfg.media_dir / "Movies" / "United States" / "Dune.2021.1080p.BluRay" / "Dune.2021.mkv").is_file())

            # 3) Legacy rename_title_folder=True migrates cleanly to wrap_single_files=True + folder_mode='rename'
            migrated = CategoryRule.from_dict({"id": "c1", "name": "Legacy", "folder": "Movies", "rename_title_folder": True})
            self.assertTrue(migrated.wrap_single_files)
            self.assertEqual(migrated.folder_mode, "rename")

    def test_plexmatch_episode_mapping_auto_manual_and_custom_preservation(self) -> None:
        from movarr.core.media_meta import set_plexmatch_episodes
        from movarr.core.plexmatch import (
            MANAGED_EPISODES_END,
            MANAGED_EPISODES_START,
            build_episode_mapping_entries,
        )
        from movarr.core.title_parser import parse
        from movarr.integrations.clients import write_plexmatch_if_needed

        # 1) Auto-detection handles standard episodes and never guesses specials/OVAs/S shorts
        self.assertEqual(parse("[ReinForce] Himouto! Umaru-chan - 01 (BDRip 1920x1080).mkv").episode_hint, "S01E01")
        self.assertEqual(parse("Season 02/Show - 05.mkv").episode_hint, "S02E05")
        self.assertEqual(parse("Black.Mirror.S03E04.1080p.mkv").episode_hint, "S03E04")
        self.assertEqual(parse("S/Himouto! Umaru-chan S - 01.mkv").episode_hint, "")
        self.assertEqual(parse("OVA/Himouto! Umaru-chan - OAD 01.mkv").episode_hint, "")
        self.assertEqual(parse("Extras/NCOP01.mkv").episode_hint, "")

        with tempfile.TemporaryDirectory() as td:
            show_dir = Path(td) / "Himouto! Umaru-chan (2015)"
            (show_dir / "S").mkdir(parents=True)
            (show_dir / "OVA").mkdir(parents=True)
            (show_dir / "[ReinForce] Himouto! Umaru-chan - 01.mkv").write_bytes(b"ep1")
            (show_dir / "[ReinForce] Himouto! Umaru-chan - 12.mkv").write_bytes(b"ep12")
            for i in range(1, 13):
                (show_dir / "S" / f"Himouto! Umaru-chan S - {i:02d}.mkv").write_bytes(b"short")
            (show_dir / "OVA" / "Himouto! Umaru-chan - OVA 01.mkv").write_bytes(b"ova1")
            (show_dir / "OVA" / "Himouto! Umaru-chan - OVA 02.mkv").write_bytes(b"ova2")

            # Pre-existing manual custom line in .plexmatch must survive updates
            (show_dir / ".plexmatch").write_text(
                "title: Himouto! Umaru-chan\ntmdbid: 63225\ntvdbid: 295648\n",
                encoding="utf-8",
            )

            # Map S shorts -> SP01..SP12 and OVAs -> SP13..SP14
            overrides = {f"S/Himouto! Umaru-chan S - {i:02d}.mkv": f"SP{i:02d}" for i in range(1, 13)}
            overrides["OVA/Himouto! Umaru-chan - OVA 01.mkv"] = "SP13"
            overrides["OVA/Himouto! Umaru-chan - OVA 02.mkv"] = "SP14"
            set_plexmatch_episodes(show_dir, overrides)

            entries = build_episode_mapping_entries(show_dir)
            by_rel = {e["rel_path"]: e for e in entries}
            self.assertEqual(by_rel["[ReinForce] Himouto! Umaru-chan - 01.mkv"]["effective_hint"], "S01E01")
            self.assertEqual(by_rel["[ReinForce] Himouto! Umaru-chan - 01.mkv"]["source"], "auto")
            self.assertEqual(by_rel["S/Himouto! Umaru-chan S - 12.mkv"]["effective_hint"], "SP12")
            self.assertEqual(by_rel["S/Himouto! Umaru-chan S - 12.mkv"]["source"], "manual")
            self.assertEqual(by_rel["OVA/Himouto! Umaru-chan - OVA 02.mkv"]["effective_hint"], "SP14")

            wrote = write_plexmatch_if_needed(
                show_dir,
                "Himouto! Umaru-chan",
                63225,
                overwrite=True,
                include_episodes=True,
            )
            self.assertTrue(wrote)
            pm_text = (show_dir / ".plexmatch").read_text(encoding="utf-8")
            self.assertIn("tvdbid: 295648", pm_text)
            self.assertIn(MANAGED_EPISODES_START, pm_text)
            self.assertIn(MANAGED_EPISODES_END, pm_text)
            self.assertIn("do not edit inside this block", pm_text)
            self.assertIn("History -> .plexmatch", pm_text)
            self.assertIn("below this line", pm_text)
            # Movarr managed block must appear BEFORE custom hint and user custom rules (Plex uses last-one-wins)
            self.assertLess(pm_text.index(MANAGED_EPISODES_END), pm_text.index("below this line"))
            self.assertLess(pm_text.index("below this line"), pm_text.index("tvdbid: 295648"))
            self.assertIn("ep: S01E01: [ReinForce] Himouto! Umaru-chan - 01.mkv", pm_text)
            self.assertIn("ep: SP01: S/Himouto! Umaru-chan S - 01.mkv", pm_text)
            self.assertIn("ep: SP14: OVA/Himouto! Umaru-chan - OVA 02.mkv", pm_text)

            # Disabling episode mappings strips Movarr's managed block while preserving custom lines
            wrote_off = write_plexmatch_if_needed(
                show_dir,
                "Himouto! Umaru-chan",
                63225,
                overwrite=True,
                include_episodes=False,
            )
            self.assertTrue(wrote_off)
            pm_off = (show_dir / ".plexmatch").read_text(encoding="utf-8")
            self.assertNotIn(MANAGED_EPISODES_START, pm_off)
            self.assertNotIn("ep: SP01:", pm_off)
            self.assertIn("tvdbid: 295648", pm_off)


if __name__ == "__main__":
    unittest.main()
