<script lang="ts">
  import { ChevronDown } from 'lucide-svelte';
  import Chip from '../../components/Chip.svelte';
  import EmojiPicker from '../../components/EmojiPicker.svelte';
  import MultiSelect from '../../components/MultiSelect.svelte';
  import SearchableSelect from '../../components/SearchableSelect.svelte';
  import { buildCategoryFromPreset, categoryPresetOptions } from '../../categoryPresets';
  import * as m from '../../../paraglide/messages';
  import type {
    CategoryRule,
    GenreInfo,
    RuntimeDefaults,
    SelectOption,
    SettingsData,
  } from '../../types';

  interface Props {
    settings: SettingsData;
    runtimeDefaults: RuntimeDefaults;
    countryCodeByName: Record<string, string>;
    countryCodeOptions: SelectOption[];
    languageOptions: SelectOption[];
    genreList: GenreInfo[];
  }

  let {
    settings = $bindable(),
    runtimeDefaults,
    countryCodeByName,
    countryCodeOptions,
    languageOptions,
    genreList,
  }: Props = $props();

  let collapsedCats = $state<Record<string, boolean>>({});
  let advancedOpenCats = $state<Record<string, boolean>>({});
  let newCategoryPreset = $state('');
  let dragOverCatKey = $state<string | null>(null);
  let dragOverFolderCatKey = $state<string | null>(null);

  const mediaTypeOptions: SelectOption[] = [
    { value: 'any', label: 'Any (Movie or TV)' },
    { value: 'movie', label: 'Movie' },
    { value: 'tv', label: 'TV Show' },
  ];

  function mediaTypeBadgeLabel(mediaType: string): string {
    if (mediaType === 'movie') return m.cat_rule_badge_movie();
    if (mediaType === 'tv') return m.cat_rule_badge_tv();
    return m.cat_rule_badge_any();
  }

  const adultFilterOptions: SelectOption[] = [
    { value: 'exclude', label: 'Exclude Adult' },
    { value: 'any', label: 'Allow Any' },
    { value: 'only', label: 'Only Adult' },
  ];

  const folderModeOptions = $derived<SelectOption[]>([
    { value: 'keep', label: m.cat_folder_mode_keep() },
    { value: 'rename', label: m.cat_folder_mode_rename() },
    { value: 'wrap', label: m.cat_folder_mode_wrap() },
  ]);

  const categoryLanguageOptions = $derived<SelectOption[]>([
    { value: '', label: m.cat_tmdb_lang_default() },
    ...languageOptions,
  ]);

  const genreOptions = $derived.by<SelectOption[]>(() => {
    const tmdbOn = Boolean(settings.general.tmdb_enabled);
    const imdbOn = Boolean(settings.general.imdb_enabled);
    const showBoth = (tmdbOn && imdbOn) || (!tmdbOn && !imdbOn);
    return genreList
      .filter((g) => {
        if (showBoth) return true;
        if (tmdbOn) return g.providers.includes('tmdb');
        return g.providers.includes('imdb');
      })
      .map((g) => {
        let badge: string | undefined;
        if (showBoth && g.providers.length === 1) {
          badge = g.providers[0] === 'tmdb' ? 'TMDB' : 'IMDb';
        }
        return { value: g.name, label: g.name, badge };
      });
  });

  const destPathTokens = $derived.by(() => {
    const home = (settings.general.home_country || 'United States').trim();
    const homeCode = countryCodeByName[home] || 'KR';
    const isUsHome = homeCode === 'US';
    const otherName = isUsHome ? 'South Korea' : 'United States';
    const otherCode = isUsHome ? 'KR' : 'US';
    const uiLang = (settings.general.tmdb_language || 'en-US').trim();
    const langBase = (uiLang.split('-')[0] || 'en').toLowerCase();
    let homeLocal = home;
    let otherLocal = otherName;
    try {
      const dn = new Intl.DisplayNames([langBase], { type: 'region' });
      homeLocal = dn.of(homeCode) || home;
      otherLocal = dn.of(otherCode) || otherName;
    } catch {
      // ignore
    }
    const homeLocale = `${langBase}-${homeCode}`;
    const otherLocale = isUsHome ? 'ko-KR' : 'en-US';
    return [
      { token: '{country}', title: 'English Country Name', example: `e.g. ${home}, ${otherName}` },
      { token: '{country_local}', title: 'Localized Country Name', example: `e.g. ${homeLocal}, ${otherLocal}` },
      { token: '{country_code}', title: 'ISO Country Code', example: `e.g. ${homeCode}, ${otherCode}` },
      { token: '{locale}', title: 'Locale Code', example: `e.g. ${homeLocale}, ${otherLocale}` },
      { token: '{lang}', title: 'Original Language (ISO 639-1)', example: `e.g. ${langBase}, ${isUsHome ? 'ko' : 'en'}` },
      { token: '{region}', title: 'Domestic / Foreign', example: 'e.g. Domestic, Foreign' },
      { token: '{year}', title: 'Release / First-Air Year', example: 'e.g. 2024, 2019' },
      { token: '{decade}', title: 'Release Decade', example: 'e.g. 2020s, 2010s' },
      { token: '{genre}', title: 'Primary TMDB Genre', example: 'e.g. Drama, Animation' },
    ];
  });

  const titleFolderTokens = [
    { token: '{title}', title: 'Matched Title', example: 'Whiplash' },
    { token: '{original_title}', title: 'Original Title', example: 'Whiplash / 기생충' },
    { token: '{year}', title: 'Release Year', example: '2014' },
    { token: '{tmdb_id}', title: 'TMDB ID', example: '244786 (for {tmdb-{tmdb_id}})' },
    { token: '{imdb_id}', title: 'IMDb ID', example: 'tt2582802 (for {imdb-{imdb_id}})' },
    { token: '{country}', title: 'Origin Country', example: 'United States' },
    { token: '{original_name}', title: 'Original Name', example: 'Whiplash.2014.1080p.BluRay.x264' },
  ];

  function hasPathTokens(folder: string | undefined): boolean {
    const s = folder ?? '';
    return s.includes('{') && s.includes('}');
  }

  function appendDestToken(cat: CategoryRule, token: string) {
    const cur = (cat.folder || '').replace(/\/+$/, '');
    cat.folder = cur ? `${cur}/${token}` : token;
  }

  function appendFolderToken(cat: CategoryRule, token: string) {
    const cur = (cat.title_folder_template || '').trimEnd();
    cat.title_folder_template = cur ? `${cur} ${token}` : token;
  }

  function handleFolderTokenDrop(e: DragEvent, cat: CategoryRule) {
    e.preventDefault();
    dragOverFolderCatKey = null;
    const token = (e.dataTransfer?.getData('text/plain') || '').trim();
    if (!token) return;
    const input = e.currentTarget as HTMLInputElement | null;
    const cur = cat.title_folder_template || '';
    if (
      input &&
      document.activeElement === input &&
      typeof input.selectionStart === 'number' &&
      typeof input.selectionEnd === 'number'
    ) {
      const start = input.selectionStart;
      const end = input.selectionEnd;
      cat.title_folder_template = cur.slice(0, start) + token + cur.slice(end);
    } else {
      appendFolderToken(cat, token);
    }
  }

  function renderTitleFolderPreview(tpl: string | undefined): string {
    const raw = (tpl || '').trim() || '{title} ({year})';
    return raw
      .replaceAll('{title}', 'Whiplash')
      .replaceAll('{original_title}', 'Whiplash')
      .replaceAll('{year}', '2014')
      .replaceAll('{tmdb_id}', '244786')
      .replaceAll('{imdb_id}', 'tt2582802')
      .replaceAll('{country}', 'United States')
      .replaceAll('{original_name}', 'Whiplash.2014.1080p.BluRay.x264');
  }

  function handleDestTokenDrop(e: DragEvent, cat: CategoryRule) {
    e.preventDefault();
    dragOverCatKey = null;
    const token = (e.dataTransfer?.getData('text/plain') || '').trim();
    if (!token) return;
    const input = e.currentTarget as HTMLInputElement | null;
    const cur = cat.folder || '';
    if (
      input &&
      document.activeElement === input &&
      typeof input.selectionStart === 'number' &&
      typeof input.selectionEnd === 'number'
    ) {
      const start = input.selectionStart;
      const end = input.selectionEnd;
      cat.folder = cur.slice(0, start) + token + cur.slice(end);
    } else {
      cat.folder = cur + token;
    }
  }

  function hasDotPathSegments(folder: string): boolean {
    return (folder || '')
      .replace(/\\/g, '/')
      .split('/')
      .some((seg) => {
        const s = seg.trim();
        return s === '.' || s === '..';
      });
  }

  function formatCategoryFullPath(folder: string, root: string): string {
    const clean = (folder || '')
      .replace(/\\/g, '/')
      .split('/')
      .map((s) => s.trim())
      .filter((s) => s && s !== '.' && s !== '..')
      .join('/');
    const base = (root || '').replace(/\/+$/, '');
    if (!clean) return base || '/';
    return base ? `${base}/${clean}` : clean;
  }

  function renderPathPreview(template: string, sampleIdx: 0 | 1, langOverride?: string): string {
    const home = (settings.general.home_country || 'United States').trim();
    const homeCode = countryCodeByName[home] || 'KR';
    const isUsHome = homeCode === 'US';
    const otherName = isUsHome ? 'South Korea' : 'United States';
    const otherCode = isUsHome ? 'KR' : 'US';
    const uiLang = (langOverride || settings.general.tmdb_language || 'en-US').trim();
    let homeLocal = home;
    let otherLocal = otherName;
    try {
      const dn = new Intl.DisplayNames([uiLang.split('-')[0] || 'en'], { type: 'region' });
      homeLocal = dn.of(homeCode) || home;
      otherLocal = dn.of(otherCode) || otherName;
    } catch {
      // ignore
    }
    const map: Record<string, string> =
      sampleIdx === 0
        ? {
            '{country}': home,
            '{country_local}': homeLocal,
            '{country_code}': homeCode,
            '{locale}': `${(uiLang.split('-')[0] || 'ko').toLowerCase()}-${homeCode}`,
            '{lang}': (uiLang.split('-')[0] || 'ko').toLowerCase(),
            '{region}': 'Domestic',
            '{year}': '2024',
            '{decade}': '2020s',
            '{genre}': 'Drama',
          }
        : {
            '{country}': otherName,
            '{country_local}': otherLocal,
            '{country_code}': otherCode,
            '{locale}': isUsHome ? 'ko-KR' : 'en-US',
            '{lang}': isUsHome ? 'ko' : 'en',
            '{region}': 'Foreign',
            '{year}': '2019',
            '{decade}': '2010s',
            '{genre}': 'Animation',
          };
    let out = (template || '').replace(/^\/+/, '');
    for (const [tok, val] of Object.entries(map)) {
      out = out.split(tok).join(val);
    }
    return out.replace(/\/+/g, '/').replace(/\/$/, '');
  }

  function getFolderMode(cat: CategoryRule): 'keep' | 'rename' | 'wrap' {
    return (cat.folder_mode ?? (cat.rename_title_folder ? 'rename' : 'keep')) as 'keep' | 'rename' | 'wrap';
  }

  function folderModeDesc(mode: 'keep' | 'rename' | 'wrap'): string {
    if (mode === 'rename') return m.cat_folder_mode_desc_rename();
    if (mode === 'wrap') return m.cat_folder_mode_desc_wrap();
    return m.cat_folder_mode_desc_keep();
  }

  function catKey(cat: CategoryRule, idx: number): string {
    return cat.id || `new-${idx}`;
  }

  function isCatCollapsed(cat: CategoryRule, idx: number): boolean {
    return collapsedCats[catKey(cat, idx)] ?? false;
  }

  function toggleCat(cat: CategoryRule, idx: number) {
    const k = catKey(cat, idx);
    collapsedCats = { ...collapsedCats, [k]: !isCatCollapsed(cat, idx) };
  }

  function isAdvancedOpen(cat: CategoryRule, idx: number): boolean {
    return advancedOpenCats[catKey(cat, idx)] ?? false;
  }

  function toggleAdvanced(cat: CategoryRule, idx: number) {
    const k = catKey(cat, idx);
    advancedOpenCats = { ...advancedOpenCats, [k]: !isAdvancedOpen(cat, idx) };
  }

  function addCategory() {
    if (!newCategoryPreset) return;
    const newIdx = settings.categories.length;
    settings.categories = [...settings.categories, buildCategoryFromPreset(newCategoryPreset)];
    collapsedCats = { ...collapsedCats, [`new-${newIdx}`]: false };
    newCategoryPreset = '';
  }

  function removeCategory(idx: number) {
    settings.categories = settings.categories.filter((_, i) => i !== idx);
  }
