<script lang="ts">
  import { ArrowDown, ArrowUp } from 'lucide-svelte';
  import Button from '../../components/Button.svelte';
  import Chip from '../../components/Chip.svelte';
  import SearchableSelect from '../../components/SearchableSelect.svelte';
  import SecretField from '../../components/SecretField.svelte';
  import StatusBadge from '../../components/StatusBadge.svelte';
  import * as m from '../../../paraglide/messages';
  import {
    AI_PROVIDER_HINTS,
    AI_PROVIDER_OPTIONS,
    DEFAULT_AI_PROMPT,
    type AIProviderConfig,
    type RuntimeDefaults,
    type SecretSummary,
    type SelectOption,
    type SettingsData,
    type TitleParserOptionInfo,
  } from '../../types';

  interface Props {
    settings: SettingsData;
    secretDrafts: Record<string, string>;
    secrets: SecretSummary[];
    services: Record<string, boolean>;
    runtimeDefaults: RuntimeDefaults;
    languageOptions: SelectOption[];
    aiModelsByKey: Record<string, string[]>;
    aiModelsLoadingByKey: Record<string, boolean>;
    isFromEnv: (fieldKey: string, currentValue: string | undefined) => boolean;
    setDraft: (key: string, val: string) => void;
    onrefreshmodelsfor: (provider: string, baseUrl?: string) => Promise<void>;
    onrefreshallmodels: () => Promise<void>;
    ontoast: (msg: string) => void;
  }

  let {
    settings = $bindable(),
    secretDrafts,
    secrets,
    services,
    runtimeDefaults,
    languageOptions,
    aiModelsByKey,
    aiModelsLoadingByKey,
    isFromEnv,
    setDraft,
    onrefreshmodelsfor,
    onrefreshallmodels,
    ontoast,
  }: Props = $props();

  const metadataProviderOrderOptions: SelectOption[] = [
    { value: 'tmdb_first', label: 'TMDB primary, IMDb fallback (TMDB → IMDb)' },
    { value: 'imdb_first', label: 'IMDb primary, TMDB fallback (IMDb → TMDB)' },
  ];

  // Title parser state
  let installingParserId = $state<string | null>(null);
  let localTitleParsers = $state<RuntimeDefaults['title_parsers'] | null>(null);
  let validatingCustomParser = $state(false);
  let customParserCheck = $state<{ ok: boolean; detail: string; hooks?: string[] } | null>(null);

  interface ParserCompareRow {
    id: string;
    label: string;
    available: boolean;
    queries: string[];
    year: number | null;
    is_tv: boolean;
    error: string;
  }
  let compareSample = $state('');
  let comparingParsers = $state(false);
  let compareResults = $state<ParserCompareRow[]>([]);
  let compareError = $state('');

  // Metadata provider test state (tmdb / imdb)
  let testingService = $state<Record<string, boolean>>({});
  let testServiceResult = $state<Record<string, { ok: boolean; text: string }>>({});

  // Adult guard keyword input state
  let newAdultKeyword = $state('');
  let newAdultIsRegex = $state(false);

  const titleParserMetaList = $derived(
    (localTitleParsers ?? runtimeDefaults.title_parsers) && (localTitleParsers ?? runtimeDefaults.title_parsers)!.length > 0
      ? (localTitleParsers ?? runtimeDefaults.title_parsers)!
      : [
          { id: 'builtin', label: 'Built-in (Default)', available: true, install_hint: '', can_install: false },
          { id: 'guessit', label: 'GuessIt', available: false, install_hint: 'pip install guessit', can_install: false },
          { id: 'aniparse', label: 'Aniparse', available: false, install_hint: 'pip install aniparse', can_install: false },
          { id: 'anitopy', label: 'Anitopy', available: false, install_hint: 'pip install anitopy', can_install: false },
          { id: 'ptt', label: 'PTT / Parsett', available: false, install_hint: 'pip install parsett', can_install: false },
          { id: 'ptn', label: 'PTN', available: false, install_hint: 'pip install parse-torrent-name', can_install: false },
          { id: 'custom', label: 'Custom Python Module', available: true, install_hint: '', can_install: false },
        ]
  );

  const titleParserOptions = $derived<SelectOption[]>(
    titleParserMetaList.map((p) => ({
      value: p.id,
      label: p.available ? p.label : `${p.label} (Not installed)`,
    }))
  );

  const canAddFallbackParser = $derived(
    (settings.general.title_parsers?.length ?? 1) < titleParserMetaList.length
  );

  const selectedTitleParserMeta = $derived(
    titleParserMetaList.find((p) => p.id === (settings.general.title_parsers?.[0] ?? settings.general.title_parser ?? 'builtin'))
  );

  const adultCategoryOptions = $derived<SelectOption[]>(
    settings.categories.map((c) => ({ value: c.id, label: c.name }))
  );

  function parserMetaById(pid: string): TitleParserOptionInfo | undefined {
    return titleParserMetaList.find((p) => p.id === pid);
  }

  function parserDescById(pid: string): string {
    switch (pid || 'builtin') {
      case 'guessit':
        return m.classifiers_parser_desc_guessit();
      case 'aniparse':
        return m.classifiers_parser_desc_aniparse();
      case 'anitopy':
        return m.classifiers_parser_desc_anitopy();
      case 'ptt':
        return m.classifiers_parser_desc_ptt();
      case 'ptn':
        return m.classifiers_parser_desc_ptn();
      case 'custom':
        return m.classifiers_parser_desc_custom();
      default:
        return m.classifiers_parser_desc_builtin();
    }
  }

  function titleParserOptionsForIndex(idx: number): SelectOption[] {
    const chain = settings.general.title_parsers ?? [settings.general.title_parser || 'builtin'];
    const current = chain[idx];
    const usedElsewhere = new Set(chain.filter((_, i) => i !== idx));
    return titleParserOptions.filter((opt) => opt.value === current || !usedElsewhere.has(opt.value));
  }

  function syncPrimaryTitleParser(nextChain: string[]) {
    const clean = nextChain.length > 0 ? nextChain : ['builtin'];
    settings.general.title_parsers = clean;
    settings.general.title_parser = clean[0];
  }

  function updateTitleParserAt(idx: number, nextId: string) {
    const chain = [...(settings.general.title_parsers ?? [settings.general.title_parser || 'builtin'])];
    chain[idx] = nextId;
    syncPrimaryTitleParser(chain);
  }

  function addFallbackTitleParser() {
    const chain = [...(settings.general.title_parsers ?? [settings.general.title_parser || 'builtin'])];
    const used = new Set(chain);
    const nextMeta =
      titleParserMetaList.find((p) => !used.has(p.id) && p.available) ??
      titleParserMetaList.find((p) => !used.has(p.id));
    if (!nextMeta) return;
    chain.push(nextMeta.id);
    syncPrimaryTitleParser(chain);
  }

  function removeTitleParserAt(idx: number) {
    const chain = [...(settings.general.title_parsers ?? [settings.general.title_parser || 'builtin'])];
    if (chain.length <= 1) return;
    chain.splice(idx, 1);
    syncPrimaryTitleParser(chain);
  }

  function moveTitleParser(idx: number, delta: -1 | 1) {
    const chain = [...(settings.general.title_parsers ?? [settings.general.title_parser || 'builtin'])];
    const target = idx + delta;
    if (target < 0 || target >= chain.length) return;
    const [item] = chain.splice(idx, 1);
    chain.splice(target, 0, item);
    syncPrimaryTitleParser(chain);
  }

  async function installTitleParser(parserId: string) {
    installingParserId = parserId;
    try {
      const res = await fetch(`/api/title-parsers/${encodeURIComponent(parserId)}/install`, {
        method: 'POST',
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        if (Array.isArray(data.title_parsers)) {
          localTitleParsers = data.title_parsers;
        }
        ontoast(data.detail || 'Installed!');
      } else {
        ontoast('Install failed: ' + (data.detail || data.error || res.status));
      }
    } catch (err) {
      ontoast('Install error: ' + err);
    } finally {
      installingParserId = null;
    }
  }

  async function validateCustomParser() {
    validatingCustomParser = true;
    customParserCheck = null;
    try {
      const res = await fetch('/api/title-parsers/validate-custom', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: settings.general.custom_title_parser || '' }),
      });
      const data = await res.json();
      if (res.ok) {
        customParserCheck = {
          ok: Boolean(data.ok),
          detail: String(data.detail || (data.ok ? 'Valid module' : 'Validation failed')),
          hooks: Array.isArray(data.hooks) ? data.hooks : [],
        };
      } else {
        customParserCheck = { ok: false, detail: String(data.detail || `HTTP ${res.status}`) };
      }
    } catch {
      customParserCheck = { ok: false, detail: 'Network error while validating module.' };
    } finally {
      validatingCustomParser = false;
    }
  }

  async function runCompareParsers() {
    const sample = compareSample.trim();
    if (!sample) return;
    comparingParsers = true;
    compareError = '';
    try {
      const res = await fetch('/api/title-parsers/compare', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          filename: sample,
          custom_path: settings.general.custom_title_parser || '',
        }),
      });
      const data = await res.json();
      if (res.ok && Array.isArray(data.results)) {
        compareResults = data.results;
      } else {
        compareError = data.detail || `Comparison failed (HTTP ${res.status})`;
      }
    } catch (err) {
      compareError = String(err);
    } finally {
      comparingParsers = false;
    }
  }

  async function testMetadataProvider(svc: 'tmdb' | 'imdb') {
    testingService = { ...testingService, [svc]: true };
    const body: Record<string, string> = {};
    if (svc === 'tmdb') {
      if (secretDrafts['tmdb_read_token']) body.read_token = secretDrafts['tmdb_read_token'];
      if (secretDrafts['tmdb_api_key']) body.api_key = secretDrafts['tmdb_api_key'];
    } else if (svc === 'imdb') {
      if (secretDrafts['omdb_api_key']) body.api_key = secretDrafts['omdb_api_key'];
    }
    try {
      const res = await fetch(`/api/integrations/${svc}/test`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        testServiceResult = {
          ...testServiceResult,
          [svc]: { ok: true, text: data.detail || 'Connected!' },
        };
      } else {
        testServiceResult = {
          ...testServiceResult,
          [svc]: { ok: false, text: data.detail || `Connection failed (HTTP ${res.status})` },
        };
      }
    } catch (err) {
      testServiceResult = {
        ...testServiceResult,
        [svc]: { ok: false, text: `Network error: ${err}` },
      };
    } finally {
      testingService = { ...testingService, [svc]: false };
    }
  }

  function aiSecretMeta(provider: string) {
    switch (provider) {
      case 'jev':
        return { key: 'jev_api_key', label: 'Jev (TypeSafe AI) API Key', desc: 'API key for TypeSafe AI System One.' };
      case 'gemini_decisions':
        return { key: 'gemini_api_key', label: 'Gemini API Key', desc: 'Google AI Studio API key.' };
      case 'anthropic':
        return { key: 'anthropic_api_key', label: 'Anthropic Claude API Key', desc: 'API key from Anthropic Console.' };
      default:
        return { key: 'ai_api_key', label: 'OpenAI / OpenAI-Compatible API Key', desc: 'Optional for local Ollama endpoints.' };
    }
  }

  function modelsKey(p: AIProviderConfig): string {
    return `${p.provider}|${(p.base_url || '').trim()}`;
  }

  function modelOptionsFor(p: AIProviderConfig): SelectOption[] {
    const k = modelsKey(p);
    if (aiModelsLoadingByKey[k]) return [{ value: '', label: 'Loading models...' }];
    const list = aiModelsByKey[k] || [];
    if (!list.length) return [{ value: '', label: 'Unavailable — configure API key' }];
    const opts: SelectOption[] = [{ value: '', label: 'Default (env)' }];
    if (p.model && !list.includes(p.model)) {
      opts.push({ value: p.model, label: `${p.model} (saved)` });
    }
    list.forEach((mItem) => opts.push({ value: mItem, label: mItem }));
    return opts;
  }

  function isModelSelectDisabled(p: AIProviderConfig): boolean {
    const k = modelsKey(p);
    return Boolean(aiModelsLoadingByKey[k]) || (aiModelsByKey[k]?.length ?? 0) === 0;
  }

  function addAiProvider() {
    const next: AIProviderConfig = {
      id: '',
      provider: 'gemini_decisions',
      enabled: true,
      model: '',
      base_url: '',
      prompt_template: DEFAULT_AI_PROMPT,
    };
    settings.ai.providers = [...settings.ai.providers, next];
    onrefreshmodelsfor(next.provider, next.base_url);
  }

  function removeAiProvider(idx: number) {
    if (settings.ai.providers.length <= 1) return;
    settings.ai.providers = settings.ai.providers.filter((_, i) => i !== idx);
  }

  function moveAiProvider(idx: number, delta: -1 | 1) {
    const target = idx + delta;
    if (target < 0 || target >= settings.ai.providers.length) return;
    const copy = [...settings.ai.providers];
    [copy[idx], copy[target]] = [copy[target], copy[idx]];
    settings.ai.providers = copy;
  }

  function isRegexKeyword(kw: string): boolean {
    return kw.length >= 2 && kw.startsWith('/') && kw.endsWith('/');
  }

  function addAdultKeyword() {
    let val = newAdultKeyword.trim();
    if (!val) return;
    if (newAdultIsRegex && !isRegexKeyword(val)) {
      val = `/${val}/`;
    }
    if (!settings.adult_guard.keywords.includes(val)) {
      settings.adult_guard.keywords = [...settings.adult_guard.keywords, val];
    }
    newAdultKeyword = '';
  }
