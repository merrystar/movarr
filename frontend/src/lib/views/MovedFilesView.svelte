<script lang="ts">
  import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight, CircleHelp, MoreVertical } from 'lucide-svelte';
  import Button from '../components/Button.svelte';
  import Chip from '../components/Chip.svelte';
  import DownloadsPanel from '../components/DownloadsPanel.svelte';
  import DropdownMenu from '../components/DropdownMenu.svelte';
  import Modal from '../components/Modal.svelte';
  import SearchableSelect from '../components/SearchableSelect.svelte';
  import { listRows, treeRows } from '../fileTree';
  import { matchesSearchQuery, parseSearchQuery } from '../searchQuery';
  import * as m from '../../paraglide/messages';
  import type { CategoryRule, SelectOption, TrackedItem } from '../types';

  interface Props {
    mode: 'queue' | 'history';
    items: TrackedItem[];
    counts: Record<string, number>;
    existingBannerDismissed?: boolean;
    categories: CategoryRule[];
    onrefresh: () => Promise<void>;
    onopenjobs?: () => void;
    ondismissexistingbanner?: () => void;
    ontoast: (msg: string) => void;
  }

  let {
    mode,
    items,
    counts,
    existingBannerDismissed = false,
    categories,
    onrefresh,
    onopenjobs,
    ondismissexistingbanner,
    ontoast,
  }: Props = $props();

  type SortKey = 'name' | 'destination' | 'status' | 'updated';
  type SortDir = 'asc' | 'desc';

  interface HashTableState {
    statusFilter: string;
    search: string;
    sortKey: SortKey;
    sortDir: SortDir;
    page: number;
    pageSize: number;
  }

  const VALID_STATUS_FILTERS = new Set(['moved', 'ignored', 'skipped', 'all', 'existing_skipped', 'incomplete_meta', 'unmatched_meta', 'duplicate_id']);
  const VALID_SORT_KEYS = new Set<SortKey>(['name', 'destination', 'status', 'updated']);
  const VALID_PAGE_SIZES = new Set([25, 50, 100, 200]);

  function parseTableStateFromHash(mMode: 'queue' | 'history'): HashTableState {
    const defaults: HashTableState = {
      statusFilter: 'moved',
      search: '',
      sortKey: 'updated',
      sortDir: 'desc',
      page: 1,
      pageSize: 25,
    };
    const rawHash = window.location.hash.replace(/^#\/?/, '');
    const qIdx = rawHash.indexOf('?');
    const tabName = (qIdx >= 0 ? rawHash.slice(0, qIdx) : rawHash).split('/')[0]?.toLowerCase() ?? '';
    if (tabName !== mMode || qIdx < 0) return defaults;
    const params = new URLSearchParams(rawHash.slice(qIdx + 1));
    const st = params.get('status') ?? '';
    const q = params.get('q') ?? '';
    const sk = params.get('sort') ?? '';
    const sd = params.get('dir') ?? '';
    const pg = Number(params.get('page'));
    const sz = Number(params.get('size'));
    return {
      statusFilter: mMode === 'history' && VALID_STATUS_FILTERS.has(st) ? st : defaults.statusFilter,
      search: q,
      sortKey: VALID_SORT_KEYS.has(sk as SortKey) ? (sk as SortKey) : defaults.sortKey,
      sortDir: sd === 'asc' || sd === 'desc' ? sd : defaults.sortDir,
      page: Number.isFinite(pg) && pg >= 1 ? Math.floor(pg) : 1,
      pageSize: VALID_PAGE_SIZES.has(sz) ? sz : defaults.pageSize,
    };
  }

  function buildHashFromTableState(mMode: 'queue' | 'history', st: HashTableState): string {
    const params = new URLSearchParams();
    if (mMode === 'history' && st.statusFilter !== 'moved') {
      params.set('status', st.statusFilter);
    }
    if (st.search.trim()) {
      params.set('q', st.search);
    }
    if (st.sortKey !== 'updated' || st.sortDir !== 'desc') {
      params.set('sort', st.sortKey);
      params.set('dir', st.sortDir);
    }
    if (st.page > 1) {
      params.set('page', String(st.page));
    }
    if (st.pageSize !== 25) {
      params.set('size', String(st.pageSize));
    }
    const qs = params.toString();
    return qs ? `#${mMode}?${qs}` : `#${mMode}`;
  }

  interface ReasonWarning {
    label: string;
    cls: string;
  }

  function classifyReasonWarning(reason: string | undefined): ReasonWarning | null {
    const low = (reason || '').toLowerCase();
    if (!low) return null;
    if (
      low.includes('duplicate item detected') ||
      low.includes('duplicate folder') ||
      low.includes('already exists')
    ) {
      return {
        label: m.queue_warn_duplicate(),
        cls: 'border-warn-ink/20 bg-warn-soft text-warn-ink',
      };
    }
    if (low.includes('missing token:')) {
      return {
        label: m.queue_warn_missing_token(),
        cls: 'border-warn-ink/20 bg-warn-soft text-warn-ink',
      };
    }
    if (
      low.includes('adult keyword') ||
      low.includes('adult=true') ||
      low.includes('adult content')
    ) {
      return {
        label: m.queue_warn_adult(),
        cls: 'border-warn-ink/20 bg-warn-soft text-warn-ink',
      };
    }
    return null;
  }

  let loadedMode = $state<'queue' | 'history' | null>(null);
  let statusFilter = $state('moved');
  let search = $state('');
  let sortKey = $state<SortKey>('updated');
  let sortDir = $state<SortDir>('desc');
  let currentPage = $state(1);
  let pageSize = $state(25);
  let pickedCategory: Record<string, string> = $state({});
  let busyIds: Record<string, boolean> = $state({});
  let selectedIds: Record<string, boolean> = $state({});
  let lastClickedIdx: number | null = $state(null);
  let selectAllEl: HTMLInputElement | undefined = $state();
  let bulkCategory = $state('');
  let bulkBusy = $state(false);
  let confirmBulkDelete = $state(false);
  let confirmBulkUndo = $state(false);
  let confirmBulkRestoreName = $state(false);
  let confirmBulkReclassify = $state(false);
  let confirmSingleDelete = $state<TrackedItem | null>(null);
  let confirmDeleteFromDisk = $state<TrackedItem | null>(null);
  let confirmReclassifyItem = $state<TrackedItem | null>(null);
  let confirmRestoreNameItem = $state<TrackedItem | null>(null);
  let openActionMenuId = $state<string | null>(null);
  let openActionMenuAnchor = $state<HTMLElement | undefined>(undefined);

  const openActionMenuItem = $derived(
    openActionMenuId ? items.find((it) => it.id === openActionMenuId) ?? null : null
  );

  interface DuplicateIdInfo {
    count: number;
    others: string[];
    query: string;
  }

  const duplicateIdByItemId = $derived.by(() => {
    const tmdbMap = new Map<number, TrackedItem[]>();
    const imdbMap = new Map<string, TrackedItem[]>();
    for (const it of items) {
      if (it.status !== 'moved') continue;
      if (it.tmdb_id) {
        const arr = tmdbMap.get(it.tmdb_id) ?? [];
        arr.push(it);
        tmdbMap.set(it.tmdb_id, arr);
      }
      const imdb = (it.imdb_id || '').trim().toLowerCase();
      if (imdb) {
        const arr = imdbMap.get(imdb) ?? [];
        arr.push(it);
        imdbMap.set(imdb, arr);
      }
    }
    const out = new Map<string, DuplicateIdInfo>();
    for (const it of items) {
      if (it.status !== 'moved') continue;
      const peers = new Map<string, TrackedItem>();
      let query = '';
      if (it.tmdb_id) {
        const grp = tmdbMap.get(it.tmdb_id);
        if (grp && grp.length > 1) {
          for (const p of grp) peers.set(p.id, p);
          query = String(it.tmdb_id);
        }
      }
      const imdb = (it.imdb_id || '').trim().toLowerCase();
      if (imdb) {
        const grp = imdbMap.get(imdb);
        if (grp && grp.length > 1) {
          for (const p of grp) peers.set(p.id, p);
          if (!query) query = it.imdb_id || imdb;
        }
      }
      if (peers.size > 1) {
        const others = Array.from(peers.values())
          .filter((p) => p.id !== it.id)
          .map((p) => p.name);
        out.set(it.id, { count: peers.size, others, query });
      }
    }
    return out;
  });

  function currentFolderBasename(it: TrackedItem): string {
    const raw = (it.dst_path || '').replace(/\\/g, '/').replace(/\/+$/, '');
    if (!raw) return it.name;
    const idx = raw.lastIndexOf('/');
    return idx >= 0 ? raw.slice(idx + 1) : raw;
  }

  interface PlexmatchEntry {
    rel_path: string;
    dir_group: string;
    auto_hint: string;
    manual_hint: string;
    effective_hint: string;
    source: 'auto' | 'manual' | 'unmapped' | 'ignored';
    ignored: boolean;
    is_sample?: boolean;
    plex_ignored_dir?: string;
    bridge_rel_path?: string;
    bridged?: boolean;
  }
  interface PlexmatchModalData {
    item_id: string;
    target_dir: string;
    plexmatch_path: string;
    plexmatch_exists: boolean;
    plexignore_exists: boolean;
    title: string;
    tmdb_id: number | null;
    imdb_id: string;
    include_episodes: boolean;
    custom_lines: string[];
    ignored_files: string[];
    plexignore_custom_lines: string[];
    plexignore_preview: string;
    entries: PlexmatchEntry[];
    preview: string;
  }

  let plexmatchModalItem = $state<TrackedItem | null>(null);
  let plexmatchData = $state<PlexmatchModalData | null>(null);
  let plexmatchDraft = $state<Record<string, string>>({});
  let plexmatchIgnored = $state<Record<string, boolean>>({});
  let plexmatchIncludeEpisodes = $state(true);
  let plexmatchLoading = $state(false);
  let plexmatchSaving = $state(false);
  let plexmatchBatchFolder = $state('__all__');
  let plexmatchBatchStart = $state('');
  let plexmatchShowPreview = $state(true);
  let plexmatchTreeView = $state(false);
  let plexmatchCollapsedDirs = $state<Record<string, boolean>>({});
  let plexignoreShowPreview = $state(false);
  let confirmDiscardPlexmatch = $state(false);

  const plexmatchIsDirty = $derived.by(() => {
    if (!plexmatchData) return false;
    if (plexmatchIncludeEpisodes !== Boolean(plexmatchData.include_episodes)) return true;
    for (const e of plexmatchData.entries) {
      const curIgn = Boolean(plexmatchIgnored[e.rel_path]);
      if (curIgn !== Boolean(e.ignored)) return true;
      if (curIgn) continue;
      const cur = (plexmatchDraft[e.rel_path] ?? '').trim().toUpperCase();
      const orig = (e.effective_hint ?? '').trim().toUpperCase();
      if (cur !== orig) return true;
    }
    return false;
  });

  function requestClosePlexmatchModal() {
    if (plexmatchSaving) return;
    if (plexmatchIsDirty) {
      confirmDiscardPlexmatch = true;
    } else {
      plexmatchModalItem = null;
    }
  }

  const livePlexmatchPreview = $derived.by(() => {
    if (!plexmatchData) return '';
    const lines: string[] = [`title: ${plexmatchData.title}`];
    if (plexmatchData.tmdb_id) lines.push(`tmdbid: ${plexmatchData.tmdb_id}`);
    if (plexmatchData.imdb_id) lines.push(`imdbid: ${plexmatchData.imdb_id}`);

    if (plexmatchIncludeEpisodes) {
      const epLines: string[] = [];
      for (const e of plexmatchData.entries) {
        if (plexmatchIgnored[e.rel_path]) continue;
        const val = (plexmatchDraft[e.rel_path] ?? '').trim().toUpperCase();
        if (val) epLines.push(`ep: ${val}: ${e.bridge_rel_path || e.rel_path}`);
      }
      if (epLines.length > 0) {
        lines.push('');
        lines.push('# --- movarr:episodes:start ---');
        lines.push('# Managed by Movarr — do not edit inside this block.');
        lines.push('# Edit episode mappings in Movarr WebUI (History -> .plexmatch).');
        lines.push(...epLines);
        lines.push('# --- movarr:episodes:end ---');
        lines.push('# Add custom rules below this line to override Movarr entries.');
      }
    }

    const custom = plexmatchData.custom_lines ?? [];
    if (custom.length > 0) {
      lines.push('');
      lines.push(...custom);
    }
    return lines.join('\n') + '\n';
  });

  const livePlexignorePreview = $derived.by(() => {
    if (!plexmatchData) return '';
    const ignFiles = plexmatchData.entries
      .filter((e) => Boolean(plexmatchIgnored[e.rel_path]))
      .map((e) => e.rel_path);
    const custom = plexmatchData.plexignore_custom_lines ?? [];
    if (ignFiles.length === 0 && custom.length === 0) return '';
    const lines: string[] = [];
    if (ignFiles.length > 0) {
      lines.push('# --- movarr:ignore:start ---');
      lines.push('# Managed by Movarr — do not edit inside this block.');
      lines.push('# Edit ignored files in Movarr WebUI (History -> .plexmatch).');
      lines.push(...ignFiles);
      lines.push('# --- movarr:ignore:end ---');
    }
    if (custom.length > 0) {
      if (lines.length > 0) lines.push('');
      lines.push(...custom);
    }
    return lines.join('\n') + '\n';
  });

  function canonicalPlexmatchSlot(raw: string): string {
    const up = raw.trim().toUpperCase();
    const mSp = /^SP(\d{1,3})$/.exec(up);
    if (mSp) return `S00E${String(Number(mSp[1])).padStart(2, '0')}`;
    const mSe = /^S(\d{1,2})E(\d{1,3})(?:-E?(\d{1,3}))?$/.exec(up);
    if (mSe) {
      const base = `S${String(Number(mSe[1])).padStart(2, '0')}E${String(Number(mSe[2])).padStart(2, '0')}`;
      return mSe[3] ? `${base}-E${String(Number(mSe[3])).padStart(2, '0')}` : base;
    }
    return up;
  }

  const plexmatchDuplicateSlots = $derived.by(() => {
    if (!plexmatchData || !plexmatchIncludeEpisodes) return [] as string[];
    const counts = new Map<string, number>();
    for (const e of plexmatchData.entries) {
      if (plexmatchIgnored[e.rel_path]) continue;
      const val = (plexmatchDraft[e.rel_path] ?? '').trim();
      if (!val) continue;
      const slot = canonicalPlexmatchSlot(val);
      counts.set(slot, (counts.get(slot) ?? 0) + 1);
    }
    return Array.from(counts.entries())
      .filter(([, cnt]) => cnt > 1)
      .map(([slot]) => slot);
  });

  const plexmatchRows = $derived.by(() => {
    const entries = plexmatchData?.entries ?? [];
    return plexmatchTreeView ? treeRows(entries, plexmatchCollapsedDirs) : listRows(entries);
  });

  const plexmatchDirGroups = $derived.by(() => {
    const groups = new Set<string>();
    for (const e of plexmatchData?.entries ?? []) {
      groups.add(e.dir_group || '');
    }
    return Array.from(groups).sort((a, b) => a.localeCompare(b));
  });

  async function openPlexmatchModal(it: TrackedItem) {
    plexmatchModalItem = it;
    plexmatchData = null;
    plexmatchDraft = {};
    plexmatchIgnored = {};
    plexmatchLoading = true;
    plexmatchShowPreview = false;
    plexignoreShowPreview = false;
    plexmatchBatchFolder = '__all__';
    plexmatchCollapsedDirs = {};
    plexmatchBatchStart = '';
    try {
      const res = await fetch(`/api/items/${encodeURIComponent(it.id)}/plexmatch`);
      const data = await res.json();
      if (!res.ok || !data.ok) {
        ontoast(m.plexmatch_load_failed({ detail: data.detail || String(res.status) }));
        plexmatchModalItem = null;
        return;
      }
      plexmatchData = data as PlexmatchModalData;
      plexmatchIncludeEpisodes = Boolean(plexmatchData.include_episodes ?? true);
      const draft: Record<string, string> = {};
      const ign: Record<string, boolean> = {};
      for (const e of plexmatchData.entries) {
        draft[e.rel_path] = e.effective_hint;
        if (e.ignored) ign[e.rel_path] = true;
      }
      plexmatchDraft = draft;
      plexmatchIgnored = ign;
    } catch (err) {
      ontoast(m.plexmatch_load_failed({ detail: String(err) }));
      plexmatchModalItem = null;
    } finally {
      plexmatchLoading = false;
    }
  }

  function applyPlexmatchBatchFill() {
    if (!plexmatchData) return;
    const raw = plexmatchBatchStart.trim().toUpperCase();
    const mSp = /^SP(\d{1,3})$/.exec(raw);
    const mSe = /^S(\d{1,2})E(\d{1,3})$/.exec(raw);
    if (!mSp && !mSe) {
      ontoast(m.plexmatch_invalid_start());
      return;
    }
    let counter = mSp ? Number(mSp[1]) : Number(mSe![2]);
    const season = mSe ? Number(mSe[1]) : 0;
    const next = { ...plexmatchDraft };
    for (const e of plexmatchData.entries) {
      if (plexmatchIgnored[e.rel_path]) continue;
      if (plexmatchBatchFolder !== '__all__' && e.dir_group !== plexmatchBatchFolder) continue;
      next[e.rel_path] = mSp
        ? `SP${String(counter).padStart(2, '0')}`
        : `S${String(season).padStart(2, '0')}E${String(counter).padStart(2, '0')}`;
      counter += 1;
    }
    plexmatchDraft = next;
  }

  const plexmatchBatchTargets = $derived.by(() => {
    if (!plexmatchData) return [] as PlexmatchEntry[];
    return plexmatchData.entries.filter(
      (e) => plexmatchBatchFolder === '__all__' || e.dir_group === plexmatchBatchFolder,
    );
  });

  const plexmatchBatchFolderOptions = $derived.by<SelectOption[]>(() => {
    if (!plexmatchData) return [];
    return [
      { value: '__all__', label: `All (${plexmatchData.entries.length})` },
      ...plexmatchDirGroups.map((grp) => ({
        value: grp,
        label: grp || m.plexmatch_root_folder(),
      })),
    ];
  });

  const plexmatchBatchAllIgnored = $derived.by(() => {
    const targets = plexmatchBatchTargets;
    return targets.length > 0 && targets.every((e) => Boolean(plexmatchIgnored[e.rel_path]));
  });

  function togglePlexmatchBatchIgnore() {
    const targets = plexmatchBatchTargets;
    if (targets.length === 0) return;
    const shouldIgnore = !plexmatchBatchAllIgnored;
    const next = { ...plexmatchIgnored };
    for (const e of targets) {
      if (shouldIgnore) {
        next[e.rel_path] = true;
      } else {
        delete next[e.rel_path];
      }
    }
    plexmatchIgnored = next;
  }

  function resetPlexmatchToAuto() {
    if (!plexmatchData) return;
    const next: Record<string, string> = {};
    for (const e of plexmatchData.entries) {
      next[e.rel_path] = e.auto_hint;
    }
    plexmatchDraft = next;
    plexmatchIgnored = {};
  }

  async function savePlexmatchModal() {
    if (!plexmatchModalItem || !plexmatchData) return;
    plexmatchSaving = true;
    try {
      // Only persist explicit overrides that differ from auto_hint (including explicit empty clears)
      const overrides: Record<string, string> = {};
      const ignoredFiles: string[] = [];
      for (const e of plexmatchData.entries) {
        if (plexmatchIgnored[e.rel_path]) {
          ignoredFiles.push(e.rel_path);
          continue;
        }
        const val = (plexmatchDraft[e.rel_path] ?? '').trim();
        if (val !== e.auto_hint) {
          overrides[e.rel_path] = val;
        }
      }
      const res = await fetch(`/api/items/${encodeURIComponent(plexmatchModalItem.id)}/plexmatch`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          episodes: overrides,
          ignored_files: ignoredFiles,
          include_episodes: plexmatchIncludeEpisodes,
          write_file: true,
        }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        ontoast(m.plexmatch_save_failed({ detail: data.detail || String(res.status) }));
        return;
      }
      plexmatchData = {
        ...plexmatchData,
        plexmatch_exists: true,
        plexignore_exists: Boolean(data.plexignore_exists ?? plexmatchData.plexignore_exists),
        include_episodes: Boolean(data.include_episodes ?? plexmatchIncludeEpisodes),
        custom_lines: data.custom_lines ?? plexmatchData.custom_lines,
        ignored_files: data.ignored_files ?? ignoredFiles,
        plexignore_custom_lines: data.plexignore_custom_lines ?? plexmatchData.plexignore_custom_lines,
        plexignore_preview: data.plexignore_preview ?? plexmatchData.plexignore_preview,
        entries: data.entries ?? plexmatchData.entries,
        preview: data.preview ?? plexmatchData.preview,
      };
      plexmatchIncludeEpisodes = plexmatchData.include_episodes;
      const refreshed: Record<string, string> = {};
      const refreshedIgn: Record<string, boolean> = {};
      for (const e of plexmatchData.entries) {
        refreshed[e.rel_path] = e.effective_hint;
        if (e.ignored) refreshedIgn[e.rel_path] = true;
      }
      plexmatchDraft = refreshed;
      plexmatchIgnored = refreshedIgn;
      ontoast(data.plex_refreshed ? m.plexmatch_saved_refreshed() : m.plexmatch_saved());
      onrefresh();
    } catch (err) {
      ontoast(m.plexmatch_save_failed({ detail: String(err) }));
    } finally {
      plexmatchSaving = false;
    }
  }
  let confirmUndoItem = $state<TrackedItem | null>(null);
  let lastPointerShift = false;

  // Hydrate view state from URL hash whenever mode mounts or switches between queue and history
  $effect(() => {
    const targetMode = mode;
    if (loadedMode !== targetMode) {
      const restored = parseTableStateFromHash(targetMode);
      statusFilter = restored.statusFilter;
      search = restored.search;
      sortKey = restored.sortKey;
      sortDir = restored.sortDir;
      currentPage = restored.page;
      pageSize = restored.pageSize;
      selectedIds = {};
      lastClickedIdx = null;
      loadedMode = targetMode;
    }
  });

  // Sync view state (filter, search, sort, pager) to URL hash without using localStorage
  $effect(() => {
    if (loadedMode !== mode) return;
    const nextHash = buildHashFromTableState(mode, {
      statusFilter,
      search,
      sortKey,
      sortDir,
      page: currentPage,
      pageSize,
    });
    if (window.location.hash !== nextHash) {
      history.replaceState(null, '', nextHash);
    }
  });

  // Match the exact order of statCards: moved, ignored, skipped, all (+ existing_skipped, incomplete_meta)
  const historyStatusOptions: SelectOption[] = [
    { value: 'moved', label: m.stat_moved() },
    { value: 'ignored', label: m.stat_ignored() },
    { value: 'skipped', label: m.stat_skipped() },
    { value: 'all', label: m.stat_all_history() },
    { value: 'existing_skipped', label: m.history_filter_existing() },
    { value: 'incomplete_meta', label: m.history_filter_incomplete_meta() },
    { value: 'unmatched_meta', label: m.history_filter_unmatched_meta() },
    { value: 'duplicate_id', label: m.history_filter_duplicate_id() },
  ];

  const pageSizeOptions: SelectOption[] = [
    { value: '25', label: m.pager_per_page({ count: 25 }) },
    { value: '50', label: m.pager_per_page({ count: 50 }) },
    { value: '100', label: m.pager_per_page({ count: 100 }) },
    { value: '200', label: m.pager_per_page({ count: 200 }) },
  ];

  const categoryOptions = $derived<SelectOption[]>(
    categories.map((c) => ({ value: c.id, label: c.name }))
  );

  const historyTotal = $derived(
    items.filter((it) => it.status !== 'pending').length
  );

  const statCards = $derived([
    { key: 'moved', label: m.stat_moved(), num: counts.moved || 0 },
    { key: 'ignored', label: m.stat_ignored(), num: counts.ignored || 0 },
    { key: 'skipped', label: m.stat_skipped(), num: counts.skipped || 0 },
    { key: 'all', label: m.stat_all_history(), num: historyTotal },
  ]);

  const filteredItems = $derived.by(() => {
    const q = parseSearchQuery(search);
    return items.filter((it) => {
      if (mode === 'queue') {
        if (it.status !== 'pending') return false;
      } else {
        if (it.status === 'pending') return false;
        if (statusFilter === 'incomplete_meta') {
          if (!it.incomplete_meta) return false;
        } else if (statusFilter === 'unmatched_meta') {
          if (!it.unmatched_meta) return false;
        } else if (statusFilter === 'duplicate_id') {
          if (!duplicateIdByItemId.has(it.id)) return false;
        } else if (statusFilter !== 'all' && it.status !== statusFilter) {
          return false;
        }
      }
      return matchesSearchQuery(it, q);
    });
  });

  const sortedItems = $derived.by(() => {
    const dir = sortDir === 'asc' ? 1 : -1;
    const list = [...filteredItems];
    list.sort((a, b) => {
      let cmp = 0;
      if (sortKey === 'name') {
        cmp = (a.name || '').localeCompare(b.name || '', undefined, { numeric: true, sensitivity: 'base' });
      } else if (sortKey === 'destination') {
        const da = a.category || a.suggested || '';
        const db = b.category || b.suggested || '';
        cmp = da.localeCompare(db, undefined, { numeric: true, sensitivity: 'base' });
      } else if (sortKey === 'status') {
        cmp = (a.status || '').localeCompare(b.status || '', undefined, { sensitivity: 'base' });
      } else {
        cmp = Number(a.updated_at || 0) - Number(b.updated_at || 0);
      }
      if (cmp !== 0) return cmp * dir;
      return (a.name || '').localeCompare(b.name || '', undefined, { numeric: true, sensitivity: 'base' });
    });
    return list;
  });

  const totalPages = $derived(Math.max(1, Math.ceil(sortedItems.length / pageSize)));
  const safePage = $derived(Math.min(Math.max(1, currentPage), totalPages));
  const pagedItems = $derived.by(() => {
    const start = (safePage - 1) * pageSize;
    return sortedItems.slice(start, start + pageSize);
  });

  const pageRangeStart = $derived(sortedItems.length === 0 ? 0 : (safePage - 1) * pageSize + 1);
  const pageRangeEnd = $derived(Math.min(safePage * pageSize, sortedItems.length));

  const visiblePageNumbers = $derived.by<Array<number | 'ellipsis'>>(() => {
    const total = totalPages;
    const cur = safePage;
    if (total <= 7) {
      return Array.from({ length: total }, (_, i) => i + 1);
    }
    const out: Array<number | 'ellipsis'> = [1];
    if (cur > 3) out.push('ellipsis');
    const start = Math.max(2, cur - 1);
    const end = Math.min(total - 1, cur + 1);
    for (let p = start; p <= end; p += 1) out.push(p);
    if (cur < total - 2) out.push('ellipsis');
    out.push(total);
    return out;
  });

  // Clamp currentPage when items are loaded and page exceeds totalPages (do not clobber while items is empty on initial mount)
  $effect(() => {
    if (items.length > 0 && currentPage > totalPages) {
      currentPage = totalPages;
    }
  });

  function toggleSort(key: SortKey) {
    if (sortKey === key) {
      sortDir = sortDir === 'asc' ? 'desc' : 'asc';
    } else {
      sortKey = key;
      sortDir = key === 'updated' ? 'desc' : 'asc';
    }
    currentPage = 1;
    lastClickedIdx = null;
  }

  function setStatusFilter(nextFilter: string) {
    if (statusFilter !== nextFilter) {
      statusFilter = nextFilter;
      currentPage = 1;
      lastClickedIdx = null;
    }
  }

  const selectedItems = $derived(
    sortedItems.filter((it) => Boolean(selectedIds[it.id]))
  );
  const selectedCount = $derived(selectedItems.length);
  const selectedOnPageCount = $derived(
    pagedItems.filter((it) => Boolean(selectedIds[it.id])).length
  );
  const allVisibleSelected = $derived(
    pagedItems.length > 0 && selectedOnPageCount === pagedItems.length
  );
  const someVisibleSelected = $derived(
    selectedOnPageCount > 0 && selectedOnPageCount < pagedItems.length
  );
  const classifiableSelected = $derived(
    selectedItems.filter((it) => it.can_classify)
  );
  const movedClassifiableSelected = $derived(
    classifiableSelected.filter((it) => it.status === 'moved')
  );
  const suggestedSelected = $derived(
    selectedItems.filter((it) => it.can_classify && Boolean(it.suggested_id))
  );
  const ignorableSelected = $derived(
    selectedItems.filter((it) => it.can_classify && it.status !== 'ignored' && it.status !== 'moved')
  );
  const undoableSelected = $derived(
    selectedItems.filter((it) => it.can_classify && it.status === 'moved')
  );

  const restorableSelected = $derived(
    selectedItems.filter((it) => Boolean(it.can_restore_original_name))
  );

  // Prune hidden selections whenever the filtered list changes
  $effect(() => {
    const visibleSet = new Set(sortedItems.map((it) => it.id));
    let changed = false;
    const next: Record<string, boolean> = {};
    for (const [id, checked] of Object.entries(selectedIds)) {
      if (checked && visibleSet.has(id)) {
        next[id] = true;
      } else if (checked) {
        changed = true;
      }
    }
    if (changed) {
      selectedIds = next;
      lastClickedIdx = null;
    }
  });

  // Keep header select-all checkbox indeterminate state in sync
  $effect(() => {
    if (selectAllEl) {
      selectAllEl.indeterminate = someVisibleSelected;
    }
  });

  function toggleSelectAll() {
    const next = { ...selectedIds };
    if (allVisibleSelected) {
      for (const it of pagedItems) delete next[it.id];
    } else {
      for (const it of pagedItems) next[it.id] = true;
    }
    selectedIds = next;
    lastClickedIdx = null;
  }

  function toggleSelectRow(it: TrackedItem, idx: number, shiftKey: boolean) {
    const nextVal = !selectedIds[it.id];
    const next = { ...selectedIds };
    if (shiftKey && lastClickedIdx !== null && lastClickedIdx !== idx) {
      const start = Math.min(lastClickedIdx, idx);
      const end = Math.max(lastClickedIdx, idx);
      for (let i = start; i <= end; i += 1) {
        const row = pagedItems[i];
        if (row) {
          if (nextVal) next[row.id] = true;
          else delete next[row.id];
        }
      }
    } else {
      if (nextVal) next[it.id] = true;
      else delete next[it.id];
    }
    selectedIds = next;
    lastClickedIdx = idx;
  }

  function clearSelection() {
    selectedIds = {};
    lastClickedIdx = null;
  }

  async function runBulkAction(action: 'move' | 'move_suggested' | 'reclassify' | 'undo' | 'ignore' | 'restore_original_name' | 'delete_records') {
    let targetItems: TrackedItem[] = [];
    if (action === 'move' || action === 'reclassify') targetItems = classifiableSelected;
    else if (action === 'move_suggested') targetItems = suggestedSelected;
    else if (action === 'undo') targetItems = undoableSelected;
    else if (action === 'ignore') targetItems = ignorableSelected;
    else if (action === 'restore_original_name') targetItems = restorableSelected;
    else targetItems = selectedItems;

    if (targetItems.length === 0) return;
    if (action === 'move' && !bulkCategory) return;

    bulkBusy = true;
    confirmBulkDelete = false;
    confirmBulkUndo = false;
    confirmBulkReclassify = false;
    confirmBulkRestoreName = false;
    try {
      const res = await fetch('/api/items/bulk-action', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          item_ids: targetItems.map((it) => it.id),
          action,
          category_id: action === 'move' ? bulkCategory : '',
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        ontoast(m.queue_toast_bulk_failed({ detail: String(data.detail || data.error || res.status) }));
        return;
      }
      const succeeded = Number(data.succeeded || 0);
      const failed = Number(data.failed || 0);
      const failedIds: Record<string, boolean> = {};
      for (const r of data.results || []) {
        if (!r.ok && r.id) failedIds[r.id] = true;
      }
      selectedIds = failedIds;
      lastClickedIdx = null;

      const verb =
        action === 'delete_records'
          ? m.queue_verb_removed()
          : action === 'ignore'
            ? m.queue_verb_ignored()
            : action === 'reclassify'
              ? m.queue_verb_reclassified()
              : action === 'undo'
                ? m.queue_verb_undone()
                : action === 'restore_original_name'
                  ? m.queue_verb_name_restored()
                  : m.queue_verb_moved();
      if (failed > 0) {
        ontoast(m.queue_toast_bulk_partial({ verb, count: succeeded, failed }));
      } else {
        ontoast(m.queue_toast_bulk_ok({ verb, count: succeeded }));
      }
      await onrefresh();
    } catch (err) {
      ontoast(m.queue_toast_bulk_error({ error: String(err) }));
    } finally {
      bulkBusy = false;
    }
  }

  function getSelectedCat(it: TrackedItem): string {
    if (pickedCategory[it.id]) return pickedCategory[it.id];
    if (it.status !== 'moved' && it.suggested_id) return it.suggested_id;
    return '';
  }

  function formatTime(ts: number): string {
    return ts ? new Date(ts * 1000).toLocaleString() : '-';
  }

  function statusBadge(status: string): [string, string] {
    switch (status) {
      case 'moved': return ['bg-success-soft text-success-ink', m.status_moved()];
      case 'pending': return ['bg-warn-soft text-warn-ink', m.status_pending()];
      case 'ignored': return ['bg-surface-muted text-ink-muted', m.status_ignored()];
      case 'skipped': return ['bg-surface-muted text-ink-muted', m.status_skipped()];
      case 'existing_skipped': return ['bg-surface-muted text-ink-muted', m.status_existing()];
      default: return ['bg-accent-soft text-accent', status];
    }
  }

  async function runAction(
    it: TrackedItem,
    action: 'move' | 'ignore' | 'reorganize' | 'reclassify' | 'undo' | 'restore_original_name'
  ) {
    busyIds[it.id] = true;
    try {
      const res = await fetch(`/api/items/${encodeURIComponent(it.id)}/action`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action,
          category_id:
            action === 'move'
              ? getSelectedCat(it)
              : action === 'reorganize'
                ? (it.reorganize_category_id || '')
                : '',
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        ontoast(data.detail || m.queue_toast_done());
        await onrefresh();
      } else {
        ontoast(m.queue_toast_action_failed({ detail: String(data.error || data.detail || res.status) }));
      }
    } catch (err) {
      ontoast(m.queue_toast_action_error({ error: String(err) }));
    } finally {
      busyIds[it.id] = false;
    }
  }

  async function removeSingleRecord(it: TrackedItem, deleteFiles = false) {
    busyIds[it.id] = true;
    try {
      const url = `/api/items/${encodeURIComponent(it.id)}${deleteFiles ? '?delete_files=true' : ''}`;
      const res = await fetch(url, { method: 'DELETE' });
      const data = await res.json();
      if (res.ok && data.ok) {
        const next = { ...selectedIds };
        delete next[it.id];
        selectedIds = next;
        ontoast(data.detail || m.queue_toast_record_removed());
        await onrefresh();
      } else {
        ontoast(m.queue_toast_remove_failed({ detail: String(data.detail || data.error || res.status) }));
      }
    } catch (err) {
      ontoast(m.queue_toast_remove_error({ error: String(err) }));
    } finally {
      busyIds[it.id] = false;
    }
  }
