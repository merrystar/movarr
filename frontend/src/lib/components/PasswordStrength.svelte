<script lang="ts">
  import * as m from '../../paraglide/messages';

  interface Props {
    password: string;
  }

  let { password }: Props = $props();

  const evalResult = $derived.by(() => {
    const pw = password || '';
    if (!pw) return null;
    let score = 0;
    if (pw.length >= 6) score += 1;
    if (pw.length >= 10) score += 1;
    let classes = 0;
    if (/[a-z]/.test(pw)) classes += 1;
    if (/[A-Z]/.test(pw)) classes += 1;
    if (/[0-9]/.test(pw)) classes += 1;
    if (/[^A-Za-z0-9]/.test(pw)) classes += 1;
    if (classes >= 2) score += 1;
    if (classes >= 3 && pw.length >= 8) score += 1;

    // Clamp to 1..4 levels
    const level = Math.max(1, Math.min(4, pw.length < 4 ? 1 : score));
    if (level === 1) {
      return { level, label: m.pwd_strength_weak(), bar: 'bg-danger', text: 'text-danger-ink' };
    }
    if (level === 2) {
      return { level, label: m.pwd_strength_fair(), bar: 'bg-warn-ink', text: 'text-warn-ink' };
    }
    if (level === 3) {
      return { level, label: m.pwd_strength_good(), bar: 'bg-accent', text: 'text-accent-ink' };
    }
    return { level, label: m.pwd_strength_strong(), bar: 'bg-success', text: 'text-success-ink' };
  });
</script>

{#if evalResult}
  <div class="mt-1 flex items-center gap-2">
    <div class="grid flex-1 grid-cols-4 gap-1">
      {#each [1, 2, 3, 4] as step (step)}
        <div
          class={`h-1 rounded-full transition-colors ${
            step <= evalResult.level ? evalResult.bar : 'bg-surface-muted'
          }`}
        ></div>
      {/each}
    </div>
    <span class={`shrink-0 text-[11px] font-semibold ${evalResult.text}`}>
      {evalResult.label}
    </span>
  </div>
{/if}
