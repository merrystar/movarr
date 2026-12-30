<script lang="ts">
  import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight, File, FolderOpen, MoreVertical } from 'lucide-svelte';
  import Button from '../components/Button.svelte';
  import Chip from '../components/Chip.svelte';
  import DownloadsPanel from '../components/DownloadsPanel.svelte';
  import DropdownMenu from '../components/DropdownMenu.svelte';
  import ItemFilesModal from '../components/ItemFilesModal.svelte';
  import Modal from '../components/Modal.svelte';
  import SearchableSelect from '../components/SearchableSelect.svelte';
  import { localizeApiMessage } from '../apiMessage';
  import { classifyReasonWarning, formatItemReason } from '../reasonFormat';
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

  let expandedReasonIds = $state<Record<string, boolean>>({});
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

  let filesModalItem = $state<TrackedItem | null>(null);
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
        ontoast(localizeApiMessage(data, m.queue_toast_done()));
        await onrefresh();
      } else {
        ontoast(m.queue_toast_action_failed({ detail: localizeApiMessage(data, String(res.status)) }));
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
        ontoast(deleteFiles ? m.queue_toast_removed_from_disk() : m.queue_toast_record_removed());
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
            {@const reasonInfo = formatItemReason(it)}
            {@const warnInfo = it.status !== 'moved' ? classifyReasonWarning(it) : null}
            {@const metaSummary = [
              it.matched_title ? m.queue_matched_prefix({ title: it.matched_title }) : '',
              it.tmdb_id ? `TMDB #${it.tmdb_id}` : '',
              it.imdb_id ? `IMDb ${it.imdb_id}` : '',
              !warnInfo && reasonInfo.summary && it.status !== 'moved' ? reasonInfo.summary : '',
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
                <div class="flex items-start gap-1.5">
                  <div class="min-w-0 flex-1 font-medium text-ink break-words">{it.name}</div>
                  {#if it.can_view_contents}
                    <button
                      type="button"
                      onclick={() => { filesModalItem = it; }}
                      data-tooltip={it.can_edit_plexmatch ? m.files_btn_tip_plexmatch() : m.files_btn_tip()}
                      aria-label={m.files_btn()}
                      class="mt-0.5 shrink-0 rounded p-0.5 text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink"
                    >
                      {#if it.is_dir === false}
                        <File class="h-3.5 w-3.5" />
                      {:else}
                        <FolderOpen class="h-3.5 w-3.5" />
                      {/if}
                    </button>
                  {/if}
                </div>
                {#if metaSummary}
                  <div class="mt-1 flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-xs text-ink-muted">
                    <span>{metaSummary}</span>
                    {#if !warnInfo && reasonInfo.detail && it.status !== 'moved'}
                      <button
                        type="button"
                        onclick={() => { expandedReasonIds = { ...expandedReasonIds, [it.id]: !expandedReasonIds[it.id] }; }}
                        class="text-[11px] font-medium text-accent hover:underline"
                      >
                        {expandedReasonIds[it.id] ? m.reason_details_hide() : m.reason_details_show()}
                      </button>
                    {/if}
                  </div>
                {/if}
                {#if warnInfo && reasonInfo.summary}
                  <div class={`mt-1.5 inline-flex max-w-full flex-wrap items-baseline gap-x-1.5 gap-y-0.5 rounded-md border px-2 py-1 text-xs ${warnInfo.cls}`}>
                    <span class="shrink-0 font-semibold">{warnInfo.label}</span>
                    <span class="break-words opacity-90">{reasonInfo.summary}</span>
                    {#if reasonInfo.detail}
                      <button
                        type="button"
                        onclick={() => { expandedReasonIds = { ...expandedReasonIds, [it.id]: !expandedReasonIds[it.id] }; }}
                        class="ml-1 shrink-0 text-[11px] font-semibold underline opacity-85 hover:opacity-100"
                      >
                        {expandedReasonIds[it.id] ? m.reason_details_hide() : m.reason_details_show()}
                      </button>
                    {/if}
                  </div>
                {/if}
                {#if reasonInfo.detail && expandedReasonIds[it.id] && it.status !== 'moved'}
                  <pre class="mt-1.5 max-h-40 overflow-auto whitespace-pre-wrap break-all rounded-md border border-line-subtle bg-surface-subtle p-2 font-mono text-[11px] text-ink-secondary">{reasonInfo.detail}</pre>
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
    {@const canViewFiles = Boolean(it.can_view_contents)}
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
        disabled={!canViewFiles || busyIds[it.id]}
        onclick={() => { const target = it; openActionMenuId = null; filesModalItem = target; }}
        data-tooltip={it.can_edit_plexmatch ? m.files_btn_tip_plexmatch() : m.files_btn_tip()}
        class="flex w-full items-center px-3 py-1.5 text-left text-ink transition-colors hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
      >
        {m.files_btn()}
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

<ItemFilesModal
  item={filesModalItem}
  onclose={() => { filesModalItem = null; }}
  {onrefresh}
  {ontoast}
/>
