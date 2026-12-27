"""File move backends (local / symlink / ssh_linux / ssh_windows) and empty folder cleanup."""

from __future__ import annotations

import asyncio
import base64
import errno
import logging
import os
import shlex
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .config import CategoryRule, Config
from .media_meta import (
    MOVARR_META_FILENAME,
    can_merge_into_series_folder,
    can_merge_single_file_into_folder,
    invalidate_meta_cache,
)
from .parser import find_sidecar_subtitles, render_destination_path

log = logging.getLogger("movarr")

OS_JUNK_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}
EMPTY_DIR_IGNORED_FILES = OS_JUNK_FILES | {MOVARR_META_FILENAME}


def _collect_tree_manifest(root: Path) -> dict[str, tuple[str, int | str]]:
    """Build a relative-path -> ('file', size) | ('link', target) manifest for copy verification."""
    manifest: dict[str, tuple[str, int | str]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        base = Path(dirpath)
        for dname in dirnames:
            dp = base / dname
            if dp.is_symlink():
                rel = dp.relative_to(root).as_posix()
                manifest[rel] = ("link", os.readlink(dp))
        for fname in filenames:
            fp = base / fname
            rel = fp.relative_to(root).as_posix()
            if fp.is_symlink():
                manifest[rel] = ("link", os.readlink(fp))
            else:
                manifest[rel] = ("file", fp.stat().st_size)
    return manifest


def _verify_copied_tree(src: Path, dst: Path) -> None:
    """Verify file count and per-file sizes (or symlink targets) match before removing cross-device source."""
    # Case 1: Symlink
    if src.is_symlink():
        if not dst.is_symlink() or os.readlink(src) != os.readlink(dst):
            raise RuntimeError(f"Cross-device copy verification failed (symlink mismatch): {src} -> {dst}")
        return
    # Case 2: Directory tree
    if src.is_dir():
        if not dst.is_dir() or dst.is_symlink():
            raise RuntimeError(f"Cross-device copy verification failed (destination is not a directory): {dst}")
        src_manifest = _collect_tree_manifest(src)
        dst_manifest = _collect_tree_manifest(dst)
        if len(src_manifest) != len(dst_manifest):
            raise RuntimeError(
                f"Cross-device copy verification failed (file count mismatch: src={len(src_manifest)}, dst={len(dst_manifest)}): {src}"
            )
        for rel, src_entry in src_manifest.items():
            dst_entry = dst_manifest.get(rel)
            if dst_entry != src_entry:
                raise RuntimeError(
                    f"Cross-device copy verification failed (entry mismatch for {rel}: src={src_entry}, dst={dst_entry}): {src}"
                )
        return
    # Case 3: Regular file
    if not dst.is_file() or dst.is_symlink():
        raise RuntimeError(f"Cross-device copy verification failed (destination missing): {dst}")
    src_size = src.stat().st_size
    dst_size = dst.stat().st_size
    if src_size != dst_size:
        raise RuntimeError(
            f"Cross-device copy verification failed (size mismatch: src={src_size}, dst={dst_size}): {src}"
        )


def _cross_device_move(local_src: Path, local_dst: Path) -> None:
    """Copy local_src to a temp path next to local_dst, verify integrity, atomically place, then remove source."""
    local_dst_dir = local_dst.parent
    tmp_path = local_dst_dir / f".movarr_tmp_{os.getpid()}_{local_dst.name}"
    if tmp_path.exists() or tmp_path.is_symlink():
        shutil.rmtree(tmp_path) if tmp_path.is_dir() and not tmp_path.is_symlink() else tmp_path.unlink()
    try:
        if local_src.is_symlink():
            os.symlink(os.readlink(local_src), tmp_path)
        elif local_src.is_dir():
            shutil.copytree(local_src, tmp_path, symlinks=True)
        else:
            shutil.copy2(local_src, tmp_path)
        # Verify file count and per-file sizes before committing destination or deleting source
        _verify_copied_tree(local_src, tmp_path)
        if local_dst.exists() or local_dst.is_symlink():
            raise FileExistsError(f"Destination already exists: {local_dst}")
        os.replace(tmp_path, local_dst)
    except Exception:
        if tmp_path.exists() or tmp_path.is_symlink():
            try:
                shutil.rmtree(tmp_path) if tmp_path.is_dir() and not tmp_path.is_symlink() else tmp_path.unlink()
            except OSError:
                pass
        raise
    # Only remove source after verified copy is safely in place
    shutil.rmtree(local_src) if local_src.is_dir() and not local_src.is_symlink() else local_src.unlink()


@dataclass
class MoveResult:
    rel_dir: str          # Category destination dir under MEDIA_DIR (e.g. "Movies/United States")
    dest_name: str        # Final folder or file name under rel_dir (e.g. "Dune - Part Two (2024)" or "file.mkv")
    is_file: bool         # True if source in INBOX_DIR was a single file
    wrapped_file: bool    # True if a single file was wrapped into <rel_dir>/<dest_name>/<src_name>
    wrapped_folder: bool = False  # True if a release folder was wrapped into <rel_dir>/<dest_name>/<leaf_name>
    leaf_name: str = ""           # Inner release folder name when wrapped_folder is True
    sidecars: list[str] = field(default_factory=list)

    @property
    def dst_rel_path(self) -> str:
        """Relative path under MEDIA_DIR pointing to the moved folder or file."""
        if self.wrapped_folder and self.leaf_name:
            return f"{self.rel_dir}/{self.dest_name}/{self.leaf_name}"
        return f"{self.rel_dir}/{self.dest_name}"

    @property
    def title_folder_rel_path(self) -> str:
        """Relative path to the enclosing title/series folder."""
        return f"{self.rel_dir}/{self.dest_name}" if (not self.is_file or self.wrapped_file or self.wrapped_folder) else self.rel_dir


def _ssh_base_cmd(cfg: Config) -> list[str]:
    target = f"{cfg.move_ssh_user}@{cfg.move_ssh_host}" if cfg.move_ssh_user else cfg.move_ssh_host
    cmd = [
        "ssh",
        "-p", str(cfg.move_ssh_port),
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=10",
    ]
    if cfg.move_ssh_key:
        cmd += ["-i", cfg.move_ssh_key]
    cmd.append(target)
    return cmd


async def _run_subprocess(cmd: list[str]) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    return (
        proc.returncode or 0,
        out.decode("utf-8", errors="replace").strip(),
        err.decode("utf-8", errors="replace").strip(),
    )


def _create_relative_symlink(src: Path, dst: Path) -> None:
    """Create a symlink at dst pointing to src using a relative path (fallback to absolute on cross-drive)."""
    try:
        # Canonicalize both parent dirs so symlinked prefixes (e.g. macOS /var -> /private/var) match
        canonical_src = src.parent.resolve() / src.name
        canonical_dst_dir = dst.parent.resolve()
        link_target = os.path.relpath(canonical_src, canonical_dst_dir)
    except ValueError:
        link_target = str(src.resolve())
    os.symlink(link_target, dst)


def _relink_after_relocate(moved_item: Path, old_parent: Path) -> None:
    """Recompute relative symlinks after moving a file or directory to a new depth inside MEDIA_DIR."""
    def _fix_one(link_path: Path, rel_inside: Path | None) -> None:
        raw_target = os.readlink(link_path)
        if os.path.isabs(raw_target):
            return
        old_link_parent = (old_parent / rel_inside.parent) if rel_inside else old_parent
        abs_target = Path(os.path.normpath(str(old_link_parent.resolve() / raw_target)))
        # Create temp symlink then atomically replace so link_path is never lost on failure
        tmp_link = link_path.parent / f".movarr_relink_{os.getpid()}_{link_path.name}"
        if tmp_link.exists() or tmp_link.is_symlink():
            tmp_link.unlink()
        try:
            _create_relative_symlink(abs_target, tmp_link)
            os.replace(tmp_link, link_path)
        except Exception:
            if tmp_link.exists() or tmp_link.is_symlink():
                try:
                    tmp_link.unlink()
                except OSError:
                    pass
            raise

    if moved_item.is_symlink():
        _fix_one(moved_item, None)
        return
    if moved_item.is_dir():
        for root, _, files in os.walk(moved_item):
            for fn in files:
                fp = Path(root) / fn
                if fp.is_symlink():
                    _fix_one(fp, fp.relative_to(moved_item.parent))


async def _move_paths(
    cfg: Config,
    remote_src: str,
    remote_dst_dir: str,
    remote_dst: str,
    local_src: Path,
    local_dst_dir: Path,
    target_name: str | None = None,
    links: list[tuple[str, str]] | None = None,
) -> None:
    """Low-level move/link dispatcher across ssh_windows, ssh_linux, local, and symlink backends."""
    dst_name = target_name or local_src.name
    # Backend 1: ssh_windows -- instant same-volume move (-LiteralPath handles brackets/Unicode safely)
    if cfg.move_backend == "ssh_windows":
        local_dst_dir.mkdir(parents=True, exist_ok=True)
        src_b64 = base64.b64encode(remote_src.encode("utf-8")).decode("ascii")
        dst_b64 = base64.b64encode(remote_dst.encode("utf-8")).decode("ascii")
        ps_script = (
            "$ErrorActionPreference='Stop'; "
            f"$src=[System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{src_b64}')); "
            f"$dst=[System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{dst_b64}')); "
            "if (-not (Test-Path -LiteralPath $src)) { throw \"Source not found: $src\" }; "
            "if (Test-Path -LiteralPath $dst) { throw \"Destination already exists: $dst\" }; "
            "Move-Item -LiteralPath $src -Destination $dst; "
            # Skip icacls /reset for Windows Server for NFS POSIX-owned items (S-1-5-88-*).
            # PowerShell's (Get-Acl).Owner may prefix unresolved SIDs with 'O:' (SDDL format,
            # e.g. 'O:S-1-5-88-1-1000'), so match '*S-1-5-88-*' and also skip if Get-Acl fails.
            # Running /reset on NFS-owned items strips NFS group/other/mode ACEs (and wipes
            # the ACL to 0000 if the destination parent has no inheritable NTFS ACEs).
            "$dstOwner = ''; try { $dstOwner = (Get-Acl -LiteralPath $dst).Owner } catch {}; "
            "if ($dstOwner -and ($dstOwner -notlike '*S-1-5-88-*')) { "
            "try { icacls.exe $dst /reset /T /C /Q | Out-Null } catch {} "
            "}"
        )
        encoded = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")
        cmd = _ssh_base_cmd(cfg) + [
            "powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded
        ]
        rc, out, err = await _run_subprocess(cmd)
        if rc != 0:
            raise RuntimeError(f"Windows SSH move failed (rc={rc}): {err or out}")
        return

    # Backend 2: ssh_linux -- instant move on remote Linux file server (e.g. ZFS)
    if cfg.move_backend == "ssh_linux":
        local_dst_dir.mkdir(parents=True, exist_ok=True)
        remote_cmd = (
            f"(test -e {shlex.quote(remote_src)} || test -L {shlex.quote(remote_src)}) || {{ echo 'Source not found' >&2; exit 2; }}; "
            f"(test ! -e {shlex.quote(remote_dst)} && test ! -L {shlex.quote(remote_dst)}) || {{ echo 'Destination already exists' >&2; exit 3; }}; "
            f"mv -- {shlex.quote(remote_src)} {shlex.quote(remote_dst)}"
        )
        cmd = _ssh_base_cmd(cfg) + [remote_cmd]
        rc, out, err = await _run_subprocess(cmd)
        if rc != 0:
            raise RuntimeError(f"Linux SSH move failed (rc={rc}): {err or out}")
        return

    # Backend 3: local -- direct local move (uses temp copy + atomic rename if cross-filesystem)
    if cfg.move_backend == "local":
        local_dst_dir.mkdir(parents=True, exist_ok=True)
        local_dst = local_dst_dir / dst_name
        if not local_src.exists() and not local_src.is_symlink():
            raise FileNotFoundError(f"Source not found: {local_src}")
        if local_dst.exists() or local_dst.is_symlink():
            raise FileExistsError(f"Destination already exists: {local_dst}")
        # Prevent moving a directory into itself (would corrupt or lose data)
        if local_src.is_dir() and not local_src.is_symlink():
            try:
                local_dst.parent.resolve().relative_to(local_src.resolve())
                raise ValueError(f"Cannot move directory into itself: {local_src} -> {local_dst}")
            except ValueError as exc:
                if "Cannot move directory into itself" in str(exc):
                    raise

        def _do_local_move() -> None:
            if local_src.lstat().st_dev == local_dst_dir.lstat().st_dev:
                try:
                    os.replace(local_src, local_dst)
                    return
                except OSError as exc:
                    if exc.errno != errno.EXDEV:
                        raise
            _cross_device_move(local_src, local_dst)

        await asyncio.to_thread(_do_local_move)
        return

    # Backend 4: symlink -- keep original in Inbox for seeding; create per-file relative symlinks in MEDIA_DIR
    if cfg.move_backend == "symlink":
        local_dst_dir.mkdir(parents=True, exist_ok=True)
        local_dst = local_dst_dir / dst_name
        if not local_src.exists():
            raise FileNotFoundError(f"Source not found: {local_src}")
        if local_dst.exists() or local_dst.is_symlink():
            raise FileExistsError(f"Destination already exists: {local_dst}")

        def _link_selected(pairs: list[tuple[str, str]]) -> None:
            # Part of a split pack: link only its own files, leaving nothing behind on failure
            created: list[Path] = []
            try:
                for src_rel, dst_rel in pairs:
                    dst_file = local_dst / dst_rel
                    dst_file.parent.mkdir(parents=True, exist_ok=True)
                    _create_relative_symlink(local_src / src_rel, dst_file)
                    created.append(dst_file)
            except Exception:
                for link in created:
                    link.unlink(missing_ok=True)
                for root, _, _ in os.walk(local_dst, topdown=False):
                    os.rmdir(root)
                raise

        def _do_symlink() -> None:
            if links is not None:
                _link_selected(links)
            elif local_src.is_dir():
                for root, dirs, files in os.walk(local_src):
                    rel = Path(root).relative_to(local_src)
                    target_dir = local_dst / rel
                    target_dir.mkdir(parents=True, exist_ok=True)
                    for dname in dirs:
                        (target_dir / dname).mkdir(parents=True, exist_ok=True)
                    for fname in files:
                        src_file = Path(root) / fname
                        dst_file = target_dir / fname
                        if not dst_file.exists() and not dst_file.is_symlink():
                            _create_relative_symlink(src_file, dst_file)
            else:
                _create_relative_symlink(local_src, local_dst)

        await asyncio.to_thread(_do_symlink)
        return

    raise ValueError(f"Unknown MOVE_BACKEND: {cfg.move_backend}")


def _pick_unique_folder_name(parent_dir: Path, desired_name: str, *, auto_number: bool) -> str:
    """Resolve duplicate folder collision: either auto-number 'Name (2)' or raise FileExistsError."""
    candidate = parent_dir / desired_name
    if not candidate.exists() and not candidate.is_symlink():
        return desired_name
    if not auto_number:
        raise FileExistsError(f"Destination folder already exists: {candidate}")
    idx = 2
    while True:
        numbered = f"{desired_name} ({idx})"
        p = parent_dir / numbered
        if not p.exists() and not p.is_symlink():
            return numbered
        idx += 1


async def move_item_detailed(
    cfg: Config,
    name: str,
    cat: CategoryRule,
    locale: str | None = None,
    dest_rel_dir: str | None = None,
    *,
    title_folder_name: str = "",
    auto_number_duplicates: bool = True,
    tmdb_id: int | None = None,
    imdb_id: str = "",
    matched_title: str = "",
    year: int | None = None,
    subtitle_exts: set[str] | frozenset[str] | None = None,
    link_source: str = "",
    links: list[tuple[str, str]] | None = None,
) -> MoveResult:
    """Move a top-level file/folder from INBOX_DIR into MEDIA_DIR with optional folder rename/wrapping.

    With `links` (symlink mode only), link just those files of the Inbox folder `link_source` as item `name`.
    """
    if links is not None and cfg.move_backend != "symlink":
        raise ValueError("links requires the symlink backend")
    if "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError(f"Invalid item name: {name}")

    if dest_rel_dir and dest_rel_dir.strip("/"):
        rel_dir = dest_rel_dir.strip("/")
    elif cat.has_path_tokens:
        from .media_meta import normalize_origin_country

        rel_dir = render_destination_path(
            cat.folder,
            origin_country=normalize_origin_country(fallback_country=locale or "") or None,
            tmdb_language=cat.effective_tmdb_language(cfg.tmdb_language),
        ) or cat.base_folder
    else:
        base_folder = cat.resolve_rel_folder(cfg.media_dir)
        sub_locale = locale if (locale and cat.use_country_folder) else None
        if sub_locale and ("/" in sub_locale or "\\" in sub_locale or sub_locale in (".", "..")):
            raise ValueError(f"Invalid country folder: {sub_locale}")
        rel_dir = f"{base_folder}/{sub_locale}" if sub_locale else base_folder

    if not rel_dir or ".." in Path(rel_dir).parts:
        raise ValueError(f"Invalid relative target folder under MEDIA_DIR: {cat.folder!r}")

    local_src = cfg.torrent_dir / (link_source or name)
    if not local_src.exists():
        raise FileNotFoundError(f"Source not found: {local_src}")
    is_file = local_src.is_file()
    base_dst_dir = cfg.media_dir / rel_dir
    clean_folder_name = title_folder_name.strip().replace("/", " ").replace("\\", " ")

    def _remote_paths(src_name: str, dst_rel_parent: str, dst_leaf_name: str) -> tuple[str, str, str]:
        if cfg.move_backend == "ssh_windows":
            r_src = cfg.remote_torrent_root.rstrip("\\/") + "\\" + src_name
            r_dir = cfg.remote_media_root.rstrip("\\/") + "\\" + dst_rel_parent.replace("/", "\\")
            r_dst = r_dir + "\\" + dst_leaf_name
        else:
            r_src = cfg.remote_torrent_root.rstrip("/") + "/" + src_name
            r_dir = cfg.remote_media_root.rstrip("/") + "/" + dst_rel_parent
            r_dst = r_dir + "/" + dst_leaf_name
        return r_src, r_dir, r_dst

    # Case 1: Single file wrapped into <rel_dir>/<folder_name>/<name>
    if is_file and cat.wrap_single_files and clean_folder_name:
        target_folder_path = base_dst_dir / clean_folder_name
        if target_folder_path.exists() or target_folder_path.is_symlink():
            # Strict rule: only merge single-file into existing wrapped folder of the same media
            if can_merge_single_file_into_folder(
                target_folder_path,
                tmdb_id=tmdb_id,
                imdb_id=imdb_id,
                title=matched_title,
                year=year,
            ):
                final_folder_name = clean_folder_name
            else:
                final_folder_name = _pick_unique_folder_name(
                    base_dst_dir, clean_folder_name, auto_number=auto_number_duplicates
                )
        else:
            final_folder_name = clean_folder_name

        wrapped_rel_dir = f"{rel_dir}/{final_folder_name}"
        r_src, r_dir, r_dst = _remote_paths(name, wrapped_rel_dir, name)
        await _move_paths(cfg, r_src, r_dir, r_dst, local_src, cfg.media_dir / wrapped_rel_dir, target_name=name)

        moved_sidecars: list[str] = []
        if subtitle_exts:
            for sub in find_sidecar_subtitles(local_src, subtitle_exts):
                if not sub.exists():
                    continue
                try:
                    sr_src, sr_dir, sr_dst = _remote_paths(sub.name, wrapped_rel_dir, sub.name)
                    await _move_paths(cfg, sr_src, sr_dir, sr_dst, sub, cfg.media_dir / wrapped_rel_dir, target_name=sub.name)
                    moved_sidecars.append(sub.name)
                except Exception as exc:
                    log.warning("Failed to move sidecar subtitle %s: %s", sub.name, exc)

        invalidate_meta_cache()
        return MoveResult(
            rel_dir=rel_dir,
            dest_name=final_folder_name,
            is_file=True,
            wrapped_file=True,
            sidecars=moved_sidecars,
        )

    # Case 2a: Directory wrapped into <rel_dir>/<series_folder_name>/<name> (groups multi-season releases)
    if (not is_file) and cat.folder_mode == "wrap" and clean_folder_name:
        target_series_path = base_dst_dir / clean_folder_name
        if target_series_path.exists() or target_series_path.is_symlink():
            if can_merge_into_series_folder(
                target_series_path,
                tmdb_id=tmdb_id,
                imdb_id=imdb_id,
                title=matched_title,
                year=year,
            ):
                final_series_name = clean_folder_name
            else:
                final_series_name = _pick_unique_folder_name(
                    base_dst_dir, clean_folder_name, auto_number=auto_number_duplicates
                )
        else:
            final_series_name = clean_folder_name

        wrapped_rel_dir = f"{rel_dir}/{final_series_name}"
        series_abs_dir = cfg.media_dir / wrapped_rel_dir
        final_leaf_name = name
        if (series_abs_dir / name).exists() or (series_abs_dir / name).is_symlink():
            final_leaf_name = _pick_unique_folder_name(
                series_abs_dir, name, auto_number=auto_number_duplicates
            )
        r_src, r_dir, r_dst = _remote_paths(name, wrapped_rel_dir, final_leaf_name)
        await _move_paths(cfg, r_src, r_dir, r_dst, local_src, series_abs_dir, target_name=final_leaf_name, links=links)
        invalidate_meta_cache()
        return MoveResult(
            rel_dir=rel_dir,
            dest_name=final_series_name,
            is_file=False,
            wrapped_file=False,
            wrapped_folder=True,
            leaf_name=final_leaf_name,
        )

    # Case 2b: Directory renamed to <rel_dir>/<final_folder_name> (never merged into existing folder)
    if (not is_file) and cat.folder_mode == "rename" and clean_folder_name:
        final_folder_name = _pick_unique_folder_name(
            base_dst_dir, clean_folder_name, auto_number=auto_number_duplicates
        )
        r_src, r_dir, r_dst = _remote_paths(name, rel_dir, final_folder_name)
        await _move_paths(cfg, r_src, r_dir, r_dst, local_src, base_dst_dir, target_name=final_folder_name, links=links)
        invalidate_meta_cache()
        return MoveResult(
            rel_dir=rel_dir,
            dest_name=final_folder_name,
            is_file=False,
            wrapped_file=False,
        )

    # Case 3: Default (no rename / wrap) -> move directly into <rel_dir>/<name>
    final_name = name
    if (not is_file) and ((base_dst_dir / name).exists() or (base_dst_dir / name).is_symlink()):
        final_name = _pick_unique_folder_name(base_dst_dir, name, auto_number=auto_number_duplicates)
    r_src, r_dir, r_dst = _remote_paths(name, rel_dir, final_name)
    await _move_paths(cfg, r_src, r_dir, r_dst, local_src, base_dst_dir, target_name=final_name, links=links)

    moved_sidecars = []
    if is_file and subtitle_exts:
        for sub in find_sidecar_subtitles(local_src, subtitle_exts):
            if not sub.exists():
                continue
            try:
                sr_src, sr_dir, sr_dst = _remote_paths(sub.name, rel_dir, sub.name)
                await _move_paths(cfg, sr_src, sr_dir, sr_dst, sub, base_dst_dir, target_name=sub.name)
                moved_sidecars.append(sub.name)
            except Exception as exc:
                log.warning("Failed to move sidecar subtitle %s: %s", sub.name, exc)

    invalidate_meta_cache()
    return MoveResult(
        rel_dir=rel_dir,
        dest_name=final_name,
        is_file=is_file,
        wrapped_file=False,
        sidecars=moved_sidecars,
    )


async def move_item(
    cfg: Config,
    name: str,
    cat: CategoryRule,
    locale: str | None = None,
    dest_rel_dir: str | None = None,
) -> str:
    """Move a top-level file/folder from INBOX_DIR into MEDIA_DIR/<rendered destination>."""
    res = await move_item_detailed(cfg, name, cat, locale=locale, dest_rel_dir=dest_rel_dir)
    return res.rel_dir


async def move_media_relative(
    cfg: Config,
    src_rel: Path,
    dst_rel_dir: Path,
    target_name: str | None = None,
) -> None:
    """Move (and optionally rename) an existing item inside MEDIA_DIR from src_rel to dst_rel_dir/<target_name>."""
    if src_rel.is_absolute() or dst_rel_dir.is_absolute() or ".." in src_rel.parts or ".." in dst_rel_dir.parts:
        raise ValueError(f"Path traversal or absolute path not allowed in move_media_relative: {src_rel} -> {dst_rel_dir}")
    dst_name = (target_name or src_rel.name).strip()
    if not dst_name or "/" in dst_name or "\\" in dst_name or dst_name in (".", ".."):
        raise ValueError(f"Invalid destination name: {dst_name!r}")
    if cfg.move_backend in ("symlink", "local"):
        media_root = cfg.media_dir.resolve()
        local_src = cfg.media_dir / src_rel
        local_dst_dir = cfg.media_dir / dst_rel_dir
        local_src.parent.resolve().relative_to(media_root)
        local_dst_dir.mkdir(parents=True, exist_ok=True)
        local_dst_dir.resolve().relative_to(media_root)
        local_dst = local_dst_dir / dst_name
        if not local_src.exists() and not local_src.is_symlink():
            raise FileNotFoundError(f"Source not found: {local_src}")
        if local_dst.exists() or local_dst.is_symlink():
            raise FileExistsError(f"Destination already exists: {local_dst}")
        if local_src.is_dir() and not local_src.is_symlink():
            try:
                local_dst.parent.resolve().relative_to(local_src.resolve())
                raise ValueError(f"Cannot move directory into itself: {local_src} -> {local_dst}")
            except ValueError as exc:
                if "Cannot move directory into itself" in str(exc):
                    raise

        def _do_relocate_symlink_aware() -> None:
            old_parent = local_src.parent
            try:
                os.replace(local_src, local_dst)
            except OSError as exc:
                if exc.errno != errno.EXDEV:
                    raise
                _cross_device_move(local_src, local_dst)
            _relink_after_relocate(local_dst, old_parent)

        await asyncio.to_thread(_do_relocate_symlink_aware)
        invalidate_meta_cache()
        return

    if cfg.move_backend == "ssh_windows":
        root = cfg.remote_media_root.rstrip("\\/")
        remote_src = root + "\\" + str(src_rel).replace("/", "\\")
        remote_dst_dir = root + "\\" + str(dst_rel_dir).replace("/", "\\")
        remote_dst = remote_dst_dir + "\\" + dst_name
    else:
        root = cfg.remote_media_root.rstrip("/")
        remote_src = root + "/" + src_rel.as_posix()
        remote_dst_dir = root + "/" + dst_rel_dir.as_posix()
        remote_dst = remote_dst_dir + "/" + dst_name

    await _move_paths(
        cfg,
        remote_src,
        remote_dst_dir,
        remote_dst,
        cfg.media_dir / src_rel,
        cfg.media_dir / dst_rel_dir,
        target_name=dst_name,
    )
    invalidate_meta_cache()


async def move_media_to_inbox(
    cfg: Config,
    src_rel: Path,
    target_name: str,
) -> None:
    """Move a previously moved file or folder from MEDIA_DIR/src_rel back to INBOX_DIR/target_name."""
    if src_rel.is_absolute() or ".." in src_rel.parts:
        raise ValueError(f"Path traversal or absolute path not allowed in move_media_to_inbox: {src_rel}")
    dst_name = target_name.strip()
    if not dst_name or "/" in dst_name or "\\" in dst_name or dst_name in (".", ".."):
        raise ValueError(f"Invalid inbox target name: {dst_name!r}")
    if cfg.move_backend == "symlink":
        raise ValueError("move_media_to_inbox is not used for symlink backend")

    local_src = cfg.media_dir / src_rel
    local_dst_dir = cfg.torrent_dir
    if cfg.move_backend == "ssh_windows":
        m_root = cfg.remote_media_root.rstrip("\\/")
        t_root = cfg.remote_torrent_root.rstrip("\\/")
        remote_src = m_root + "\\" + str(src_rel).replace("/", "\\")
        remote_dst_dir = t_root
        remote_dst = t_root + "\\" + dst_name
    elif cfg.move_backend == "ssh_linux":
        m_root = cfg.remote_media_root.rstrip("/")
        t_root = cfg.remote_torrent_root.rstrip("/")
        remote_src = m_root + "/" + src_rel.as_posix()
        remote_dst_dir = t_root
        remote_dst = t_root + "/" + dst_name
    else:
        remote_src = str(local_src)
        remote_dst_dir = str(local_dst_dir)
        remote_dst = str(local_dst_dir / dst_name)

    await _move_paths(
        cfg,
        remote_src,
        remote_dst_dir,
        remote_dst,
        local_src,
        local_dst_dir,
        target_name=dst_name,
    )
    invalidate_meta_cache()


async def move_within_inbox(cfg: Config, src_rel: str, dst_rel: str) -> None:
    """Move a file or folder between two relative paths inside INBOX_DIR (split / merge mixed packs)."""
    for rel in (src_rel, dst_rel):
        parts = Path(rel).parts
        if not parts or Path(rel).is_absolute() or ".." in parts:
            raise ValueError(f"Invalid Inbox path: {rel!r}")
    if cfg.move_backend == "symlink":
        raise ValueError("Inbox items cannot be rearranged in symlink mode")
    sep = "\\" if cfg.move_backend == "ssh_windows" else "/"
    root = cfg.remote_torrent_root.rstrip("\\/")
    dst = cfg.torrent_dir / dst_rel
    remote_dst = root + sep + dst_rel.replace("/", sep)
    await _move_paths(
        cfg,
        root + sep + src_rel.replace("/", sep),
        remote_dst.rsplit(sep, 1)[0],
        remote_dst,
        cfg.torrent_dir / src_rel,
        dst.parent,
        target_name=dst.name,
    )


def is_effectively_empty_dir(path: Path) -> bool:
    """Return True if path is a directory containing no files/subdirs other than OS junk & Movarr metadata."""
    if not path.is_dir():
        return False
    for child in path.iterdir():
        if child.is_dir() or child.name not in EMPTY_DIR_IGNORED_FILES:
            return False
    return True


def dir_has_only_plexmatch_and_junk(path: Path) -> bool:
    """Return True if path would be effectively empty except for a .plexmatch file (preserved for user safety)."""
    if not path.is_dir():
        return False
    saw_plexmatch = False
    for child in path.iterdir():
        if child.is_dir():
            return False
        if child.name == ".plexmatch":
            saw_plexmatch = True
        elif child.name not in EMPTY_DIR_IGNORED_FILES:
            return False
    return saw_plexmatch


async def remove_empty_media_dir(cfg: Config, rel_dir: Path) -> None:
    """Remove an effectively empty legacy locale/country folder inside MEDIA_DIR."""
    if not rel_dir.parts or ".." in rel_dir.parts:
        return
    local_dir = cfg.media_dir / rel_dir
    try:
        # Never allow deleting MEDIA_DIR root itself or anything outside it
        if local_dir.resolve() == cfg.media_dir.resolve():
            return
        local_dir.resolve().relative_to(cfg.media_dir.resolve())
    except ValueError:
        return
    if not is_effectively_empty_dir(local_dir):
        return

    if cfg.move_backend == "ssh_windows":
        root = cfg.remote_media_root.rstrip("\\/")
        target = root + "\\" + str(rel_dir).replace("/", "\\")
        target_b64 = base64.b64encode(target.encode("utf-8")).decode("ascii")
        ps_script = (
            "$ErrorActionPreference='Stop'; "
            f"$d=[System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{target_b64}')); "
            "if (-not (Test-Path -LiteralPath $d -PathType Container)) { exit 0 }; "
            "$items = Get-ChildItem -LiteralPath $d -Force; "
            "$junk = @('.DS_Store','Thumbs.db','desktop.ini','.movarr.json'); "
            "foreach ($it in $items) { if ($it.PSIsContainer -or ($junk -notcontains $it.Name)) { throw \"Directory not empty: $d\" } }; "
            "foreach ($it in $items) { Remove-Item -LiteralPath $it.FullName -Force }; "
            "[System.IO.Directory]::Delete($d, $false)"
        )
        encoded = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")
        cmd = _ssh_base_cmd(cfg) + [
            "powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded
        ]
        rc, out, err = await _run_subprocess(cmd)
        if rc != 0:
            raise RuntimeError(f"Windows SSH rmdir failed (rc={rc}): {err or out}")
        return

    if cfg.move_backend == "ssh_linux":
        target = cfg.remote_media_root.rstrip("/") + "/" + rel_dir.as_posix()
        remote_cmd = (
            f"for f in .DS_Store Thumbs.db desktop.ini .movarr.json; do rm -f -- {shlex.quote(target)}/\"$f\"; done; "
            f"rmdir -- {shlex.quote(target)}"
        )
        cmd = _ssh_base_cmd(cfg) + [remote_cmd]
        rc, out, err = await _run_subprocess(cmd)
        if rc != 0:
            raise RuntimeError(f"Linux SSH rmdir failed (rc={rc}): {err or out}")
        return

    if cfg.move_backend in ("local", "symlink"):
        for child in list(local_dir.iterdir()):
            if child.name in EMPTY_DIR_IGNORED_FILES and (child.is_file() or child.is_symlink()):
                child.unlink()
        local_dir.rmdir()
        return

    raise ValueError(f"Unknown MOVE_BACKEND: {cfg.move_backend}")
