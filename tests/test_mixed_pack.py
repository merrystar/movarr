"""Unit tests: splitting mixed TV + movie packs and merging them back."""

from __future__ import annotations

from tests._helpers import *  # noqa: F401,F403
from tests._helpers import _make_cfg

from movarr.classifiers import classify_item
from movarr.core.media_meta import read_meta, record_folder_source
from movarr.core.mixed_pack import load_split, plan_mixed_pack
from movarr.engine import MovarrEngine

EXTS = {".mkv"}
PACK = "[Grp] Foo S1+S2+Movie [BD]"


def _touch(root: Path, *rels: str) -> None:
    for rel in rels:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(rel.encode())


def _tree(root: Path) -> dict[str, bytes]:
    # Undo keeps the generated .plexmatch of a regular folder, so it is not compared
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and p.name != ".plexmatch"
    }


class _FakeTMDB:
    enabled = True
    provider_name = "TMDB"

    def __init__(self, movie_score: float = 1.0, tv_genres: list[int] | None = None) -> None:
        self.movie_score = movie_score
        self.calls: list[tuple[list[str], int | None]] = []

    async def lookup(self, queries, year):
        self.calls.append((list(queries), year))
        is_movie = any(k in q.lower() for q in queries for k in ("movie", "극장판"))
        hit = {
            "id": 2 if is_movie else 1,
            "tmdb_id": 2 if is_movie else 1,
            "title": "Foo the Movie" if is_movie else "Foo",
            "original_title": "Foo",
            "year": 2017 if is_movie else 2010,
            "genres": ["Drama"],
            "adult": False,
            "original_language": "en",
            "origin_country": ["US"],
            "score": self.movie_score if is_movie else 1.0,
        }
        return (hit, None) if is_movie else (None, hit)

    async def fetch_tvdb_id(self, _):
        return None


class _NoAI:
    enabled = True

    async def classify(self, *a, **kw):
        raise AssertionError("AI must not be called")


class _FakeDownloader:
    enabled = True

    def __init__(self) -> None:
        self.removed: list[str] = []

    async def fetch_states_safe(self):
        return {PACK: "completed"}, False

    async def pause_by_name(self, name):
        return []

    async def remove_from_list(self, name):
        self.removed.append(name)
        return []


class TestMixedPackPlan(unittest.TestCase):
    def _plan(self, *rels: str):
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / PACK
            _touch(pack, *rels)
            plan = plan_mixed_pack(pack, EXTS)
            return [(p.kind, p.path, sorted(p.files), p.inbox_name) for p in plan.pieces] if plan else None

    def test_layouts(self) -> None:
        eps = ["Season 1/Foo S01E01.mkv", "Season 1/Foo S01E02.mkv"]
        loose = ["Foo - 01.mkv", "Foo - 02.mkv"]
        movie = "Foo Movie (2017)"
        folder = [("folder", "Movie", [], movie)]
        files = [("files", "", [f"{movie}.ass", f"{movie}.mka", f"{movie}.mkv"], movie)]
        companions = [f"{movie}.mkv", f"{movie}.ass", f"{movie}.mka"]
        in_folder = [f"Movie/{movie}.mkv", "Movie/SPs/Foo [NCOP].mkv", "Movie/Fonts/a.ttf"]
        # Movie in its own folder leaves as a folder; a movie next to other videos leaves as files
        self.assertEqual(self._plan(*eps, *in_folder), folder)
        self.assertEqual(self._plan(*loose, *in_folder), folder)
        self.assertEqual(self._plan(*eps, *companions), files)
        self.assertEqual(self._plan(*loose, *companions), files)
        # Two movies sharing one folder are detached one by one
        self.assertEqual(
            self._plan(*eps, "Movies/Foo Movie 1.mkv", "Movies/Foo Movie 2.mkv"),
            [("files", "Movies", ["Foo Movie 1.mkv"], "Foo Movie 1"), ("files", "Movies", ["Foo Movie 2.mkv"], "Foo Movie 2")],
        )
        # Numbered movies next to loose episodes are not mistaken for episodes 1 and 2
        self.assertEqual(len(self._plan(*loose, "Foo Movie 1.mkv", "Foo Movie 2.mkv") or []), 2)
        # CD1/CD2 stay together
        self.assertEqual(
            self._plan(*loose, "Foo Movie CD1.mkv", "Foo Movie CD2.mkv"),
            [("files", "", ["Foo Movie CD1.mkv", "Foo Movie CD2.mkv"], "Foo Movie")],
        )

    def test_kinds(self) -> None:
        # Korean season markers count as TV even without an episode number, unless a movie marker is present
        plan = self._plan("작품 2기 01화.mkv", "작품 2기 02화.mkv", "작품 극장판 2기.mkv")
        self.assertEqual(plan, [("files", "", ["작품 극장판 2기.mkv"], "작품 극장판 2기")])
        # OVAs, creditless clips, and unmarked files never leave the pack
        self.assertIsNone(self._plan("Foo - 01.mkv", "Foo - 02.mkv", "Foo [OVA].mkv", "SPs/Foo [NCOP].mkv", "Foo Recap.mkv"))
        # Movie-only and TV-only packs are not mixed
        self.assertIsNone(self._plan("Foo (1986).mkv", "Bar (1987).mkv", "Baz (1988).mkv"))
        self.assertIsNone(self._plan("Foo S01E01.mkv", "Foo S01E02.mkv", "Foo S02E01.mkv"))