</script>

<div class="space-y-4">
  <!-- Title Parser Backend -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">{m.classifiers_parser_title()}</h2>
      {#if selectedTitleParserMeta}
        <span
          class={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
            selectedTitleParserMeta.available
              ? 'bg-success-soft text-success-ink'
              : 'bg-warn-soft text-warn-ink'
          }`}
        >
          {selectedTitleParserMeta.available ? m.classifiers_parser_ready() : m.classifiers_parser_not_installed_badge()}
        </span>
      {/if}
    </div>
    <p class="mt-1 text-xs text-ink-muted">{m.classifiers_parser_subtitle()}</p>

    <div class="mt-3.5 max-w-xl space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="text-xs font-medium text-ink-secondary">{m.classifiers_parser_pipeline_title()}</span>
        {#if isFromEnv('general.title_parser', settings.general.title_parser)}
          <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
        {/if}
      </div>
      <p class="text-[11px] text-ink-muted">
        {m.classifiers_parser_pipeline_desc()}
      </p>

      <div class="space-y-2.5">
        {#each settings.general.title_parsers as pid, idx (`${pid}-${idx}`)}
          {@const meta = parserMetaById(pid)}
          <div class="rounded-lg border border-line-subtle bg-surface-subtle p-3.5 space-y-2.5">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex flex-wrap items-center gap-1.5">
                <Chip variant={idx === 0 ? 'accent' : 'neutral'} size="xs">
                  {idx === 0 ? m.classifiers_parser_primary_badge() : m.classifiers_parser_fallback_badge({ rank: idx + 1 })}
                </Chip>
                {#if pid === 'custom'}
                  {#if customParserCheck}
                    <Chip variant={customParserCheck.ok ? 'success' : 'danger'} size="xs">
                      {customParserCheck.ok ? m.classifiers_parser_valid() : m.classifiers_parser_invalid()}
                    </Chip>
                  {:else}
                    <Chip variant={settings.general.custom_title_parser?.trim() ? 'neutral' : 'warn'} size="xs">
                      {settings.general.custom_title_parser?.trim() ? m.classifiers_parser_unverified() : m.classifiers_parser_path_required()}
                    </Chip>
                  {/if}
                {:else if meta}
                  <Chip variant={meta.available ? 'success' : 'warn'} size="xs">
                    {meta.available ? m.classifiers_parser_ready() : m.classifiers_parser_not_installed_badge()}
                  </Chip>
                {/if}
              </div>
              <div class="flex items-center gap-1">
                <button
                  type="button"
                  disabled={idx === 0}
                  onclick={() => moveTitleParser(idx, -1)}
                  data-tooltip={m.classifiers_move_up()}
                  class="inline-flex h-7 w-7 items-center justify-center rounded-md border border-line bg-surface text-ink-secondary transition-colors hover:bg-surface-hover disabled:opacity-35"
                >
                  <ArrowUp class="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  disabled={idx === settings.general.title_parsers.length - 1}
                  onclick={() => moveTitleParser(idx, 1)}
                  data-tooltip={m.classifiers_move_down()}
                  class="inline-flex h-7 w-7 items-center justify-center rounded-md border border-line bg-surface text-ink-secondary transition-colors hover:bg-surface-hover disabled:opacity-35"
                >
                  <ArrowDown class="h-3.5 w-3.5" />
                </button>
                {#if settings.general.title_parsers.length > 1}
                  <Button variant="danger" size="xs" onclick={() => removeTitleParserAt(idx)}>
                    {m.btn_remove()}
                  </Button>
                {/if}
              </div>
            </div>

            <div class="flex items-center gap-2">
              <div class="flex-1">
                <SearchableSelect
                  options={titleParserOptionsForIndex(idx)}
                  value={pid}
                  searchable={false}
                  onchange={(val) => updateTitleParserAt(idx, val)}
                />
              </div>
              {#if meta?.repo_url}
                <a
                  href={meta.repo_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  data-tooltip={m.classifiers_parser_repo_tip({ label: meta.label })}
                  aria-label={m.classifiers_parser_repo_tip({ label: meta.label })}
                  class="inline-flex h-[38px] w-[38px] shrink-0 items-center justify-center rounded-lg border border-line bg-surface-muted text-ink-secondary transition-colors hover:border-accent hover:bg-surface-hover-strong hover:text-ink"
                >
                  <svg class="h-4 w-4" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                    <path d="M12 .5C5.65.5.5 5.65.5 12c0 5.08 3.29 9.39 7.86 10.91.58.11.79-.25.79-.56 0-.28-.01-1.02-.02-2-3.2.7-3.88-1.54-3.88-1.54-.52-1.33-1.28-1.69-1.28-1.69-1.05-.72.08-.7.08-.7 1.16.08 1.77 1.19 1.77 1.19 1.03 1.76 2.7 1.25 3.36.96.1-.75.4-1.25.73-1.54-2.55-.29-5.24-1.28-5.24-5.68 0-1.25.45-2.28 1.19-3.08-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.18 1.18a11.1 11.1 0 0 1 5.79 0c2.21-1.49 3.18-1.18 3.18-1.18.63 1.59.23 2.76.11 3.05.74.8 1.19 1.83 1.19 3.08 0 4.41-2.69 5.39-5.26 5.67.41.36.78 1.06.78 2.14 0 1.54-.01 2.79-.01 3.17 0 .31.21.68.8.56A11.51 11.51 0 0 0 23.5 12C23.5 5.65 18.35.5 12 .5Z" />
                  </svg>
                </a>
              {/if}
            </div>
            <span class="block text-[11px] text-ink-muted">{parserDescById(pid)}</span>

            {#if pid === 'custom'}
              <div class="space-y-2 border-t border-line-subtle pt-2.5">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <span class="text-xs font-medium text-ink-secondary">{m.classifiers_parser_custom_path()}</span>
                  {#if isFromEnv('general.custom_title_parser', settings.general.custom_title_parser)}
                    <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
                  {/if}
                </div>
                <span class="block text-[11px] text-ink-muted">{m.classifiers_parser_custom_desc()}</span>
                <div class="flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    value={settings.general.custom_title_parser}
                    oninput={(e) => {
                      settings.general.custom_title_parser = (e.currentTarget as HTMLInputElement).value;
                      customParserCheck = null;
                    }}
                    placeholder="/path/to/my_title_parser.py"
                    class="field-input min-w-[200px] flex-1 font-mono text-xs"
                  />
                  <Button
                    variant="secondary"
                    size="md"
                    disabled={validatingCustomParser || !settings.general.custom_title_parser?.trim()}
                    onclick={() => void validateCustomParser()}
                  >
                    {validatingCustomParser ? m.classifiers_parser_checking() : m.classifiers_parser_validate()}
                  </Button>
                </div>
                {#if customParserCheck}
                  <div
                    class={`rounded-lg px-3 py-2 text-xs ${
                      customParserCheck.ok
                        ? 'bg-success-soft text-success-ink'
                        : 'bg-danger-soft text-danger-ink'
                    }`}
                  >
                    {customParserCheck.detail}
                  </div>
                {/if}
              </div>
            {/if}

            {#if meta && !meta.available && meta.install_hint}
              <div class="flex flex-wrap items-center justify-between gap-2.5 rounded-lg border border-warn/40 bg-warn-soft px-3 py-2 text-xs text-warn-ink">
                <div class="space-y-1">
                  <div>{m.classifiers_parser_not_installed()}</div>
                  <Chip variant="code" shape="tag">{meta.install_hint}</Chip>
                </div>
                {#if meta.can_install}
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={installingParserId !== null}
                    onclick={() => installTitleParser(meta.id)}
                  >
                    {installingParserId === meta.id ? m.btn_installing() : m.btn_install()}
                  </Button>
                {/if}
              </div>
            {/if}
          </div>
        {/each}
      </div>

      {#if canAddFallbackParser}
        <div>
          <Button variant="secondary" size="sm" onclick={addFallbackTitleParser}>
            {m.classifiers_parser_add_fallback()}
          </Button>
        </div>
      {/if}

      <!-- Compare Title Parsers Preview Tool -->
      <div class="rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-3">
        <div>
          <span class="block text-xs font-semibold text-ink">{m.classifiers_compare_title()}</span>
          <span class="block text-[11px] text-ink-muted">
            {m.classifiers_compare_desc()}
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <input
            type="text"
            bind:value={compareSample}
            placeholder="e.g. Whiplash.2014.1080p.BluRay.x264.mkv"
            onkeydown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault();
                void runCompareParsers();
              }
            }}
            class="field-input min-w-[200px] flex-1 font-mono text-xs"
          />
          <Button
            variant="secondary"
            size="md"
            disabled={comparingParsers || !compareSample.trim()}
            onclick={() => void runCompareParsers()}
          >
            {comparingParsers ? m.classifiers_compare_busy() : m.classifiers_compare_btn()}
          </Button>
        </div>
        {#if compareError}
          <div class="rounded-lg bg-danger-soft px-3 py-2 text-xs text-danger-ink">{compareError}</div>
        {/if}
        {#if compareResults.length > 0}
          <div class="overflow-x-auto rounded-lg border border-line-subtle bg-surface">
            <table class="w-full border-collapse text-xs">
              <thead>
                <tr class="border-b border-line-subtle text-left text-[11px] uppercase tracking-wider text-ink-muted">
                  <th class="px-3 py-2">{m.classifiers_compare_col_parser()}</th>
                  <th class="px-3 py-2">{m.classifiers_compare_col_queries()}</th>
                  <th class="px-3 py-2">{m.classifiers_compare_col_year()}</th>
                  <th class="px-3 py-2">{m.classifiers_compare_col_type()}</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-line-subtle">
                {#each compareResults as row (row.id)}
                  <tr>
                    <td class="whitespace-nowrap px-3 py-2 font-medium text-ink">
                      <div class="flex items-center gap-1.5">
                        <span>{row.label}</span>
                        {#if settings.general.title_parsers.includes(row.id)}
                          {@const pRank = settings.general.title_parsers.indexOf(row.id)}
                          <Chip variant={pRank === 0 ? 'accent' : 'neutral'} shape="pill">
                            {pRank === 0 ? m.classifiers_parser_primary_badge() : `#${pRank + 1}`}
                          </Chip>
                        {/if}
                      </div>
                    </td>
                    <td class="px-3 py-2">
                      {#if !row.available}
                        <Chip variant="warn" shape="pill">{m.classifiers_parser_not_installed_badge()}</Chip>
                      {:else if row.error}
                        <span class="text-danger-ink">{row.error}</span>
                      {:else if row.queries.length === 0}
                        <span class="text-ink-muted">—</span>
                      {:else}
                        <div class="flex flex-wrap gap-1">
                          {#each row.queries as q, qi (`${row.id}-${qi}`)}
                            <Chip variant="code" shape="tag">{q}</Chip>
                          {/each}
                        </div>
                      {/if}
                    </td>
                    <td class="whitespace-nowrap px-3 py-2 font-mono text-ink-secondary">
                      {row.available ? (row.year ?? '—') : '—'}
                    </td>
                    <td class="whitespace-nowrap px-3 py-2">
                      {#if row.available}
                        <Chip variant={row.is_tv ? 'accent' : 'neutral'} shape="pill">
                          {row.is_tv ? 'TV' : 'Movie / Other'}
                        </Chip>
                      {:else}
                        <span class="text-ink-muted">—</span>
                      {/if}
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        {/if}
      </div>
    </div>
  </div>

  {#if settings.general.tmdb_enabled && settings.general.imdb_enabled}
    <!-- Primary Metadata Provider Order -->
    <div class="rounded-xl border border-line-subtle bg-surface p-5">
      <h2 class="text-base font-semibold text-accent">{m.classifiers_priority_title()}</h2>
      <p class="mt-1 text-xs text-ink-muted">
        {m.classifiers_priority_desc()}
      </p>
      <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4">
        <div class="flex flex-col gap-1">
          <span class="text-xs font-medium text-ink-secondary">{m.classifiers_priority_order()}</span>
          <SearchableSelect
            options={metadataProviderOrderOptions}
            bind:value={settings.general.metadata_provider_order}
            searchable={false}
          />
        </div>
      </div>
    </div>
  {/if}

  <!-- TMDB Classification (Toggleable Primary Stage) -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">{m.classifiers_tmdb_title()}</h2>
      {#if 'TMDB' in services}
        <StatusBadge connected={Boolean(services['TMDB'])} connectedLabel={m.badge_configured()} disconnectedLabel={m.badge_not_configured()} />
      {/if}
    </div>
    <p class="mt-1 text-xs text-ink-muted">
      {m.classifiers_tmdb_subtitle()}
    </p>

    <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
      <div class="flex items-start gap-2.5">
        <input type="checkbox" bind:checked={settings.general.tmdb_enabled} class="mt-0.5 cursor-pointer accent-accent" />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.classifiers_tmdb_enable()}</span>
          <span class="block text-xs text-ink-muted">{m.classifiers_tmdb_enable_desc()}</span>
        </div>
      </div>

      {#if settings.general.tmdb_enabled}
        <div class="space-y-4 border-t border-line-subtle pt-4">
          <div class="flex flex-col gap-1">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-medium text-ink-secondary">{m.classifiers_tmdb_lang()}</span>
              {#if isFromEnv('general.tmdb_language', settings.general.tmdb_language)}
                <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
              {/if}
            </div>
            <span class="text-[11px] text-ink-muted">{m.classifiers_tmdb_lang_desc()}</span>
            <SearchableSelect
              options={languageOptions}
              bind:value={settings.general.tmdb_language}
              searchable={true}
              searchPlaceholder={m.classifiers_tmdb_search_lang()}
            />
          </div>

          <div class="flex flex-col gap-1">
            <span class="text-xs font-medium text-ink-secondary">{m.classifiers_tmdb_conf()}</span>
            <span class="text-[11px] text-ink-muted">{m.classifiers_tmdb_conf_desc()}</span>
            <input type="number" step="0.05" min="0" max="1" bind:value={settings.general.tmdb_auto_confidence} class="field-input" />
          </div>

          <SecretField
            secretKey="tmdb_read_token"
            label={m.classifiers_tmdb_token_label()}
            description={m.classifiers_tmdb_token_desc()}
            {secrets}
            draftValue={secretDrafts['tmdb_read_token']}
            oninput={(v) => setDraft('tmdb_read_token', v)}
          />
          <SecretField
            secretKey="tmdb_api_key"
            label={m.classifiers_tmdb_apikey_label()}
            description={m.classifiers_tmdb_apikey_desc()}
            {secrets}
            draftValue={secretDrafts['tmdb_api_key']}
            oninput={(v) => setDraft('tmdb_api_key', v)}
          />
          <div class="flex flex-wrap items-center gap-2 pt-1">
            <button
              type="button"
              disabled={Boolean(testingService['tmdb'])}
              onclick={() => void testMetadataProvider('tmdb')}
              class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
            >
              {testingService['tmdb'] ? m.btn_testing() : m.btn_test_connection()}
            </button>
            {#if testServiceResult['tmdb']}
              <span class={`text-xs font-medium ${testServiceResult['tmdb'].ok ? 'text-success-ink' : 'text-danger'}`}>
                {testServiceResult['tmdb'].text}
              </span>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>

  <!-- IMDb Classification (via OMDb API) -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">{m.classifiers_imdb_title()}</h2>
      {#if 'IMDb' in services}
        <StatusBadge connected={Boolean(services['IMDb'])} connectedLabel={m.badge_configured()} disconnectedLabel={m.badge_not_configured()} />
      {/if}
    </div>
    <p class="mt-1 text-xs text-ink-muted">
      {m.classifiers_imdb_subtitle()}
    </p>

    <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
      <div class="flex items-start gap-2.5">
        <input type="checkbox" bind:checked={settings.general.imdb_enabled} class="mt-0.5 cursor-pointer accent-accent" />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.classifiers_imdb_enable()}</span>
          <span class="block text-xs text-ink-muted">{m.classifiers_imdb_enable_desc()}</span>
        </div>
      </div>

      {#if settings.general.imdb_enabled}
        <div class="space-y-4 border-t border-line-subtle pt-4">
          <div class="flex flex-col gap-1">
            <span class="text-xs font-medium text-ink-secondary">{m.classifiers_imdb_conf()}</span>
            <span class="text-[11px] text-ink-muted">{m.classifiers_imdb_conf_desc()}</span>
            <input type="number" step="0.05" min="0" max="1" bind:value={settings.general.imdb_auto_confidence} class="field-input" />
          </div>

          <SecretField
            secretKey="omdb_api_key"
            label={m.classifiers_imdb_key_label()}
            description={m.classifiers_imdb_key_desc()}
            {secrets}
            draftValue={secretDrafts['omdb_api_key']}
            oninput={(v) => setDraft('omdb_api_key', v)}
          />
          <div class="flex flex-wrap items-center gap-2 pt-1">
            <button
              type="button"
              disabled={Boolean(testingService['imdb'])}
              onclick={() => void testMetadataProvider('imdb')}
              class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
            >
              {testingService['imdb'] ? m.btn_testing() : m.btn_test_connection()}
            </button>
            {#if testServiceResult['imdb']}
              <span class={`text-xs font-medium ${testServiceResult['imdb'].ok ? 'text-success-ink' : 'text-danger'}`}>
                {testServiceResult['imdb'].text}
              </span>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>

  <!-- AI Decision Provider (Multi-provider Fallback Chain + Delay/Retry) -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-semibold text-accent">{m.classifiers_ai_title()}</h2>
      {#if 'AI' in services}
        <StatusBadge connected={Boolean(services['AI'])} connectedLabel={m.badge_configured()} disconnectedLabel={m.badge_not_configured()} />
      {/if}
    </div>
    <p class="mt-1 text-xs text-ink-muted">
      {m.classifiers_ai_subtitle()}
    </p>

    <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
      <div class="space-y-4">
        <div class="flex items-start gap-2.5">
          <input
            type="checkbox"
            bind:checked={settings.ai.enabled}
            onchange={() => { if (settings.ai.enabled) onrefreshallmodels(); }}
            class="mt-0.5 cursor-pointer accent-accent"
          />
          <div>
            <span class="block text-xs font-semibold text-ink">{m.classifiers_ai_enable()}</span>
            <span class="block text-xs text-ink-muted">{m.classifiers_ai_enable_desc()}</span>
          </div>
        </div>

        {#if settings.ai.enabled}
          <div class="space-y-4 border-t border-line-subtle pt-4">
            <div class="flex flex-col gap-1">
              <span class="text-xs font-medium text-ink-secondary">{m.classifiers_ai_conf()}</span>
              <span class="text-[11px] text-ink-muted">{m.classifiers_ai_conf_desc()}</span>
              <input type="number" step="0.05" min="0" max="1" bind:value={settings.ai.auto_confidence} class="field-input" />
            </div>

            <div class="flex flex-col gap-1">
              <span class="text-xs font-medium text-ink-secondary">{m.classifiers_ai_delay()}</span>
              <span class="text-[11px] text-ink-muted">{m.classifiers_ai_delay_desc()}</span>
              <input type="number" step="0.1" min="0" max="60" bind:value={settings.ai.request_delay_sec} class="field-input" />
            </div>

            <div class="flex flex-col gap-1">
              <span class="text-xs font-medium text-ink-secondary">{m.classifiers_ai_retry_delay()}</span>
              <span class="text-[11px] text-ink-muted">{m.classifiers_ai_retry_delay_desc()}</span>
              <input type="number" step="0.5" min="0" max="300" bind:value={settings.ai.retry_delay_sec} class="field-input" />
            </div>

            <div class="flex flex-col gap-1">
              <span class="text-xs font-medium text-ink-secondary">{m.classifiers_ai_max_retries()}</span>
              <span class="text-[11px] text-ink-muted">{m.classifiers_ai_max_retries_desc()}</span>
              <input type="number" step="1" min="0" max="10" bind:value={settings.ai.max_retries} class="field-input" />
            </div>
          </div>
        {/if}
      </div>

      {#if settings.ai.enabled}
        <!-- Ordered Provider Fallback Chain -->
        <div class="space-y-3 border-t border-line-subtle pt-4">
          <div class="flex items-center justify-between gap-2">
            <span class="text-xs font-semibold text-ink">{m.classifiers_fallback_chain()}</span>
            <button
              type="button"
              onclick={addAiProvider}
              class="h-[38px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong"
            >
              {m.classifiers_add_provider()}
            </button>
          </div>

          {#each settings.ai.providers as prov, idx (prov.id || `ai-${idx}`)}
            {@const secMeta = aiSecretMeta(prov.provider)}
            <div class="rounded-xl border border-line-subtle bg-surface p-4 space-y-3.5">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <span class="rounded-full bg-accent-soft px-2 py-0.5 text-[11px] font-semibold text-accent-ink">
                    {idx === 0 ? m.classifiers_ai_primary() : m.classifiers_ai_fallback_n({ rank: idx })}
                  </span>
                  <div class="flex items-center gap-1.5 text-xs text-ink-secondary">
                    <input type="checkbox" bind:checked={prov.enabled} class="cursor-pointer accent-accent" />
                    <span>{m.label_enabled()}</span>
                  </div>
                </div>

                <div class="flex items-center gap-1">
                  <button
                    type="button"
                    data-tooltip={m.classifiers_move_up()}
                    disabled={idx === 0}
                    onclick={() => moveAiProvider(idx, -1)}
                    class="flex h-7 w-7 items-center justify-center rounded-md border border-line bg-surface-muted text-ink-secondary transition-colors hover:bg-surface-hover-strong disabled:opacity-35"
                  >
                    <ArrowUp class="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    data-tooltip={m.classifiers_move_down()}
                    disabled={idx === settings.ai.providers.length - 1}
                    onclick={() => moveAiProvider(idx, 1)}
                    class="flex h-7 w-7 items-center justify-center rounded-md border border-line bg-surface-muted text-ink-secondary transition-colors hover:bg-surface-hover-strong disabled:opacity-35"
                  >
                    <ArrowDown class="h-3.5 w-3.5" />
                  </button>
                  {#if settings.ai.providers.length > 1}
                    <button
                      type="button"
                      onclick={() => removeAiProvider(idx)}
                      class="ml-1 rounded-md bg-danger px-2 py-1 text-xs font-semibold text-white transition-colors hover:bg-danger-hover"
                    >
                      {m.btn_remove()}
                    </button>
                  {/if}
                </div>
              </div>

              <div class="flex flex-col gap-1 text-xs text-ink-muted">
                <span class="font-medium text-ink-secondary">{m.classifiers_ai_provider()}</span>
                <SearchableSelect
                  options={AI_PROVIDER_OPTIONS}
                  bind:value={prov.provider}
                  searchable={false}
                  onchange={() => onrefreshmodelsfor(prov.provider, prov.base_url)}
                />
              </div>

              <SecretField
                secretKey={secMeta.key}
                label={secMeta.label}
                description={secMeta.desc}
                {secrets}
                draftValue={secretDrafts[secMeta.key]}
                oninput={(v) => setDraft(secMeta.key, v)}
              />

              {#if ['jev', 'openai_decisions', 'openai_compatible'].includes(prov.provider)}
                <div class="flex flex-col gap-1">
                  <span class="text-xs font-medium text-ink-secondary">{m.classifiers_ai_base_url()}</span>
                  <input
                    type="text"
                    bind:value={prov.base_url}
                    onchange={() => onrefreshmodelsfor(prov.provider, prov.base_url)}
                    placeholder="e.g. https://api.openai.com/v1 or https://api.typesafe.ai/v1/systemone"
                    class="field-input"
                  />
                </div>
              {/if}

              <div class="flex flex-col gap-1 text-xs text-ink-muted">
                <span class="font-medium text-ink-secondary">{m.classifiers_ai_model()}</span>
                <SearchableSelect
                  options={modelOptionsFor(prov)}
                  bind:value={prov.model}
                  searchable={true}
                  searchPlaceholder={m.classifiers_ai_search_models()}
                  disabled={isModelSelectDisabled(prov)}
                />
              </div>

              {#if ['openai_compatible', 'anthropic'].includes(prov.provider)}
                <div>
                  <div class="mb-1.5 flex items-center justify-between gap-2">
                    <span class="text-xs font-semibold text-ink">{m.classifiers_ai_prompt_title()}</span>
                    <button
                      type="button"
                      onclick={() => { prov.prompt_template = DEFAULT_AI_PROMPT; }}
                      class="rounded-lg border border-line bg-surface-muted px-2.5 py-1 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong"
                    >
                      {m.classifiers_ai_reset_default()}
                    </button>
                  </div>
                  <p class="mb-1.5 text-[11px] text-ink-muted">
                    Placeholders <Chip variant="code" shape="tag">{'{categories}'}</Chip> and
                    <Chip variant="code" shape="tag">{'{countries}'}</Chip> are injected dynamically.
                  </p>
                  <textarea
                    bind:value={prov.prompt_template}
                    rows="5"
                    class="field-textarea font-mono text-xs"
                  ></textarea>
                </div>
              {/if}

              <p class="text-[11px] text-ink-muted">{AI_PROVIDER_HINTS[prov.provider] || ''}</p>
            </div>
          {/each}
        </div>
      {/if}
    </div>
  </div>

  <!-- Adult Keyword Guard -->
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <h2 class="text-base font-semibold text-accent">{m.adult_guard_title()}</h2>
    <p class="mt-1 text-xs text-ink-muted">
      {m.adult_guard_subtitle()}
    </p>

    <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
      <div class="flex items-start gap-2.5">
        <input type="checkbox" bind:checked={settings.adult_guard.enabled} class="mt-0.5 cursor-pointer accent-accent" />
        <div>
          <span class="block text-xs font-semibold text-ink">{m.adult_guard_enable()}</span>
          <span class="block text-xs text-ink-muted">{m.adult_guard_enable_desc()}</span>
        </div>
      </div>

      {#if settings.adult_guard.enabled}
        <div class="space-y-4 border-t border-line-subtle pt-4">
          <div class="flex flex-col gap-1 text-xs text-ink-muted">
            <span class="font-medium text-ink-secondary">{m.adult_guard_target()}</span>
            <SearchableSelect options={adultCategoryOptions} bind:value={settings.adult_guard.target_category} searchable={false} />
          </div>

          <div class="flex items-start gap-2.5">
            <input type="checkbox" bind:checked={settings.adult_guard.auto_move} class="mt-0.5 cursor-pointer accent-accent" />
            <div>
              <span class="block text-xs font-semibold text-ink">{m.adult_guard_auto_move()}</span>
              <span class="block text-xs text-ink-muted">{m.adult_guard_auto_move_desc()}</span>
            </div>
          </div>

          <div class="flex items-start gap-2.5">
            <input type="checkbox" bind:checked={settings.adult_guard.skip_external_apis} class="mt-0.5 cursor-pointer accent-accent" />
            <div>
              <span class="block text-xs font-semibold text-ink">{m.adult_guard_skip_api()}</span>
              <span class="block text-xs text-ink-muted">{m.adult_guard_skip_api_desc()}</span>
            </div>
          </div>

          <div class="space-y-2 border-t border-line-subtle pt-4">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-medium text-ink-secondary">{m.adult_guard_keywords()}</span>
              {#if runtimeDefaults.default_adult_keywords && runtimeDefaults.default_adult_keywords.length > 0}
                <button
                  type="button"
                  onclick={() => {
                    settings.adult_guard.keywords = [...(runtimeDefaults.default_adult_keywords ?? [])];
                  }}
                  class="text-[11px] font-semibold text-accent hover:underline"
                >
                  {m.adult_guard_reset()}
                </button>
              {/if}
            </div>
            <span class="block text-[11px] text-ink-muted">
              {m.adult_guard_keywords_desc()}
            </span>

            <div class="flex flex-wrap gap-1.5">
              {#each settings.adult_guard.keywords as kw, idx (`${kw}-${idx}`)}
                {@const isRe = isRegexKeyword(kw)}
                <span
                  class={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 font-mono text-[11px] ${
                    isRe
                      ? 'border-accent/40 bg-accent-soft text-accent-ink'
                      : 'border-line bg-surface-muted text-ink-secondary'
                  }`}
                >
                  {#if isRe}
                    <span class="rounded bg-accent/15 px-1 text-[9px] font-bold uppercase tracking-wider text-accent">RE</span>
                  {/if}
                  <span>{kw}</span>
                  <button
                    type="button"
                    aria-label={`Remove ${kw}`}
                    onclick={() => {
                      settings.adult_guard.keywords = settings.adult_guard.keywords.filter((_, i) => i !== idx);
                    }}
                    class="ml-0.5 text-ink-muted hover:text-danger-ink"
                  >
                    ×
                  </button>
                </span>
              {/each}
            </div>

            <div class="flex gap-2">
              <input
                type="text"
                bind:value={newAdultKeyword}
                onkeydown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    addAdultKeyword();
                  }
                }}
                placeholder={m.adult_guard_keywords_placeholder()}
                class="field-input flex-1 font-mono text-xs"
              />
              <button
                type="button"
                data-tooltip={m.adult_guard_regex_tip()}
                aria-pressed={newAdultIsRegex}
                onclick={() => { newAdultIsRegex = !newAdultIsRegex; }}
                class={`h-[38px] shrink-0 rounded-lg border px-2.5 font-mono text-xs font-bold transition-colors ${
                  newAdultIsRegex
                    ? 'border-accent bg-accent-soft text-accent-ink'
                    : 'border-line bg-surface-muted text-ink-muted hover:bg-surface-hover-strong hover:text-ink'
                }`}
              >
                .*
              </button>
              <button
                type="button"
                onclick={addAdultKeyword}
                class="h-[38px] shrink-0 rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong"
              >
                {m.btn_add()}
              </button>
            </div>
          </div>
        </div>
      {/if}
    </div>
  </div>
</div>
