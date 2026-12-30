<script lang="ts">
  import { CircleHelp } from 'lucide-svelte';
  import Button from './Button.svelte';
  import Chip from './Chip.svelte';
  import Modal from './Modal.svelte';
  import SearchableSelect from './SearchableSelect.svelte';
  import { localizeApiMessage } from '../apiMessage';
  import { listRows, treeRows } from '../fileTree';
  import * as m from '../../paraglide/messages';
  import type { SelectOption, TrackedItem } from '../types';

  interface ContentFileEntry {
    rel_path: string;
    size_bytes: number;
    kind: 'video' | 'subtitle' | 'other';
    dir_group: string;
  }

  interface PlexmatchEntry {
    rel_path: string;
    filename: string;
    dir_group: string;
    auto_hint: string;
    override_hint: string | null;
    effective_hint: string;
    source: 'auto' | 'manual' | 'unmapped' | 'ignored';
    ignored?: boolean;
    is_sample?: boolean;
    plex_ignored_dir?: string;
    bridge_rel_path?: string;
    bridged?: boolean;
  }

  interface PlexmatchData {
    item_id: string;
    target_dir: string;
    scope_prefix?: string;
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

  interface ItemContentsData {
    ok: boolean;
    item_id: string;
    name: string;
    status: string;
    is_dir: boolean;
    display_path: string;
    title: string;
    tmdb_id: number | null;
    imdb_id: string;
    total_files: number;
    video_count: number;
    total_bytes: number;
    files: ContentFileEntry[];
    can_edit_plexmatch: boolean;
    plexmatch: PlexmatchData | null;
  }

  interface Props {
    item: TrackedItem | null;
    onclose: () => void;
    onrefresh: () => Promise<void> | void;
    ontoast: (msg: string) => void;
  }

  let { item, onclose, onrefresh, ontoast }: Props = $props();

  let contentsData = $state<ItemContentsData | null>(null);
  let plexmatchData = $state<PlexmatchData | null>(null);
  let plexmatchDraft = $state<Record<string, string>>({});
  let plexmatchIgnored = $state<Record<string, boolean>>({});
  let plexmatchIncludeEpisodes = $state(true);
  let loading = $state(false);
  let saving = $state(false);
  let videosOnly = $state(true);
  let treeView = $state(false);
  let collapsedDirs = $state<Record<string, boolean>>({});
  let batchFolder = $state('__all__');
  let batchStart = $state('');
  let showPlexmatchPreview = $state(false);
  let showPlexignorePreview = $state(false);
  let confirmDiscard = $state(false);
  let loadedItemId = $state<string | null>(null);

  const canEditPlexmatch = $derived(Boolean(contentsData?.can_edit_plexmatch && plexmatchData));
  const isDirModal = $derived(contentsData ? contentsData.is_dir : item?.is_dir !== false);
  const showPlexmatchCols = $derived(canEditPlexmatch && plexmatchIncludeEpisodes);
  const scopePrefix = $derived(plexmatchData?.scope_prefix ?? '');

  function plexmatchKeyFor(fileRelPath: string): string {
    return scopePrefix ? `${scopePrefix}/${fileRelPath}` : fileRelPath;
  }

  const plexmatchEntryByKey = $derived.by(() => {
    const map = new Map<string, PlexmatchEntry>();
    for (const e of plexmatchData?.entries ?? []) {
      map.set(e.rel_path, e);
    }
    return map;
  });

  function formatBytes(bytes: number): string {
    if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let val = bytes;
    let idx = 0;
    while (val >= 1024 && idx < units.length - 1) {
      val /= 1024;
      idx += 1;
    }
    return `${val >= 10 || idx === 0 ? val.toFixed(0) : val.toFixed(1)} ${units[idx]}`;
  }

  const isDirty = $derived.by(() => {
    if (!canEditPlexmatch || !plexmatchData) return false;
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

  function requestClose() {
    if (saving) return;
    if (isDirty) {
      confirmDiscard = true;
    } else {
      onclose();
    }
  }

  const visibleFiles = $derived.by(() => {
    const all = contentsData?.files ?? [];
    if (!videosOnly) return all;
    return all.filter((f) => f.kind === 'video');
  });

  const displayRows = $derived.by(() => {
    return treeView ? treeRows(visibleFiles, collapsedDirs) : listRows(visibleFiles);
  });

  const batchDirGroups = $derived.by(() => {
    const groups = new Set<string>();
    for (const e of plexmatchData?.entries ?? []) {
      groups.add(e.dir_group || '');
    }
    return Array.from(groups).sort((a, b) => a.localeCompare(b));
  });

  const batchFolderOptions = $derived.by<SelectOption[]>(() => {
    if (!plexmatchData) return [];
    return [
      { value: '__all__', label: `All (${plexmatchData.entries.length})` },
      ...batchDirGroups.map((grp) => ({
        value: grp,
        label: grp || m.plexmatch_root_folder(),
      })),
    ];
  });

  const batchTargets = $derived.by(() => {
    if (!plexmatchData) return [] as PlexmatchEntry[];
    return plexmatchData.entries.filter(
      (e) => batchFolder === '__all__' || e.dir_group === batchFolder,
    );
  });

  const batchAllIgnored = $derived.by(() => {
    const targets = batchTargets;
    return targets.length > 0 && targets.every((e) => Boolean(plexmatchIgnored[e.rel_path]));
  });

  function canonicalSlot(raw: string): string {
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

  const duplicateSlots = $derived.by(() => {
    if (!canEditPlexmatch || !plexmatchData || !plexmatchIncludeEpisodes) return [] as string[];
    const counts = new Map<string, number>();
    for (const e of plexmatchData.entries) {
      if (plexmatchIgnored[e.rel_path]) continue;
      const val = (plexmatchDraft[e.rel_path] ?? '').trim();
      if (!val) continue;
      const slot = canonicalSlot(val);
      counts.set(slot, (counts.get(slot) ?? 0) + 1);
    }
    return Array.from(counts.entries())
      .filter(([, cnt]) => cnt > 1)
      .map(([slot]) => slot);
  });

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
        lines.push('# Edit episode mappings in Movarr WebUI (History -> View Files).');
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
      lines.push('# Edit ignored files in Movarr WebUI (History -> View Files).');
      lines.push(...ignFiles);
      lines.push('# --- movarr:ignore:end ---');
    }
    if (custom.length > 0) {
      if (lines.length > 0) lines.push('');
      lines.push(...custom);
    }
    return lines.join('\n') + '\n';
  });

  async function loadContents(target: TrackedItem) {
    contentsData = null;
    plexmatchData = null;
    plexmatchDraft = {};
    plexmatchIgnored = {};
    loading = true;
    showPlexmatchPreview = false;
    showPlexignorePreview = false;
    batchFolder = '__all__';
    collapsedDirs = {};
    batchStart = '';
    videosOnly = true;
    try {
      const res = await fetch(`/api/items/${encodeURIComponent(target.id)}/contents`);
      const data = await res.json();
      if (!res.ok || !data.ok) {
        ontoast(m.files_load_failed({ detail: localizeApiMessage(data, String(res.status)) }));
        onclose();
        return;
      }
      const parsed = data as ItemContentsData;
      contentsData = parsed;
      // Default to videos-only, but automatically show all files when the item contains no videos
      videosOnly = parsed.video_count > 0;
      if (parsed.can_edit_plexmatch && parsed.plexmatch) {
        plexmatchData = parsed.plexmatch;
        plexmatchIncludeEpisodes = Boolean(parsed.plexmatch.include_episodes ?? true);
        const draft: Record<string, string> = {};
        const ign: Record<string, boolean> = {};
        for (const e of parsed.plexmatch.entries) {
          draft[e.rel_path] = e.effective_hint;
          if (e.ignored) ign[e.rel_path] = true;
        }
        plexmatchDraft = draft;
        plexmatchIgnored = ign;
      }
    } catch (err) {
      ontoast(m.files_load_failed({ detail: String(err) }));
      onclose();
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    const cur = item;
    if (!cur) {
      loadedItemId = null;
      contentsData = null;
      plexmatchData = null;
      confirmDiscard = false;
      return;
    }
    if (loadedItemId !== cur.id) {
      loadedItemId = cur.id;
      void loadContents(cur);
    }
  });

  function applyBatchFill() {
    if (!plexmatchData) return;
    const raw = batchStart.trim().toUpperCase();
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
      if (batchFolder !== '__all__' && e.dir_group !== batchFolder) continue;
      next[e.rel_path] = mSp
        ? `SP${String(counter).padStart(2, '0')}`
        : `S${String(season).padStart(2, '0')}E${String(counter).padStart(2, '0')}`;
      counter += 1;
    }
    plexmatchDraft = next;
  }

  function toggleBatchIgnore() {
    const targets = batchTargets;
    if (targets.length === 0) return;
    const shouldIgnore = !batchAllIgnored;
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

  function resetToAuto() {
    if (!plexmatchData) return;
    const next: Record<string, string> = {};
    for (const e of plexmatchData.entries) {
      next[e.rel_path] = e.auto_hint;
    }
    plexmatchDraft = next;
    plexmatchIgnored = {};
  }

  async function savePlexmatch() {
    if (!item || !plexmatchData) return;
    saving = true;
    try {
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
      const res = await fetch(`/api/items/${encodeURIComponent(item.id)}/plexmatch`, {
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
        ontoast(m.plexmatch_save_failed({ detail: localizeApiMessage(data, String(res.status)) }));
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
      saving = false;
    }
  }
</script>

<Modal
  open={item !== null}
  title={isDirModal ? m.files_modal_title_folder() : m.files_modal_title_file()}
  maxWidth="max-w-3xl"
  onclose={requestClose}
>
  {#if loading}
    <p class="py-6 text-center text-xs text-ink-muted">{m.files_loading()}</p>
  {:else if contentsData}
    <div class="space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line-subtle bg-surface-subtle px-3 py-2 text-xs">
        <div class="min-w-0 flex-1">
          <div class="flex flex-wrap items-center gap-1.5 font-semibold text-ink">
            <span class="break-words">{plexmatchData?.title || contentsData.title}</span>
            {#if (plexmatchData?.tmdb_id ?? contentsData.tmdb_id)}
              <span class="font-mono text-[11px] font-normal text-ink-muted">tmdb:{plexmatchData?.tmdb_id ?? contentsData.tmdb_id}</span>
            {/if}
            {#if (plexmatchData?.imdb_id || contentsData.imdb_id)}
              <span class="font-mono text-[11px] font-normal text-ink-muted">{plexmatchData?.imdb_id || contentsData.imdb_id}</span>
            {/if}
          </div>
          <div class="truncate font-mono text-[11px] text-ink-muted" title={contentsData.display_path}>
            {contentsData.display_path}
          </div>
        </div>
        <div class="shrink-0 text-right font-mono text-[11px] text-ink-muted">
          {m.files_summary({ videos: contentsData.video_count, total: contentsData.total_files, size: formatBytes(contentsData.total_bytes) })}
        </div>
      </div>

      {#if canEditPlexmatch && plexmatchData}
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

        {#if plexmatchIncludeEpisodes && plexmatchData.entries.length > 0}
          <div class="flex flex-wrap items-end gap-2 rounded-lg border border-line-subtle bg-surface px-3 py-2 text-xs">
            <div class="flex w-44 flex-col gap-1 text-[11px] text-ink-muted">
              <span>{m.plexmatch_batch_folder()}</span>
              <SearchableSelect
                options={batchFolderOptions}
                bind:value={batchFolder}
                compact={true}
              />
            </div>
            <label class="flex flex-col gap-1 text-[11px] text-ink-muted">
              <span>{m.plexmatch_batch_start()}</span>
              <input
                type="text"
                bind:value={batchStart}
                placeholder="e.g. SP01"
                class="field-input h-7 w-24 py-0 font-mono text-xs"
              />
            </label>
            <Button variant="secondary" size="xs" onclick={applyBatchFill}>
              {m.plexmatch_batch_fill()}
            </Button>
            <Button variant="secondary" size="xs" onclick={toggleBatchIgnore}>
              {batchAllIgnored ? m.plexmatch_batch_unignore() : m.plexmatch_batch_ignore()}
            </Button>
            <div class="ml-auto">
              <Button variant="secondary" size="xs" onclick={resetToAuto}>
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

          {#if duplicateSlots.length > 0}
            <div class="rounded-lg border border-warn-ink/20 bg-warn-soft px-3 py-2 text-xs font-medium text-warn-ink">
              ⚠️ {m.plexmatch_dup_warning({ slots: duplicateSlots.join(', ') })}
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
        {/if}
      {/if}

      {#if contentsData.files.length === 0}
        <p class="py-4 text-center text-xs text-ink-muted">{m.files_empty()}</p>
      {:else}
        <div class="max-h-72 overflow-y-auto rounded-lg border border-line-subtle">
          <table class="w-full text-left text-xs">
            <thead class="sticky top-0 bg-surface-subtle text-[11px] text-ink-muted">
              <tr>
                <th class="px-2.5 py-1.5 font-semibold">
                  <div class="flex flex-wrap items-center gap-2">
                    <span>{m.plexmatch_col_file()}</span>
                    <button
                      type="button"
                      aria-pressed={treeView}
                      onclick={() => { treeView = !treeView; }}
                      class="rounded border border-line px-1.5 py-0.5 text-[10.5px] font-semibold text-ink-secondary transition-colors hover:bg-surface-hover hover:text-ink"
                    >
                      {treeView ? m.plexmatch_view_list() : m.plexmatch_view_tree()}
                    </button>
                    <label class="inline-flex cursor-pointer items-center gap-1 font-normal text-ink-secondary">
                      <input
                        type="checkbox"
                        bind:checked={videosOnly}
                        class="cursor-pointer accent-accent"
                      />
                      <span>{m.files_videos_only()}</span>
                    </label>
                  </div>
                </th>
                {#if showPlexmatchCols}
                  <th class="w-20 px-2 py-1.5 font-semibold">{m.plexmatch_col_source()}</th>
                  <th class="w-32 px-2.5 py-1.5 font-semibold">{m.plexmatch_col_code()}</th>
                  <th class="w-16 px-2 py-1.5 text-center font-semibold" title={m.plexmatch_col_ignore_tip()}>{m.plexmatch_col_ignore()}</th>
                {:else}
                  <th class="w-20 px-2 py-1.5 font-semibold">{m.files_col_type()}</th>
                  <th class="w-24 px-2.5 py-1.5 text-right font-semibold">{m.files_col_size()}</th>
                {/if}
              </tr>
            </thead>
            <tbody class="divide-y divide-line-subtle">
              {#if displayRows.length === 0}
                <tr>
                  <td colspan={showPlexmatchCols ? 4 : 3} class="px-3 py-4 text-center text-xs text-ink-muted">
                    {m.plexmatch_empty()}
                  </td>
                </tr>
              {:else}
                {#each displayRows as row (row.key)}
                  {#if row.kind === 'dir'}
                    <tr class="bg-surface-subtle/60">
                      <td colspan={showPlexmatchCols ? 4 : 3} class="px-2.5 py-1" style:padding-left={`${0.625 + row.depth}rem`}>
                        <button
                          type="button"
                          aria-expanded={!collapsedDirs[row.path]}
                          onclick={() => {
                            collapsedDirs = { ...collapsedDirs, [row.path]: !collapsedDirs[row.path] };
                          }}
                          class="flex w-full items-start gap-1.5 text-left font-mono text-[11px] font-semibold text-ink-secondary hover:text-ink"
                        >
                          <span class="shrink-0">{collapsedDirs[row.path] ? '▸' : '▾'}</span>
                          <span class="break-all">{row.name}/</span>
                          <span class="shrink-0 font-normal text-ink-muted">({row.count})</span>
                        </button>
                      </td>
                    </tr>
                  {:else}
                    {@const file = row.entry}
                    {@const pmEntry = showPlexmatchCols ? plexmatchEntryByKey.get(plexmatchKeyFor(file.rel_path)) : undefined}
                    {@const isIgnored = pmEntry ? Boolean(plexmatchIgnored[pmEntry.rel_path]) : false}
                    {@const curVal = pmEntry ? (plexmatchDraft[pmEntry.rel_path] ?? '').trim() : ''}
                    {@const curSrc = pmEntry ? (isIgnored ? 'ignored' : (curVal !== pmEntry.auto_hint ? (curVal ? 'manual' : 'unmapped') : (curVal ? 'auto' : 'unmapped'))) : ''}
                    <tr class="hover:bg-surface-hover">
                      <td
                        class={`break-all px-2.5 py-1.5 font-mono text-[11px] ${isIgnored ? 'text-ink-muted line-through' : 'text-ink'}`}
                        style:padding-left={`${0.625 + row.depth}rem`}
                      >
                        <div>{row.name}</div>
                        {#if pmEntry && ((pmEntry.plex_ignored_dir && !isIgnored) || pmEntry.bridged || pmEntry.is_sample)}
                          <div class="mt-0.5 flex flex-wrap items-center gap-1 font-sans">
                            {#if pmEntry.bridged && !isIgnored}
                              <span data-tooltip={m.plexmatch_bridged_tip({ path: pmEntry.bridge_rel_path || '_MovarrLinks/' })}>
                                <Chip variant="accent" shape="tag">{m.plexmatch_bridged_badge()}</Chip>
                              </span>
                            {:else if pmEntry.plex_ignored_dir && !isIgnored}
                              <span data-tooltip={m.plexmatch_plex_ignored_dir_tip({ dir: pmEntry.plex_ignored_dir })}>
                                <Chip variant="warn" shape="tag">{m.plexmatch_plex_ignored_dir_badge({ dir: pmEntry.plex_ignored_dir })}</Chip>
                              </span>
                            {/if}
                            {#if pmEntry.is_sample}
                              <Chip variant="neutral" shape="tag">{m.plexmatch_sample_badge()}</Chip>
                            {/if}
                          </div>
                        {/if}
                      </td>
                      {#if showPlexmatchCols}
                        {#if pmEntry}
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
                              value={plexmatchDraft[pmEntry.rel_path] ?? ''}
                              oninput={(e) => {
                                plexmatchDraft = {
                                  ...plexmatchDraft,
                                  [pmEntry.rel_path]: (e.currentTarget as HTMLInputElement).value,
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
                                  next[pmEntry.rel_path] = true;
                                } else {
                                  delete next[pmEntry.rel_path];
                                }
                                plexmatchIgnored = next;
                              }}
                              class="cursor-pointer accent-accent"
                            />
                          </td>
                        {:else}
                          <td class="px-2 py-1.5">
                            <Chip variant="neutral" shape="tag">
                              {file.kind === 'subtitle' ? m.files_kind_subtitle() : file.kind === 'video' ? m.files_kind_video() : m.files_kind_other()}
                            </Chip>
                          </td>
                          <td class="px-2.5 py-1.5 font-mono text-[11px] text-ink-muted">{formatBytes(file.size_bytes)}</td>
                          <td class="px-2 py-1.5 text-center text-ink-muted">—</td>
                        {/if}
                      {:else}
                        <td class="px-2 py-1.5">
                          <Chip variant={file.kind === 'video' ? 'accent' : 'neutral'} shape="tag">
                            {file.kind === 'video' ? m.files_kind_video() : file.kind === 'subtitle' ? m.files_kind_subtitle() : m.files_kind_other()}
                          </Chip>
                        </td>
                        <td class="px-2.5 py-1.5 text-right font-mono text-[11px] text-ink-muted">
                          {formatBytes(file.size_bytes)}
                        </td>
                      {/if}
                    </tr>
                  {/if}
                {/each}
              {/if}
            </tbody>
          </table>
        </div>
      {/if}

      {#if canEditPlexmatch && plexmatchData}
        <div class="rounded-lg border border-line-subtle bg-surface-subtle">
          <button
            type="button"
            onclick={() => { showPlexmatchPreview = !showPlexmatchPreview; }}
            class="flex w-full items-center justify-between px-3 py-1.5 text-left text-xs font-medium text-ink-secondary hover:text-ink"
          >
            <span>{m.plexmatch_preview_toggle()}</span>
            <span>{showPlexmatchPreview ? '▲' : '▼'}</span>
          </button>
          {#if showPlexmatchPreview}
            <pre class="max-h-48 overflow-auto border-t border-line-subtle px-3 py-2 font-mono text-[11px] text-ink-secondary">{livePlexmatchPreview}</pre>
          {/if}
        </div>

        {#if livePlexignorePreview}
          <div class="rounded-lg border border-line-subtle bg-surface-subtle">
            <button
              type="button"
              onclick={() => { showPlexignorePreview = !showPlexignorePreview; }}
              class="flex w-full items-center justify-between px-3 py-1.5 text-left text-xs font-medium text-ink-secondary hover:text-ink"
            >
              <span>{m.plexmatch_ignore_preview_toggle()}</span>
              <span>{showPlexignorePreview ? '▲' : '▼'}</span>
            </button>
            {#if showPlexignorePreview}
              <pre class="max-h-40 overflow-auto border-t border-line-subtle px-3 py-2 font-mono text-[11px] text-ink-secondary">{livePlexignorePreview}</pre>
            {/if}
          </div>
          <p class="px-0.5 text-[11px] text-ink-muted">{m.plexmatch_ignore_dance_hint()}</p>
        {/if}
      {/if}
    </div>
  {/if}
  {#snippet actions()}
    <Button variant="secondary" disabled={saving} onclick={requestClose}>
      {m.plexmatch_close_btn()}
    </Button>
    {#if canEditPlexmatch}
      <Button variant="primary" disabled={loading || saving || !plexmatchData} onclick={savePlexmatch}>
        {saving ? m.plexmatch_saving() : m.plexmatch_save_btn()}
      </Button>
    {/if}
  {/snippet}
</Modal>

<Modal
  open={confirmDiscard}
  title={m.plexmatch_discard_title()}
  onclose={() => { confirmDiscard = false; }}
>
  <p>{m.plexmatch_discard_desc()}</p>
  {#snippet actions()}
    <Button variant="secondary" onclick={() => { confirmDiscard = false; }}>
      {m.btn_stay()}
    </Button>
    <Button
      variant="danger"
      onclick={() => {
        confirmDiscard = false;
        onclose();
      }}
    >
      {m.plexmatch_discard_confirm()}
    </Button>
  {/snippet}
</Modal>