</script>

<div class="rounded-xl border border-line-subtle bg-surface p-5">
  <div class="mb-4 space-y-3">
    <div>
      <h2 class="text-base font-semibold text-accent">{m.cat_title()}</h2>
      <p class="mt-0.5 text-xs text-ink-muted">
        {m.cat_subtitle()}
      </p>
    </div>
    <div class="flex flex-wrap items-center gap-2">
      <div class="w-48">
        <SearchableSelect
          options={categoryPresetOptions}
          bind:value={newCategoryPreset}
          placeholder={m.cat_title()}
          searchable={true}
          searchPlaceholder={m.cat_search_presets()}
        />
      </div>
      <button
        type="button"
        disabled={!newCategoryPreset}
        onclick={addCategory}
        class="h-[38px] shrink-0 rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-40"
      >
        {m.btn_plus_add()}
      </button>
    </div>
  </div>

  <div class="space-y-3">
    {#each settings.categories as cat, idx (catKey(cat, idx))}
      {@const collapsed = isCatCollapsed(cat, idx)}
      {@const advOpen = isAdvancedOpen(cat, idx)}
      {@const mediaRoot = (settings.general.media_dir || runtimeDefaults.media_dir || './media').replace(/\/+$/, '')}
      <div class="rounded-xl border border-line-subtle bg-surface-subtle">
        <!-- Clickable Accordion Header -->
        <div class="flex items-center justify-between gap-2 px-4 py-3">
          <button
            type="button"
            onclick={() => toggleCat(cat, idx)}
            class="flex min-h-[34px] min-w-0 flex-1 flex-wrap items-center gap-x-2.5 gap-y-1.5 text-left"
          >
            <ChevronDown
              class={`h-4 w-4 shrink-0 text-ink-muted transition-transform ${collapsed ? '-rotate-90' : ''}`}
            />
            {#if cat.emoji}
              <span class="text-sm leading-none">{cat.emoji}</span>
            {/if}
            <strong class="text-sm text-ink">{cat.name}</strong>
            {#if cat.folder}
              <Chip variant="code" shape="tag" class="max-w-full break-all">{formatCategoryFullPath(cat.folder, mediaRoot)}</Chip>
            {/if}
            {#if cat.tmdb_rule.enabled}
              <Chip variant="accent" shape="pill">{m.cat_rule_badge({ type: mediaTypeBadgeLabel(cat.tmdb_rule.media_type) })}</Chip>
            {/if}
            {#if cat.arr_type !== 'none'}
              <Chip variant="success" shape="pill">{cat.arr_type}</Chip>
            {/if}
          </button>
          <button
            type="button"
            onclick={() => removeCategory(idx)}
            class="h-[34px] shrink-0 rounded-lg bg-danger px-3 text-xs font-semibold text-white transition-colors hover:bg-danger-hover"
          >
            {m.btn_remove()}
          </button>
        </div>

        {#if !collapsed}
          <div class="border-t border-line-subtle p-4">
            <!-- Basic Options -->
            <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div class="flex flex-col gap-1 text-xs text-ink-muted sm:col-span-2">
                <span>{m.cat_field_name()}</span>
                <div class="flex items-center gap-2">
                  <EmojiPicker bind:value={cat.emoji} />
                  <input type="text" bind:value={cat.name} class="field-input min-w-0 flex-1" />
                </div>
              </div>
              <div class="flex flex-col gap-1 text-xs text-ink-muted sm:col-span-2">
                <span>{m.cat_dest_path()}</span>
                <input
                  type="text"
                  bind:value={cat.folder}
                  oninput={() => { if (!hasPathTokens(cat.folder)) cat.plex_sync_subfolders = false; }}
                  ondragover={(e) => {
                    e.preventDefault();
                    if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
                    dragOverCatKey = catKey(cat, idx);
                  }}
                  ondragleave={() => {
                    if (dragOverCatKey === catKey(cat, idx)) dragOverCatKey = null;
                  }}
                  ondrop={(e) => handleDestTokenDrop(e, cat)}
                  placeholder="e.g. Movies/{'{country}'}"
                  class={`field-input font-mono text-xs transition-shadow ${
                    hasDotPathSegments(cat.folder)
                      ? 'border-danger ring-2 ring-danger/20'
                      : dragOverCatKey === catKey(cat, idx)
                        ? 'border-accent ring-2 ring-accent/25'
                        : ''
                  }`}
                />
                {#if hasDotPathSegments(cat.folder)}
                  <span class="mt-1 text-[11px] font-medium text-danger-ink">
                    {m.cat_dot_segment_err()}
                  </span>
                {/if}
                <span class="mt-1.5 text-[11px] text-ink-muted">{m.cat_dest_tokens_hint()}</span>
                <div class="rounded-lg border border-line-subtle bg-surface p-2.5">
                  <div class="flex flex-wrap items-center gap-1.5">
                    {#each destPathTokens as item (item.token)}
                      <button
                        type="button"
                        draggable="true"
                        data-tooltip={item.title}
                        data-tooltip-sub={item.example}
                        ondragstart={(e) => {
                          e.dataTransfer?.setData('text/plain', item.token);
                          if (e.dataTransfer) e.dataTransfer.effectAllowed = 'copy';
                        }}
                        onclick={() => appendDestToken(cat, item.token)}
                        class="inline-flex cursor-grab items-center rounded-full border border-line bg-surface-muted px-2.5 py-0.5 font-mono text-[11px] text-ink-secondary transition-colors hover:border-accent hover:bg-accent-soft hover:text-accent-ink active:cursor-grabbing"
                      >
                        {item.token}
                      </button>
                    {/each}
                  </div>
                </div>
                <div class="mt-1 text-[11px] text-ink-muted">
                  {m.cat_dest_preview()} <code>{mediaRoot}/{renderPathPreview(cat.folder, 0, cat.tmdb_language)}</code>
                </div>
              </div>
            </div>

            <div class="mt-3.5 flex items-start gap-2.5">
              <input type="checkbox" bind:checked={cat.auto_move} class="mt-0.5 cursor-pointer accent-accent" />
              <div>
                <span class="block text-xs font-semibold text-ink">{m.cat_auto_move_title()}</span>
                <span class="block text-xs text-ink-muted">{m.cat_auto_move_desc()}</span>
              </div>
            </div>

            <!-- Collapsible Advanced Options (Collapsed by default) -->
            <div class="mt-4 border-t border-line-subtle pt-3">
              <button
                type="button"
                onclick={() => toggleAdvanced(cat, idx)}
                class="flex items-center gap-1.5 text-xs font-semibold text-ink-secondary transition-colors hover:text-accent"
              >
                <ChevronDown class={`h-3.5 w-3.5 transition-transform ${advOpen ? '' : '-rotate-90'}`} />
                <span>{m.cat_adv_title()}</span>
                <span class="font-normal text-ink-muted">{m.cat_adv_hint()}</span>
              </button>

              {#if advOpen}
                <div class="mt-3.5 space-y-4">
                  <!-- Metadata Auto-Match Rule Builder -->
                  <div class="rounded-lg border border-line-subtle bg-surface p-3.5">
                    <div class="flex items-start gap-2.5">
                      <input type="checkbox" bind:checked={cat.tmdb_rule.enabled} class="mt-0.5 cursor-pointer accent-accent" />
                      <div>
                        <span class="block text-xs font-semibold text-ink">{m.cat_rule_enable_title()}</span>
                        <span class="block text-xs text-ink-muted">{m.cat_rule_enable_desc()}</span>
                      </div>
                    </div>

                    {#if cat.tmdb_rule.enabled}
                      <div class="mt-3 grid grid-cols-1 gap-3 border-t border-line-subtle pt-3 sm:grid-cols-2">
                        <div class="flex flex-col gap-1 text-xs text-ink-muted">
                          <span>{m.cat_rule_media_type()}</span>
                          <SearchableSelect options={mediaTypeOptions} bind:value={cat.tmdb_rule.media_type} searchable={false} />
                        </div>
                        <div class="flex flex-col gap-1 text-xs text-ink-muted">
                          <span>{m.cat_rule_adult_filter()}</span>
                          <SearchableSelect options={adultFilterOptions} bind:value={cat.tmdb_rule.adult} searchable={false} />
                        </div>
                        <div class="flex flex-col gap-1 text-xs text-ink-muted">
                          <span>{m.cat_rule_include_genres()}</span>
                          <MultiSelect
                            options={genreOptions}
                            bind:values={cat.tmdb_rule.include_genres}
                            placeholder={m.cat_rule_any_genre()}
                            searchPlaceholder={m.cat_rule_search_genres()}
                            allowCustom={false}
                          />
                        </div>
                        <div class="flex flex-col gap-1 text-xs text-ink-muted">
                          <span>{m.cat_rule_exclude_genres()}</span>
                          <MultiSelect
                            options={genreOptions}
                            bind:values={cat.tmdb_rule.exclude_genres}
                            placeholder={m.cat_rule_none_excluded()}
                            searchPlaceholder={m.cat_rule_search_genres()}
                            allowCustom={false}
                          />
                        </div>
                        <div class="flex flex-col gap-1 text-xs text-ink-muted sm:col-span-2">
                          <span>{m.cat_rule_origin_countries()}</span>
                          <MultiSelect
                            options={countryCodeOptions}
                            bind:values={cat.tmdb_rule.countries}
                            placeholder={m.cat_rule_all_countries()}
                            searchPlaceholder={m.cat_rule_search_countries()}
                          />
                        </div>
                      </div>
                    {/if}
                  </div>

                  <!-- Write .plexmatch -->
                  <div class="flex items-start gap-2.5">
                    <input type="checkbox" bind:checked={cat.write_plexmatch} class="mt-0.5 cursor-pointer accent-accent" />
                    <div>
                      <span class="block text-xs font-semibold text-ink">{m.cat_plexmatch_title()}</span>
                      <span class="block text-xs text-ink-muted">{m.cat_plexmatch_desc()}</span>
                    </div>
                  </div>

                  <!-- Title Folder Wrapping & Grouping -->
                  <div class="space-y-2.5">
                    <div class="flex items-start gap-2.5">
                      <input
                        type="checkbox"
                        checked={Boolean(cat.wrap_single_files ?? cat.rename_title_folder)}
                        onchange={(e) => {
                          const checked = (e.currentTarget as HTMLInputElement).checked;
                          cat.wrap_single_files = checked;
                          cat.rename_title_folder = checked || (cat.folder_mode ?? 'keep') !== 'keep';
                          if (checked && !cat.title_folder_template) {
                            cat.title_folder_template = '{title} ({year})';
                          }
                        }}
                        class="mt-0.5 cursor-pointer accent-accent"
                      />
                      <div>
                        <span class="block text-xs font-semibold text-ink">{m.cat_wrap_single_files_title()}</span>
                        <span class="block text-xs text-ink-muted">{m.cat_wrap_single_files_desc()}</span>
                      </div>
                    </div>

                    <div class="flex flex-col gap-1 text-xs text-ink-muted">
                      <span class="font-semibold text-ink">{m.cat_folder_mode_label()}</span>
                      <SearchableSelect
                        options={folderModeOptions}
                        value={getFolderMode(cat)}
                        searchable={false}
                        onchange={(val) => {
                          const mode = val as 'keep' | 'rename' | 'wrap';
                          cat.folder_mode = mode;
                          cat.rename_title_folder = Boolean(cat.wrap_single_files) || mode !== 'keep';
                          if (mode !== 'keep' && !cat.title_folder_template) {
                            cat.title_folder_template = '{title} ({year})';
                          }
                        }}
                      />
                      <span class="text-[11px] text-ink-muted">{folderModeDesc(getFolderMode(cat))}</span>
                    </div>

                    {#if Boolean(cat.wrap_single_files) || (cat.folder_mode && cat.folder_mode !== 'keep')}
                      <div class="rounded-lg border border-line-subtle bg-surface p-3 space-y-2">
                        <div class="flex flex-col gap-1 text-xs text-ink-muted">
                          <span>{m.cat_folder_template_label()}</span>
                          <input
                            type="text"
                            value={cat.title_folder_template ?? '{title} ({year})'}
                            oninput={(e) => { cat.title_folder_template = (e.currentTarget as HTMLInputElement).value; }}
                            ondragover={(e) => {
                              e.preventDefault();
                              if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
                              dragOverFolderCatKey = catKey(cat, idx);
                            }}
                            ondragleave={() => {
                              if (dragOverFolderCatKey === catKey(cat, idx)) dragOverFolderCatKey = null;
                            }}
                            ondrop={(e) => handleFolderTokenDrop(e, cat)}
                            placeholder="e.g. {'{title}'} ({'{year}'})"
                            class={`field-input font-mono text-xs transition-shadow ${
                              dragOverFolderCatKey === catKey(cat, idx) ? 'border-accent ring-2 ring-accent/25' : ''
                            }`}
                          />
                          <span class="mt-1 text-[11px] text-ink-muted">{m.cat_folder_tokens_hint()}</span>
                          <div class="rounded-lg border border-line-subtle bg-surface-subtle p-2.5">
                            <div class="flex flex-wrap items-center gap-1.5">
                              {#each titleFolderTokens as item (item.token)}
                                <button
                                  type="button"
                                  draggable="true"
                                  data-tooltip={item.title}
                                  data-tooltip-sub={item.example}
                                  ondragstart={(e) => {
                                    e.dataTransfer?.setData('text/plain', item.token);
                                    if (e.dataTransfer) e.dataTransfer.effectAllowed = 'copy';
                                  }}
                                  onclick={() => appendFolderToken(cat, item.token)}
                                  class="inline-flex cursor-grab items-center rounded-full border border-line bg-surface-muted px-2.5 py-0.5 font-mono text-[11px] text-ink-secondary transition-colors hover:border-accent hover:bg-accent-soft hover:text-accent-ink active:cursor-grabbing"
                                >
                                  {item.token}
                                </button>
                              {/each}
                            </div>
                          </div>
                          <div class="mt-1 text-[11px] text-ink-muted">
                            {m.cat_folder_preview()} <code>{renderTitleFolderPreview(cat.title_folder_template)}</code>
                          </div>
                        </div>
                      </div>
                    {/if}
                  </div>

                  <!-- TMDB Language Override -->
                  <div class="flex flex-col gap-1 text-xs text-ink-muted">
                    <span class="font-medium text-ink-secondary">{m.cat_tmdb_lang_label()}</span>
                    <div class="max-w-sm">
                      <SearchableSelect
                        options={categoryLanguageOptions}
                        value={cat.tmdb_language ?? ''}
                        onchange={(v) => { cat.tmdb_language = v; }}
                      />
                    </div>
                    <span class="text-[11px] text-ink-muted">{m.cat_tmdb_lang_desc()}</span>
                  </div>

                  <!-- AI Criteria -->
                  <div class="flex flex-col gap-1 text-xs text-ink-muted">
                    <span>{m.cat_ai_criteria_label()}</span>
                    <textarea bind:value={cat.ai_criteria} rows="2" class="field-textarea"></textarea>
                  </div>
                </div>
              {/if}
            </div>
          </div>
        {/if}
      </div>
    {/each}
  </div>
</div>
