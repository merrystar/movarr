<script lang="ts">
  import PasswordInput from '../components/PasswordInput.svelte';
  import { localizeApiMessage } from '../apiMessage';
  import * as m from '../../paraglide/messages';

  interface Props {
    onlogin: (username: string) => Promise<void>;
  }

  let { onlogin }: Props = $props();

  let username = $state('');
  let password = $state('');
  let submitting = $state(false);
  let errorMsg = $state('');

  async function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    errorMsg = '';
    submitting = true;
    try {
      const res = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: username.trim(), password }),
      });
      const data = await res.json();
      if (!res.ok) {
        errorMsg = localizeApiMessage(data, m.login_err_invalid());
        return;
      }
      await onlogin(data.username || username.trim());
    } catch (err) {
      errorMsg = m.err_connection({ error: String(err) });
    } finally {
      submitting = false;
    }
  }
</script>

<div class="flex min-h-[calc(100vh-4rem)] items-center justify-center px-4 py-10">
  <div class="w-full max-w-sm rounded-2xl border border-line-subtle bg-surface p-6 shadow-xl">
    <div class="mb-5">
      <h1 class="text-xl font-bold text-ink">{m.login_title()}</h1>
      <p class="mt-1 text-xs text-ink-muted">{m.login_subtitle()}</p>
    </div>

    <form onsubmit={handleSubmit} class="space-y-4">
      <div class="flex flex-col gap-1">
        <span class="text-xs font-medium text-ink-secondary">{m.login_username()}</span>
        <input
          type="text"
          bind:value={username}
          autocomplete="username"
          placeholder={m.login_username()}
          class="field-input"
          required
        />
      </div>

      <div class="flex flex-col gap-1">
        <span class="text-xs font-medium text-ink-secondary">{m.login_password()}</span>
        <PasswordInput
          value={password}
          placeholder={m.login_password()}
          oninput={(v) => { password = v; }}
        />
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
        {submitting ? m.login_submitting() : m.login_submit()}
      </button>
    </form>
  </div>
</div>
