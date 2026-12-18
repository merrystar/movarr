<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { flip } from 'svelte/animate';
  import { fly } from 'svelte/transition';
  import { KeyRound, LogOut, Monitor, Moon, Sun, User } from 'lucide-svelte';
  import * as m from './paraglide/messages';
  import { setLocale } from './paraglide/runtime';
  import Button from './lib/components/Button.svelte';
  import Chip from './lib/components/Chip.svelte';
  import DropdownMenu from './lib/components/DropdownMenu.svelte';
  import Modal from './lib/components/Modal.svelte';
  import PasswordInput from './lib/components/PasswordInput.svelte';
  import PasswordStrength from './lib/components/PasswordStrength.svelte';
  import TooltipHost from './lib/components/TooltipHost.svelte';
  import JobsView from './lib/views/JobsView.svelte';
  import LoginView from './lib/views/LoginView.svelte';
  import MovedFilesView from './lib/views/MovedFilesView.svelte';
  import SettingsView from './lib/views/SettingsView.svelte';
  import SetupWizard from './lib/views/SetupWizard.svelte';
  import {
    DEFAULT_AI_PROMPT,
    DEFAULT_GENRE_LIST,
    type GenreInfo,
    type LogEntry,
    type ReorganizeRecommendation,
    type RuntimeDefaults,
    type SecretSummary,
    type SelectOption,
    type SettingsData,
    type TrackedItem,
  } from './lib/types';

  let authState = $state<'loading' | 'setup' | 'login' | 'ready'>('loading');
  let authUsername = $state('');
  let accountMenuOpen = $state(false);
  let accountMenuBtnEl: HTMLButtonElement | undefined = $state();
  let accountMenuWrapEl: HTMLDivElement | undefined = $state();
  let accountModalOpen = $state(false);
  let accountUsername = $state('');
  let currentPassword = $state('');
  let newPassword = $state('');
  let confirmNewPassword = $state('');
  let updatingAccount = $state(false);
  let accountError = $state('');

  function openAccountModal() {
    accountMenuOpen = false;
    accountUsername = authUsername;
    currentPassword = '';
    newPassword = '';
    confirmNewPassword = '';
    accountError = '';
    accountModalOpen = true;
  }

  async function updateAccount(e?: Event) {
    e?.preventDefault();
    accountError = '';
    if (!currentPassword) {
      accountError = m.security_err_current_required();
      return;
    }
    if (newPassword && newPassword.length < 4) {
      accountError = m.security_err_new_length();
      return;
    }
    if (newPassword && newPassword !== confirmNewPassword) {
      accountError = m.security_err_mismatch();
      return;
    }
    updatingAccount = true;
    try {
      const res = await fetch('/api/auth/account', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          current_password: currentPassword,
          username: accountUsername.trim(),
          new_password: newPassword,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        accountError = data.detail || m.security_err_failed();
        return;
      }
      authUsername = data.username || accountUsername.trim();
      accountModalOpen = false;
      currentPassword = '';
      newPassword = '';
      confirmNewPassword = '';
      showToast(m.security_toast_updated());
    } catch (err) {
      accountError = m.err_generic({ error: String(err) });
    } finally {
      updatingAccount = false;
    }
  }
  let detectedHomeCountry = $state('United States');
  let detectedLanguage = $state('en-US');
  let initialOpenJobId = $state<string | null>(null);

  function detectBrowserUiLanguage(): 'en' | 'ko' {
    try {
      const langs = navigator.languages?.length ? navigator.languages : [navigator.language || 'en'];
      for (const raw of langs) {
        const base = raw.toLowerCase().split('-')[0];
        if (base === 'ko') return 'ko';
        if (base === 'en') return 'en';
      }
    } catch {
      // ignore
    }
    return 'en';
  }

  const initialUiLanguage = detectBrowserUiLanguage();
  let uiLanguage = $state<'en' | 'ko'>(initialUiLanguage);
  function applyUiLanguage(lang: string) {
    const norm: 'en' | 'ko' = lang === 'ko' ? 'ko' : 'en';
    uiLanguage = norm;
    setLocale(norm, { reload: false });
  }
  setLocale(initialUiLanguage, { reload: false });

  $effect(() => {
    const cfgLang = settings?.general?.ui_language;
    if (cfgLang && (cfgLang === 'en' || cfgLang === 'ko') && cfgLang !== uiLanguage) {
      applyUiLanguage(cfgLang);
    }
  });

  const VALID_MAIN_TABS = ['queue', 'history', 'jobs', 'settings'] as const;
  type MainTab = (typeof VALID_MAIN_TABS)[number];

  function parseMainTabFromHash(): MainTab {
    const raw = window.location.hash.replace(/^#\/?/, '').split('?')[0].split('/')[0]?.toLowerCase() ?? '';
    if ((VALID_MAIN_TABS as readonly string[]).includes(raw)) {
      return raw as MainTab;
    }
    return 'queue';
  }

  let mainTab = $state<MainTab>(parseMainTabFromHash());
  $effect(() => {
    if (mainTab !== 'settings') {
      const target = `#${mainTab}`;
      // Preserve hash query params (e.g. #history?status=ignored&page=2) when already on the same tab
      const currentTabInHash = window.location.hash.replace(/^#\/?/, '').split('?')[0].split('/')[0]?.toLowerCase() ?? '';
      if (currentTabInHash !== mainTab) {
        history.replaceState(null, '', target);
      }
    }
  });
  let themeMode = $state<'auto' | 'light' | 'dark'>('auto');
  let settings = $state<SettingsData | null>(null);
  let runtimeDefaults = $state<RuntimeDefaults>({ torrent_dir: '', media_dir: '', transmission_url: '' });
  let rawCountries = $state<{ code: string; name: string }[]>([]);
  const countryOptions = $derived.by<SelectOption[]>(() => {
    let dn: Intl.DisplayNames | null = null;
    try {
      dn = new Intl.DisplayNames([uiLanguage], { type: 'region' });
    } catch {
      dn = null;
    }
    return rawCountries
      .map((c) => {
        let localized = c.name;
        if (dn && c.code) {
          try {
            localized = dn.of(c.code.toUpperCase()) || c.name;
          } catch {
            localized = c.name;
          }
        }
        return { value: c.name, label: localized };
      })
      .sort((a, b) => a.label.localeCompare(b.label, uiLanguage));
  });
  let countryCodeByName = $state<Record<string, string>>({});
  let languageOptions = $state<SelectOption[]>([]);
  let genreList = $state<GenreInfo[]>(DEFAULT_GENRE_LIST);
  let savedSettingsJson = $state('');
  let secretDrafts = $state<Record<string, string>>({});
  let savingSettings = $state(false);
  let pendingNavTab = $state<'queue' | 'history' | 'jobs' | 'settings' | null>(null);
  let services = $state<Record<string, boolean>>({});
  let updateAvailable = $state(false);
  let secrets = $state<SecretSummary[]>([]);
  let items = $state<TrackedItem[]>([]);
  let itemCounts = $state<Record<string, number>>({});
  let existingBannerDismissed = $state(false);
  let reorganizeRecommended = $state<ReorganizeRecommendation | null>(null);
  let runningReorgDryRun = $state(false);

  let aiModelsByKey = $state<Record<string, string[]>>({});
  let aiModelsLoadingByKey = $state<Record<string, boolean>>({});

  let logs = $state<LogEntry[]>([]);
  let sseConnected = $state(false);
  let logSource: EventSource | null = null;

  const TOAST_DURATION_MS = 4500;
  interface ToastItem {
    id: number;
    message: string;
    remainingMs: number;
    startedAt: number;
    timer: ReturnType<typeof setTimeout> | null;
  }
  let toasts = $state<ToastItem[]>([]);
  let toastPaused = $state(false);
  let toastSeq = 0;

  const hasSecretDrafts = $derived(
    Object.entries(secretDrafts).some(([k, v]) => {
      const cur = secrets.find((s) => s.key === k)?.value ?? '';
      return (v ?? '').trim() !== cur;
    })
  );

  const isDirty = $derived(
    (settings !== null && savedSettingsJson !== '' && JSON.stringify(settings) !== savedSettingsJson) ||
      hasSecretDrafts
  );

  function showToast(msg: string) {
    const id = ++toastSeq;
    const now = Date.now();
    const timer = toastPaused
      ? null
      : setTimeout(() => { dismissToast(id); }, TOAST_DURATION_MS);
    toasts = [
      ...toasts.slice(-4),
      { id, message: msg, remainingMs: TOAST_DURATION_MS, startedAt: now, timer },
    ];
  }

  function dismissToast(id: number) {
    const target = toasts.find((t) => t.id === id);
    if (target?.timer) clearTimeout(target.timer);
    toasts = toasts.filter((t) => t.id !== id);
    if (toasts.length === 0) toastPaused = false;
  }

  function pauseAllToasts() {
    if (toastPaused) return;
    toastPaused = true;
    const now = Date.now();
    for (const t of toasts) {
      if (t.timer) {
        clearTimeout(t.timer);
        t.timer = null;
      }
      t.remainingMs = Math.max(0, t.remainingMs - (now - t.startedAt));
    }
  }

  function resumeAllToasts() {
    if (!toastPaused) return;
    toastPaused = false;
    const now = Date.now();
    for (const t of toasts) {
      t.startedAt = now;
      const delay = Math.max(50, t.remainingMs);
      t.timer = setTimeout(() => { dismissToast(t.id); }, delay);
    }
  }

  function normalizeSettings(raw: SettingsData & { _runtime?: RuntimeDefaults }): SettingsData {
    if (raw._runtime) {
      runtimeDefaults = raw._runtime;
      delete raw._runtime;
    }
    const sData: SettingsData = raw;
    if (sData.general.torrent_dir === undefined) sData.general.torrent_dir = '';
    if (sData.general.media_dir === undefined) sData.general.media_dir = '';
    if (sData.general.web_ui_public_url === undefined) sData.general.web_ui_public_url = '';
    if (!sData.general.move_backend) sData.general.move_backend = 'local';
    if (!Array.isArray(sData.general.ignore_names)) {
      const rawIgn = typeof sData.general.ignore_names === 'string' ? (sData.general.ignore_names as string) : '';
      sData.general.ignore_names = rawIgn ? rawIgn.split(',').map((x) => x.trim()).filter(Boolean) : [];
    }
    if (!sData.general.ui_language) sData.general.ui_language = uiLanguage;
    if (!sData.general.home_country) sData.general.home_country = 'United States';
    if (sData.general.tmdb_enabled === undefined) sData.general.tmdb_enabled = true;
    if (sData.general.imdb_enabled === undefined) sData.general.imdb_enabled = false;
    if (sData.general.metadata_provider_order !== 'imdb_first') sData.general.metadata_provider_order = 'tmdb_first';
    if (sData.general.primary_downloader !== 'qbittorrent') sData.general.primary_downloader = 'transmission';
    if (sData.general.tmdb_language === undefined) sData.general.tmdb_language = 'en-US';
    if (sData.general.imdb_auto_confidence === undefined) sData.general.imdb_auto_confidence = 0.8;
    if (sData.general.stable_scans_required === undefined) sData.general.stable_scans_required = 2;
    if (sData.general.allow_unknown_token_fallback === undefined) sData.general.allow_unknown_token_fallback = true;
    if (!sData.general.title_parser) sData.general.title_parser = 'builtin';
    if (!Array.isArray(sData.general.title_parsers) || sData.general.title_parsers.length === 0) {
      sData.general.title_parsers = [sData.general.title_parser];
    }
    sData.general.title_parser = sData.general.title_parsers[0] || 'builtin';
    if (sData.general.custom_title_parser === undefined) sData.general.custom_title_parser = '';
    if (sData.adult_guard.auto_move === undefined) sData.adult_guard.auto_move = false;
    if (!Array.isArray(sData.adult_guard.keywords)) {
      sData.adult_guard.keywords = [...(runtimeDefaults.default_adult_keywords ?? [])];
    }
    if (!sData.integrations) {
      sData.integrations = {
        plex: { enabled: true, url: '' },
        radarr: { enabled: true, url: '' },
        sonarr: { enabled: true, url: '' },
        transmission: { enabled: true, url: '' },
        qbittorrent: { enabled: false, url: '' },
      };
    }
    for (const key of ['plex', 'radarr', 'sonarr', 'transmission', 'qbittorrent'] as const) {
      if (!sData.integrations[key]) {
        sData.integrations[key] = { enabled: key !== 'qbittorrent', url: '' };
      }
    }
    if (!Array.isArray(sData.integrations.plex.tv_sync_mappings)) {
      sData.integrations.plex.tv_sync_mappings = [];
    }
    if (sData.integrations.plex.tv_sync_enabled === undefined) {
      sData.integrations.plex.tv_sync_enabled = sData.integrations.plex.tv_sync_mappings.length > 0;
    }
    if (!Array.isArray(sData.integrations.radarr.rules)) {
      sData.integrations.radarr.rules = [];
    }
    if (sData.integrations.radarr.auto_register_enabled === undefined) {
      sData.integrations.radarr.auto_register_enabled = sData.integrations.radarr.rules.length > 0;
    }
    if (!Array.isArray(sData.integrations.sonarr.rules)) {
      sData.integrations.sonarr.rules = [];
    }
    if (sData.integrations.sonarr.auto_register_enabled === undefined) {
      sData.integrations.sonarr.auto_register_enabled = sData.integrations.sonarr.rules.length > 0;
    }
    if (!Array.isArray(sData.ai.providers) || sData.ai.providers.length === 0) {
      sData.ai.providers = [
        {
          id: 'ai000001',
          provider: 'jev',
          enabled: true,
          model: '',
          base_url: '',
          prompt_template: DEFAULT_AI_PROMPT,
        },
      ];
    }
    sData.ai.providers.forEach((p) => {
      if (!p.prompt_template) p.prompt_template = DEFAULT_AI_PROMPT;
    });
    if (sData.ai.request_delay_sec === undefined) sData.ai.request_delay_sec = 0.5;
    if (sData.ai.retry_delay_sec === undefined) sData.ai.retry_delay_sec = 3.0;
    if (sData.ai.max_retries === undefined) sData.ai.max_retries = 2;
    if (!sData.notifications || !Array.isArray(sData.notifications.providers)) {
      sData.notifications = { providers: [] };
    }
    if (!sData.interactive_bots) {
      sData.interactive_bots = {
        discord: { enabled: true, channel_id: '' },
        telegram: { enabled: false, chat_id: '' },
        slack: { enabled: false, channel_id: '' },
        ntfy: { enabled: false, server_url: 'https://ntfy.sh', topic: '' },
      };
    }
    return sData;
  }

  function modelCacheKey(provider: string, baseUrl: string): string {
    return `${provider}|${(baseUrl || '').trim()}`;
  }

  async function refreshModelsFor(provider: string, baseUrl: string = '') {
    const key = modelCacheKey(provider, baseUrl);
    aiModelsLoadingByKey = { ...aiModelsLoadingByKey, [key]: true };
    try {
      const qs = new URLSearchParams({ provider });
      if (baseUrl.trim()) qs.set('base_url', baseUrl.trim());
      const res = await fetch('/api/ai/models?' + qs.toString());
      const data = await res.json();
      aiModelsByKey = { ...aiModelsByKey, [key]: res.ok ? (data.models || []) : [] };
    } catch {
      aiModelsByKey = { ...aiModelsByKey, [key]: [] };
    } finally {
      aiModelsLoadingByKey = { ...aiModelsLoadingByKey, [key]: false };
    }
  }

  async function refreshAllAiModels() {
    if (!settings || !settings.ai.enabled) return;
    const unique = new Map<string, [string, string]>();
    for (const p of settings.ai.providers) {
      const k = modelCacheKey(p.provider, p.base_url);
      if (!unique.has(k)) unique.set(k, [p.provider, p.base_url]);
    }
    await Promise.all(Array.from(unique.values()).map(([pr, bu]) => refreshModelsFor(pr, bu)));
  }

  async function refreshStatus() {
    const res = await fetch('/api/status');
    if (res.ok) {
      const data = await res.json();
      services = data.services || {};
      updateAvailable = Boolean(data.update_available);
    }
  }

  async function refreshItems() {
    const res = await fetch('/api/items');
    if (res.ok) {
      const data = await res.json();
      items = data.items || [];
      itemCounts = data.counts || {};
      existingBannerDismissed = Boolean(data.existing_banner_dismissed);
    }
  }

  async function dismissExistingBanner() {
    existingBannerDismissed = true;
    try {
      await fetch('/api/ui/dismiss-existing-banner', { method: 'POST' });
    } catch {
      // ignore transient network errors
    }
  }

  async function runRecommendedReorgDryRun() {
    runningReorgDryRun = true;
    try {
      const res = await fetch('/api/jobs/reorganize_media/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dry_run: true }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        showToast(m.toast_reorg_dry_run_failed({ detail: String(data.detail || res.status) }));
        return;
      }
      reorganizeRecommended = null;
      initialOpenJobId = 'reorganize_media';
      switchMainTab('jobs');
      showToast(m.toast_reorg_dry_run_started());
    } catch (err) {
      showToast(m.err_request({ error: String(err) }));
    } finally {
      runningReorgDryRun = false;
    }
  }

  function detectBrowserCountry(countries: { code: string; name: string }[]): string {
    try {
      const langs = navigator.languages?.length ? navigator.languages : [navigator.language || 'en-US'];
      for (const raw of langs) {
        if (!raw) continue;
        const loc = new Intl.Locale(raw).maximize();
        const region = (loc.region || '').toUpperCase();
        const found = countries.find((c) => c.code.toUpperCase() === region);
        if (found) return found.name;
      }
    } catch {
      // fallback below
    }
    return 'United States';
  }

  async function loadPublicReferences() {
    const [countriesRes, langsRes] = await Promise.all([
      fetch('/api/countries'),
      fetch('/api/languages'),
    ]);
    if (countriesRes.ok) {
      const cJson = await countriesRes.json();
      if (Array.isArray(cJson.countries) && cJson.countries.length > 0) {
        const list = cJson.countries as { code: string; name: string }[];
        rawCountries = list;
        const codeMap: Record<string, string> = {};
        for (const c of list) codeMap[c.name] = c.code;
        countryCodeByName = codeMap;
        detectedHomeCountry = detectBrowserCountry(list);
      }
    }
    if (langsRes.ok) {
      const lJson = await langsRes.json();
      if (Array.isArray(lJson.languages) && lJson.languages.length > 0) {
        const lList = lJson.languages as { code: string; label: string }[];
        languageOptions = lList.map((l) => ({
          value: l.code,
          label: l.label,
        }));
        try {
          const langs = navigator.languages?.length ? navigator.languages : [navigator.language || 'en-US'];
          for (const raw of langs) {
            if (!raw) continue;
            const loc = new Intl.Locale(raw).maximize();
            const candidate = `${loc.language}-${loc.region}`;
            if (lList.some((l) => l.code === candidate)) {
              detectedLanguage = candidate;
              break;
            }
          }
        } catch {
          // keep default
        }
      }
    }
  }

  async function bootstrapAuth() {
    await loadPublicReferences();
    const res = await fetch('/api/auth/status');
    if (!res.ok) {
      authState = 'login';
      return;
    }
    const data = await res.json();
    if (data.setup_required) {
      authState = 'setup';
      return;
    }
    if (!data.authenticated) {
      authState = 'login';
      return;
    }
    authUsername = data.username || '';
    authState = 'ready';
    await loadAll();
  }

  async function handleAuthSuccess(username: string) {
    authUsername = username;
    authState = 'ready';
    await loadAll();
  }

  async function handleLogout() {
    await fetch('/api/auth/logout', { method: 'POST' });
    logSource?.close();
    logSource = null;
    sseConnected = false;
    settings = null;
    authUsername = '';
    authState = 'login';
  }

  async function loadAll() {
    // Load local state first so slow/unreachable external integrations never block initial UI render
    const [sRes, secRes, itemsRes, genresRes] = await Promise.all([
      fetch('/api/settings'),
      fetch('/api/secrets'),
      fetch('/api/items'),
      fetch('/api/genres'),
    ]);
    if (sRes.status === 401) {
      authState = 'login';
      return;
    }
    const sData = normalizeSettings(await sRes.json());
    settings = sData;
    savedSettingsJson = JSON.stringify(sData);
    secretDrafts = {};
    secrets = secRes.ok ? ((await secRes.json()).secrets || []) : [];
    const itemsJson = itemsRes.ok ? await itemsRes.json() : {};
    items = itemsJson.items || [];
    itemCounts = itemsJson.counts || {};
    existingBannerDismissed = Boolean(itemsJson.existing_banner_dismissed);
    if (genresRes.ok) {
      const gJson = await genresRes.json();
      if (Array.isArray(gJson.genres) && gJson.genres.length > 0) {
        genreList = gJson.genres.map((g: { name: string; providers?: Array<'tmdb' | 'imdb'> }) => ({
          name: String(g.name),
          providers: Array.isArray(g.providers) ? g.providers : ['tmdb'],
        }));
      }
    }
    void refreshStatus();
    void refreshAllAiModels();
  }

  async function saveAllSettings(): Promise<boolean> {
    if (!settings || !isDirty) return true;
    savingSettings = true;
    try {
      const settingsChanged = JSON.stringify(settings) !== savedSettingsJson;
      if (settingsChanged) {
        const res = await fetch('/api/settings', {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(settings),
        });
        if (!res.ok) {
          showToast(m.err_save_failed({ status: String(res.status) }));
          return false;
        }
        const rawUpdated = await res.json();
        const rec = rawUpdated.reorganize_recommended as ReorganizeRecommendation | undefined;
        delete rawUpdated.reorganize_recommended;
        const updated = normalizeSettings(rawUpdated);
        settings = updated;
        savedSettingsJson = JSON.stringify(updated);
        if (rec && (rec.count > 0 || rec.has_existing)) {
          reorganizeRecommended = rec;
        }
      }

      if (hasSecretDrafts) {
        const values: Record<string, string> = {};
        const clear: string[] = [];
        for (const [k, v] of Object.entries(secretDrafts)) {
          const meta = secrets.find((s) => s.key === k);
          const cur = meta?.value ?? '';
          const trimmed = (v ?? '').trim();
          if (trimmed === cur) continue;
          if (trimmed) {
            values[k] = trimmed;
          } else if (meta?.source === 'webui') {
            clear.push(k);
          }
        }
        const secRes = await fetch('/api/secrets', {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ values, clear }),
        });
        if (!secRes.ok) {
          showToast(m.err_save_secrets_failed({ status: String(secRes.status) }));
          return false;
        }
        secrets = (await secRes.json()).secrets || [];
        secretDrafts = {};
      }

      await Promise.all([refreshStatus(), refreshAllAiModels()]);
      showToast(m.toast_saved());
      return true;
    } finally {
      savingSettings = false;
    }
  }

  function discardAll() {
    if (savedSettingsJson) {
      settings = JSON.parse(savedSettingsJson);
    }
    secretDrafts = {};
  }

  function connectLogStream() {
    if (logSource) return;
    logSource = new EventSource('/api/logs/stream');
    logSource.onopen = () => { sseConnected = true; };
    logSource.onerror = () => { sseConnected = false; };
    logSource.onmessage = (ev) => {
      try {
        const entry: LogEntry = JSON.parse(ev.data);
        logs = [...logs.slice(-1999), entry];
      } catch {
        // ignore malformed chunk
      }
    };
  }

  function applyTheme(mode: 'auto' | 'light' | 'dark') {
    themeMode = mode;
    try {
      localStorage.setItem('movarr-theme', mode);
    } catch {
      // ignore storage errors
    }
    const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
    const useDark = mode === 'dark' || (mode === 'auto' && prefersDark);
    document.documentElement.classList.toggle('dark', useDark);
  }

  function switchMainTab(tab: 'queue' | 'history' | 'jobs' | 'settings') {
    if (tab === mainTab) return;
    if (mainTab === 'settings' && isDirty) {
      pendingNavTab = tab;
      return;
    }
    mainTab = tab;
    if (tab === 'queue' || tab === 'history') refreshItems();
  }

  function discardAndLeave() {
    discardAll();
    const target = pendingNavTab;
    pendingNavTab = null;
    if (target) {
      mainTab = target;
      if (target === 'queue' || target === 'history') refreshItems();
    }
  }

  async function saveAndLeave() {
    const ok = await saveAllSettings();
    if (!ok) return;
    const target = pendingNavTab;
    pendingNavTab = null;
    if (target) {
      mainTab = target;
      if (target === 'queue' || target === 'history') refreshItems();
    }
  }

  function handleBeforeUnload(e: BeforeUnloadEvent) {
    if (isDirty) e.preventDefault();
  }

  onMount(() => {
    const saved = (localStorage.getItem('movarr-theme') || 'auto') as 'auto' | 'light' | 'dark';
    applyTheme(['auto', 'light', 'dark'].includes(saved) ? saved : 'auto');
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onMqChange = () => { if (themeMode === 'auto') applyTheme('auto'); };
    mq.addEventListener('change', onMqChange);
    bootstrapAuth();
    return () => mq.removeEventListener('change', onMqChange);
  });

  onDestroy(() => {
    logSource?.close();
    for (const t of toasts) {
      if (t.timer) clearTimeout(t.timer);
    }
  });
