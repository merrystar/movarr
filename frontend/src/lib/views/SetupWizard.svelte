<script lang="ts">
  import PasswordInput from '../components/PasswordInput.svelte';
  import PasswordStrength from '../components/PasswordStrength.svelte';
  import SearchableSelect from '../components/SearchableSelect.svelte';
  import { buildUiLanguageOptions } from '../i18n';
  import { localizeApiMessage } from '../apiMessage';
  import * as m from '../../paraglide/messages';
  import type { SelectOption } from '../types';

  interface Props {
    countryOptions: SelectOption[];
    countryCodeByName: Record<string, string>;
    languageOptions: SelectOption[];
    defaultHomeCountry: string;
    defaultLanguage: string;
    uiLanguage: string;
    onchangeuilanguage: (lang: string) => void;
    oncomplete: (username: string) => Promise<void>;
  }

  let {
    countryOptions,
    countryCodeByName,
    languageOptions,
    defaultHomeCountry,
    defaultLanguage,
    uiLanguage,
    onchangeuilanguage,
    oncomplete,
  }: Props = $props();

  const uiLanguageOptions: SelectOption[] = buildUiLanguageOptions();

  let homeCountry = $state('');
  let username = $state('admin');
  let password = $state('');
  let confirmPassword = $state('');
  let submitting = $state(false);
  let errorMsg = $state('');

  function guessLocaleForCountry(countryName: string): string {
    const code = countryCodeByName[countryName];
    if (!code) return defaultLanguage || 'en-US';
    try {
      const lang = new Intl.Locale(`und-${code}`).maximize().language;
      const candidate = `${lang}-${code}`;
      if (languageOptions.some((o) => o.value === candidate)) return candidate;
    } catch {
      // ignore
    }
    const suffixMatch = languageOptions.find((o) => o.value.endsWith(`-${code}`));
    return suffixMatch?.value || defaultLanguage || 'en-US';
  }

  $effect(() => {
    if (!homeCountry && defaultHomeCountry) {
      homeCountry = defaultHomeCountry;
    }
  });

  async function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    errorMsg = '';
    if (username.trim().length < 2) {
      errorMsg = m.setup_err_username();
      return;
    }
    if (password.length < 4) {
      errorMsg = m.setup_err_password();
      return;
    }
    if (password !== confirmPassword) {
      errorMsg = m.setup_err_mismatch();
      return;
    }
    submitting = true;
    try {
      const res = await fetch('/api/auth/setup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          username: username.trim(),
          password,
          home_country: homeCountry || 'United States',
          tmdb_language: guessLocaleForCountry(homeCountry || 'United States'),
          ui_language: uiLanguage || 'en',
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        errorMsg = localizeApiMessage(data, m.setup_err_failed());
        return;
      }
      await oncomplete(data.username || username.trim());
    } catch (err) {
      errorMsg = m.err_connection({ error: String(err) });
    } finally {
      submitting = false;
    }
  }
</script>

<div class="flex min-h-[calc(100vh-4rem)] items-center justify-center px-4 py-10">
  <div class="w-full max-w-md rounded-2xl border border-line-subtle bg-surface p-6 shadow-xl">
    <div class="mb-5">
      <h1 class="text-xl font-bold text-ink">{m.setup_title()}</h1>
      <p class="mt-1 text-xs text-ink-muted">
        {m.setup_subtitle()}
      </p>
    </div>

    <form onsubmit={handleSubmit} class="space-y-4">
      <div class="flex flex-col gap-1">
        <span class="text-xs font-medium text-ink-secondary">{m.setup_ui_language()}</span>
        <SearchableSelect
          options={uiLanguageOptions}
          value={uiLanguage}
          onchange={(v) => onchangeuilanguage(v)}
          searchable={false}
        />
      </div>

      <div class="flex flex-col gap-1">
        <span class="text-xs font-medium text-ink-secondary">{m.setup_home_country()}</span>
        <SearchableSelect
          options={countryOptions}
          bind:value={homeCountry}
          searchable={true}
          placeholder={m.setup_country_placeholder()}
          searchPlaceholder={m.setup_country_search()}
        />
      </div>

      <div class="border-t border-line-subtle pt-4">
        <div class="space-y-3.5">
          <div class="flex flex-col gap-1">
            <span class="text-xs font-medium text-ink-secondary">{m.setup_username()}</span>
            <input
              type="text"
              bind:value={username}
              autocomplete="username"
              placeholder="e.g. admin"
              class="field-input"
              required
            />
          </div>

          <div class="flex flex-col gap-1">
            <span class="text-xs font-medium text-ink-secondary">{m.setup_password()}</span>
            <PasswordInput
              value={password}
              placeholder={m.setup_password_placeholder()}
              oninput={(v) => { password = v; }}
            />
            <PasswordStrength {password} />
          </div>

          <div class="flex flex-col gap-1">
            <span class="text-xs font-medium text-ink-secondary">{m.setup_confirm_password()}</span>
            <PasswordInput
              value={confirmPassword}
              placeholder={m.setup_confirm_placeholder()}
              oninput={(v) => { confirmPassword = v; }}
            />
          </div>
        </div>
      </div>

      {#if errorMsg}
        <div class="rounded-lg bg-danger-soft px-3 py-2 text-xs font-medium text-danger-ink">
          {errorMsg}
        </div>
      {/if}

      <button
        type="submit"
        disabled={submitting}
        class="h-[34px] w-full rounded-lg bg-accent px-4 text-xs font-semibold text-accent-fg transition-colors hover:bg-accent-hover disabled:opacity-50"
      >
        {submitting ? m.setup_submitting() : m.setup_submit()}
      </button>
    </form>
  </div>
</div>