class TestMixedPackSplit(unittest.TestCase):
    RELS = (
        "Season 1/Foo S01E01.mkv",
        "Season 1/Foo S01E02.mkv",
        "Movie/Foo Movie (2017).mkv",
        "Movie/Fonts/a.ttf",
        "Foo Movie 2 (2021).mkv",
        "Foo Movie 2 (2021).ass",
        "Fonts/shared.ttf",
    )

    def _setup(self, tmp: str, *, enabled: bool = True, tmdb: _FakeTMDB | None = None):
        cfg = _make_cfg(tmp)
        cfg.move_backend = "local"
        cfg.torrent_dir.mkdir(parents=True, exist_ok=True)
        cfg.media_dir.mkdir(parents=True, exist_ok=True)
        st = SettingsStore(cfg.settings_file)
        st.data["general"]["split_mixed_packs"] = enabled
        st.save()
        state = StateStore(Path(tmp) / "movarr.db")
        state.initialized = True
        engine = MovarrEngine(cfg, st, state)
        engine.tmdb = tmdb or _FakeTMDB()  # type: ignore[assignment]
        engine.ai = _NoAI()  # type: ignore[assignment]
        engine.downloader = _FakeDownloader()  # type: ignore[assignment]
        engine.tr = object()  # type: ignore[assignment]
        engine.arr = object()  # type: ignore[assignment]
        engine.http_session = None
        engine.bot_hub = None
        engine.notifier = None
        _touch(cfg.torrent_dir / PACK, *self.RELS)
        return cfg, st, state, engine

    def test_split_and_undo_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg, _, state, engine = self._setup(tmp)
            before = _tree(cfg.torrent_dir / PACK)
            asyncio.run(engine.scan_once())

            rows = {r["name"]: r for r in state.list_items()}
            self.assertEqual(set(rows), {PACK, "Foo Movie (2017)", "Foo Movie 2 (2021)"})
            self.assertEqual({r["status"] for r in rows.values()}, {"moved"})
            self.assertEqual(list(cfg.torrent_dir.iterdir()), [])
            self.assertTrue(rows[PACK]["dst_path"] != rows["Foo Movie (2017)"]["dst_path"])
            self.assertNotEqual(rows[PACK]["category"], rows["Foo Movie (2017)"]["category"])
            self.assertIn(PACK, engine.downloader.removed)
            # One lookup per part, and no movie year in the TV search
            self.assertEqual(len(engine.tmdb.calls), 3)
            self.assertIsNone(engine.tmdb.calls[0][1])
            # The split is recorded on disk without the in-progress marker
            metas = [m for p in cfg.media_dir.rglob(".movarr.json") if (m := json.loads(p.read_text()))]
            splits = [s["split"] for m in metas for s in m["sources"] if s.get("split")]
            self.assertEqual(sorted(s["kind"] for s in splits), ["files", "folder", "rest"])
            self.assertFalse(any("phase" in s for s in splits))

            # A subtitle added later comes back too
            movie_dir = next(p.parent for p in cfg.media_dir.rglob("Foo Movie 2 (2021).mkv"))
            (movie_dir / "Foo Movie 2 (2021).ko.srt").write_bytes(b"sub")
            ok, detail = asyncio.run(engine.undo_moved_item(rows["Foo Movie (2017)"]))
            self.assertTrue(ok, detail)
            self.assertEqual(_tree(cfg.torrent_dir / PACK), {**before, "Foo Movie 2 (2021).ko.srt": b"sub"})
            self.assertEqual([p.name for p in cfg.torrent_dir.iterdir()], [PACK])
            left = state.list_items()
            self.assertEqual([(r["name"], r["status"], r["split"]) for r in left], [(PACK, "pending", "")])

    def test_undo_refuses_partial_group(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg, _, state, engine = self._setup(tmp)
            asyncio.run(engine.scan_once())
            rows = {r["name"]: r for r in state.list_items()}
            snapshot = _tree(cfg.media_dir)
            # Case 1: an item with the same name is back in Inbox
            (cfg.torrent_dir / "Foo Movie (2017)").mkdir()
            ok, _ = asyncio.run(engine.undo_moved_item(rows[PACK]))
            self.assertFalse(ok)
            self.assertEqual(_tree(cfg.media_dir), snapshot)
            (cfg.torrent_dir / "Foo Movie (2017)").rmdir()
            # Case 2: a piece is no longer tracked
            state.delete_by_id(rows["Foo Movie (2017)"]["id"])
            ok, _ = asyncio.run(engine.undo_moved_item(rows[PACK]))
            self.assertFalse(ok)
            self.assertEqual(_tree(cfg.media_dir), snapshot)

    def test_failed_and_interrupted_split_is_merged_back(self) -> None:
        import movarr.engine as eng

        real = eng.move_within_inbox
        for error in (OSError("disk"), KeyboardInterrupt()):
            with tempfile.TemporaryDirectory() as tmp:
                cfg, _, state, engine = self._setup(tmp)
                before = _tree(cfg.torrent_dir / PACK)
                calls = 0

                async def _flaky(*args):
                    nonlocal calls
                    calls += 1
                    if calls == 2:
                        raise error
                    await real(*args)

                eng.move_within_inbox = _flaky
                try:
                    try:
                        asyncio.run(engine.scan_once())
                    except KeyboardInterrupt:
                        # Simulated crash: a new engine recovers on its next scan
                        self.assertNotEqual(_tree(cfg.torrent_dir / PACK), before)
                        engine._move_lock = asyncio.Lock()
                        asyncio.run(engine.scan_once())
                finally:
                    eng.move_within_inbox = real
                self.assertEqual(_tree(cfg.torrent_dir / PACK), before)
                self.assertEqual([(r["name"], r["status"], r["split"]) for r in state.list_items()], [(PACK, "pending", "")])

    def test_kept_whole_when_disabled_uncertain_symlink_or_same_category(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg, st, _, engine = self._setup(tmp)
            pack = cfg.torrent_dir / PACK

            def run(tmdb=None):
                return asyncio.run(classify_item(pack, cfg, st, tmdb or _FakeTMDB(), None, allow_split=True))

            self.assertEqual(len(run().split_pieces), 2)
            uncertain = run(_FakeTMDB(movie_score=0.3))
            self.assertEqual((uncertain.action, uncertain.split_pieces), ("ask", []))
            st.data["general"]["split_mixed_packs"] = False
            off = run()
            self.assertEqual((off.action, off.split_pieces), ("auto", []))
            st.data["general"]["split_mixed_packs"] = True
            only = st.match_metadata_category("tv", ["Drama"], "US", False)
            st.match_metadata_category = lambda *a, **kw: only  # type: ignore[method-assign]
            same = run()
            self.assertEqual((same.action, same.split_pieces), ("auto", []))

    def test_split_record_survives_rewrite_and_db_loss(self) -> None:
        from movarr.jobs import JobManager, SyncRepairJob

        with tempfile.TemporaryDirectory() as tmp:
            cfg, st, state, engine = self._setup(tmp)
            asyncio.run(engine.scan_once())
            want = {r["name"]: load_split(r["split"]) for r in state.list_items()}
            meta_path = next(p for p in cfg.media_dir.rglob(".movarr.json") if "Foo Movie (2017)" in p.read_text())
            record_folder_source(meta_path.parent, source_name="Foo Movie (2017)", is_file=False, move_backend="local")
            src = next(s for s in read_meta(meta_path.parent)["sources"] if s["original_name"] == "Foo Movie (2017)")
            self.assertEqual(src["split"], want["Foo Movie (2017)"])

            fresh = StateStore(Path(tmp) / "new.db")
            jobs = JobManager()
            jobs.register(SyncRepairJob(cfg, st, fresh))

            async def _run() -> None:
                jobs.start_job("sync_repair", dry_run=False)
                while jobs.snapshot_job("sync_repair")["status"] == "running":
                    await asyncio.sleep(0.01)

            asyncio.run(_run())
            self.assertEqual({r["name"]: load_split(r["split"]) for r in fresh.list_items()}, want)

    def test_wrap_mode_relocate_keeps_split_and_undo_merges(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg, st, state, engine = self._setup(tmp)
            for c in st.data["categories"]:
                c["folder_mode"] = "wrap"
            st.save()
            before = _tree(cfg.torrent_dir / PACK)
            asyncio.run(engine.scan_once())
            rows = {r["name"]: r for r in state.list_items()}
            self.assertEqual({r["status"] for r in rows.values()}, {"moved"})
            movie = rows["Foo Movie (2017)"]
            tv_cat = st.match_metadata_category("tv", ["Drama"], "US", False)
            ok, detail = asyncio.run(engine.relocate_moved_item(movie, tv_cat.id))
            self.assertTrue(ok, detail)
            movie = state.get_by_id(movie["id"])
            series_meta = read_meta(Path(movie["dst_path"]).parent) or {}
            kinds = [s["split"]["kind"] for s in series_meta["sources"] if s["original_name"] == movie["name"]]
            self.assertEqual(kinds, ["folder"])
            ok, detail = asyncio.run(engine.undo_moved_item(movie))
            self.assertTrue(ok, detail)
            self.assertEqual(_tree(cfg.torrent_dir / PACK), before)

    def test_interrupted_undo_merge_resumes_on_next_scan(self) -> None:
        import movarr.engine as eng

        real = eng.move_within_inbox
        with tempfile.TemporaryDirectory() as tmp:
            cfg, _, state, engine = self._setup(tmp)
            before = _tree(cfg.torrent_dir / PACK)
            asyncio.run(engine.scan_once())

            async def _boom(*_):
                raise OSError("disk")

            eng.move_within_inbox = _boom
            try:
                ok, _ = asyncio.run(engine.undo_moved_item(state.list_items()[0]))
            finally:
                eng.move_within_inbox = real
            self.assertFalse(ok)
            asyncio.run(engine.scan_once())
            self.assertEqual(_tree(cfg.torrent_dir / PACK), before)
            self.assertEqual([(r["name"], r["split"]) for r in state.list_items()], [(PACK, "")])

    def test_process_existing_job_previews_then_splits(self) -> None:
        import movarr.jobs.process_existing as pe

        with tempfile.TemporaryDirectory() as tmp:
            cfg, _, state, engine = self._setup(tmp)
            state.set(PACK, status="existing_skipped")

            class _Session:
                async def __aenter__(self):
                    return self

                async def __aexit__(self, *_):
                    return None

            real, real_http = pe.build_metadata_router, pe.aiohttp
            pe.build_metadata_router = lambda *a, **kw: engine.tmdb
            pe.aiohttp = types.SimpleNamespace(ClientSession=_Session)

            async def _run(dry_run: bool) -> dict:
                engine.jobs.start_job("process_existing_inbox", dry_run=dry_run)
                while (snap := engine.jobs.snapshot_job("process_existing_inbox"))["status"] == "running":
                    await asyncio.sleep(0.01)
                return snap

            try:
                before = _tree(cfg.torrent_dir)
                snap = asyncio.run(_run(True))
                self.assertEqual(len(snap["summary"]["moved_items"]), 3, snap)
                self.assertEqual(_tree(cfg.torrent_dir), before)
                asyncio.run(_run(False))
            finally:
                pe.build_metadata_router, pe.aiohttp = real, real_http
            self.assertEqual({r["status"] for r in state.list_items()}, {"moved"})
            self.assertEqual(len(state.list_items()), 3)

    def _links(self, media: Path) -> dict[str, str]:
        return {p.name: p.resolve().as_posix() for p in media.rglob("*") if p.is_symlink()}

    def test_symlink_split_links_each_part_and_keeps_seeding(self) -> None:
        for mode in ("keep", "wrap"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                cfg, st, state, engine = self._setup(tmp)
                cfg.move_backend = "symlink"
                for c in st.data["categories"]:
                    c["folder_mode"] = mode
                st.save()
                before = _tree(cfg.torrent_dir)
                asyncio.run(engine.scan_once())

                rows = {r["name"]: r for r in state.list_items()}
                self.assertEqual({r["status"] for r in rows.values()}, {"moved"}, rows)
                self.assertEqual(set(rows), {PACK, "Foo Movie (2017)", "Foo Movie 2 (2021)"})
                self.assertFalse(any("phase" in load_split(r["split"]) for r in rows.values()))
                self.assertEqual(_tree(cfg.torrent_dir), before)
                self.assertEqual(engine.downloader.removed, [])
                # Every file is linked exactly once, in the part it belongs to
                pack = (cfg.torrent_dir / PACK).resolve()
                self.assertEqual(self._links(cfg.media_dir), {Path(r).name: (pack / r).as_posix() for r in self.RELS})
                self.assertTrue((Path(rows["Foo Movie (2017)"]["dst_path"]) / "Fonts/a.ttf").is_symlink())
                self.assertFalse((Path(rows[PACK]["dst_path"]) / "Movie").exists())

                # A rescan does not treat the seeding pack as a duplicate
                asyncio.run(engine.scan_once())
                self.assertEqual({r["status"] for r in state.list_items()}, {"moved"})

                # A real file blocks the undo before any link is removed
                extra = Path(rows["Foo Movie 2 (2021)"]["dst_path"]) / "added.srt"
                extra.write_bytes(b"sub")
                links = self._links(cfg.media_dir)
                self.assertFalse(asyncio.run(engine.undo_moved_item(rows[PACK]))[0])
                self.assertEqual(self._links(cfg.media_dir), links)
                extra.unlink()

                ok, detail = asyncio.run(engine.undo_moved_item(rows["Foo Movie (2017)"]))
                self.assertTrue(ok, detail)
                self.assertEqual(self._links(cfg.media_dir), {})
                self.assertEqual(_tree(cfg.torrent_dir), before)
                left = [(r["name"], r["status"], r["split"]) for r in state.list_items()]
                self.assertEqual(left, [(PACK, "pending", "")])

    def test_rescan_uses_recorded_move_backend(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            cfg, _, state, engine = self._setup(tmp)
            cfg.move_backend = "symlink"
            asyncio.run(engine.scan_once())
            pack = state.get(PACK)
            self.assertEqual(pack["move_backend"], "symlink")
            # Case 1: recorded items never have their folder searched
            with patch.object(engine, "_is_symlink_kept", side_effect=AssertionError("disk searched")):
                asyncio.run(engine.scan_once())
            # Case 2: records from before the column are checked once, keeping their History position
            state.remember_move_backend(pack["id"], "")
            asyncio.run(engine.scan_once())
            self.assertEqual(state.get(PACK), pack)
            # Case 3: an item moved for real that shows up again is still a duplicate
            state.remember_move_backend(pack["id"], "local")
            asyncio.run(engine.scan_once())
            self.assertEqual(state.get(PACK)["status"], "pending")

    def test_symlink_failed_or_interrupted_split_leaves_no_links(self) -> None:
        import movarr.core.mover as mover

        real = mover._create_relative_symlink
        for error in (OSError("disk"), KeyboardInterrupt()):
            for fail_at in (2, 5, 7):
                with self.subTest(error=error, fail_at=fail_at), tempfile.TemporaryDirectory() as tmp:
                    cfg, _, state, engine = self._setup(tmp)
                    cfg.move_backend = "symlink"
                    before = _tree(cfg.torrent_dir)
                    calls = 0

                    def _flaky(src, dst):
                        nonlocal calls
                        calls += 1
                        if calls == fail_at:
                            raise error
                        real(src, dst)

                    mover._create_relative_symlink = _flaky
                    try:
                        try:
                            asyncio.run(engine.scan_once())
                        except KeyboardInterrupt:
                            engine._move_lock = asyncio.Lock()
                            asyncio.run(engine.scan_once())
                    finally:
                        mover._create_relative_symlink = real
                    self.assertEqual(_tree(cfg.torrent_dir), before)
                    if isinstance(error, OSError):
                        self.assertEqual(self._links(cfg.media_dir), {})
                    left = [(r["name"], r["status"], r["split"]) for r in state.list_items()]
                    self.assertEqual(left, [(PACK, "pending", "")])

    def test_symlink_repair_after_media_folder_moves(self) -> None:
        from movarr.jobs import JobManager, SyncRepairJob

        with tempfile.TemporaryDirectory() as tmp:
            cfg, st, state, engine = self._setup(tmp)
            cfg.move_backend = "symlink"
            asyncio.run(engine.scan_once())
            want = self._links(cfg.media_dir)
            movie = next(r for r in state.list_items() if r["name"] == "Foo Movie (2017)")
            old = Path(movie["dst_path"])
            # Moving the folder one level up by hand breaks its relative links
            new = old.parent.parent / old.name
            old.rename(new)
            self.assertFalse((new / "Foo Movie (2017).mkv").exists())
            jobs = JobManager()
            jobs.register(SyncRepairJob(cfg, st, state))

            async def _run() -> None:
                jobs.start_job("sync_repair", dry_run=False)
                while jobs.snapshot_job("sync_repair")["status"] == "running":
                    await asyncio.sleep(0.01)

            asyncio.run(_run())
            self.assertEqual(self._links(cfg.media_dir), want)

    def test_ssh_commands_stay_inside_inbox(self) -> None:
        import base64
        from unittest.mock import patch
        from movarr.core.mover import move_within_inbox

        with tempfile.TemporaryDirectory() as tmp:
            cfg, *_ = self._setup(tmp)
            seen: list[list[str]] = []

            async def _fake(cmd):
                seen.append(cmd)
                return 0, "", ""

            with patch("movarr.core.mover._run_subprocess", _fake):
                cfg.move_backend, cfg.remote_torrent_root = "ssh_linux", "/tank/inbox/"
                asyncio.run(move_within_inbox(cfg, "Pack/It's a Movie", "It's a Movie"))
                cfg.move_backend, cfg.remote_torrent_root = "ssh_windows", "D:\\Inbox"
                asyncio.run(move_within_inbox(cfg, "Pack/Sub/a.mkv", "a/a.mkv"))
            import shlex

            self.assertIn(
                "mv -- " + shlex.quote("/tank/inbox/Pack/It's a Movie") + " " + shlex.quote("/tank/inbox/It's a Movie"),
                seen[0][-1],
            )
            script = base64.b64decode(seen[1][-1]).decode("utf-16le")
            for path in ("D:\\Inbox\\Pack\\Sub\\a.mkv", "D:\\Inbox\\a\\a.mkv"):
                self.assertIn(base64.b64encode(path.encode()).decode(), script)
            for bad in ("../x", "/x"):
                with self.assertRaises(ValueError):
                    asyncio.run(move_within_inbox(cfg, "a", bad))


if __name__ == "__main__":
    unittest.main()
