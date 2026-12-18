<script lang="ts">
  import * as m from '../../../paraglide/messages';
  import Button from '../../components/Button.svelte';
  import Modal from '../../components/Modal.svelte';
  import SearchableSelect from '../../components/SearchableSelect.svelte';
  import type { JobOptionValue, JobScheduleConfig, JobSnapshot, SelectOption } from '../../types';
  import JobOptionsInput from './JobOptionsInput.svelte';
  import { formatJobName, normalizeOptionValue } from './jobFormatters';

  let {
    job,
    categoryOptions,
    onclose,
    onsaved,
    ontoast,
  }: {
    job: JobSnapshot | null;
    categoryOptions: SelectOption[];
    onclose: () => void;
    onsaved: () => Promise<void>;
    ontoast: (msg: string) => void;
  } = $props();

  let schedEnabled = $state(false);
  let schedPreset = $state('0 3 * * *');
  let schedCron = $state('0 3 * * *');
  let schedNotifyPolicy = $state<JobScheduleConfig['notify_policy']>('on_changes_or_error');
  let schedOptions = $state<Record<string, JobOptionValue>>({});
  let schedSaving = $state(false);
  let schedError = $state('');

  const cronPresetOptions: SelectOption[] = [
    { value: '*/15 * * * *', label: m.jobs_cron_15m() },
    { value: '0 * * * *', label: m.jobs_cron_1h() },
    { value: '0 */6 * * *', label: m.jobs_cron_6h() },
    { value: '0 */12 * * *', label: m.jobs_cron_12h() },
    { value: '0 3 * * *', label: m.jobs_cron_daily() },
    { value: '0 3 * * 0', label: m.jobs_cron_weekly() },
    { value: '__custom__', label: m.jobs_cron_custom() },
  ];

  const notifyPolicyOptions: SelectOption[] = [
    { value: 'on_changes_or_error', label: m.jobs_notify_changes_or_error() },
    { value: 'always', label: m.jobs_notify_always() },
    { value: 'on_error', label: m.jobs_notify_on_error() },
    { value: 'never', label: m.jobs_notify_never() },
  ];

  const presetCronSet = new Set(cronPresetOptions.map((o) => o.value).filter((v) => v !== '__custom__'));

  $effect(() => {
    if (!job) return;
    const cur = job.schedule ?? {
      enabled: false,
      cron: '0 3 * * *',
      notify_policy: 'on_changes_or_error' as const,
      options: {},
    };
    schedEnabled = Boolean(cur.enabled);
    schedCron = (cur.cron || '0 3 * * *').trim();
    schedPreset = presetCronSet.has(schedCron) ? schedCron : '__custom__';
    schedNotifyPolicy = cur.notify_policy || 'on_changes_or_error';
    const nextOpts: Record<string, JobOptionValue> = {};
    for (const opt of job.options ?? []) {
      nextOpts[opt.key] = normalizeOptionValue(opt, cur.options?.[opt.key]);
    }
    schedOptions = nextOpts;
    schedError = '';
  });

  async function saveSchedule() {
    if (!job) return;
    const cronToSave = (schedPreset === '__custom__' ? schedCron : schedPreset).trim();
    schedSaving = true;
    schedError = '';
    try {
      const res = await fetch(`/api/jobs/${encodeURIComponent(job.id)}/schedule`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          enabled: schedEnabled,
          cron: cronToSave,
          notify_policy: schedNotifyPolicy,
          options: schedOptions,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        schedError = data.detail || m.jobs_sched_err_save();
        return;
      }
      ontoast(
        schedEnabled
          ? m.jobs_sched_toast_saved({ name: formatJobName(job), cron: cronToSave })
          : m.jobs_sched_toast_disabled({ name: formatJobName(job) })
      );
      onclose();
      await onsaved();
    } catch {
      schedError = m.jobs_sched_err_network();
    } finally {
      schedSaving = false;
    }
  }
</script>

<Modal
  open={Boolean(job)}
  title={job ? m.jobs_sched_modal_title({ name: formatJobName(job) }) : m.jobs_sched_modal_default()}
  onclose={onclose}
>
  <div class="space-y-4">
    <div class="flex items-start gap-2.5">
      <input
        id="job-sched-enabled"
        type="checkbox"
        bind:checked={schedEnabled}
        class="mt-0.5 cursor-pointer accent-accent"
      />
      <div>
        <label for="job-sched-enabled" class="block cursor-pointer text-xs font-semibold text-ink">
          {m.jobs_sched_enable()}
        </label>
        <span class="block text-xs text-ink-muted">
          {m.jobs_sched_enable_desc()}
        </span>
      </div>
    </div>

    <div class="space-y-3 border-t border-line-subtle pt-3">
      <div class="flex flex-col gap-1">
        <span class="text-xs font-medium text-ink-secondary">{m.jobs_sched_freq()}</span>
        <SearchableSelect
          options={cronPresetOptions}
          value={schedPreset}
          searchable={false}
          onchange={(val) => {
            schedPreset = val;
            if (val !== '__custom__') {
              schedCron = val;
            }
          }}
        />
      </div>

      {#if schedPreset === '__custom__'}
        <div class="flex flex-col gap-1">
          <span class="text-xs font-medium text-ink-secondary">{m.jobs_sched_cron_label()}</span>
          <input
            type="text"
            bind:value={schedCron}
            placeholder="e.g. 0 3 * * *"
            class="field-input font-mono text-xs"
          />
          <span class="text-[11px] text-ink-muted">
            {m.jobs_sched_cron_help()}
          </span>
        </div>
      {/if}

      <div class="flex flex-col gap-1">
        <span class="text-xs font-medium text-ink-secondary">{m.jobs_sched_notify()}</span>
        <SearchableSelect
          options={notifyPolicyOptions}
          value={schedNotifyPolicy}
          searchable={false}
          onchange={(val) => { schedNotifyPolicy = val as JobScheduleConfig['notify_policy']; }}
        />
        <span class="text-[11px] text-ink-muted">
          {m.jobs_sched_notify_desc()}
        </span>
      </div>

      {#if job?.options && job.options.length > 0}
        <div class="space-y-2 border-t border-line-subtle pt-3">
          <span class="block text-xs font-medium text-ink-secondary">{m.jobs_sched_options()}</span>
          <JobOptionsInput
            idPrefix="sched-opt"
            options={job.options}
            values={schedOptions}
            {categoryOptions}
            layout="stacked"
            onchange={(key, val) => {
              schedOptions = { ...schedOptions, [key]: val };
            }}
          />
        </div>
      {/if}

      {#if schedError}
        <div class="rounded-lg border border-danger/40 bg-danger-soft px-3 py-2 text-xs text-danger-ink">
          {schedError}
        </div>
      {/if}
    </div>
  </div>
  {#snippet actions()}
    <Button variant="secondary" onclick={onclose}>
      {m.btn_cancel()}
    </Button>
    <Button variant="primary" disabled={schedSaving} onclick={saveSchedule}>
      {schedSaving ? m.btn_saving() : m.jobs_sched_save()}
    </Button>
  {/snippet}
</Modal>