</script>

<svelte:window onbeforeunload={handleBeforeUnload} />

{#key uiLanguage}
<header class="sticky top-0 z-20 border-b border-line-subtle bg-surface/95 px-6 py-3.5 backdrop-blur">
  <div class="mx-auto flex max-w-5xl flex-wrap items-center gap-5">
    <button
      type="button"
      onclick={() => { if (authState === 'ready') switchMainTab('queue'); }}
      class="text-xl font-bold tracking-tight text-ink transition-colors hover:text-accent"
    >
      Movarr
    </button>
    {#if authState === 'ready'}
      <nav class="flex items-center gap-1.5">
        {#each [
          ['queue', m.nav_queue()],
          ['history', m.nav_history()],
          ['jobs', m.nav_jobs()],
          ['settings', m.nav_settings()],
        ] as [key, label] (key)}
          <button
            type="button"
            onclick={() => switchMainTab(key as typeof mainTab)}
            class={`inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-1.5 text-sm font-semibold transition-colors ${
              mainTab === key
                ? 'border-accent/40 bg-accent-soft text-accent'
                : 'border-transparent text-ink-muted hover:bg-surface-hover hover:text-ink'
            }`}
          >
            <span>{label}</span>
            {#if key === 'queue' && (itemCounts.pending || 0) > 0}
              <Chip variant="badge" size="badge">{itemCounts.pending}</Chip>
            {/if}
            {#if key === 'settings' && updateAvailable}
              <Chip variant="badge" size="badge">1</Chip>
            {/if}
          </button>
        {/each}
      </nav>
    {/if}
    <div class="ml-auto flex items-center gap-2">
      <div
        class="inline-flex items-center rounded-lg border border-line-subtle bg-surface p-0.5"
        role="group"
        aria-label={m.theme_aria()}
      >
        {#each [
          ['auto', m.theme_auto()],
          ['light', m.theme_light()],
          ['dark', m.theme_dark()],
        ] as [mode, label] (mode)}
          <button
            type="button"
            onclick={() => applyTheme(mode as 'auto' | 'light' | 'dark')}
            data-tooltip={label}
            aria-label={label}
            aria-pressed={themeMode === mode}
            class={`rounded-md p-1.5 transition-colors ${
              themeMode === mode
                ? 'bg-accent-soft text-accent'
                : 'text-ink-muted hover:text-ink'
            }`}
          >
            {#if mode === 'auto'}
              <Monitor class="h-4 w-4" />
            {:else if mode === 'light'}
              <Sun class="h-4 w-4" />
            {:else}
              <Moon class="h-4 w-4" />
            {/if}
          </button>
        {/each}
      </div>
      {#if authState === 'ready'}
        <div class="relative" bind:this={accountMenuWrapEl}>
          <button
            bind:this={accountMenuBtnEl}
            type="button"
            onclick={() => { accountMenuOpen = !accountMenuOpen; }}
            data-tooltip={m.account_tooltip({ username: authUsername })}
            aria-label={m.account_menu_aria()}
            aria-expanded={accountMenuOpen}
            aria-haspopup="menu"
            class={`inline-flex h-[34px] w-[34px] items-center justify-center rounded-lg border transition-colors ${
              accountMenuOpen
                ? 'border-accent/50 bg-accent-soft text-accent'
                : 'border-line-subtle bg-surface text-ink-muted hover:bg-surface-hover hover:text-ink'
            }`}
          >
            <User class="h-4 w-4" />
          </button>

          <DropdownMenu
            open={accountMenuOpen}
            anchor={accountMenuBtnEl}
            container={accountMenuWrapEl}
            minWidth={200}
            estimatedHeight={150}
            onclose={() => { accountMenuOpen = false; }}
          >
            <div class="border-b border-line-subtle px-3 py-2">
              <div class="text-[11px] text-ink-muted">{m.security_signed_in_as()}</div>
              <div class="truncate text-xs font-semibold text-ink">{authUsername}</div>
            </div>
            <div class="py-1">
              <button
                type="button"
                onclick={openAccountModal}
                class="flex w-full items-center gap-2 px-3 py-2 text-left text-xs font-medium text-ink transition-colors hover:bg-surface-hover"
              >
                <KeyRound class="h-3.5 w-3.5 text-ink-muted" />
                <span>{m.security_title()}</span>
              </button>
              <button
                type="button"
                onclick={() => {
                  accountMenuOpen = false;
                  void handleLogout();
                }}
                class="flex w-full items-center gap-2 px-3 py-2 text-left text-xs font-medium text-danger-ink transition-colors hover:bg-danger-soft"
              >
                <LogOut class="h-3.5 w-3.5" />
                <span>{m.sign_out()}</span>
              </button>
            </div>
          </DropdownMenu>
        </div>
      {/if}
    </div>
  </div>
</header>

{#if authState === 'loading'}
  <div class="py-20 text-center text-sm text-ink-muted">{m.loading_app()}</div>
{:else if authState === 'setup'}
  <div class="page-enter">
    <SetupWizard
      {countryOptions}
      {countryCodeByName}
      {languageOptions}
      defaultHomeCountry={detectedHomeCountry}
      defaultLanguage={detectedLanguage}
      {uiLanguage}
      onchangeuilanguage={applyUiLanguage}
      oncomplete={handleAuthSuccess}
    />
  </div>
{:else if authState === 'login'}
  <div class="page-enter">
    <LoginView onlogin={handleAuthSuccess} />
  </div>
{:else}
<main class="mx-auto max-w-5xl px-4 py-5 pb-16">
  {#if reorganizeRecommended}
    <div class="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-accent/40 bg-accent-soft px-4 py-3">
      <div class="min-w-0">
        <div class="text-xs font-semibold text-accent-ink">{m.reorg_banner_title()}</div>
        <div class="mt-0.5 text-xs text-ink-secondary">
          {#if reorganizeRecommended.count > 0}
            {m.reorg_banner_desc_count({
              categories: reorganizeRecommended.categories.join(', '),
              count: reorganizeRecommended.count,
            })}
          {:else}
            {m.reorg_banner_desc_existing({
              categories: reorganizeRecommended.categories.join(', '),
            })}
          {/if}
        </div>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={runningReorgDryRun}
          onclick={runRecommendedReorgDryRun}
          class="h-[32px] rounded-lg bg-accent px-3 text-xs font-semibold text-accent-fg transition-colors hover:bg-accent-hover disabled:opacity-50"
        >
          {m.reorg_banner_dry_run()}
        </button>
        <button
          type="button"
          onclick={() => { reorganizeRecommended = null; initialOpenJobId = 'reorganize_media'; switchMainTab('jobs'); }}
          class="h-[32px] rounded-lg border border-line bg-surface px-3 text-xs font-semibold text-ink transition-colors hover:bg-surface-hover"
        >
          {m.reorg_banner_open_jobs()}
        </button>
        <button
          type="button"
          onclick={() => { reorganizeRecommended = null; }}
          class="h-[32px] rounded-lg px-2.5 text-xs font-medium text-ink-muted hover:text-ink"
        >
          {m.reorg_banner_dismiss()}
        </button>
      </div>
    </div>
  {/if}
  {#key mainTab}
    <div class="page-enter">
      {#if mainTab === 'queue' || mainTab === 'history'}
        <MovedFilesView
          mode={mainTab}
          {items}
          counts={itemCounts}
          {existingBannerDismissed}
          categories={settings?.categories ?? []}
          onrefresh={refreshItems}
          onopenjobs={() => switchMainTab('jobs')}
          ondismissexistingbanner={dismissExistingBanner}
          ontoast={showToast}
        />
      {:else if mainTab === 'jobs'}
        <JobsView
          ontoast={showToast}
          {initialOpenJobId}
          onconsumeopenjob={() => { initialOpenJobId = null; }}
        />
      {:else if mainTab === 'settings' && settings}
        <SettingsView
          bind:settings
          bind:secretDrafts
          {secrets}
          {services}
          {updateAvailable}
          {runtimeDefaults}
          {countryOptions}
          {countryCodeByName}
          {languageOptions}
          {genreList}
          {isDirty}
          saving={savingSettings}
          {aiModelsByKey}
          {aiModelsLoadingByKey}
          {logs}
          {sseConnected}
          onconnectlogs={connectLogStream}
          onclearlogs={() => { logs = []; }}
          onsave={saveAllSettings}
          ondiscard={discardAll}
          onrefreshmodelsfor={refreshModelsFor}
          onrefreshallmodels={refreshAllAiModels}
          ontoast={showToast}
        />
      {:else}
        <div class="py-12 text-center text-sm text-ink-muted">{m.loading_app()}</div>
      {/if}
    </div>
  {/key}
</main>
{/if}

<Modal
  open={accountModalOpen}
  title={m.security_title()}
  maxWidth="max-w-md"
  onclose={() => { if (!updatingAccount) accountModalOpen = false; }}
>
  <form id="account-settings-form" onsubmit={updateAccount} class="space-y-3.5">
    <p class="text-xs text-ink-muted">
      {m.security_signed_in_as()} <strong class="text-ink">{authUsername}</strong>.
    </p>
    <div class="flex flex-col gap-1">
      <span class="text-xs font-medium text-ink-secondary">{m.security_username()}</span>
      <input
        type="text"
        bind:value={accountUsername}
        autocomplete="username"
        class="field-input"
        required
      />
    </div>
    <div class="flex flex-col gap-1">
      <span class="text-xs font-medium text-ink-secondary">{m.security_current_password()}</span>
      <PasswordInput
        value={currentPassword}
        placeholder={m.security_current_password_placeholder()}
        oninput={(v) => { currentPassword = v; }}
      />
    </div>
    <div class="flex flex-col gap-1">
      <span class="text-xs font-medium text-ink-secondary">{m.security_new_password_hint()}</span>
      <PasswordInput
        value={newPassword}
        placeholder={m.setup_password_placeholder()}
        oninput={(v) => { newPassword = v; }}
      />
      <PasswordStrength password={newPassword} />
    </div>
    <div class="flex flex-col gap-1">
      <span class="text-xs font-medium text-ink-secondary">{m.security_confirm_password()}</span>
      <PasswordInput
        value={confirmNewPassword}
        placeholder={m.security_confirm_new_placeholder()}
        oninput={(v) => { confirmNewPassword = v; }}
      />
    </div>
    {#if accountError}
      <div class="rounded-lg bg-danger-soft px-3 py-2 text-xs font-medium text-danger-ink">
        {accountError}
      </div>
    {/if}
  </form>
  {#snippet actions()}
    <Button variant="secondary" disabled={updatingAccount} onclick={() => { accountModalOpen = false; }}>
      {m.btn_cancel()}
    </Button>
    <Button variant="primary" disabled={updatingAccount} onclick={() => void updateAccount()}>
      {updatingAccount ? m.security_updating_btn() : m.security_update_btn()}
    </Button>
  {/snippet}
</Modal>

<Modal
  open={Boolean(pendingNavTab)}
  title={m.modal_unsaved_title()}
  onclose={() => { pendingNavTab = null; }}
>
  <p>{m.modal_unsaved_desc()}</p>
  {#snippet actions()}
    <Button variant="secondary" onclick={() => { pendingNavTab = null; }}>
      {m.btn_stay()}
    </Button>
    <Button variant="danger" onclick={discardAndLeave}>
      {m.btn_discard_leave()}
    </Button>
    <Button variant="primary" disabled={savingSettings} onclick={saveAndLeave}>
      {savingSettings ? m.btn_saving() : m.btn_save_leave()}
    </Button>
  {/snippet}
</Modal>
<TooltipHost />
{/key}

<div class="pointer-events-none fixed top-4 right-4 z-[60] flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2.5">
  {#each toasts as toast (toast.id)}
    <div
      role="status"
      animate:flip={{ duration: 220 }}
      in:fly|global={{ x: 96, duration: 260 }}
      out:fly|global={{ x: 96, duration: 220 }}
      onmouseenter={pauseAllToasts}
      onmouseleave={resumeAllToasts}
      class="pointer-events-auto overflow-hidden rounded-xl border border-line bg-surface text-sm font-medium text-ink shadow-2xl"
    >
      <div class="flex items-start gap-3 px-4 py-3">
        <span class="min-w-0 flex-1 break-words leading-snug">{toast.message}</span>
        <button
          type="button"
          onclick={() => dismissToast(toast.id)}
          aria-label={m.toast_dismiss_aria()}
          class="shrink-0 text-ink-muted transition-colors hover:text-ink"
        >
          ×
        </button>
      </div>
      <div class="h-1 w-full bg-surface-muted">
        <div
          class="toast-bar h-full origin-left bg-accent"
          style={`animation-duration: ${TOAST_DURATION_MS}ms; animation-play-state: ${toastPaused ? 'paused' : 'running'};`}
        ></div>
      </div>
    </div>
  {/each}
</div>
