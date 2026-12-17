<script lang="ts">
  import { onMount } from 'svelte';
  import { ArrowDown, ArrowUp, ChevronDown } from 'lucide-svelte';
  import Button from '../components/Button.svelte';
  import Chip from '../components/Chip.svelte';
  import EmojiPicker from '../components/EmojiPicker.svelte';
  import Modal from '../components/Modal.svelte';
  import MultiSelect from '../components/MultiSelect.svelte';
  import PasswordInput from '../components/PasswordInput.svelte';
  import SearchableSelect from '../components/SearchableSelect.svelte';
  import SecretField from '../components/SecretField.svelte';
  import StatusBadge from '../components/StatusBadge.svelte';
  import LiveLogsView from './LiveLogsView.svelte';
  import { buildUiLanguageOptions } from '../i18n';
  import * as m from '../../paraglide/messages';
  import {
    AI_PROVIDER_HINTS,
    AI_PROVIDER_OPTIONS,
    DEFAULT_AI_PROMPT,
    NOTIF_SCHEMAS,
    type AIProviderConfig,
    type CategoryRule,
    type GenreInfo,
    type LogEntry,
    type NotificationProvider,
    type PlexLibraryInfo,
    type RuntimeDefaults,
    type SecretSummary,
    type SelectOption,
    type SettingsData,
    type TitleParserOptionInfo,
  } from '../types';

  interface Props {
    settings: SettingsData;
    secretDrafts: Record<string, string>;
    secrets: SecretSummary[];
    services: Record<string, boolean>;
    updateAvailable?: boolean;
    runtimeDefaults: RuntimeDefaults;
    countryOptions: SelectOption[];
    countryCodeByName: Record<string, string>;
    languageOptions: SelectOption[];
    genreList: GenreInfo[];
    isDirty: boolean;
    saving: boolean;
    aiModelsByKey: Record<string, string[]>;
    aiModelsLoadingByKey: Record<string, boolean>;
    logs: LogEntry[];
    sseConnected: boolean;
    onconnectlogs: () => void;
    onclearlogs: () => void;
    onsave: () => Promise<boolean>;
    ondiscard: () => void;
    onrefreshmodelsfor: (provider: string, baseUrl?: string) => Promise<void>;
    onrefreshallmodels: () => Promise<void>;
    ontoast: (msg: string) => void;
  }

  let {
    settings = $bindable(),
    secretDrafts = $bindable(),
    secrets,
    services,
    updateAvailable = false,
    runtimeDefaults,
    countryOptions,
    countryCodeByName,
    languageOptions,
    genreList,
    isDirty,
    saving,
    aiModelsByKey,
    aiModelsLoadingByKey,
    logs,
    sseConnected,
    onconnectlogs,
    onclearlogs,
    onsave,
    ondiscard,
    onrefreshmodelsfor,
    onrefreshallmodels,
    ontoast,
  }: Props = $props();

  const uiLanguageOptions: SelectOption[] = buildUiLanguageOptions();

  const countryCodeOptions = $derived<SelectOption[]>(
    countryOptions.map((opt) => ({
      value: countryCodeByName[opt.value] || opt.value,
      label: opt.label,
    }))
  );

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

  function hasPathTokens(folder: string | undefined): boolean {
    const s = folder ?? '';
    return s.includes('{') && s.includes('}');
  }

  function appendDestToken(cat: CategoryRule, token: string) {
    const cur = (cat.folder || '').replace(/\/+$/, '');
    cat.folder = cur ? `${cur}/${token}` : token;
  }

  let dragOverCatKey = $state<string | null>(null);
  let dragOverFolderCatKey = $state<string | null>(null);

  const titleFolderTokens = [
    { token: '{title}', title: 'Matched Title', example: 'Whiplash' },
    { token: '{original_title}', title: 'Original Title', example: 'Whiplash / 기생충' },
    { token: '{year}', title: 'Release Year', example: '2014' },
    { token: '{tmdb_id}', title: 'TMDB ID', example: '244786 (for {tmdb-{tmdb_id}})' },
    { token: '{imdb_id}', title: 'IMDb ID', example: 'tt2582802 (for {imdb-{imdb_id}})' },
    { token: '{country}', title: 'Origin Country', example: 'United States' },
    { token: '{original_name}', title: 'Original Name', example: 'Whiplash.2014.1080p.BluRay.x264' },
  ];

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

  function renderPathPreview(template: string, sampleIdx: 0 | 1): string {
    const home = (settings.general.home_country || 'United States').trim();
    const homeCode = countryCodeByName[home] || 'KR';
    const isUsHome = homeCode === 'US';
    const otherName = isUsHome ? 'South Korea' : 'United States';
    const otherCode = isUsHome ? 'KR' : 'US';
    const uiLang = (settings.general.tmdb_language || 'en-US').trim();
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

  function isFromEnv(fieldKey: string, currentValue: string | undefined): boolean {
    const ev = runtimeDefaults.env_values?.[fieldKey];
    return Boolean(ev && (currentValue ?? '').trim() === ev);
  }

  const VALID_SUB_TABS = ['categories', 'classifiers', 'general', 'integrations', 'notifications', 'logs', 'about'] as const;
  type SettingsSubTab = (typeof VALID_SUB_TABS)[number];

  function parseSubTabFromHash(): SettingsSubTab {
    const parts = window.location.hash.replace(/^#\/?/, '').split('/');
    const raw = (parts[0]?.toLowerCase() === 'settings' ? parts[1] : '')?.toLowerCase() ?? '';
    if ((VALID_SUB_TABS as readonly string[]).includes(raw)) {
      return raw as SettingsSubTab;
    }
    return 'categories';
  }

  let subTab = $state<SettingsSubTab>(parseSubTabFromHash());
  $effect(() => {
    const target = `#settings/${subTab}`;
    if (window.location.hash !== target) {
      history.replaceState(null, '', target);
    }
    if (subTab === 'logs') {
      onconnectlogs();
    }
  });
  let pendingSubTab = $state<typeof subTab | null>(null);
  let collapsedCats = $state<Record<string, boolean>>({});
  let advancedOpenCats = $state<Record<string, boolean>>({});
  let newCategoryPreset = $state('');
  let newNotifType = $state('');
  let testingNotifIdx = $state<number | null>(null);
  let testingBotId = $state<string | null>(null);
  let detectingTelegramChatId = $state(false);

  function generateNtfyTopic(): string {
    const bytes = new Uint8Array(8);
    crypto.getRandomValues(bytes);
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
    return `movarr-${hex}`;
  }

  async function detectTelegramChatId() {
    detectingTelegramChatId = true;
    try {
      const payload: Record<string, string> = {};
      if (secretDrafts['telegram_bot_token']) {
        payload.bot_token = secretDrafts['telegram_bot_token'];
      }
      const res = await fetch('/api/bots/telegram/detect-chat-id', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (res.ok && data.ok && data.chat_id) {
        settings.interactive_bots.telegram.chat_id = String(data.chat_id);
        ontoast(data.detail || `Detected Chat ID: ${data.chat_id}`);
      } else {
        ontoast('Detect failed: ' + (data.detail || res.status));
      }
    } catch (err) {
      ontoast('Detect error: ' + err);
    } finally {
      detectingTelegramChatId = false;
    }
  }
  let newAdultKeyword = $state('');
  let newAdultIsRegex = $state(false);
  let plexLibraries = $state<PlexLibraryInfo[]>([]);
  let loadingPlexLibraries = $state(false);
  let installingParserId = $state<string | null>(null);
  let localTitleParsers = $state<RuntimeDefaults['title_parsers'] | null>(null);

  const categorySelectOptions = $derived<SelectOption[]>(
    settings.categories.map((c) => ({ value: c.id, label: c.name }))
  );

  const tokenCategorySelectOptions = $derived<SelectOption[]>(
    settings.categories
      .filter((c) => hasPathTokens(c.folder))
      .map((c) => ({ value: c.id, label: `${c.name} (${c.folder})` }))
  );

  const plexTvLibraryOptions = $derived<SelectOption[]>(
    plexLibraries
      .filter((lib) => lib.type === 'show')
      .map((lib) => ({ value: lib.key, label: `${lib.title} (#${lib.key})` }))
  );

  async function fetchPlexLibraries() {
    loadingPlexLibraries = true;
    try {
      const res = await fetch('/api/plex/libraries');
      if (res.ok) {
        const data = await res.json();
        plexLibraries = Array.isArray(data.libraries) ? data.libraries : [];
      }
    } catch {
      // ignore
    } finally {
      loadingPlexLibraries = false;
    }
  }

  function addPlexTvMapping() {
    const mappings = settings.integrations.plex.tv_sync_mappings ?? [];
    settings.integrations.plex.tv_sync_mappings = [
      ...mappings,
      {
        category_id: '',
        section_key: '',
        section_title: '',
      },
    ];
  }

  function removePlexTvMapping(idx: number) {
    settings.integrations.plex.tv_sync_mappings = (settings.integrations.plex.tv_sync_mappings ?? []).filter(
      (_, i) => i !== idx
    );
  }

  function addArrRule(serviceKey: 'radarr' | 'sonarr') {
    const existing = settings.integrations[serviceKey].rules ?? [];
    settings.integrations[serviceKey].rules = [
      ...existing,
      { category_id: '', countries: [] },
    ];
  }

  function removeArrRule(serviceKey: 'radarr' | 'sonarr', idx: number) {
    settings.integrations[serviceKey].rules = (settings.integrations[serviceKey].rules ?? []).filter(
      (_, i) => i !== idx
    );
  }

  let prevPlexConnected = $state(false);
  $effect(() => {
    const connected = Boolean(services['Plex']);
    if (connected && !prevPlexConnected && settings.integrations.plex.enabled) {
      fetchPlexLibraries();
    }
    prevPlexConnected = connected;
  });

  let aboutInfo = $state<Record<string, string | boolean> | null>(null);
  let loadingAbout = $state(false);

  // Title parser comparison preview state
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

  // Integration connection test state (tests current form URL + unsaved secret drafts directly)
  type IntegrationServiceId = 'plex' | 'radarr' | 'sonarr' | 'transmission' | 'qbittorrent' | 'tmdb' | 'imdb';
  let testingService = $state<Record<string, boolean>>({});
  let testServiceResult = $state<Record<string, { ok: boolean; text: string }>>({});
  let plexAuthWaiting = $state(false);
  let plexAuthUrl = $state('');
  let plexAuthPollTimer: number | null = null;

  function stopPlexAuthPolling() {
    if (plexAuthPollTimer !== null) {
      window.clearInterval(plexAuthPollTimer);
      plexAuthPollTimer = null;
    }
    plexAuthWaiting = false;
  }

  async function startPlexSignIn() {
    stopPlexAuthPolling();
    plexAuthWaiting = true;
    plexAuthUrl = '';
    const popup = window.open('about:blank', '_blank');
    try {
      const res = await fetch('/api/integrations/plex/pin', { method: 'POST' });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        if (popup && !popup.closed) popup.close();
        plexAuthWaiting = false;
        ontoast('Plex sign-in failed: ' + (data.detail || res.status));
        return;
      }
      plexAuthUrl = String(data.auth_url);
      if (popup && !popup.closed) {
        popup.location.href = plexAuthUrl;
      } else {
        window.open(plexAuthUrl, '_blank', 'noopener');
      }
      const pinId = data.pin_id;
      const code = String(data.code);
      const clientId = String(data.client_id);
      const deadline = Date.now() + 120_000;
      plexAuthPollTimer = window.setInterval(() => {
        if (Date.now() > deadline) {
          stopPlexAuthPolling();
          ontoast(m.int_plex_login_expired());
          return;
        }
        void (async () => {
          try {
            const r = await fetch(
              `/api/integrations/plex/pin/${encodeURIComponent(String(pinId))}?code=${encodeURIComponent(code)}&client_id=${encodeURIComponent(clientId)}`
            );
            if (!r.ok) return;
            const d = await r.json();
            if (d.status === 'authorized' && d.token) {
              setDraft('plex_token', String(d.token));
              stopPlexAuthPolling();
              ontoast(m.int_plex_token_received());
            } else if (d.status === 'expired') {
              stopPlexAuthPolling();
              ontoast(m.int_plex_login_expired());
            }
          } catch {
            // Ignore transient poll errors
          }
        })();
      }, 2000);
    } catch (err) {
      if (popup && !popup.closed) popup.close();
      plexAuthWaiting = false;
      ontoast('Plex sign-in error: ' + err);
    }
  }

  async function testIntegration(svc: IntegrationServiceId) {
    testingService = { ...testingService, [svc]: true };
    const body: Record<string, string> = {};
    if (svc === 'plex') {
      body.url = settings.integrations.plex.url || '';
      if (secretDrafts['plex_token']) body.token = secretDrafts['plex_token'];
    } else if (svc === 'radarr') {
      body.url = settings.integrations.radarr.url || '';
      if (secretDrafts['radarr_api_key']) body.api_key = secretDrafts['radarr_api_key'];
    } else if (svc === 'sonarr') {
      body.url = settings.integrations.sonarr.url || '';
      if (secretDrafts['sonarr_api_key']) body.api_key = secretDrafts['sonarr_api_key'];
    } else if (svc === 'transmission') {
      body.url = settings.integrations.transmission.url || '';
      if (secretDrafts['transmission_user']) body.user = secretDrafts['transmission_user'];
      if (secretDrafts['transmission_pass']) body.password = secretDrafts['transmission_pass'];
    } else if (svc === 'qbittorrent') {
      body.url = settings.integrations.qbittorrent.url || '';
      if (secretDrafts['qbittorrent_api_key']) body.api_key = secretDrafts['qbittorrent_api_key'];
      if (secretDrafts['qbittorrent_user']) body.user = secretDrafts['qbittorrent_user'];
      if (secretDrafts['qbittorrent_pass']) body.password = secretDrafts['qbittorrent_pass'];
    } else if (svc === 'tmdb') {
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

  async function loadAboutInfo() {
    loadingAbout = true;
    try {
      const res = await fetch('/api/about');
      if (res.ok) aboutInfo = await res.json();
    } catch {
      // ignore transient error
    } finally {
      loadingAbout = false;
    }
  }

  $effect(() => {
    if (subTab === 'about' && !aboutInfo && !loadingAbout) {
      void loadAboutInfo();
    }
  });

  $effect(() => {
    if (subTab === 'integrations' && settings.integrations.plex.enabled && plexLibraries.length === 0) {
      fetchPlexLibraries();
    }
  });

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

  const categoryPresetOptions: SelectOption[] = [
    { value: 'movie', label: '🎬 Movies' },
    { value: 'tv_live', label: '📺 TV Shows' },
    { value: 'tv_anime', label: '✨ Animations' },
    { value: 'anime_movie', label: '🎞️ Anime Movies' },
    { value: 'kdrama', label: '🇰🇷 K-Drama' },
    { value: 'variety', label: '🎤 Variety / Reality' },
    { value: 'documentary', label: '🌍 Documentary' },
    { value: 'scifi_fantasy', label: '🚀 Sci-Fi & Fantasy' },
    { value: 'horror_thriller', label: '👻 Horror / Thriller' },
    { value: 'comedy', label: '😂 Stand-up / Comedy' },
    { value: 'kids', label: '🧸 Kids / Family' },
    { value: 'music', label: '🎵 Music / Concert' },
    { value: 'news', label: '📰 News / Current Affairs' },
    { value: 'adult', label: '🔞 Adult' },
    { value: 'others', label: '📦 Others' },
    { value: 'custom', label: '📁 Custom (Blank)' },
  ];

  const countryExamples = $derived.by(() => {
    const home = settings.general.home_country || 'United States';
    const homeCode = countryCodeByName[home] || 'KR';
    const secondCode = homeCode === 'US' ? 'KR' : 'US';
    const secondName = homeCode === 'US' ? 'South Korea' : 'United States';
    let homeLang = 'en';
    let secondLang = secondCode === 'KR' ? 'ko' : 'en';
    let loc1 = home;
    let loc2 = secondName;
    try {
      homeLang = new Intl.Locale(`und-${homeCode}`).maximize().language || 'en';
      secondLang = new Intl.Locale(`und-${secondCode}`).maximize().language || 'en';
      const dn = new Intl.DisplayNames([homeLang], { type: 'region' });
      loc1 = dn.of(homeCode) || home;
      loc2 = dn.of(secondCode) || secondName;
    } catch {
      // fallback
    }
    return {
      english: `${home}, ${secondName}, ...`,
      localized: `${loc1}, ${loc2}, ...`,
      iso: `${homeCode}, ${secondCode}, ...`,
      locale: `${homeLang}-${homeCode}, ${secondLang}-${secondCode}, ...`,
    };
  });

  const countryFolderFormatOptions = $derived<SelectOption[]>([
    { value: 'none', label: 'Disabled (no country subfolder)' },
    { value: 'english_name', label: `Country Name (e.g. ${countryExamples.english})` },
    { value: 'localized_name', label: `Localized Country Name — follows Home Country (e.g. ${countryExamples.localized})` },
    { value: 'iso_code', label: `ISO Country Code (e.g. ${countryExamples.iso})` },
    { value: 'locale_code', label: `Locale Code (e.g. ${countryExamples.locale})` },
    { value: 'domestic_foreign', label: 'Domestic / Foreign (based on Home Country)' },
  ]);

  const moveBackendOptions: SelectOption[] = [
    { value: 'local', label: 'Local Move (local)' },
    { value: 'symlink', label: 'Symlink — Keep Seeding (symlink)' },
    { value: 'ssh_linux', label: 'Remote SSH — Linux (ssh_linux)' },
    { value: 'ssh_windows', label: 'Remote SSH — Windows (ssh_windows)' },
  ];

  const metadataProviderOrderOptions: SelectOption[] = [
    { value: 'tmdb_first', label: 'TMDB primary, IMDb fallback (TMDB → IMDb)' },
    { value: 'imdb_first', label: 'IMDb primary, TMDB fallback (IMDb → TMDB)' },
  ];

  const primaryDownloaderOptions: SelectOption[] = [
    { value: 'transmission', label: 'Transmission' },
    { value: 'qbittorrent', label: 'qBittorrent' },
  ];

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

  const mediaTypeOptions: SelectOption[] = [
    { value: 'any', label: 'Any (Movie or TV)' },
    { value: 'movie', label: 'Movie' },
    { value: 'tv', label: 'TV Show' },
  ];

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

  function getFolderMode(cat: CategoryRule): 'keep' | 'rename' | 'wrap' {
    return (cat.folder_mode ?? (cat.rename_title_folder ? 'rename' : 'keep')) as 'keep' | 'rename' | 'wrap';
  }

  function folderModeDesc(mode: 'keep' | 'rename' | 'wrap'): string {
    if (mode === 'rename') return m.cat_folder_mode_desc_rename();
    if (mode === 'wrap') return m.cat_folder_mode_desc_wrap();
    return m.cat_folder_mode_desc_keep();
  }

  const arrTypeOptions: SelectOption[] = [
    { value: 'none', label: 'none' },
    { value: 'radarr', label: 'radarr' },
    { value: 'sonarr', label: 'sonarr' },
  ];

  const notifTypeOptions: SelectOption[] = Object.entries(NOTIF_SCHEMAS).map(([value, s]) => ({
    value,
    label: s.label,
  }));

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

  const titleParserOptions = $derived<SelectOption[]>(
    titleParserMetaList.map((p) => ({
      value: p.id,
      label: p.available ? p.label : `${p.label} (Not installed)`,
    }))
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

  let validatingCustomParser = $state(false);
  let customParserCheck = $state<{ ok: boolean; detail: string; hooks?: string[] } | null>(null);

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

  const canAddFallbackParser = $derived(
    (settings.general.title_parsers?.length ?? 1) < titleParserMetaList.length
  );

  const selectedTitleParserMeta = $derived(
    titleParserMetaList.find((p) => p.id === (settings.general.title_parsers?.[0] ?? settings.general.title_parser ?? 'builtin'))
  );

  const selectedTitleParserDesc = $derived.by(() => {
    switch (settings.general.title_parser || 'builtin') {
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
  });

  const adultCategoryOptions = $derived<SelectOption[]>(
    settings.categories.map((c) => ({ value: c.id, label: c.name }))
  );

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
    list.forEach((m) => opts.push({ value: m, label: m }));
    return opts;
  }

  function isModelSelectDisabled(p: AIProviderConfig): boolean {
    const k = modelsKey(p);
    return Boolean(aiModelsLoadingByKey[k]) || (aiModelsByKey[k]?.length ?? 0) === 0;
  }

  function setDraft(key: string, val: string) {
    secretDrafts = { ...secretDrafts, [key]: val };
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

  function switchSubTab(tab: typeof subTab) {
    if (tab === subTab) return;
    if (isDirty) {
      pendingSubTab = tab;
      return;
    }
    subTab = tab;
    if (tab === 'logs') onconnectlogs();
  }

  function discardSubTabChange() {
    ondiscard();
    const target = pendingSubTab;
    pendingSubTab = null;
    if (target) {
      subTab = target;
      if (target === 'logs') onconnectlogs();
    }
  }

  async function saveSubTabChange() {
    const ok = await onsave();
    if (!ok) return;
    const target = pendingSubTab;
    pendingSubTab = null;
    if (target) {
      subTab = target;
      if (target === 'logs') onconnectlogs();
    }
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

  function isAdvancedOpen(cat: CategoryRule, idx: number): boolean {
    return advancedOpenCats[catKey(cat, idx)] ?? false;
  }

  function toggleAdvanced(cat: CategoryRule, idx: number) {
    const k = catKey(cat, idx);
    advancedOpenCats = { ...advancedOpenCats, [k]: !isAdvancedOpen(cat, idx) };
  }

  function buildCategoryFromPreset(preset: string): CategoryRule {
    if (preset === 'movie') {
      return {
        id: '',
        name: 'Movies',
        emoji: '🎬',
        folder: 'Movies',
        tmdb_rule: { enabled: true, media_type: 'movie', include_genres: [], exclude_genres: [], countries: [], adult: 'exclude' },
        country_folder_format: 'english_name',
        write_plexmatch: true,
        plex_sync_subfolders: false,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: 'Live-action films OR standalone animated feature films (theatrical anime movies).',
      };
    }
    if (preset === 'tv_live') {
      return {
        id: '',
        name: 'TV Shows',
        emoji: '📺',
        folder: 'TV Shows',
        tmdb_rule: { enabled: true, media_type: 'tv', include_genres: [], exclude_genres: ['Animation'], countries: [], adult: 'exclude' },
        country_folder_format: 'english_name',
        write_plexmatch: true,
        plex_sync_subfolders: true,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: 'Live-action TV series, dramas, reality/variety shows, or documentaries.',
      };
    }
    if (preset === 'tv_anime') {
      return {
        id: '',
        name: 'Animations',
        emoji: '✨',
        folder: 'Animations',
        tmdb_rule: { enabled: true, media_type: 'tv', include_genres: ['Animation'], exclude_genres: [], countries: [], adult: 'exclude' },
        country_folder_format: 'english_name',
        write_plexmatch: true,
        plex_sync_subfolders: true,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: 'Regular TV anime series, multi-episode anime, or anime OVAs (NOT standalone theatrical movies, NOT explicit hentai).',
      };
    }
    if (preset === 'anime_movie') {
      return {
        id: '',
        name: 'Anime Movies',
        emoji: '🎞️',
        folder: 'Anime Movies',
        tmdb_rule: { enabled: true, media_type: 'movie', include_genres: ['Animation'], exclude_genres: [], countries: [], adult: 'exclude' },
        country_folder_format: 'english_name',
        write_plexmatch: true,
        plex_sync_subfolders: false,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: 'Standalone animated feature films or theatrical anime movies (NOT multi-episode TV anime).',
      };
    }
    if (preset === 'kdrama') {
      return {
        id: '',
        name: 'K-Drama',
        emoji: '🇰🇷',
        folder: 'K-Drama',
        tmdb_rule: { enabled: true, media_type: 'tv', include_genres: [], exclude_genres: ['Animation', 'Reality', 'Talk'], countries: ['South Korea'], adult: 'exclude' },
        country_folder_format: 'none',
        write_plexmatch: true,
        plex_sync_subfolders: false,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: 'South Korean scripted live-action TV dramas and series (NOT variety/reality shows, NOT animation).',
      };
    }
    if (preset === 'variety') {
      return {
        id: '',
        name: 'Variety / Reality',
        emoji: '🎤',
        folder: 'Variety',
        tmdb_rule: { enabled: true, media_type: 'tv', include_genres: ['Reality', 'Talk'], exclude_genres: [], countries: [], adult: 'exclude' },
        country_folder_format: 'english_name',
        write_plexmatch: true,
        plex_sync_subfolders: true,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: 'Reality shows, variety programs, game shows, or talk shows.',
      };
    }
    if (preset === 'documentary') {
      return {
        id: '',
        name: 'Documentary',
        emoji: '🌍',
        folder: 'Documentary',
        tmdb_rule: { enabled: true, media_type: 'any', include_genres: ['Documentary'], exclude_genres: [], countries: [], adult: 'exclude' },
        country_folder_format: 'none',
        write_plexmatch: true,
        plex_sync_subfolders: false,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: 'Documentary films, docuseries, or nature/history/science documentaries.',
      };
    }
    if (preset === 'scifi_fantasy') {
      return {
        id: '',
        name: 'Sci-Fi & Fantasy',
        emoji: '🚀',
        folder: 'Sci-Fi & Fantasy',
        tmdb_rule: { enabled: true, media_type: 'any', include_genres: ['Science Fiction', 'Fantasy', 'Sci-Fi & Fantasy'], exclude_genres: [], countries: [], adult: 'exclude' },
        country_folder_format: 'none',
        write_plexmatch: true,
        plex_sync_subfolders: false,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: 'Science fiction, cyberpunk, space opera, or fantasy movies and series.',
      };
    }
    if (preset === 'horror_thriller') {
      return {
        id: '',
        name: 'Horror / Thriller',
        emoji: '👻',
        folder: 'Horror & Thriller',
        tmdb_rule: { enabled: true, media_type: 'any', include_genres: ['Horror', 'Thriller'], exclude_genres: [], countries: [], adult: 'exclude' },
        country_folder_format: 'none',
        write_plexmatch: true,
        plex_sync_subfolders: false,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: 'Horror, slasher, supernatural suspense, or psychological thriller titles.',
      };
    }
    if (preset === 'comedy') {
      return {
        id: '',
        name: 'Stand-up / Comedy',
        emoji: '😂',
        folder: 'Comedy',
        tmdb_rule: { enabled: true, media_type: 'any', include_genres: ['Comedy'], exclude_genres: [], countries: [], adult: 'exclude' },
        country_folder_format: 'none',
        write_plexmatch: true,
        plex_sync_subfolders: false,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: 'Stand-up comedy specials, sitcoms, or comedy films.',
      };
    }
    if (preset === 'kids') {
      return {
        id: '',
        name: 'Kids / Family',
        emoji: '🧸',
        folder: 'Kids',
        tmdb_rule: { enabled: true, media_type: 'any', include_genres: ['Kids', 'Family'], exclude_genres: [], countries: [], adult: 'exclude' },
        country_folder_format: 'none',
        write_plexmatch: true,
        plex_sync_subfolders: false,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: 'Children shows, kids animations, or family-friendly programs.',
      };
    }
    if (preset === 'music') {
      return {
        id: '',
        name: 'Music / Concert',
        emoji: '🎵',
        folder: 'Music',
        tmdb_rule: { enabled: true, media_type: 'any', include_genres: ['Music'], exclude_genres: [], countries: [], adult: 'exclude' },
        country_folder_format: 'none',
        write_plexmatch: false,
        plex_sync_subfolders: false,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: 'Concerts, live performances, music specials, or music documentaries.',
      };
    }
    if (preset === 'news') {
      return {
        id: '',
        name: 'News / Current Affairs',
        emoji: '📰',
        folder: 'News',
        tmdb_rule: { enabled: true, media_type: 'tv', include_genres: ['News'], exclude_genres: [], countries: [], adult: 'exclude' },
        country_folder_format: 'none',
        write_plexmatch: false,
        plex_sync_subfolders: false,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: 'News broadcasts, investigative journalism, or current affairs programs.',
      };
    }
    if (preset === 'adult') {
      return {
        id: '',
        name: 'Adult',
        emoji: '🔞',
        folder: 'Adult',
        tmdb_rule: { enabled: true, media_type: 'any', include_genres: [], exclude_genres: [], countries: [], adult: 'only' },
        country_folder_format: 'none',
        write_plexmatch: false,
        plex_sync_subfolders: false,
        arr_type: 'none',
        arr_countries: [],
        auto_move: true,
        ai_criteria: "Explicit adult pornography, hentai, JAV, eroge, or 3D adult animation. Do NOT mark regular TV anime or R-rated movies as adult merely because of tags like 'Uncensored'.",
      };
    }
    if (preset === 'others') {
      return {
        id: '',
        name: 'Others',
        emoji: '📦',
        folder: 'Others',
        tmdb_rule: { enabled: false, media_type: 'any', include_genres: [], exclude_genres: [], countries: [], adult: 'exclude' },
        country_folder_format: 'none',
        write_plexmatch: false,
        plex_sync_subfolders: false,
        arr_type: 'none',
        arr_countries: [],
        auto_move: false,
        ai_criteria: 'Concerts, music specials, live performances, sports, or miscellaneous videos.',
      };
    }
    return {
      id: '',
      name: 'New Category',
      emoji: '📁',
      folder: 'New Category',
      tmdb_rule: { enabled: false, media_type: 'any', include_genres: [], exclude_genres: [], countries: [], adult: 'exclude' },
      country_folder_format: 'none',
      write_plexmatch: false,
      plex_sync_subfolders: false,
      arr_type: 'none',
      arr_countries: [],
      auto_move: true,
      ai_criteria: '',
    };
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

  function addNotification() {
    if (!newNotifType) return;
    const schema = NOTIF_SCHEMAS[newNotifType] ?? NOTIF_SCHEMAS.bark;
    settings.notifications.providers = [
      ...settings.notifications.providers,
      {
        id: '',
        type: newNotifType,
        name: schema.label,
        enabled: true,
        notify_on_auto_move: true,
        notify_on_pending: true,
        notify_on_error: true,
        config: { ...schema.defaults },
      },
    ];
    newNotifType = '';
  }

  function removeNotification(idx: number) {
    settings.notifications.providers = settings.notifications.providers.filter((_, i) => i !== idx);
  }

  async function testNotification(idx: number) {
    const provider = settings.notifications.providers[idx];
    if (!provider) return;
    testingNotifIdx = idx;
    try {
      const res = await fetch('/api/notifications/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        ontoast(data.detail || 'Test sent!');
      } else {
        ontoast('Test failed: ' + (data.detail || data.error || res.status));
      }
    } catch (err) {
      ontoast('Test error: ' + err);
    } finally {
      testingNotifIdx = null;
    }
  }

  function hasSecretConfigured(key: string): boolean {
    const draft = secretDrafts[key];
    if (draft !== undefined) return draft.trim().length > 0;
    return Boolean(secrets.find((s) => s.key === key)?.configured);
  }

  function canTestBot(botId: 'discord' | 'telegram' | 'slack' | 'ntfy'): boolean {
    if (botId === 'discord') {
      return (
        settings.interactive_bots.discord.enabled &&
        hasSecretConfigured('discord_bot_token') &&
        settings.interactive_bots.discord.channel_id.trim().length > 0
      );
    }
    if (botId === 'telegram') {
      return (
        settings.interactive_bots.telegram.enabled &&
        hasSecretConfigured('telegram_bot_token') &&
        settings.interactive_bots.telegram.chat_id.trim().length > 0
      );
    }
    if (botId === 'slack') {
      return (
        settings.interactive_bots.slack.enabled &&
        hasSecretConfigured('slack_bot_token') &&
        settings.interactive_bots.slack.channel_id.trim().length > 0
      );
    }
    return (
      settings.interactive_bots.ntfy.enabled &&
      settings.interactive_bots.ntfy.server_url.trim().length > 0 &&
      settings.interactive_bots.ntfy.topic.trim().length > 0
    );
  }

  function canTestNotification(prov: NotificationProvider): boolean {
    if (!prov.enabled) return false;
    const req: Record<string, string[]> = {
      bark: ['server_url', 'device_key'],
      discord_webhook: ['webhook_url'],
      telegram: ['bot_token', 'chat_id'],
      ntfy: ['server_url', 'topic'],
      gotify: ['server_url', 'app_token'],
      pushover: ['user_key', 'app_token'],
      slack: ['webhook_url'],
    };
    const keys = req[prov.type] ?? [];
    return keys.every((k) => String(prov.config[k] ?? '').trim().length > 0);
  }

  const SLACK_APP_MANIFEST = `{
  "display_information": {
    "name": "Movarr",
    "description": "Interactive media classification and torrent intake bot for Movarr.",
    "long_description": "Movarr automatically classifies Movies, TV Shows, and Anime from your download inbox and routes them to Plex, Radarr, and Sonarr. Use this bot to approve ambiguous titles with interactive buttons and send magnet links or .torrent files directly from Slack."
  },
  "features": {
    "bot_user": {
      "display_name": "Movarr",
      "always_online": false
    }
  },
  "oauth_config": {
    "scopes": {
      "bot": [
        "chat:write",
        "channels:history",
        "files:read"
      ]
    },
    "pkce_enabled": false
  },
  "settings": {
    "event_subscriptions": {
      "bot_events": [
        "message.channels"
      ]
    },
    "interactivity": {
      "is_enabled": true
    },
    "org_deploy_enabled": false,
    "socket_mode_enabled": true,
    "is_mcp_enabled": false,
    "token_rotation_enabled": false,
    "app_level_token_rotation_enabled": false
  }
}`;
  let slackManifestCopied = $state(false);
  let discordAppId = $state('');
  let discordInviteCopied = $state(false);

  const discordInviteUrl = $derived.by(() => {
    const id = discordAppId.trim();
    return `https://discord.com/oauth2/authorize?client_id=${id || '<APPLICATION_ID>'}&permissions=68608&scope=bot`;
  });

  const discordInviteValid = $derived(/^\d{15,22}$/.test(discordAppId.trim()));

  async function copyDiscordInviteUrl() {
    try {
      await navigator.clipboard.writeText(discordInviteUrl);
      discordInviteCopied = true;
      window.setTimeout(() => { discordInviteCopied = false; }, 2000);
    } catch {
      ontoast('Failed to copy invite URL');
    }
  }

  async function copySlackManifest() {
    try {
      await navigator.clipboard.writeText(SLACK_APP_MANIFEST);
      slackManifestCopied = true;
      window.setTimeout(() => { slackManifestCopied = false; }, 2000);
    } catch {
      ontoast('Failed to copy manifest');
    }
  }

  type BotTestState = {
    token: string;
    expiresAt: number;
    status: 'waiting' | 'confirmed' | 'expired';
    remainingSec: number;
    edited: boolean;
  };
  const BOT_TESTS_STORAGE_KEY = 'movarr_bot_tests';
  let botTestStates = $state<Record<string, BotTestState>>({});

  function saveBotTestStates(states: Record<string, BotTestState>) {
    try {
      const active: Record<string, { token: string; expiresAt: number }> = {};
      const nowSec = Date.now() / 1000;
      for (const [bid, st] of Object.entries(states)) {
        if (st.status === 'waiting' && st.expiresAt > nowSec) {
          active[bid] = { token: st.token, expiresAt: st.expiresAt };
        }
      }
      if (Object.keys(active).length > 0) {
        sessionStorage.setItem(BOT_TESTS_STORAGE_KEY, JSON.stringify(active));
      } else {
        sessionStorage.removeItem(BOT_TESTS_STORAGE_KEY);
      }
    } catch {
      // Ignore storage errors
    }
  }

  onMount(() => {
    // Restore any active 60s bot test countdown across page refreshes
    try {
      const raw = sessionStorage.getItem(BOT_TESTS_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as Record<string, { token: string; expiresAt: number }>;
        const nowSec = Date.now() / 1000;
        const restored: Record<string, BotTestState> = {};
        for (const [bid, rec] of Object.entries(parsed)) {
          if (rec?.token && rec.expiresAt > nowSec) {
            restored[bid] = {
              token: rec.token,
              expiresAt: rec.expiresAt,
              status: 'waiting',
              remainingSec: Math.max(0, Math.ceil(rec.expiresAt - nowSec)),
              edited: false,
            };
          }
        }
        if (Object.keys(restored).length > 0) {
          botTestStates = { ...botTestStates, ...restored };
        } else {
          sessionStorage.removeItem(BOT_TESTS_STORAGE_KEY);
        }
      }
    } catch {
      // Ignore storage errors
    }

    let tick = 0;
    const timer = window.setInterval(() => {
      tick += 1;
      const nowSec = Date.now() / 1000;
      const entries = Object.entries(botTestStates);
      if (entries.length === 0) return;
      let changed = false;
      const next: Record<string, BotTestState> = { ...botTestStates };
      for (const [bid, st] of entries) {
        if (st.status !== 'waiting') continue;
        const rem = Math.max(0, Math.ceil(st.expiresAt - nowSec));
        if (rem !== st.remainingSec) {
          next[bid] = { ...st, remainingSec: rem };
          changed = true;
        }
        if (rem <= 0) {
          next[bid] = { ...st, remainingSec: 0, status: 'expired' };
          changed = true;
          continue;
        }
        if (tick % 2 === 0) {
          void (async () => {
            try {
              const r = await fetch(
                `/api/bots/${encodeURIComponent(bid)}/test-status?token=${encodeURIComponent(st.token)}`
              );
              if (!r.ok) return;
              const d = await r.json();
              const cur = botTestStates[bid];
              if (!cur || cur.token !== st.token) return;
              if (d.status === 'confirmed') {
                botTestStates = {
                  ...botTestStates,
                  [bid]: { ...cur, status: 'confirmed', remainingSec: 0, edited: Boolean(d.edited) },
                };
                saveBotTestStates(botTestStates);
              } else if (d.status === 'expired' || d.status === 'unknown') {
                botTestStates = {
                  ...botTestStates,
                  [bid]: { ...cur, status: 'expired', remainingSec: 0 },
                };
                saveBotTestStates(botTestStates);
              }
            } catch {
              // Ignore transient poll errors
            }
          })();
        }
      }
      if (changed) {
        botTestStates = next;
        saveBotTestStates(next);
      }
    }, 1000);

    return () => {
      window.clearInterval(timer);
      stopPlexAuthPolling();
    };
  });

  async function testInteractiveBot(botId: string) {
    testingBotId = botId;
    try {
      const payload: Record<string, string> = {};
      const bots = settings.interactive_bots;
      if (botId === 'discord') {
        if (secretDrafts['discord_bot_token']) payload.bot_token = secretDrafts['discord_bot_token'];
        if (bots?.discord?.channel_id) payload.channel_id = String(bots.discord.channel_id);
      } else if (botId === 'telegram') {
        if (secretDrafts['telegram_bot_token']) payload.bot_token = secretDrafts['telegram_bot_token'];
        if (bots?.telegram?.chat_id) payload.chat_id = String(bots.telegram.chat_id);
      } else if (botId === 'slack') {
        if (secretDrafts['slack_app_token']) payload.app_token = secretDrafts['slack_app_token'];
        if (secretDrafts['slack_bot_token']) payload.bot_token = secretDrafts['slack_bot_token'];
        if (bots?.slack?.channel_id) payload.channel_id = String(bots.slack.channel_id);
      } else if (botId === 'ntfy') {
        if (secretDrafts['ntfy_bot_token']) payload.token = secretDrafts['ntfy_bot_token'];
        if (bots?.ntfy?.server_url) payload.server_url = String(bots.ntfy.server_url);
        if (bots?.ntfy?.topic) payload.topic = String(bots.ntfy.topic);
      }
      const res = await fetch(`/api/bots/${encodeURIComponent(botId)}/test`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        ontoast(data.detail || 'Test sent!');
        if (data.test_token && data.expires_at) {
          const nowSec = Date.now() / 1000;
          const nextState: Record<string, BotTestState> = {
            ...botTestStates,
            [botId]: {
              token: String(data.test_token),
              expiresAt: Number(data.expires_at),
              status: 'waiting',
              remainingSec: Math.max(1, Math.ceil(Number(data.expires_at) - nowSec)),
              edited: false,
            },
          };
          botTestStates = nextState;
          saveBotTestStates(nextState);
        }
      } else {
        ontoast('Test failed: ' + (data.detail || res.status));
      }
    } catch (err) {
      ontoast('Test error: ' + err);
    } finally {
      testingBotId = null;
    }
  }
</script>

<!-- Sub-tabs Bar + Right-aligned Save Settings Button -->
<div class="mb-4 flex min-h-[34px] flex-wrap items-center justify-between gap-2 border-b border-line-subtle pb-3">
  <div class="flex flex-wrap items-center gap-2">
    {#each [
      ['categories', m.subtab_categories()],
      ['classifiers', m.subtab_classifiers()],
      ['general', m.subtab_general()],
      ['integrations', m.subtab_integrations()],
      ['notifications', m.subtab_notifications()],
      ['logs', m.subtab_logs()],
      ['about', m.subtab_about()],
    ] as [key, label] (key)}
      <button
        type="button"
        onclick={() => switchSubTab(key as typeof subTab)}
        class={`inline-flex h-[34px] items-center gap-1.5 rounded-lg border px-3.5 text-xs font-semibold transition-colors ${
          subTab === key
            ? 'border-accent bg-accent text-accent-fg'
            : 'border-line bg-transparent text-ink-muted hover:bg-surface-hover hover:text-ink'
        }`}
      >
        <span>{label}</span>
        {#if key === 'about' && updateAvailable}
          <Chip variant="badge" size="badge">1</Chip>
        {/if}
      </button>
    {/each}
  </div>

  {#if subTab !== 'logs' && subTab !== 'about'}
    <div class="flex items-center gap-2.5">
      {#if isDirty}
        <span class="rounded-full bg-warn-soft px-2.5 py-0.5 text-xs font-semibold text-warn-ink">
          {m.settings_unsaved_changes()}
        </span>
      {/if}
      <button
        type="button"
        disabled={!isDirty || saving}
        onclick={() => onsave()}
        class="inline-flex h-[34px] items-center rounded-lg bg-accent px-4 text-xs font-semibold text-accent-fg transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-40"
      >
        {saving ? m.btn_saving() : m.btn_save_settings()}
      </button>
    </div>
  {/if}
</div>

<!-- Sub-tab 1: Categories (Collapsible Cards) -->
{#key subTab}
<div class="page-enter">
{#if subTab === 'categories'}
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
                <Chip variant="accent" shape="pill">TMDB: {cat.tmdb_rule.media_type}</Chip>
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
                    placeholder="Movies/{'{country}'}"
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
                    {m.cat_dest_preview()} <code>{mediaRoot}/{renderPathPreview(cat.folder, 0)}</code>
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
                              placeholder="{'{title}'} ({'{year}'})"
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
{/if}

<!-- Sub-tab 2: General & AI (Single-column + TMDB Toggle + Multi-AI Fallback) -->
{#if subTab === 'general'}
  <div class="space-y-4">
    <!-- General -->
    <div class="rounded-xl border border-line-subtle bg-surface p-5">
      <div class="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h2 class="text-base font-semibold text-accent">{m.general_title()}</h2>
        <a
          href="/api/docs"
          target="_blank"
          rel="noreferrer"
          class="rounded-lg border border-line bg-surface-muted px-2.5 py-1 text-xs font-medium text-accent-ink hover:border-accent"
        >
          {m.settings_api_docs()} ↗
        </a>
      </div>
      <div class="max-w-xl space-y-4">
        <div class="flex flex-col gap-1">
          <span class="text-xs font-medium text-ink-secondary">{m.general_ui_language()}</span>
          <span class="text-[11px] text-ink-muted">{m.general_ui_language_desc()}</span>
          <SearchableSelect
            options={uiLanguageOptions}
            bind:value={settings.general.ui_language}
            searchable={false}
          />
        </div>

        <div class="flex flex-col gap-1">
          <span class="text-xs font-medium text-ink-secondary">{m.general_home_country()}</span>
          <span class="text-[11px] text-ink-muted">{m.general_home_country_desc()}</span>
          <SearchableSelect
            options={countryOptions}
            bind:value={settings.general.home_country}
            searchable={true}
            searchPlaceholder={m.setup_country_search()}
          />
        </div>

        <div class="flex flex-col gap-1">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="text-xs font-medium text-ink-secondary">{m.general_inbox_folder()}</span>
            {#if isFromEnv('general.torrent_dir', settings.general.torrent_dir)}
              <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
            {/if}
          </div>
          <span class="text-[11px] text-ink-muted">{m.general_inbox_folder_desc()}</span>
          <input
            type="text"
            bind:value={settings.general.torrent_dir}
            placeholder="/mnt/Torrent"
            class="field-input"
          />
        </div>

        <div class="flex flex-col gap-1">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="text-xs font-medium text-ink-secondary">{m.general_media_folder()}</span>
            {#if isFromEnv('general.media_dir', settings.general.media_dir)}
              <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
            {/if}
          </div>
          <span class="text-[11px] text-ink-muted">{m.general_media_folder_desc()}</span>
          <input
            type="text"
            bind:value={settings.general.media_dir}
            placeholder="/mnt/Media"
            class="field-input"
          />
        </div>

        <div class="flex flex-col gap-1">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="text-xs font-medium text-ink-secondary">{m.general_move_backend()}</span>
            {#if isFromEnv('general.move_backend', settings.general.move_backend)}
              <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
            {/if}
          </div>
          <span class="text-[11px] text-ink-muted">{m.general_move_backend_desc()}</span>
          <SearchableSelect
            options={moveBackendOptions}
            bind:value={settings.general.move_backend}
            searchable={false}
          />
          {#if settings.general.move_backend === 'symlink'}
            <div class="mt-1 rounded-lg border border-accent/30 bg-accent-soft px-3 py-2 text-[11px] leading-relaxed text-ink-secondary">
              {m.general_move_symlink_note()}
            </div>
          {:else if settings.general.move_backend === 'ssh_linux' || settings.general.move_backend === 'ssh_windows'}
            <div class="mt-1 rounded-lg border border-line-subtle bg-surface-subtle px-3 py-2 text-[11px] leading-relaxed text-ink-muted">
              {m.general_move_ssh_note()}
            </div>
          {/if}
        </div>

        <div class="flex flex-col gap-1">
          <span class="text-xs font-medium text-ink-secondary">{m.general_scan_interval()}</span>
          <span class="text-[11px] text-ink-muted">{m.general_scan_interval_desc()}</span>
          <input type="number" min="10" max="86400" bind:value={settings.general.scan_interval_sec} class="field-input" />
        </div>

        <div class="flex flex-col gap-1">
          <span class="text-xs font-medium text-ink-secondary">{m.general_stable_scans()}</span>
          <span class="text-[11px] text-ink-muted">
            {m.general_stable_scans_desc()}
          </span>
          <input type="number" min="0" max="60" bind:value={settings.general.stable_scans_required} class="field-input" />
        </div>

        <div class="flex flex-col gap-1">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="text-xs font-medium text-ink-secondary">{m.general_ignored_names()}</span>
            {#if isFromEnv('general.ignore_names', settings.general.ignore_names)}
              <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
            {/if}
          </div>
          <span class="text-[11px] text-ink-muted">{m.general_ignored_names_desc()}</span>
          <input
            type="text"
            bind:value={settings.general.ignore_names}
            placeholder="Thumbs.db, .DS_Store, @eaDir, #recycle"
            class="field-input"
          />
        </div>

        <div class="flex flex-col gap-1">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="text-xs font-medium text-ink-secondary">{m.general_public_url()}</span>
            {#if isFromEnv('general.web_ui_public_url', settings.general.web_ui_public_url)}
              <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
            {/if}
          </div>
          <span class="text-[11px] text-ink-muted">{m.general_public_url_desc()}</span>
          <input
            type="url"
            bind:value={settings.general.web_ui_public_url}
            placeholder="http://192.168.1.10:8787"
            class="field-input font-mono text-xs"
          />
        </div>

        <div class="flex items-start gap-2.5 border-t border-line-subtle pt-4">
          <input
            type="checkbox"
            bind:checked={settings.general.allow_unknown_token_fallback}
            class="mt-0.5 cursor-pointer accent-accent"
          />
          <div>
            <span class="block text-xs font-semibold text-ink">{m.general_unknown_fallback()}</span>
            <span class="block text-xs text-ink-muted">{m.general_unknown_fallback_desc()}</span>
          </div>
        </div>
      </div>
    </div>
  </div>
{/if}

<!-- Sub-tab: Classifiers (Title Parser + TMDB/IMDb + AI Decision Providers + Adult Keyword Guard) -->
{#if subTab === 'classifiers'}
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
                onclick={() => void testIntegration('tmdb')}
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
                onclick={() => void testIntegration('imdb')}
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
{/if}

<!-- Sub-tab 3: Integrations (4 Dedicated Cards with Description, Toggle & URL) -->
{#if subTab === 'integrations'}
  <div class="space-y-4">
    <!-- 1. Plex -->
    <div class="rounded-xl border border-line-subtle bg-surface p-5">
      <div class="flex flex-wrap items-center gap-2.5">
        <h2 class="text-base font-semibold text-accent">Plex</h2>
        {#if 'Plex' in services}
          <StatusBadge connected={Boolean(services['Plex'])} />
        {/if}
      </div>
      <p class="mt-1 text-xs text-ink-muted">
        {m.int_plex_desc()}
      </p>
      <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
        <div class="flex items-start gap-2.5">
          <input type="checkbox" bind:checked={settings.integrations.plex.enabled} class="mt-0.5 cursor-pointer accent-accent" />
          <div>
            <span class="block text-xs font-semibold text-ink">{m.int_plex_enable()}</span>
            <span class="block text-xs text-ink-muted">{m.int_plex_enable_desc()}</span>
          </div>
        </div>

        {#if settings.integrations.plex.enabled}
          <div class="space-y-4 border-t border-line-subtle pt-4">
            <div class="flex flex-col gap-1">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="text-xs font-medium text-ink-secondary">{m.int_plex_url()}</span>
                {#if isFromEnv('integrations.plex.url', settings.integrations.plex.url)}
                  <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
                {/if}
              </div>
              <input
                type="text"
                bind:value={settings.integrations.plex.url}
                placeholder="http://127.0.0.1:32400"
                class="field-input"
              />
            </div>
            <SecretField
              secretKey="plex_token"
              label={m.int_plex_token_label()}
              description={m.int_plex_token_desc()}
              {secrets}
              draftValue={secretDrafts['plex_token']}
              oninput={(v) => setDraft('plex_token', v)}
            />
            <div class="flex flex-wrap items-center gap-2.5">
              <Button
                variant="secondary"
                size="sm"
                disabled={plexAuthWaiting}
                onclick={() => void startPlexSignIn()}
              >
                {plexAuthWaiting ? m.int_plex_signing_in() : m.int_plex_sign_in()}
              </Button>
              {#if plexAuthWaiting && plexAuthUrl}
                <a
                  href={plexAuthUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  class="text-xs font-medium text-accent underline underline-offset-2 hover:opacity-80"
                >
                  {m.int_plex_open_login()} ↗
                </a>
              {/if}
              <Button
                variant="secondary"
                size="sm"
                disabled={Boolean(testingService['plex'])}
                onclick={() => void testIntegration('plex')}
              >
                {testingService['plex'] ? m.btn_testing() : m.btn_test_connection()}
              </Button>
              {#if testServiceResult['plex']}
                <span class={`text-xs font-medium ${testServiceResult['plex'].ok ? 'text-success-ink' : 'text-danger-ink'}`}>
                  {testServiceResult['plex'].text}
                </span>
              {/if}
            </div>

            <div class="rounded-lg border border-line-subtle bg-surface p-3.5 space-y-3">
              <div class="flex items-start gap-2.5">
                <input
                  type="checkbox"
                  bind:checked={settings.integrations.plex.tv_sync_enabled}
                  class="mt-0.5 cursor-pointer accent-accent"
                />
                <div>
                  <span class="block text-xs font-semibold text-ink">{m.plex_tv_sync_title()}</span>
                  <span class="block text-xs text-ink-muted">{m.cat_plex_sync_desc()}</span>
                </div>
              </div>

              {#if settings.integrations.plex.tv_sync_enabled}
                <div class="space-y-3 border-t border-line-subtle pt-3">
                  <div class="rounded-lg border border-warn/40 bg-warn-soft px-3 py-2 text-[11px] font-medium text-warn-ink">
                    {m.plex_tv_sync_warn()}
                  </div>

                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <span class="text-xs font-semibold text-ink">{m.mappings_heading()}</span>
                    <button
                      type="button"
                      disabled={tokenCategorySelectOptions.length === 0}
                      onclick={addPlexTvMapping}
                      class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:opacity-50"
                    >
                      {m.btn_plus_add()}
                    </button>
                  </div>

                  {#if (settings.integrations.plex.tv_sync_mappings ?? []).length === 0}
                    <div class="rounded-lg border border-dashed border-line-subtle bg-surface-subtle py-5 text-center text-xs text-ink-muted">
                      {m.plex_no_mappings()}
                    </div>
                  {:else}
                    <div class="space-y-2.5">
                      {#each settings.integrations.plex.tv_sync_mappings ?? [] as mapping, mIdx (`pm-${mIdx}`)}
                        <div class="flex flex-wrap items-center gap-2 rounded-lg border border-line-subtle bg-surface-subtle p-3">
                          <div class="min-w-[180px] flex-1">
                            <SearchableSelect
                              options={tokenCategorySelectOptions}
                              bind:value={mapping.category_id}
                              searchable={false}
                              placeholder={m.placeholder_category()}
                            />
                          </div>
                          <span class="text-xs text-ink-muted">→</span>
                          <div class="min-w-[180px] flex-1">
                            <SearchableSelect
                              options={plexTvLibraryOptions}
                              bind:value={mapping.section_key}
                              searchable={false}
                              placeholder={plexTvLibraryOptions.length ? m.placeholder_plex_library() : m.int_plex_no_libraries()}
                              onchange={(val) => {
                                const found = plexLibraries.find((l) => l.key === val);
                                mapping.section_title = found?.title ?? '';
                              }}
                            />
                          </div>
                          <button
                            type="button"
                            onclick={() => removePlexTvMapping(mIdx)}
                            class="h-[38px] shrink-0 rounded-lg bg-danger px-3 text-xs font-semibold text-white transition-colors hover:bg-danger-hover"
                          >
                            {m.btn_remove()}
                          </button>
                        </div>
                      {/each}
                    </div>
                  {/if}
                </div>
              {/if}
            </div>
          </div>
        {/if}
      </div>
    </div>

    <!-- 2. Radarr -->
    <div class="rounded-xl border border-line-subtle bg-surface p-5">
      <div class="flex flex-wrap items-center gap-2.5">
        <h2 class="text-base font-semibold text-accent">Radarr</h2>
        {#if 'Radarr' in services}
          <StatusBadge connected={Boolean(services['Radarr'])} />
        {/if}
      </div>
      <p class="mt-1 text-xs text-ink-muted">
        {m.int_radarr_desc()}
      </p>
      <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
        <div class="flex items-start gap-2.5">
          <input type="checkbox" bind:checked={settings.integrations.radarr.enabled} class="mt-0.5 cursor-pointer accent-accent" />
          <div>
            <span class="block text-xs font-semibold text-ink">{m.int_radarr_enable()}</span>
            <span class="block text-xs text-ink-muted">{m.int_radarr_enable_desc()}</span>
          </div>
        </div>

        {#if settings.integrations.radarr.enabled}
          <div class="space-y-4 border-t border-line-subtle pt-4">
            <div class="flex flex-col gap-1">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="text-xs font-medium text-ink-secondary">{m.int_radarr_url()}</span>
                {#if isFromEnv('integrations.radarr.url', settings.integrations.radarr.url)}
                  <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
                {/if}
              </div>
              <input
                type="text"
                bind:value={settings.integrations.radarr.url}
                placeholder="http://127.0.0.1:7878"
                class="field-input"
              />
            </div>
            <SecretField
              secretKey="radarr_api_key"
              label={m.int_radarr_key_label()}
              description={m.int_radarr_key_desc()}
              {secrets}
              draftValue={secretDrafts['radarr_api_key']}
              oninput={(v) => setDraft('radarr_api_key', v)}
            />
            <div class="flex flex-wrap items-center gap-2.5">
              <Button
                variant="secondary"
                size="sm"
                disabled={Boolean(testingService['radarr'])}
                onclick={() => void testIntegration('radarr')}
              >
                {testingService['radarr'] ? m.btn_testing() : m.btn_test_connection()}
              </Button>
              {#if testServiceResult['radarr']}
                <span class={`text-xs font-medium ${testServiceResult['radarr'].ok ? 'text-success-ink' : 'text-danger-ink'}`}>
                  {testServiceResult['radarr'].text}
                </span>
              {/if}
            </div>

            <div class="rounded-lg border border-line-subtle bg-surface p-3.5 space-y-3">
              <div class="flex items-start gap-2.5">
                <input
                  type="checkbox"
                  bind:checked={settings.integrations.radarr.auto_register_enabled}
                  class="mt-0.5 cursor-pointer accent-accent"
                />
                <div>
                  <span class="block text-xs font-semibold text-ink">{m.arr_auto_register_title()}</span>
                  <span class="block text-xs text-ink-muted">{m.arr_auto_register_desc()}</span>
                </div>
              </div>
              {#if settings.integrations.radarr.auto_register_enabled}
                <div class="space-y-3 border-t border-line-subtle pt-3">
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <span class="text-xs font-semibold text-ink">{m.rules_heading()}</span>
                    <button
                      type="button"
                      onclick={() => addArrRule('radarr')}
                      class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong"
                    >
                      {m.btn_plus_add()}
                    </button>
                  </div>
                  {#if (settings.integrations.radarr.rules ?? []).length === 0}
                    <div class="rounded-lg border border-dashed border-line-subtle bg-surface-subtle py-5 text-center text-xs text-ink-muted">
                      {m.arr_no_rules()}
                    </div>
                  {:else}
                    <div class="space-y-2.5">
                      {#each settings.integrations.radarr.rules ?? [] as rule, rIdx (`rad-${rIdx}`)}
                        <div class="space-y-2.5 rounded-lg border border-line-subtle bg-surface-subtle p-3">
                          <div class="flex items-center gap-2">
                            <div class="flex-1">
                              <SearchableSelect options={categorySelectOptions} bind:value={rule.category_id} placeholder={m.placeholder_category()} searchable={false} />
                            </div>
                            <button
                              type="button"
                              onclick={() => removeArrRule('radarr', rIdx)}
                              class="h-[38px] shrink-0 rounded-lg bg-danger px-3 text-xs font-semibold text-white transition-colors hover:bg-danger-hover"
                            >
                              {m.btn_remove()}
                            </button>
                          </div>
                          <MultiSelect
                            options={countryCodeOptions}
                            bind:values={rule.countries}
                            placeholder={m.arr_countries_placeholder()}
                            searchPlaceholder={m.setup_country_search()}
                          />
                        </div>
                      {/each}
                    </div>
                  {/if}
                </div>
              {/if}
            </div>
          </div>
        {/if}
      </div>
    </div>

    <!-- 3. Sonarr -->
    <div class="rounded-xl border border-line-subtle bg-surface p-5">
      <div class="flex flex-wrap items-center gap-2.5">
        <h2 class="text-base font-semibold text-accent">Sonarr</h2>
        {#if 'Sonarr' in services}
          <StatusBadge connected={Boolean(services['Sonarr'])} />
        {/if}
      </div>
      <p class="mt-1 text-xs text-ink-muted">
        {m.int_sonarr_desc()}
      </p>
      <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
        <div class="flex items-start gap-2.5">
          <input type="checkbox" bind:checked={settings.integrations.sonarr.enabled} class="mt-0.5 cursor-pointer accent-accent" />
          <div>
            <span class="block text-xs font-semibold text-ink">{m.int_sonarr_enable()}</span>
            <span class="block text-xs text-ink-muted">{m.int_sonarr_enable_desc()}</span>
          </div>
        </div>

        {#if settings.integrations.sonarr.enabled}
          <div class="space-y-4 border-t border-line-subtle pt-4">
            <div class="flex flex-col gap-1">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="text-xs font-medium text-ink-secondary">{m.int_sonarr_url()}</span>
                {#if isFromEnv('integrations.sonarr.url', settings.integrations.sonarr.url)}
                  <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
                {/if}
              </div>
              <input
                type="text"
                bind:value={settings.integrations.sonarr.url}
                placeholder="http://127.0.0.1:8989"
                class="field-input"
              />
            </div>
            <SecretField
              secretKey="sonarr_api_key"
              label={m.int_sonarr_key_label()}
              description={m.int_sonarr_key_desc()}
              {secrets}
              draftValue={secretDrafts['sonarr_api_key']}
              oninput={(v) => setDraft('sonarr_api_key', v)}
            />
            <div class="flex flex-wrap items-center gap-2.5">
              <Button
                variant="secondary"
                size="sm"
                disabled={Boolean(testingService['sonarr'])}
                onclick={() => void testIntegration('sonarr')}
              >
                {testingService['sonarr'] ? m.btn_testing() : m.btn_test_connection()}
              </Button>
              {#if testServiceResult['sonarr']}
                <span class={`text-xs font-medium ${testServiceResult['sonarr'].ok ? 'text-success-ink' : 'text-danger-ink'}`}>
                  {testServiceResult['sonarr'].text}
                </span>
              {/if}
            </div>

            <div class="rounded-lg border border-line-subtle bg-surface p-3.5 space-y-3">
              <div class="flex items-start gap-2.5">
                <input
                  type="checkbox"
                  bind:checked={settings.integrations.sonarr.auto_register_enabled}
                  class="mt-0.5 cursor-pointer accent-accent"
                />
                <div>
                  <span class="block text-xs font-semibold text-ink">{m.arr_auto_register_title()}</span>
                  <span class="block text-xs text-ink-muted">{m.arr_auto_register_desc()}</span>
                </div>
              </div>
              {#if settings.integrations.sonarr.auto_register_enabled}
                <div class="space-y-3 border-t border-line-subtle pt-3">
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <span class="text-xs font-semibold text-ink">{m.rules_heading()}</span>
                    <button
                      type="button"
                      onclick={() => addArrRule('sonarr')}
                      class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong"
                    >
                      {m.btn_plus_add()}
                    </button>
                  </div>
                  {#if (settings.integrations.sonarr.rules ?? []).length === 0}
                    <div class="rounded-lg border border-dashed border-line-subtle bg-surface-subtle py-5 text-center text-xs text-ink-muted">
                      {m.arr_no_rules()}
                    </div>
                  {:else}
                    <div class="space-y-2.5">
                      {#each settings.integrations.sonarr.rules ?? [] as rule, rIdx (`son-${rIdx}`)}
                        <div class="space-y-2.5 rounded-lg border border-line-subtle bg-surface-subtle p-3">
                          <div class="flex items-center gap-2">
                            <div class="flex-1">
                              <SearchableSelect options={categorySelectOptions} bind:value={rule.category_id} placeholder={m.placeholder_category()} searchable={false} />
                            </div>
                            <button
                              type="button"
                              onclick={() => removeArrRule('sonarr', rIdx)}
                              class="h-[38px] shrink-0 rounded-lg bg-danger px-3 text-xs font-semibold text-white transition-colors hover:bg-danger-hover"
                            >
                              {m.btn_remove()}
                            </button>
                          </div>
                          <MultiSelect
                            options={countryCodeOptions}
                            bind:values={rule.countries}
                            placeholder={m.arr_countries_placeholder()}
                            searchPlaceholder={m.setup_country_search()}
                          />
                        </div>
                      {/each}
                    </div>
                  {/if}
                </div>
              {/if}
            </div>
          </div>
        {/if}
      </div>
    </div>

    {#if settings.integrations.transmission.enabled && settings.integrations.qbittorrent.enabled}
      <!-- Primary Torrent Client -->
      <div class="rounded-xl border border-line-subtle bg-surface p-5">
        <h2 class="text-base font-semibold text-accent">{m.int_primary_dl_title()}</h2>
        <p class="mt-1 text-xs text-ink-muted">
          {m.int_primary_dl_desc()}
        </p>
        <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4">
          <div class="flex flex-col gap-1">
            <span class="text-xs font-medium text-ink-secondary">{m.int_primary_dl_label()}</span>
            <SearchableSelect
              options={primaryDownloaderOptions}
              bind:value={settings.general.primary_downloader}
              searchable={false}
            />
          </div>
        </div>
      </div>
    {/if}

    <!-- 4. Transmission -->
    <div class="rounded-xl border border-line-subtle bg-surface p-5">
      <div class="flex flex-wrap items-center gap-2.5">
        <h2 class="text-base font-semibold text-accent">Transmission</h2>
        {#if 'Transmission' in services}
          <StatusBadge connected={Boolean(services['Transmission'])} />
        {/if}
      </div>
      <p class="mt-1 text-xs text-ink-muted">
        {m.int_tr_desc()}
      </p>
      <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
        <div class="flex items-start gap-2.5">
          <input type="checkbox" bind:checked={settings.integrations.transmission.enabled} class="mt-0.5 cursor-pointer accent-accent" />
          <div>
            <span class="block text-xs font-semibold text-ink">{m.int_tr_enable()}</span>
            <span class="block text-xs text-ink-muted">{m.int_tr_enable_desc()}</span>
          </div>
        </div>

        {#if settings.integrations.transmission.enabled}
          <div class="space-y-4 border-t border-line-subtle pt-4">
            <div class="flex flex-col gap-1">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="text-xs font-medium text-ink-secondary">{m.int_tr_url()}</span>
                {#if isFromEnv('integrations.transmission.url', settings.integrations.transmission.url)}
                  <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
                {/if}
              </div>
              <input
                type="text"
                bind:value={settings.integrations.transmission.url}
                placeholder="http://192.168.1.10:9091/transmission/rpc"
                class="field-input"
              />
            </div>
            <SecretField
              secretKey="transmission_user"
              label={m.int_tr_user()}
              {secrets}
              draftValue={secretDrafts['transmission_user']}
              oninput={(v) => setDraft('transmission_user', v)}
            />
            <SecretField
              secretKey="transmission_pass"
              label={m.int_tr_pass()}
              {secrets}
              draftValue={secretDrafts['transmission_pass']}
              oninput={(v) => setDraft('transmission_pass', v)}
            />
            <div class="flex flex-wrap items-center gap-2.5">
              <Button
                variant="secondary"
                size="sm"
                disabled={Boolean(testingService['transmission'])}
                onclick={() => void testIntegration('transmission')}
              >
                {testingService['transmission'] ? m.btn_testing() : m.btn_test_connection()}
              </Button>
              {#if testServiceResult['transmission']}
                <span class={`text-xs font-medium ${testServiceResult['transmission'].ok ? 'text-success-ink' : 'text-danger-ink'}`}>
                  {testServiceResult['transmission'].text}
                </span>
              {/if}
            </div>
            <div class="rounded-lg border border-line-subtle bg-surface p-3.5 space-y-3">
              <div class="flex items-start gap-2.5">
                <input
                  type="checkbox"
                  bind:checked={settings.integrations.transmission.restrict_to_inbox}
                  class="mt-0.5 cursor-pointer accent-accent"
                />
                <div>
                  <span class="block text-xs font-semibold text-ink">{m.int_restrict_inbox_title()}</span>
                  <span class="block text-xs text-ink-muted">{m.int_restrict_inbox_desc()}</span>
                </div>
              </div>
              {#if settings.integrations.transmission.restrict_to_inbox}
                <div class="flex flex-col gap-1 border-t border-line-subtle pt-3">
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <span class="text-xs font-medium text-ink-secondary">{m.int_tr_inbox_path()}</span>
                    {#if isFromEnv('integrations.transmission.inbox_root', settings.integrations.transmission.inbox_root || '')}
                      <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
                    {/if}
                  </div>
                  <input
                    type="text"
                    bind:value={settings.integrations.transmission.inbox_root}
                    placeholder={m.int_inbox_placeholder()}
                    class="field-input font-mono text-xs"
                  />
                  <span class="text-[11px] text-ink-muted">{m.int_tr_inbox_hint()}</span>
                </div>
              {/if}
            </div>
          </div>
        {/if}
      </div>
    </div>

    <!-- 5. qBittorrent -->
    <div class="rounded-xl border border-line-subtle bg-surface p-5">
      <div class="flex flex-wrap items-center gap-2.5">
        <h2 class="text-base font-semibold text-accent">qBittorrent</h2>
        {#if 'qBittorrent' in services}
          <StatusBadge connected={Boolean(services['qBittorrent'])} />
        {/if}
      </div>
      <p class="mt-1 text-xs text-ink-muted">
        {m.int_qbit_desc()}
      </p>
      <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
        <div class="flex items-start gap-2.5">
          <input type="checkbox" bind:checked={settings.integrations.qbittorrent.enabled} class="mt-0.5 cursor-pointer accent-accent" />
          <div>
            <span class="block text-xs font-semibold text-ink">{m.int_qbit_enable()}</span>
            <span class="block text-xs text-ink-muted">{m.int_qbit_enable_desc()}</span>
          </div>
        </div>

        {#if settings.integrations.qbittorrent.enabled}
          <div class="space-y-4 border-t border-line-subtle pt-4">
            <div class="flex flex-col gap-1">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="text-xs font-medium text-ink-secondary">{m.int_qbit_url()}</span>
                {#if isFromEnv('integrations.qbittorrent.url', settings.integrations.qbittorrent.url)}
                  <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
                {/if}
              </div>
              <input
                type="text"
                bind:value={settings.integrations.qbittorrent.url}
                placeholder="http://192.168.1.10:8080"
                class="field-input"
              />
            </div>
            <SecretField
              secretKey="qbittorrent_api_key"
              label={m.int_qbit_api_key()}
              description={m.int_qbit_api_key_desc()}
              placeholder="qbt_..."
              {secrets}
              draftValue={secretDrafts['qbittorrent_api_key']}
              oninput={(v) => setDraft('qbittorrent_api_key', v)}
            />
            <SecretField
              secretKey="qbittorrent_user"
              label={m.int_qbit_user()}
              {secrets}
              draftValue={secretDrafts['qbittorrent_user']}
              oninput={(v) => setDraft('qbittorrent_user', v)}
            />
            <SecretField
              secretKey="qbittorrent_pass"
              label={m.int_qbit_pass()}
              {secrets}
              draftValue={secretDrafts['qbittorrent_pass']}
              oninput={(v) => setDraft('qbittorrent_pass', v)}
            />
            <div class="flex flex-wrap items-center gap-2.5">
              <Button
                variant="secondary"
                size="sm"
                disabled={Boolean(testingService['qbittorrent'])}
                onclick={() => void testIntegration('qbittorrent')}
              >
                {testingService['qbittorrent'] ? m.btn_testing() : m.btn_test_connection()}
              </Button>
              {#if testServiceResult['qbittorrent']}
                <span class={`text-xs font-medium ${testServiceResult['qbittorrent'].ok ? 'text-success-ink' : 'text-danger-ink'}`}>
                  {testServiceResult['qbittorrent'].text}
                </span>
              {/if}
            </div>
            <div class="rounded-lg border border-line-subtle bg-surface p-3.5 space-y-3">
              <div class="flex items-start gap-2.5">
                <input
                  type="checkbox"
                  bind:checked={settings.integrations.qbittorrent.restrict_to_inbox}
                  class="mt-0.5 cursor-pointer accent-accent"
                />
                <div>
                  <span class="block text-xs font-semibold text-ink">{m.int_restrict_inbox_title()}</span>
                  <span class="block text-xs text-ink-muted">{m.int_restrict_inbox_desc()}</span>
                </div>
              </div>
              {#if settings.integrations.qbittorrent.restrict_to_inbox}
                <div class="flex flex-col gap-1 border-t border-line-subtle pt-3">
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <span class="text-xs font-medium text-ink-secondary">{m.int_qbit_inbox_path()}</span>
                    {#if isFromEnv('integrations.qbittorrent.inbox_root', settings.integrations.qbittorrent.inbox_root || '')}
                      <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
                    {/if}
                  </div>
                  <input
                    type="text"
                    bind:value={settings.integrations.qbittorrent.inbox_root}
                    placeholder={m.int_inbox_placeholder()}
                    class="field-input font-mono text-xs"
                  />
                  <span class="text-[11px] text-ink-muted">{m.int_qbit_inbox_hint()}</span>
                </div>
              {/if}
            </div>
          </div>
        {/if}
      </div>
    </div>
  </div>
{/if}

<!-- Sub-tab 3: Notifications (4 Interactive Bots + Bespoke Channels) -->
{#if subTab === 'notifications'}
  <div class="space-y-4">
    <!-- 1. Discord Interactive Bot -->
    <div class="rounded-xl border border-line-subtle bg-surface p-5">
      <div class="flex flex-wrap items-center gap-2.5">
        <h2 class="text-base font-semibold text-accent">{m.bot_discord_title()}</h2>
        {#if 'Discord' in services}
          <StatusBadge connected={Boolean(services['Discord'])} connectedLabel={m.badge_configured()} disconnectedLabel={m.badge_not_configured()} />
        {/if}
      </div>
      <p class="mt-1 text-xs text-ink-muted">
        {m.bot_discord_desc()}
      </p>
      <details class="mt-2 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle px-3 py-2 text-xs">
        <summary class="cursor-pointer select-none font-medium text-ink-secondary hover:text-accent">
          {m.bot_discord_setup_title()}
        </summary>
        <div class="mt-2.5 space-y-2.5">
          <div>
            <a
              href="https://discord.com/developers/applications"
              target="_blank"
              rel="noopener noreferrer"
              class="inline-flex items-center gap-1 font-semibold text-accent underline underline-offset-2 hover:opacity-80"
            >
              Discord Developer Portal ↗
            </a>
          </div>
          <p class="whitespace-pre-line leading-relaxed text-ink-muted">{m.bot_discord_setup_steps()}</p>
          <div class="flex flex-col gap-1 border-t border-line-subtle pt-2.5">
            <span class="text-[11px] font-medium text-ink-secondary">{m.bot_discord_app_id_label()}</span>
            <input
              type="text"
              bind:value={discordAppId}
              placeholder={m.bot_discord_app_id_placeholder()}
              class="field-input font-mono text-xs"
            />
          </div>
          <div class="overflow-x-auto rounded-md border border-line-subtle bg-surface px-2.5 py-2 font-mono text-[11px] text-ink break-all">
            {discordInviteUrl}
          </div>
          <div class="flex flex-wrap items-center justify-end gap-2">
            <button
              type="button"
              onclick={copyDiscordInviteUrl}
              class="rounded-md border border-line bg-surface px-2.5 py-1 text-[11px] font-semibold text-ink hover:bg-surface-hover-strong"
            >
              {discordInviteCopied ? m.bot_slack_manifest_copied() : m.bot_discord_invite_copy()}
            </button>
            {#if discordInviteValid}
              <a
                href={discordInviteUrl}
                target="_blank"
                rel="noopener noreferrer"
                class="rounded-md bg-accent px-2.5 py-1 text-[11px] font-semibold text-white hover:opacity-90"
              >
                {m.bot_discord_invite_open()}
              </a>
            {/if}
          </div>
        </div>
      </details>
      <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
        <div class="flex items-start gap-2.5">
          <input type="checkbox" bind:checked={settings.interactive_bots.discord.enabled} class="mt-0.5 cursor-pointer accent-accent" />
          <div>
            <span class="block text-xs font-semibold text-ink">{m.bot_discord_enable()}</span>
            <span class="block text-xs text-ink-muted">{m.bot_discord_enable_desc()}</span>
          </div>
        </div>

        {#if settings.interactive_bots.discord.enabled}
          <div class="space-y-4 border-t border-line-subtle pt-4">
            <SecretField
              secretKey="discord_bot_token"
              label={m.bot_discord_token_label()}
              description={m.bot_discord_token_desc()}
              {secrets}
              draftValue={secretDrafts['discord_bot_token']}
              oninput={(v) => setDraft('discord_bot_token', v)}
            />
            <div class="flex flex-col gap-1">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="text-xs font-medium text-ink-secondary">{m.bot_discord_channel_id()}</span>
                {#if isFromEnv('interactive_bots.discord.channel_id', settings.interactive_bots.discord.channel_id)}
                  <span class="rounded-full bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn-ink">{m.badge_from_env()}</span>
                {/if}
              </div>
              <span class="text-[11px] text-ink-muted">{m.bot_discord_channel_hint()}</span>
              <input
                type="text"
                bind:value={settings.interactive_bots.discord.channel_id}
                placeholder="e.g. 123456789012345678"
                class="field-input"
              />
            </div>
            <div>
              <button
                type="button"
                disabled={testingBotId === 'discord' || !canTestBot('discord')}
                onclick={() => testInteractiveBot('discord')}
                class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
              >
                {testingBotId === 'discord' ? m.btn_sending() : m.btn_send_test()}
              </button>
              {#if botTestStates['discord']}
                {@const st = botTestStates['discord']}
                <span class="text-xs font-medium {st.status === 'confirmed' ? 'text-success-ink' : st.status === 'waiting' ? 'text-accent' : 'text-ink-muted'}">
                  {#if st.status === 'waiting'}⏳ {m.bot_test_waiting({ seconds: st.remainingSec })}
                  {:else if st.status === 'confirmed'}✅ {st.edited ? m.bot_test_confirmed_edited() : m.bot_test_confirmed_simple()}
                  {:else}⏱️ {m.bot_test_expired_ui()}{/if}
                </span>
              {/if}
            </div>
          </div>
        {/if}
      </div>
    </div>

    <!-- 2. Telegram Interactive Bot -->
    <div class="rounded-xl border border-line-subtle bg-surface p-5">
      <div class="flex flex-wrap items-center gap-2.5">
        <h2 class="text-base font-semibold text-accent">{m.bot_telegram_title()}</h2>
        {#if 'Telegram' in services}
          <StatusBadge connected={Boolean(services['Telegram'])} connectedLabel={m.badge_configured()} disconnectedLabel={m.badge_not_configured()} />
        {/if}
      </div>
      <p class="mt-1 text-xs text-ink-muted">
        {m.bot_telegram_desc()}
      </p>
      <details class="mt-2 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle px-3 py-2 text-xs">
        <summary class="cursor-pointer select-none font-medium text-ink-secondary hover:text-accent">
          {m.bot_telegram_setup_title()}
        </summary>
        <p class="mt-2 whitespace-pre-line leading-relaxed text-ink-muted">{m.bot_telegram_setup_steps()}</p>
      </details>
      <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
        <div class="flex items-start gap-2.5">
          <input type="checkbox" bind:checked={settings.interactive_bots.telegram.enabled} class="mt-0.5 cursor-pointer accent-accent" />
          <div>
            <span class="block text-xs font-semibold text-ink">{m.bot_telegram_enable()}</span>
            <span class="block text-xs text-ink-muted">{m.bot_telegram_enable_desc()}</span>
          </div>
        </div>

        {#if settings.interactive_bots.telegram.enabled}
          <div class="space-y-4 border-t border-line-subtle pt-4">
            <SecretField
              secretKey="telegram_bot_token"
              label={m.bot_telegram_token_label()}
              description={m.bot_telegram_token_desc()}
              {secrets}
              draftValue={secretDrafts['telegram_bot_token']}
              oninput={(v) => setDraft('telegram_bot_token', v)}
            />
            <div class="flex flex-col gap-1">
              <span class="text-xs font-medium text-ink-secondary">{m.bot_telegram_chat_id()}</span>
              <div class="flex items-center gap-2">
                <input
                  type="text"
                  bind:value={settings.interactive_bots.telegram.chat_id}
                  placeholder="e.g. 123456789 or -1001234567890"
                  class="field-input flex-1"
                />
                <button
                  type="button"
                  disabled={detectingTelegramChatId || !hasSecretConfigured('telegram_bot_token')}
                  onclick={detectTelegramChatId}
                  class="h-[34px] shrink-0 rounded-lg border border-line bg-surface-muted px-3 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {detectingTelegramChatId ? m.bot_telegram_detecting() : m.bot_telegram_detect_chat_id()}
                </button>
              </div>
              <span class="text-[11px] text-ink-muted">{m.bot_telegram_chat_id_hint()}</span>
            </div>
            <div>
              <button
                type="button"
                disabled={testingBotId === 'telegram' || !canTestBot('telegram')}
                onclick={() => testInteractiveBot('telegram')}
                class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
              >
                {testingBotId === 'telegram' ? m.btn_sending() : m.btn_send_test()}
              </button>
              {#if botTestStates['telegram']}
                {@const st = botTestStates['telegram']}
                <span class="text-xs font-medium {st.status === 'confirmed' ? 'text-success-ink' : st.status === 'waiting' ? 'text-accent' : 'text-ink-muted'}">
                  {#if st.status === 'waiting'}⏳ {m.bot_test_waiting({ seconds: st.remainingSec })}
                  {:else if st.status === 'confirmed'}✅ {st.edited ? m.bot_test_confirmed_edited() : m.bot_test_confirmed_simple()}
                  {:else}⏱️ {m.bot_test_expired_ui()}{/if}
                </span>
              {/if}
            </div>
          </div>
        {/if}
      </div>
    </div>

    <!-- 3. Slack Interactive Bot -->
    <div class="rounded-xl border border-line-subtle bg-surface p-5">
      <div class="flex flex-wrap items-center gap-2.5">
        <h2 class="text-base font-semibold text-accent">{m.bot_slack_title()}</h2>
        {#if 'Slack' in services}
          <StatusBadge connected={Boolean(services['Slack'])} connectedLabel={m.badge_configured()} disconnectedLabel={m.badge_not_configured()} />
        {/if}
      </div>
      <p class="mt-1 text-xs text-ink-muted">
        {m.bot_slack_desc()}
      </p>
      <details class="mt-2 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle px-3 py-2 text-xs">
        <summary class="cursor-pointer select-none font-medium text-ink-secondary hover:text-accent">
          {m.bot_slack_setup_title()}
        </summary>
        <div class="mt-2.5 space-y-2.5">
          <div>
            <a
              href="https://api.slack.com/apps"
              target="_blank"
              rel="noopener noreferrer"
              class="inline-flex items-center gap-1 font-semibold text-accent underline underline-offset-2 hover:opacity-80"
            >
              api.slack.com/apps ↗
            </a>
          </div>
          <p class="whitespace-pre-line leading-relaxed text-ink-muted">{m.bot_slack_setup_steps()}</p>
          <div class="flex justify-end border-t border-line-subtle pt-2">
            <button
              type="button"
              onclick={copySlackManifest}
              class="rounded-md border border-line bg-surface px-2.5 py-1 text-[11px] font-semibold text-ink hover:bg-surface-hover-strong"
            >
              {slackManifestCopied ? m.bot_slack_manifest_copied() : m.bot_slack_manifest_copy()}
            </button>
          </div>
          <pre class="overflow-x-auto rounded-md border border-line-subtle bg-surface p-2.5 font-mono text-[11px] leading-relaxed text-ink">{SLACK_APP_MANIFEST}</pre>
        </div>
      </details>
      <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
        <div class="flex items-start gap-2.5">
          <input type="checkbox" bind:checked={settings.interactive_bots.slack.enabled} class="mt-0.5 cursor-pointer accent-accent" />
          <div>
            <span class="block text-xs font-semibold text-ink">{m.bot_slack_enable()}</span>
            <span class="block text-xs text-ink-muted">{m.bot_slack_enable_desc()}</span>
          </div>
        </div>

        {#if settings.interactive_bots.slack.enabled}
          <div class="space-y-4 border-t border-line-subtle pt-4">
            <SecretField
              secretKey="slack_app_token"
              label={m.bot_slack_app_token_label()}
              description={m.bot_slack_app_token_desc()}
              {secrets}
              draftValue={secretDrafts['slack_app_token']}
              oninput={(v) => setDraft('slack_app_token', v)}
            />
            <SecretField
              secretKey="slack_bot_token"
              label={m.bot_slack_bot_token_label()}
              description={m.bot_slack_bot_token_desc()}
              {secrets}
              draftValue={secretDrafts['slack_bot_token']}
              oninput={(v) => setDraft('slack_bot_token', v)}
            />
            <div class="flex flex-col gap-1">
              <span class="text-xs font-medium text-ink-secondary">{m.bot_slack_channel_id()}</span>
              <input
                type="text"
                bind:value={settings.interactive_bots.slack.channel_id}
                placeholder="e.g. C0123456789"
                class="field-input"
              />
            </div>
            <div>
              <button
                type="button"
                disabled={testingBotId === 'slack' || !canTestBot('slack')}
                onclick={() => testInteractiveBot('slack')}
                class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
              >
                {testingBotId === 'slack' ? m.btn_sending() : m.btn_send_test()}
              </button>
              {#if botTestStates['slack']}
                {@const st = botTestStates['slack']}
                <span class="text-xs font-medium {st.status === 'confirmed' ? 'text-success-ink' : st.status === 'waiting' ? 'text-accent' : 'text-ink-muted'}">
                  {#if st.status === 'waiting'}⏳ {m.bot_test_waiting({ seconds: st.remainingSec })}
                  {:else if st.status === 'confirmed'}✅ {st.edited ? m.bot_test_confirmed_edited() : m.bot_test_confirmed_simple()}
                  {:else}⏱️ {m.bot_test_expired_ui()}{/if}
                </span>
              {/if}
            </div>
          </div>
        {/if}
      </div>
    </div>

    <!-- 4. ntfy Interactive Bot -->
    <div class="rounded-xl border border-line-subtle bg-surface p-5">
      <div class="flex flex-wrap items-center gap-2.5">
        <h2 class="text-base font-semibold text-accent">{m.bot_ntfy_title()}</h2>
        {#if 'ntfy' in services}
          <StatusBadge connected={Boolean(services['ntfy'])} connectedLabel={m.badge_configured()} disconnectedLabel={m.badge_not_configured()} />
        {/if}
      </div>
      <p class="mt-1 text-xs text-ink-muted">
        {m.bot_ntfy_desc()}
      </p>
      <details class="mt-2 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle px-3 py-2 text-xs">
        <summary class="cursor-pointer select-none font-medium text-ink-secondary hover:text-accent">
          {m.bot_ntfy_setup_title()}
        </summary>
        <p class="mt-2 whitespace-pre-line leading-relaxed text-ink-muted">{m.bot_ntfy_setup_steps()}</p>
      </details>
      <div class="mt-3.5 max-w-xl rounded-lg border border-line-subtle bg-surface-subtle p-4 space-y-4">
        <div class="flex items-start gap-2.5">
          <input type="checkbox" bind:checked={settings.interactive_bots.ntfy.enabled} class="mt-0.5 cursor-pointer accent-accent" />
          <div>
            <span class="block text-xs font-semibold text-ink">{m.bot_ntfy_enable()}</span>
            <span class="block text-xs text-ink-muted">{m.bot_ntfy_enable_desc()}</span>
          </div>
        </div>

        {#if settings.interactive_bots.ntfy.enabled}
          <div class="space-y-4 border-t border-line-subtle pt-4">
            <div class="flex flex-col gap-1">
              <span class="text-xs font-medium text-ink-secondary">{m.bot_ntfy_url()}</span>
              <input
                type="text"
                bind:value={settings.interactive_bots.ntfy.server_url}
                placeholder="https://ntfy.sh"
                class="field-input"
              />
            </div>
            <div class="flex flex-col gap-1">
              <span class="text-xs font-medium text-ink-secondary">{m.bot_ntfy_topic()}</span>
              <div class="flex items-center gap-2">
                <input
                  type="text"
                  bind:value={settings.interactive_bots.ntfy.topic}
                  placeholder="my-movarr-topic"
                  class="field-input flex-1 font-mono text-xs"
                />
                <button
                  type="button"
                  onclick={() => { settings.interactive_bots.ntfy.topic = generateNtfyTopic(); }}
                  class="h-[34px] shrink-0 rounded-lg border border-line bg-surface-muted px-3 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong"
                >
                  {m.bot_ntfy_generate_topic()}
                </button>
              </div>
            </div>
            <SecretField
              secretKey="ntfy_bot_token"
              label={m.bot_ntfy_token_label()}
              description={m.bot_ntfy_token_desc()}
              {secrets}
              draftValue={secretDrafts['ntfy_bot_token']}
              oninput={(v) => setDraft('ntfy_bot_token', v)}
            />
            <div>
              <button
                type="button"
                disabled={testingBotId === 'ntfy' || !canTestBot('ntfy')}
                onclick={() => testInteractiveBot('ntfy')}
                class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
              >
                {testingBotId === 'ntfy' ? m.btn_sending() : m.btn_send_test()}
              </button>
              {#if botTestStates['ntfy']}
                {@const st = botTestStates['ntfy']}
                <span class="text-xs font-medium {st.status === 'confirmed' ? 'text-success-ink' : st.status === 'waiting' ? 'text-accent' : 'text-ink-muted'}">
                  {#if st.status === 'waiting'}⏳ {m.bot_test_waiting({ seconds: st.remainingSec })}
                  {:else if st.status === 'confirmed'}✅ {st.edited ? m.bot_test_confirmed_edited() : m.bot_test_confirmed_simple()}
                  {:else}⏱️ {m.bot_test_expired_ui()}{/if}
                </span>
              {/if}
            </div>
          </div>
        {/if}
      </div>
    </div>

    <!-- Bespoke One-Way Notification Channels -->
    <div class="rounded-xl border border-line-subtle bg-surface p-5">
      <div class="mb-4 space-y-3">
        <div>
          <div class="flex flex-wrap items-center gap-2.5">
            <h2 class="text-base font-semibold text-accent">{m.notif_oneway_title()}</h2>
            {#if 'Notifications' in services}
              <StatusBadge connected={Boolean(services['Notifications'])} connectedLabel={m.badge_configured()} disconnectedLabel={m.badge_not_configured()} />
            {/if}
          </div>
          <p class="mt-0.5 text-xs text-ink-muted">
            {m.notif_oneway_subtitle()}
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <div class="w-44">
            <SearchableSelect
              options={notifTypeOptions}
              bind:value={newNotifType}
              placeholder={m.notif_channels_placeholder()}
              searchable={false}
            />
          </div>
          <button
            type="button"
            disabled={!newNotifType}
            onclick={addNotification}
            class="h-[38px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-40"
          >
            {m.btn_plus_add()}
          </button>
        </div>
      </div>

      {#if settings.notifications.providers.length === 0}
        <div class="max-w-xl rounded-lg border border-dashed border-line-subtle bg-surface-subtle py-6 text-center text-xs text-ink-muted">
          {m.notif_empty()}
        </div>
      {:else}
        <div class="space-y-4">
          {#each settings.notifications.providers as prov, idx (prov.id || `np-${idx}`)}
            {@const schema = NOTIF_SCHEMAS[prov.type] ?? NOTIF_SCHEMAS.bark}
            <div class="max-w-xl rounded-xl border border-line-subtle bg-surface-subtle p-4">
              <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-2.5">
                  <span class="rounded-full bg-accent-soft px-2.5 py-0.5 text-xs font-semibold text-accent">
                    {schema.label}
                  </span>
                  <strong class="text-sm text-ink">{prov.name || schema.label}</strong>
                  <div class="flex items-center gap-1.5 text-xs text-ink-secondary">
                    <input type="checkbox" bind:checked={prov.enabled} class="cursor-pointer accent-accent" />
                    <span>{m.label_enabled()}</span>
                  </div>
                </div>
                <div class="flex items-center gap-2">
                  <button
                    type="button"
                    onclick={() => removeNotification(idx)}
                    class="h-[34px] rounded-lg bg-danger px-3 text-xs font-semibold text-white transition-colors hover:bg-danger-hover"
                  >
                    {m.btn_remove()}
                  </button>
                </div>
              </div>

              <div class="space-y-3.5">
                <div class="flex flex-col gap-1 text-xs text-ink-muted">
                  <span>{m.notif_channel_name()}</span>
                  <input type="text" bind:value={prov.name} class="field-input" />
                </div>

                {#each schema.fields as f (f.key)}
                  <div class="flex flex-col gap-1 text-xs text-ink-muted">
                    <span>{f.label}</span>
                    {#if f.secret}
                      <PasswordInput
                        value={String(prov.config[f.key] ?? '')}
                        placeholder={f.placeholder}
                        oninput={(v) => { prov.config[f.key] = v; }}
                      />
                    {:else if f.type === 'number'}
                      <input
                        type="number"
                        value={Number(prov.config[f.key] ?? 5)}
                        placeholder={f.placeholder}
                        onchange={(e) => { prov.config[f.key] = parseInt(e.currentTarget.value, 10) || 0; }}
                        class="field-input"
                      />
                    {:else}
                      <input
                        type="text"
                        value={String(prov.config[f.key] ?? '')}
                        placeholder={f.placeholder}
                        oninput={(e) => { prov.config[f.key] = e.currentTarget.value; }}
                        class="field-input"
                      />
                    {/if}
                  </div>
                {/each}

                <div class="space-y-2.5 border-t border-line-subtle pt-3">
                  <div class="flex items-start gap-2.5">
                    <input type="checkbox" bind:checked={prov.notify_on_auto_move} class="mt-0.5 cursor-pointer accent-accent" />
                    <div>
                      <span class="block text-xs font-semibold text-ink">{m.notif_on_auto_move()}</span>
                      <span class="block text-xs text-ink-muted">{m.notif_on_auto_move_desc()}</span>
                    </div>
                  </div>
                  <div class="flex items-start gap-2.5">
                    <input type="checkbox" bind:checked={prov.notify_on_pending} class="mt-0.5 cursor-pointer accent-accent" />
                    <div>
                      <span class="block text-xs font-semibold text-ink">{m.notif_on_pending()}</span>
                      <span class="block text-xs text-ink-muted">{m.notif_on_pending_desc()}</span>
                    </div>
                  </div>
                  <div class="flex items-start gap-2.5">
                    <input type="checkbox" bind:checked={prov.notify_on_error} class="mt-0.5 cursor-pointer accent-accent" />
                    <div>
                      <span class="block text-xs font-semibold text-ink">{m.notif_on_error()}</span>
                      <span class="block text-xs text-ink-muted">{m.notif_on_error_desc()}</span>
                    </div>
                  </div>
                </div>

                <div>
                  <button
                    type="button"
                    disabled={testingNotifIdx === idx || !canTestNotification(prov)}
                    onclick={() => testNotification(idx)}
                    class="h-[34px] rounded-lg border border-line bg-surface-muted px-3.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover-strong disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {testingNotifIdx === idx ? m.btn_sending() : m.btn_send_test()}
                  </button>
                </div>
              </div>
            </div>
          {/each}
        </div>
      {/if}
    </div>
  </div>
{/if}

<!-- Sub-tab 5: Logs -->
{#if subTab === 'logs'}
  <LiveLogsView
    {logs}
    connected={sseConnected}
    onclear={onclearlogs}
  />
{/if}

<!-- Sub-tab 7: About -->
{#if subTab === 'about'}
  <div class="rounded-xl border border-line-subtle bg-surface p-5">
    <h2 class="text-base font-semibold text-accent">{m.about_title()}</h2>
    <p class="mt-1 text-xs text-ink-muted">{m.about_subtitle()}</p>

    {#if loadingAbout && !aboutInfo}
      <div class="mt-4 text-xs text-ink-muted">{m.about_loading()}</div>
    {:else if aboutInfo}
      {#if aboutInfo.update_available && aboutInfo.latest_version}
        <div class="mt-4 flex max-w-xl flex-wrap items-center justify-between gap-3 rounded-lg border border-accent/40 bg-accent-soft px-4 py-3 text-xs">
          <span class="font-semibold text-accent-ink">
            {m.about_update_available({ version: String(aboutInfo.latest_version) })}
          </span>
          {#if aboutInfo.release_url}
            <a
              href={String(aboutInfo.release_url)}
              target="_blank"
              rel="noopener noreferrer"
              class="inline-flex h-[30px] items-center rounded-lg bg-accent px-3 text-xs font-semibold text-accent-fg transition-colors hover:bg-accent-hover"
            >
              {m.about_view_release()} ↗
            </a>
          {/if}
        </div>
      {/if}
      <div class="mt-4 max-w-xl divide-y divide-line-subtle rounded-lg border border-line-subtle bg-surface-subtle text-xs">
        {#each [
          [m.about_movarr_version(), `v${aboutInfo.version}`],
          [m.about_python_runtime(), String(aboutInfo.python_version || '—')],
          [m.about_python_executable(), String(aboutInfo.python_executable || '—')],
          [m.about_sqlite_version(), String(aboutInfo.sqlite_version || '—')],
          [m.about_os(), String(aboutInfo.os || '—')],
          [m.about_architecture(), String(aboutInfo.architecture || '—')],
          [m.about_environment(), String(aboutInfo.environment || '—')],
          [m.about_move_backend(), String(aboutInfo.move_backend || '—')],
          [m.about_inbox_folder(), String(aboutInfo.inbox_dir || '—')],
          [m.about_media_folder(), String(aboutInfo.media_dir || '—')],
          [m.about_db_file(), String(aboutInfo.db_file || '—')],
          [m.about_settings_file(), String(aboutInfo.settings_file || '—')],
        ] as [label, val] (label)}
          <div class="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
            <span class="font-medium text-ink-secondary">{label}</span>
            <Chip variant="code" shape="tag">{val}</Chip>
          </div>
        {/each}
      </div>
    {/if}
  </div>
{/if}
</div>
{/key}

<Modal
  open={Boolean(pendingSubTab)}
  title={m.modal_unsaved_title()}
  onclose={() => { pendingSubTab = null; }}
>
  <p>{m.modal_unsaved_tab_desc()}</p>
  {#snippet actions()}
    <Button variant="secondary" onclick={() => { pendingSubTab = null; }}>
      {m.btn_stay()}
    </Button>
    <Button variant="danger" onclick={discardSubTabChange}>
      {m.btn_discard_switch()}
    </Button>
    <Button variant="primary" disabled={saving} onclick={saveSubTabChange}>
      {saving ? m.btn_saving() : m.btn_save_switch()}
    </Button>
  {/snippet}
</Modal>