</script>

{#if mode === 'queue'}
  <DownloadsPanel
    {ontoast}
    pendingNames={items.filter((it) => it.status === 'pending').map((it) => it.name)}
  />
{/if}

{#if mode === 'queue' && !existingBannerDismissed && (counts.existing_skipped || 0) > 0}
  <div class="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-accent/30 bg-accent-soft px-4 py-3 text-xs text-ink">
    <p class="min-w-0 flex-1 leading-relaxed">
      {m.queue_existing_banner({ count: counts.existing_skipped || 0 })}
    </p>
    <div class="flex shrink-0 items-center gap-2">
      {#if onopenjobs}
        <button
          type="button"
          onclick={onopenjobs}
          class="h-[34px] rounded-lg bg-accent px-3.5 text-xs font-semibold text-accent-fg transition-colors hover:bg-accent-hover"
        >
          {m.btn_open_jobs()}
        </button>
      {/if}
      {#if ondismissexistingbanner}
        <button
          type="button"
          onclick={ondismissexistingbanner}
          aria-label={m.queue_dismiss_notice()}
          data-tooltip={m.queue_dismiss_notice()}
          class="inline-flex h-[34px] w-[34px] items-center justify-center rounded-lg text-base text-ink-muted transition-colors hover:bg-surface-hover hover:text-ink"
        >
          ×
        </button>
      {/if}
    </div>
  </div>
{/if}

{#if mode === 'history'}
  <div class="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
    {#each statCards as card (card.key)}
      <button
        type="button"
        onclick={() => setStatusFilter(card.key)}
        class={`rounded-xl border p-4 text-left transition-colors ${
          statusFilter === card.key
            ? 'border-accent bg-accent-soft'
            : 'border-line-subtle bg-surface hover:border-line'
        }`}
      >
        <div class="text-2xl font-bold text-ink">{card.num}</div>
        <div class="mt-0.5 text-xs text-ink-muted">{card.label}</div>
      </button>
    {/each}
  </div>
{/if}

<div class="rounded-xl border border-line-subtle bg-surface p-5">
  <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
    <div>
      <h2 class="text-base font-semibold text-accent">
        {mode === 'queue' ? m.queue_title() : m.history_title()}
      </h2>
      <p class="mt-0.5 text-xs text-ink-muted">
        {mode === 'queue'
          ? m.queue_subtitle()
          : m.history_subtitle()}
      </p>
    </div>
    <div class="ml-auto flex flex-wrap items-center justify-end gap-2">
      {#if mode === 'history'}
        <div class="w-48">
          <SearchableSelect
            options={historyStatusOptions}
            value={statusFilter}
            searchable={false}
            onchange={(v) => setStatusFilter(v)}
          />
        </div>
      {/if}
      <input
        type="text"
        value={search}
        oninput={(e) => {
          search = (e.currentTarget as HTMLInputElement).value;
          currentPage = 1;
          lastClickedIdx = null;
        }}
        placeholder={m.queue_search_placeholder()}
        class="field-input w-56"
      />
    </div>
  </div>

  {#if selectedCount > 0}
    <div class="mb-3 flex flex-wrap items-center justify-between gap-2.5 rounded-lg border border-accent/30 bg-accent-soft px-3.5 py-2.5">
      <div class="flex items-center gap-2">
        <span class="rounded-full bg-accent px-2.5 py-0.5 text-xs font-semibold text-accent-fg">
          {m.bulk_selected({ count: selectedCount })}
        </span>
        <button
          type="button"
          disabled={bulkBusy}
          onclick={clearSelection}
          class="text-xs font-medium text-ink-secondary hover:text-ink hover:underline disabled:opacity-50"
        >
          {m.bulk_clear()}
        </button>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        {#if classifiableSelected.length > 0 && categoryOptions.length > 0}
          <div class="w-44">
            <SearchableSelect
              options={categoryOptions}
              bind:value={bulkCategory}
              placeholder={m.bulk_category_placeholder()}
              searchable={false}
              compact={true}
            />
          </div>
          <button
            type="button"
            disabled={bulkBusy || !bulkCategory}
            onclick={() => runBulkAction('move')}
            data-tooltip={m.queue_tip_bulk_move()}
            class="h-[34px] rounded-lg bg-accent px-3.5 text-xs font-semibold text-accent-fg transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-40"
          >
            {bulkBusy ? m.bulk_processing() : m.action_move()}
          </button>
        {/if}

        {#if mode === 'queue' && suggestedSelected.length > 0}
          <button
            type="button"
            disabled={bulkBusy}
            onclick={() => runBulkAction('move_suggested')}
            data-tooltip={m.queue_tip_bulk_suggested()}
            class="h-[34px] rounded-lg bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:opacity-50"
          >
            {m.bulk_move_suggested({ count: suggestedSelected.length })}
          </button>
        {/if}

        {#if classifiableSelected.length > 0}
          <button
            type="button"
            disabled={bulkBusy}
            onclick={() => {
              if (movedClassifiableSelected.length > 0) {
                confirmBulkReclassify = true;
              } else {
                void runBulkAction('reclassify');
              }
            }}
            data-tooltip={m.queue_tip_bulk_reclassify()}
            class="h-[34px] rounded-lg bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:opacity-50"
          >
            {m.action_reclassify()}
          </button>
        {/if}

        {#if undoableSelected.length > 0}
          <button
            type="button"
            disabled={bulkBusy}
            onclick={() => { confirmBulkUndo = true; }}
            data-tooltip={m.queue_tip_bulk_undo()}
            class="h-[34px] rounded-lg bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:opacity-50"
          >
            {m.action_undo()}
          </button>
        {/if}

        {#if restorableSelected.length > 0}
          <button
            type="button"
            disabled={bulkBusy}
            onclick={() => { confirmBulkRestoreName = true; }}
            data-tooltip={m.queue_tip_bulk_restore_name()}
            class="h-[34px] rounded-lg bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:opacity-50"
          >
            {m.action_restore_original_name()}
          </button>
        {/if}

        {#if ignorableSelected.length > 0}
          <button
            type="button"
            disabled={bulkBusy}
            onclick={() => runBulkAction('ignore')}
            data-tooltip={m.queue_tip_bulk_ignore()}
            class="h-[34px] rounded-lg bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:opacity-50"
          >
            {m.action_ignore()}
          </button>
        {/if}

        <button
          type="button"
          disabled={bulkBusy}
          onclick={() => { confirmBulkDelete = true; }}
          data-tooltip={m.queue_tip_bulk_remove()}
          class="h-[34px] rounded-lg bg-danger px-3.5 text-xs font-semibold text-white transition-colors hover:bg-danger-hover disabled:opacity-50"
        >
          {m.action_remove_record()}
        </button>
      </div>
    </div>
  {/if}

  <div class="overflow-x-auto">
    <table class="w-full border-collapse text-sm">
      <thead>
        <tr class="border-b border-line-subtle text-left text-xs uppercase tracking-wider text-ink-muted">
          <th class="w-10 px-3 py-2.5">
            <input
              type="checkbox"
              bind:this={selectAllEl}
              checked={allVisibleSelected}
              disabled={pagedItems.length === 0 || bulkBusy}
              onchange={toggleSelectAll}
              aria-label={m.queue_select_all_page()}
              class="cursor-pointer accent-accent"
            />
          </th>
          <th class="whitespace-nowrap px-3 py-2.5">
            <button
              type="button"
              onclick={() => toggleSort('name')}
              class="inline-flex items-center gap-1 uppercase tracking-wider transition-colors hover:text-ink"
            >
              <span>{m.queue_col_item()}</span>
              {#if sortKey === 'name'}
                {#if sortDir === 'asc'}<ArrowUp class="h-3.5 w-3.5 shrink-0 text-accent" />{:else}<ArrowDown class="h-3.5 w-3.5 shrink-0 text-accent" />{/if}
              {:else}
                <ArrowUpDown class="h-3 w-3 shrink-0 opacity-40" />
              {/if}
            </button>
          </th>
          <th class="whitespace-nowrap px-3 py-2.5">
            <button
              type="button"
              onclick={() => toggleSort('destination')}
              class="inline-flex items-center gap-1 uppercase tracking-wider transition-colors hover:text-ink"
            >
              <span>{mode === 'queue' ? m.queue_col_suggestion() : m.queue_col_destination()}</span>
              {#if sortKey === 'destination'}
                {#if sortDir === 'asc'}<ArrowUp class="h-3.5 w-3.5 shrink-0 text-accent" />{:else}<ArrowDown class="h-3.5 w-3.5 shrink-0 text-accent" />{/if}
              {:else}
                <ArrowUpDown class="h-3 w-3 shrink-0 opacity-40" />
              {/if}
            </button>
          </th>
          <th class="whitespace-nowrap px-3 py-2.5">
            <button
              type="button"
              onclick={() => toggleSort('status')}
              class="inline-flex items-center gap-1 uppercase tracking-wider transition-colors hover:text-ink"
            >
              <span>{m.queue_col_status()}</span>
              {#if sortKey === 'status'}
                {#if sortDir === 'asc'}<ArrowUp class="h-3.5 w-3.5 shrink-0 text-accent" />{:else}<ArrowDown class="h-3.5 w-3.5 shrink-0 text-accent" />{/if}
              {:else}
                <ArrowUpDown class="h-3 w-3 shrink-0 opacity-40" />
              {/if}
            </button>
          </th>
          <th class="whitespace-nowrap px-3 py-2.5">{m.queue_col_action()}</th>
          <th class="whitespace-nowrap px-3 py-2.5">
            <button
              type="button"
              onclick={() => toggleSort('updated')}
              class="inline-flex items-center gap-1 uppercase tracking-wider transition-colors hover:text-ink"
            >
              <span>{m.queue_col_updated()}</span>
              {#if sortKey === 'updated'}
                {#if sortDir === 'asc'}<ArrowUp class="h-3.5 w-3.5 shrink-0 text-accent" />{:else}<ArrowDown class="h-3.5 w-3.5 shrink-0 text-accent" />{/if}
              {:else}
                <ArrowUpDown class="h-3 w-3 shrink-0 opacity-40" />
              {/if}
            </button>
          </th>
        </tr>
      </thead>
      <tbody class="divide-y divide-line-subtle">
        {#if sortedItems.length === 0}
          <tr>
            <td colspan="6" class="py-10 text-center text-sm text-ink-muted">
              {mode === 'queue' ? m.queue_empty() : m.history_empty()}
            </td>
          </tr>
        {:else}
          {#each pagedItems as it, idx (it.id)}
            {@const [badgeCls, badgeLbl] = statusBadge(it.status)}
            {@const dest =
              it.category ||
              (it.suggested
                ? mode === 'queue'
                  ? it.suggested
                  : m.queue_suggested_prefix({ name: it.suggested })
                : '-')}
            {@const isSelected = Boolean(selectedIds[it.id])}
            {@const warnInfo = it.status !== 'moved' ? classifyReasonWarning(it.reason) : null}
            {@const metaSummary = [
              it.matched_title ? m.queue_matched_prefix({ title: it.matched_title }) : '',
              it.tmdb_id ? `TMDB #${it.tmdb_id}` : '',
              it.imdb_id ? `IMDb ${it.imdb_id}` : '',
              !warnInfo && it.reason && it.status !== 'moved' ? it.reason : '',
            ]
              .filter(Boolean)
              .join(' · ')}
            <tr class={isSelected ? 'bg-accent-soft/50 hover:bg-accent-soft/75' : 'hover:bg-surface-muted'}>
              <td class="px-3 py-3 align-top">
                <input
                  type="checkbox"
                  checked={isSelected}
                  disabled={bulkBusy}
                  onpointerdown={(e) => { lastPointerShift = e.shiftKey; }}
                  onchange={() => {
                    const shift = lastPointerShift;
                    lastPointerShift = false;
                    toggleSelectRow(it, idx, shift);
                  }}
                  aria-label={m.queue_select_item({ name: it.name })}
                  class="mt-0.5 cursor-pointer accent-accent"
                />
              </td>
              <td class="min-w-[180px] px-3 py-3 align-top">
                <div class="font-medium text-ink break-words">{it.name}</div>
                {#if metaSummary}
                  <div class="mt-1 text-xs text-ink-muted">{metaSummary}</div>
                {/if}
                {#if warnInfo && it.reason}
                  <div class={`mt-1.5 inline-flex max-w-full flex-wrap items-baseline gap-x-1.5 gap-y-0.5 rounded-md border px-2 py-1 text-xs ${warnInfo.cls}`}>
                    <span class="shrink-0 font-semibold">{warnInfo.label}</span>
                    <span class="break-words opacity-90">{it.reason}</span>
                  </div>
                {/if}
              </td>
              <td class="px-3 py-3 align-top">
                <Chip variant="code" shape="tag" class="whitespace-nowrap">{dest}</Chip>
              </td>
              <td class="whitespace-nowrap px-3 py-3 align-top">
                <div class="flex flex-col items-start gap-1">
                  <span class={`inline-block whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ${badgeCls}`}>
                    {badgeLbl}
                  </span>
                  {#if it.incomplete_meta}
                    <Chip variant="warn" size="sm" class="whitespace-nowrap">{m.badge_incomplete_meta()}</Chip>
                  {/if}
                  {#if it.unmatched_meta}
                    <Chip variant="neutral" size="sm" class="whitespace-nowrap">{m.badge_unmatched_meta()}</Chip>
                  {/if}
                  {#if it.split_with?.length}
                    <span
                      class="cursor-help"
                      data-tooltip={m.badge_split_pack_tip({ others: it.split_with.slice(0, 3).join(', ') + (it.split_with.length > 3 ? ` (+${it.split_with.length - 3})` : '') })}
                    >
                      <Chip variant="neutral" size="sm" class="whitespace-nowrap">{m.badge_split_pack()}</Chip>
                    </span>
                  {/if}
                  {#if it.has_custom_plexmatch}
                    <Chip variant="accent" size="sm" class="whitespace-nowrap">{m.badge_custom_plexmatch()}</Chip>
                  {/if}
                  {#if duplicateIdByItemId.has(it.id)}
                    {@const dup = duplicateIdByItemId.get(it.id)!}
                    <button
                      type="button"
                      onclick={() => {
                        search = dup.query;
                        currentPage = 1;
                      }}
                      data-tooltip={m.badge_duplicate_id_tip({ others: dup.others.slice(0, 3).join(', ') + (dup.others.length > 3 ? ` (+${dup.others.length - 3})` : '') })}
                      class="cursor-pointer transition-opacity hover:opacity-80"
                    >
                      <Chip variant="warn" size="sm" class="whitespace-nowrap">{m.badge_duplicate_id({ count: dup.count })}</Chip>
                    </button>
                  {/if}
                </div>
              </td>
              <td class="px-3 py-3 align-top">
                <div class="flex flex-nowrap items-center gap-1.5">
                  {#if categoryOptions.length > 0}
                    <div class="inline-flex shrink-0 items-center gap-1.5">
                      <div class="w-36">
                        <SearchableSelect
                          options={categoryOptions}
                          value={getSelectedCat(it)}
                          placeholder={m.placeholder_category()}
                          searchable={false}
                          compact={true}
                          disabled={!it.can_classify || busyIds[it.id]}
                          onchange={(val) => { pickedCategory[it.id] = val; }}
                        />
                      </div>
                      <Button
                        variant="primary"
                        size="xs"
                        disabled={!it.can_classify || busyIds[it.id] || !getSelectedCat(it)}
                        onclick={() => runAction(it, 'move')}
                        title={it.status === 'moved'
                          ? m.queue_tip_relocate()
                          : m.queue_tip_move()}
                      >
                        {busyIds[it.id] ? '...' : m.action_move()}
                      </Button>
                    </div>
                  {/if}
                  <button
                    type="button"
                    disabled={busyIds[it.id]}
                    onclick={(e) => {
                      if (openActionMenuId === it.id) {
                        openActionMenuId = null;
                      } else {
                        openActionMenuAnchor = e.currentTarget as HTMLElement;
                        openActionMenuId = it.id;
                      }
                    }}
                    data-tooltip={m.action_more_tip()}
                    aria-label={m.action_more_tip()}
                    class="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-md text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <MoreVertical class="h-4 w-4" />
                  </button>
                </div>
              </td>
              <td class="whitespace-nowrap px-3 py-3 align-top text-xs text-ink-muted">
                {formatTime(it.updated_at)}
              </td>
            </tr>
          {/each}
        {/if}
      </tbody>
    </table>
  </div>

  {#if sortedItems.length > 0}
    <div class="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-line-subtle pt-3.5 text-xs text-ink-muted">
      <div class="flex flex-wrap items-center gap-3">
        <span>{m.pager_showing({ start: pageRangeStart, end: pageRangeEnd, total: sortedItems.length })}</span>
        <div class="w-32">
          <SearchableSelect
            options={pageSizeOptions}
            value={String(pageSize)}
            searchable={false}
            compact={true}
            onchange={(v) => {
              const n = Number(v);
              if (VALID_PAGE_SIZES.has(n)) {
                pageSize = n;
                currentPage = 1;
                lastClickedIdx = null;
              }
            }}
          />
        </div>
      </div>

      {#if totalPages > 1}
        <div class="flex items-center gap-1">
          <Button
            variant="secondary"
            size="xs"
            disabled={safePage <= 1}
            onclick={() => { currentPage = Math.max(1, safePage - 1); lastClickedIdx = null; }}
            title={m.pager_prev_title()}
          >
            <ChevronLeft class="h-3.5 w-3.5" />
            <span>{m.pager_prev()}</span>
          </Button>
          {#each visiblePageNumbers as entry, pIdx (`${entry}-${pIdx}`)}
            {#if entry === 'ellipsis'}
              <span class="px-1.5 text-ink-muted">…</span>
            {:else}
              <button
                type="button"
                onclick={() => { currentPage = entry; lastClickedIdx = null; }}
                class={`min-w-[28px] rounded-md px-2 py-1 text-xs font-semibold transition-colors ${
                  entry === safePage
                    ? 'bg-accent text-accent-fg'
                    : 'text-ink-secondary hover:bg-surface-hover hover:text-ink'
                }`}
              >
                {entry}
              </button>
            {/if}
          {/each}
          <Button
            variant="secondary"
            size="xs"
            disabled={safePage >= totalPages}
            onclick={() => { currentPage = Math.min(totalPages, safePage + 1); lastClickedIdx = null; }}
            title={m.pager_next_title()}
          >
            <span>{m.pager_next()}</span>
            <ChevronRight class="h-3.5 w-3.5" />
          </Button>
        </div>
      {/if}
    </div>
  {/if}
</div>

<Modal
  open={confirmUndoItem !== null}
  title={m.queue_undo_title()}
  maxWidth="max-w-sm"
  onclose={() => {
    if (confirmUndoItem && !busyIds[confirmUndoItem.id]) confirmUndoItem = null;
  }}
>
  {#if confirmUndoItem}
    <p class="text-xs leading-relaxed text-ink-secondary break-words">
      {m.queue_undo_desc({ name: confirmUndoItem.name })}
    </p>
    {#if confirmUndoItem.split_with?.length}
      <p class="mt-3 text-xs leading-relaxed text-ink-secondary">{m.queue_undo_split_desc()}</p>
      <ul class="mt-1 list-disc pl-4 text-xs leading-relaxed text-ink-secondary break-words">
        {#each confirmUndoItem.split_with as member}
          <li>{member}</li>
        {/each}
      </ul>
    {/if}
  {/if}
  {#snippet actions()}
    <Button
      variant="secondary"
      disabled={Boolean(confirmUndoItem && busyIds[confirmUndoItem.id])}
      onclick={() => { confirmUndoItem = null; }}
    >
      {m.btn_cancel()}
    </Button>
    <Button
      variant="primary"
      disabled={Boolean(confirmUndoItem && busyIds[confirmUndoItem.id])}
      onclick={async () => {
        if (!confirmUndoItem) return;
        const target = confirmUndoItem;
        confirmUndoItem = null;
        await runAction(target, 'undo');
      }}
    >
      {m.action_undo()}
    </Button>
  {/snippet}
</Modal>

<Modal
  open={confirmSingleDelete !== null}
  title={m.action_remove_record()}
  maxWidth="max-w-sm"
  onclose={() => {
    if (confirmSingleDelete && !busyIds[confirmSingleDelete.id]) confirmSingleDelete = null;
  }}
>
  {#if confirmSingleDelete}
    <p class="text-xs leading-relaxed text-ink-secondary break-words">
      {m.queue_single_delete_desc({ name: confirmSingleDelete.name })}
    </p>
  {/if}
  {#snippet actions()}
    <Button
      variant="secondary"
      disabled={Boolean(confirmSingleDelete && busyIds[confirmSingleDelete.id])}
      onclick={() => { confirmSingleDelete = null; }}
    >
      {m.btn_cancel()}
    </Button>
    <Button
      variant="danger"
      disabled={Boolean(confirmSingleDelete && busyIds[confirmSingleDelete.id])}
      onclick={async () => {
        if (!confirmSingleDelete) return;
        const target = confirmSingleDelete;
        confirmSingleDelete = null;
        await removeSingleRecord(target);
      }}
    >
      {m.action_remove_record()}
    </Button>
  {/snippet}
</Modal>

<Modal
  open={confirmBulkDelete}
  title={m.bulk_delete_title({ count: selectedCount })}
  onclose={() => { if (!bulkBusy) confirmBulkDelete = false; }}
>
  <p>{m.bulk_delete_desc()}</p>
  {#snippet actions()}
    <Button variant="secondary" disabled={bulkBusy} onclick={() => { confirmBulkDelete = false; }}>
      {m.btn_cancel()}
    </Button>
    <Button variant="danger" disabled={bulkBusy} onclick={() => runBulkAction('delete_records')}>
      {bulkBusy ? m.bulk_processing() : m.action_remove_record()}
    </Button>
  {/snippet}
</Modal>

<DropdownMenu
  open={openActionMenuItem !== null}
  anchor={openActionMenuAnchor}
  minWidth={195}
  estimatedHeight={300}
  onclose={() => { openActionMenuId = null; }}
>
  {#if openActionMenuItem}
    {@const it = openActionMenuItem}
    {@const canReorg = Boolean(it.can_classify && it.needs_reorganize)}
    {@const canReclass = Boolean(it.can_classify)}
    {@const canPlexmatch = Boolean(it.status === 'moved' && it.can_edit_plexmatch)}
    {@const canRestore = Boolean(it.can_restore_original_name)}
    {@const canUndo = Boolean(it.can_classify && it.status === 'moved')}
    {@const canIgnore = Boolean(it.can_classify && it.status !== 'ignored' && it.status !== 'moved')}
    {@const canDeleteDisk = Boolean(it.can_delete_from_disk)}
    <div class="py-1 text-xs">
      <button
        type="button"
        disabled={!canReorg || busyIds[it.id]}
        onclick={() => { const target = it; openActionMenuId = null; void runAction(target, 'reorganize'); }}
        data-tooltip={m.queue_tip_reorganize()}
        class="flex w-full items-center px-3 py-1.5 text-left text-ink transition-colors hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
      >
        {m.action_reorganize()}
      </button>
      <button
        type="button"
        disabled={!canReclass || busyIds[it.id]}
        onclick={() => {
          const target = it;
          openActionMenuId = null;
          if (target.status === 'moved') {
            confirmReclassifyItem = target;
          } else {
            void runAction(target, 'reclassify');
          }
        }}
        data-tooltip={m.queue_tip_reclassify()}
        class="flex w-full items-center px-3 py-1.5 text-left text-ink transition-colors hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
      >
        {m.action_reclassify()}
      </button>
      <button
        type="button"
        disabled={!canPlexmatch || busyIds[it.id]}
        onclick={() => { const target = it; openActionMenuId = null; void openPlexmatchModal(target); }}
        data-tooltip={m.plexmatch_btn_tip()}
        class="flex w-full items-center px-3 py-1.5 text-left text-ink transition-colors hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
      >
        {m.plexmatch_btn()}
      </button>
      <button
        type="button"
        disabled={!canRestore || busyIds[it.id]}
        onclick={() => { const target = it; openActionMenuId = null; confirmRestoreNameItem = target; }}
        data-tooltip={m.queue_tip_restore_original_name()}
        class="flex w-full items-center px-3 py-1.5 text-left text-ink transition-colors hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
      >
        {m.action_restore_original_name()}
      </button>
      <button
        type="button"
        disabled={!canUndo || busyIds[it.id]}
        onclick={() => { const target = it; openActionMenuId = null; confirmUndoItem = target; }}
        data-tooltip={m.queue_tip_undo()}
        class="flex w-full items-center px-3 py-1.5 text-left text-ink transition-colors hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
      >
        {m.action_undo()}
      </button>
      <button
        type="button"
        disabled={!canIgnore || busyIds[it.id]}
        onclick={() => { const target = it; openActionMenuId = null; void runAction(target, 'ignore'); }}
        data-tooltip={m.queue_tip_ignore()}
        class="flex w-full items-center px-3 py-1.5 text-left text-ink transition-colors hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
      >
        {m.action_ignore()}
      </button>
      <div class="my-1 border-t border-line-subtle"></div>
      <button
        type="button"
        disabled={busyIds[it.id]}
        onclick={() => { const target = it; openActionMenuId = null; confirmSingleDelete = target; }}
        data-tooltip={m.queue_tip_remove_record()}
        class="flex w-full items-center px-3 py-1.5 text-left text-danger-ink transition-colors hover:bg-danger-soft disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
      >
        {m.action_remove_from_list()}
      </button>
      <button
        type="button"
        disabled={!canDeleteDisk || busyIds[it.id]}
        onclick={() => { const target = it; openActionMenuId = null; confirmDeleteFromDisk = target; }}
        data-tooltip={m.queue_tip_remove_from_disk()}
        class="flex w-full items-center px-3 py-1.5 text-left text-danger-ink transition-colors hover:bg-danger-soft disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
      >
        {m.action_remove_from_disk()}
      </button>
    </div>
  {/if}
</DropdownMenu>

<Modal
  open={confirmDeleteFromDisk !== null}
  title={m.queue_delete_disk_title()}
  maxWidth="max-w-sm"
  onclose={() => {
    if (confirmDeleteFromDisk && !busyIds[confirmDeleteFromDisk.id]) confirmDeleteFromDisk = null;
  }}
>
  {#if confirmDeleteFromDisk}
    <div class="space-y-2 text-xs leading-relaxed text-ink-secondary">
      <p class="break-words">{m.queue_delete_disk_desc({ name: confirmDeleteFromDisk.name })}</p>
      {#if confirmDeleteFromDisk.dst_path}
        <div class="break-all rounded-md border border-danger-ink/20 bg-danger-soft/50 px-2.5 py-1.5 font-mono text-[11px] text-danger-ink">
          {confirmDeleteFromDisk.dst_path}
        </div>
      {/if}
    </div>
  {/if}
  {#snippet actions()}
    <Button
      variant="secondary"
      disabled={Boolean(confirmDeleteFromDisk && busyIds[confirmDeleteFromDisk.id])}
      onclick={() => { confirmDeleteFromDisk = null; }}
    >
      {m.btn_cancel()}
    </Button>
    <Button
      variant="danger"
      disabled={Boolean(confirmDeleteFromDisk && busyIds[confirmDeleteFromDisk.id])}
      onclick={async () => {
        if (!confirmDeleteFromDisk) return;
        const target = confirmDeleteFromDisk;
        confirmDeleteFromDisk = null;
        await removeSingleRecord(target, true);
      }}
    >
      {m.action_remove_from_disk()}
    </Button>
  {/snippet}
</Modal>

<Modal
  open={confirmReclassifyItem !== null}
  title={m.queue_reclassify_confirm_title()}
  maxWidth="max-w-sm"
  onclose={() => {
    if (confirmReclassifyItem && !busyIds[confirmReclassifyItem.id]) confirmReclassifyItem = null;
  }}
>
  {#if confirmReclassifyItem}
    <p class="text-xs leading-relaxed text-ink-secondary break-words">
      {m.queue_reclassify_confirm_desc({ name: confirmReclassifyItem.name })}
    </p>
  {/if}
  {#snippet actions()}
    <Button
      variant="secondary"
      disabled={Boolean(confirmReclassifyItem && busyIds[confirmReclassifyItem.id])}
      onclick={() => { confirmReclassifyItem = null; }}
    >
      {m.btn_cancel()}
    </Button>
    <Button
      variant="primary"
      disabled={Boolean(confirmReclassifyItem && busyIds[confirmReclassifyItem.id])}
      onclick={async () => {
        if (!confirmReclassifyItem) return;
        const target = confirmReclassifyItem;
        confirmReclassifyItem = null;
        await runAction(target, 'reclassify');
      }}
    >
      {m.action_reclassify()}
    </Button>
  {/snippet}
</Modal>

<Modal
  open={confirmBulkReclassify}
  title={m.bulk_reclassify_title({ count: classifiableSelected.length })}
  onclose={() => { if (!bulkBusy) confirmBulkReclassify = false; }}
>
  <p>{m.bulk_reclassify_desc({ movedCount: movedClassifiableSelected.length })}</p>
  {#snippet actions()}
    <Button variant="secondary" disabled={bulkBusy} onclick={() => { confirmBulkReclassify = false; }}>
      {m.btn_cancel()}
    </Button>
    <Button variant="primary" disabled={bulkBusy} onclick={() => runBulkAction('reclassify')}>
      {bulkBusy ? m.bulk_processing() : m.action_reclassify()}
    </Button>
  {/snippet}
</Modal>

<Modal
  open={confirmRestoreNameItem !== null}
  title={m.queue_restore_name_title()}
  maxWidth="max-w-sm"
  onclose={() => {
    if (confirmRestoreNameItem && !busyIds[confirmRestoreNameItem.id]) confirmRestoreNameItem = null;
  }}
>
  {#if confirmRestoreNameItem}
    <p class="text-xs leading-relaxed text-ink-secondary break-words">
      {m.queue_restore_name_desc({
        current: currentFolderBasename(confirmRestoreNameItem),
        original: confirmRestoreNameItem.original_name || confirmRestoreNameItem.name,
      })}
    </p>
  {/if}
  {#snippet actions()}
    <Button
      variant="secondary"
      disabled={Boolean(confirmRestoreNameItem && busyIds[confirmRestoreNameItem.id])}
      onclick={() => { confirmRestoreNameItem = null; }}
    >
      {m.btn_cancel()}
    </Button>
    <Button
      variant="primary"
      disabled={Boolean(confirmRestoreNameItem && busyIds[confirmRestoreNameItem.id])}
      onclick={async () => {
        if (!confirmRestoreNameItem) return;
        const target = confirmRestoreNameItem;
        confirmRestoreNameItem = null;
        await runAction(target, 'restore_original_name');
      }}
    >
      {m.action_restore_original_name()}
    </Button>
  {/snippet}
</Modal>

<Modal
  open={confirmBulkUndo}
  title={m.bulk_undo_title({ count: undoableSelected.length })}
  onclose={() => { if (!bulkBusy) confirmBulkUndo = false; }}
>
  <p>{m.bulk_undo_desc()}</p>
  {#snippet actions()}
    <Button variant="secondary" disabled={bulkBusy} onclick={() => { confirmBulkUndo = false; }}>
      {m.btn_cancel()}
    </Button>
    <Button variant="primary" disabled={bulkBusy} onclick={() => runBulkAction('undo')}>
      {bulkBusy ? m.bulk_processing() : m.action_undo()}
    </Button>
  {/snippet}
</Modal>

<Modal
  open={confirmBulkRestoreName}
  title={m.bulk_restore_name_title({ count: restorableSelected.length })}
  onclose={() => { if (!bulkBusy) confirmBulkRestoreName = false; }}
>
  <p>{m.bulk_restore_name_desc()}</p>
  {#if restorableSelected.length < selectedCount}
    <p class="mt-2 text-xs text-ink-muted">
      {m.bulk_restore_name_skipped({ count: selectedCount - restorableSelected.length })}
    </p>
  {/if}
  {#snippet actions()}
    <Button variant="secondary" disabled={bulkBusy} onclick={() => { confirmBulkRestoreName = false; }}>
      {m.btn_cancel()}
    </Button>
    <Button variant="primary" disabled={bulkBusy} onclick={() => runBulkAction('restore_original_name')}>
      {bulkBusy ? m.bulk_processing() : m.action_restore_original_name()}
    </Button>
  {/snippet}
</Modal>

<Modal
  open={plexmatchModalItem !== null}
  title={m.plexmatch_modal_title()}
  maxWidth="max-w-3xl"
  onclose={requestClosePlexmatchModal}
>
  {#if plexmatchLoading}
    <p class="py-6 text-center text-xs text-ink-muted">{m.plexmatch_loading()}</p>
  {:else if plexmatchData}
    <div class="space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line-subtle bg-surface-subtle px-3 py-2 text-xs">
        <div class="min-w-0">
          <div class="font-semibold text-ink">
            {plexmatchData.title}
            {#if plexmatchData.tmdb_id}
              <span class="ml-1.5 font-mono text-[11px] font-normal text-ink-muted">tmdb:{plexmatchData.tmdb_id}</span>
            {/if}
            {#if plexmatchData.imdb_id}
              <span class="ml-1.5 font-mono text-[11px] font-normal text-ink-muted">{plexmatchData.imdb_id}</span>
            {/if}
          </div>
          <div class="truncate font-mono text-[11px] text-ink-muted">{plexmatchData.plexmatch_path}</div>
        </div>
      </div>

      <label class="flex cursor-pointer items-start gap-2.5 rounded-lg border border-line-subtle bg-surface px-3 py-2 text-xs">
        <input
          type="checkbox"
          bind:checked={plexmatchIncludeEpisodes}
          class="mt-0.5 cursor-pointer accent-accent"
        />
        <div>
          <span class="block font-semibold text-ink">{m.plexmatch_include_episodes_title()}</span>
          <span class="block text-[11px] text-ink-muted">{m.plexmatch_include_episodes_desc()}</span>
        </div>
      </label>

      {#if plexmatchIncludeEpisodes}
      {#if plexmatchData.entries.length === 0}
        <p class="py-4 text-center text-xs text-ink-muted">{m.plexmatch_empty()}</p>
      {:else}
        <div class="flex flex-wrap items-end gap-2 rounded-lg border border-line-subtle bg-surface px-3 py-2 text-xs">
          <div class="flex w-44 flex-col gap-1 text-[11px] text-ink-muted">
            <span>{m.plexmatch_batch_folder()}</span>
            <SearchableSelect
              options={plexmatchBatchFolderOptions}
              bind:value={plexmatchBatchFolder}
              compact={true}
            />
          </div>
          <label class="flex flex-col gap-1 text-[11px] text-ink-muted">
            <span>{m.plexmatch_batch_start()}</span>
            <input
              type="text"
              bind:value={plexmatchBatchStart}
              placeholder="e.g. SP01"
              class="field-input h-7 w-24 py-0 font-mono text-xs"
            />
          </label>
          <Button variant="secondary" size="xs" onclick={applyPlexmatchBatchFill}>
            {m.plexmatch_batch_fill()}
          </Button>
          <Button variant="secondary" size="xs" onclick={togglePlexmatchBatchIgnore}>
            {plexmatchBatchAllIgnored ? m.plexmatch_batch_unignore() : m.plexmatch_batch_ignore()}
          </Button>
          <div class="ml-auto">
            <Button variant="secondary" size="xs" onclick={resetPlexmatchToAuto}>
              {m.plexmatch_reset_auto()}
            </Button>
          </div>
        </div>

        <div class="rounded-lg border border-line-subtle bg-surface-subtle/60 px-3 py-2 text-[11px] text-ink-muted">
          <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span>{m.plexmatch_fmt_regular()}: <code class="rounded bg-surface px-1 py-0.5 font-mono text-ink">S01E01</code></span>
            <span>{m.plexmatch_fmt_multi()}: <code class="rounded bg-surface px-1 py-0.5 font-mono text-ink">S01E01-E02</code></span>
            <span class="inline-flex items-center gap-1">
              <span>{m.plexmatch_fmt_special()}: <code class="rounded bg-surface px-1 py-0.5 font-mono text-ink">S00E01</code> / <code class="rounded bg-surface px-1 py-0.5 font-mono text-ink">SP01</code></span>
              <span
                data-tooltip={m.plexmatch_fmt_sp_note()}
                aria-label={m.plexmatch_fmt_sp_note()}
                class="inline-flex cursor-help items-center text-ink-muted transition-colors hover:text-accent"
              >
                <CircleHelp class="h-3.5 w-3.5" />
              </span>
            </span>
          </div>
        </div>

        {#if plexmatchDuplicateSlots.length > 0}
          <div class="rounded-lg border border-warn-ink/20 bg-warn-soft px-3 py-2 text-xs font-medium text-warn-ink">
            ⚠️ {m.plexmatch_dup_warning({ slots: plexmatchDuplicateSlots.join(', ') })}
          </div>
        {/if}

        {@const plexIgnoredMappedDirs = Array.from(
          new Set(
            plexmatchData.entries
              .filter((e) => e.plex_ignored_dir && !plexmatchIgnored[e.rel_path] && (plexmatchDraft[e.rel_path] ?? '').trim())
              .map((e) => `${e.plex_ignored_dir}/`)
          )
        )}
        {#if plexIgnoredMappedDirs.length > 0}
          <div class="rounded-lg border border-warn-ink/20 bg-warn-soft px-3 py-2 text-xs font-medium text-warn-ink">
            ⚠️ {m.plexmatch_plex_ignored_banner({ dirs: plexIgnoredMappedDirs.join(', ') })}
          </div>
        {/if}

        <div class="max-h-72 overflow-y-auto rounded-lg border border-line-subtle">
          <table class="w-full text-left text-xs">
            <thead class="sticky top-0 bg-surface-subtle text-[11px] text-ink-muted">
              <tr>
                <th class="px-2.5 py-1.5 font-semibold">
                  <div class="flex items-center gap-2">
                    <span>{m.plexmatch_col_file()}</span>
                    <button
                      type="button"
                      aria-pressed={plexmatchTreeView}
                      onclick={() => { plexmatchTreeView = !plexmatchTreeView; }}
                      class="rounded border border-line px-1.5 py-0.5 text-[10.5px] font-semibold text-ink-secondary transition-colors hover:bg-surface-hover hover:text-ink"
                    >
                      {plexmatchTreeView ? m.plexmatch_view_list() : m.plexmatch_view_tree()}
                    </button>
                  </div>
                </th>
                <th class="w-20 px-2 py-1.5 font-semibold">{m.plexmatch_col_source()}</th>
                <th class="w-32 px-2.5 py-1.5 font-semibold">{m.plexmatch_col_code()}</th>
                <th class="w-16 px-2 py-1.5 text-center font-semibold" title={m.plexmatch_col_ignore_tip()}>{m.plexmatch_col_ignore()}</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-line-subtle">
              {#each plexmatchRows as row (row.key)}
                {#if row.kind === 'dir'}
                <tr class="bg-surface-subtle/60">
                  <td colspan="4" class="px-2.5 py-1" style:padding-left={`${0.625 + row.depth}rem`}>
                    <button
                      type="button"
                      aria-expanded={!plexmatchCollapsedDirs[row.path]}
                      onclick={() => {
                        plexmatchCollapsedDirs = { ...plexmatchCollapsedDirs, [row.path]: !plexmatchCollapsedDirs[row.path] };
                      }}
                      class="flex w-full items-start gap-1.5 text-left font-mono text-[11px] font-semibold text-ink-secondary hover:text-ink"
                    >
                      <span class="shrink-0">{plexmatchCollapsedDirs[row.path] ? '▸' : '▾'}</span>
                      <span class="break-all">{row.name}/</span>
                      <span class="shrink-0 font-normal text-ink-muted">({row.count})</span>
                    </button>
                  </td>
                </tr>
                {:else}
                {@const entry = row.entry}
                {@const isIgnored = Boolean(plexmatchIgnored[entry.rel_path])}
                {@const curVal = (plexmatchDraft[entry.rel_path] ?? '').trim()}
                {@const curSrc = isIgnored ? 'ignored' : (curVal !== entry.auto_hint ? (curVal ? 'manual' : 'unmapped') : (curVal ? 'auto' : 'unmapped'))}
                <tr class="hover:bg-surface-hover">
                  <td
                    class={`break-all px-2.5 py-1.5 font-mono text-[11px] ${isIgnored ? 'text-ink-muted line-through' : 'text-ink'}`}
                    style:padding-left={`${0.625 + row.depth}rem`}
                  >
                    <div>{row.name}</div>
                    {#if (entry.plex_ignored_dir && !isIgnored) || entry.bridged || entry.is_sample}
                      <div class="mt-0.5 flex flex-wrap items-center gap-1 font-sans">
                        {#if entry.bridged && !isIgnored}
                          <span data-tooltip={m.plexmatch_bridged_tip({ path: entry.bridge_rel_path || '_MovarrLinks/' })}>
                            <Chip variant="accent" shape="tag">
                              {m.plexmatch_bridged_badge()}
                            </Chip>
                          </span>
                        {:else if entry.plex_ignored_dir && !isIgnored}
                          <span data-tooltip={m.plexmatch_plex_ignored_dir_tip({ dir: entry.plex_ignored_dir })}>
                            <Chip variant="warn" shape="tag">
                              {m.plexmatch_plex_ignored_dir_badge({ dir: entry.plex_ignored_dir })}
                            </Chip>
                          </span>
                        {/if}
                        {#if entry.is_sample}
                          <Chip variant="neutral" shape="tag">{m.plexmatch_sample_badge()}</Chip>
                        {/if}
                      </div>
                    {/if}
                  </td>
                  <td class="px-2 py-1.5">
                    {#if curSrc === 'ignored'}
                      <Chip variant="neutral" shape="tag">{m.plexmatch_src_ignored()}</Chip>
                    {:else if curSrc === 'manual'}
                      <Chip variant="accent" shape="tag">{m.plexmatch_src_manual()}</Chip>
                    {:else if curSrc === 'auto'}
                      <Chip variant="success" shape="tag">{m.plexmatch_src_auto()}</Chip>
                    {:else}
                      <Chip variant="warn" shape="tag">{m.plexmatch_src_unmapped()}</Chip>
                    {/if}
                  </td>
                  <td class="px-2.5 py-1.5">
                    <input
                      type="text"
                      disabled={isIgnored}
                      value={plexmatchDraft[entry.rel_path] ?? ''}
                      oninput={(e) => {
                        plexmatchDraft = {
                          ...plexmatchDraft,
                          [entry.rel_path]: (e.currentTarget as HTMLInputElement).value,
                        };
                      }}
                      placeholder={m.plexmatch_code_empty_placeholder()}
                      class="field-input h-7 w-full py-0 font-mono text-xs disabled:opacity-45"
                    />
                  </td>
                  <td class="px-2 py-1.5 text-center">
                    <input
                      type="checkbox"
                      checked={isIgnored}
                      title={m.plexmatch_col_ignore_tip()}
                      onchange={(e) => {
                        const checked = (e.currentTarget as HTMLInputElement).checked;
                        const next = { ...plexmatchIgnored };
                        if (checked) {
                          next[entry.rel_path] = true;
                        } else {
                          delete next[entry.rel_path];
                        }
                        plexmatchIgnored = next;
                      }}
                      class="cursor-pointer accent-accent"
                    />
                  </td>
                </tr>
                {/if}
              {/each}
            </tbody>
          </table>
        </div>
      {/if}
      {/if}

      <div class="rounded-lg border border-line-subtle bg-surface-subtle">
        <button
          type="button"
          onclick={() => { plexmatchShowPreview = !plexmatchShowPreview; }}
          class="flex w-full items-center justify-between px-3 py-1.5 text-left text-xs font-medium text-ink-secondary hover:text-ink"
        >
          <span>{m.plexmatch_preview_toggle()}</span>
          <span>{plexmatchShowPreview ? '▲' : '▼'}</span>
        </button>
        {#if plexmatchShowPreview}
          <pre class="max-h-48 overflow-auto border-t border-line-subtle px-3 py-2 font-mono text-[11px] text-ink-secondary">{livePlexmatchPreview}</pre>
        {/if}
      </div>

      {#if livePlexignorePreview}
        <div class="rounded-lg border border-line-subtle bg-surface-subtle">
          <button
            type="button"
            onclick={() => { plexignoreShowPreview = !plexignoreShowPreview; }}
            class="flex w-full items-center justify-between px-3 py-1.5 text-left text-xs font-medium text-ink-secondary hover:text-ink"
          >
            <span>{m.plexmatch_ignore_preview_toggle()}</span>
            <span>{plexignoreShowPreview ? '▲' : '▼'}</span>
          </button>
          {#if plexignoreShowPreview}
            <pre class="max-h-40 overflow-auto border-t border-line-subtle px-3 py-2 font-mono text-[11px] text-ink-secondary">{livePlexignorePreview}</pre>
          {/if}
        </div>
        <p class="px-0.5 text-[11px] text-ink-muted">{m.plexmatch_ignore_dance_hint()}</p>
      {/if}
    </div>
  {/if}
  {#snippet actions()}
    <Button variant="secondary" disabled={plexmatchSaving} onclick={requestClosePlexmatchModal}>
      {m.plexmatch_close_btn()}
    </Button>
    <Button variant="primary" disabled={plexmatchLoading || plexmatchSaving || !plexmatchData} onclick={savePlexmatchModal}>
      {plexmatchSaving ? m.plexmatch_saving() : m.plexmatch_save_btn()}
    </Button>
  {/snippet}
</Modal>

<Modal
  open={confirmDiscardPlexmatch}
  title={m.plexmatch_discard_title()}
  onclose={() => { confirmDiscardPlexmatch = false; }}
>
  <p>{m.plexmatch_discard_desc()}</p>
  {#snippet actions()}
    <Button variant="secondary" onclick={() => { confirmDiscardPlexmatch = false; }}>
      {m.btn_stay()}
    </Button>
    <Button
      variant="danger"
      onclick={() => {
        confirmDiscardPlexmatch = false;
        plexmatchModalItem = null;
      }}
    >
      {m.plexmatch_discard_confirm()}
    </Button>
  {/snippet}
</Modal>
