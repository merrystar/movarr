<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { ChevronDown, ChevronRight, CircleHelp, Clock, Eye, Play, RefreshCw, Square } from 'lucide-svelte';
  import * as m from '../../paraglide/messages';
  import Button from '../components/Button.svelte';
  import Chip from '../components/Chip.svelte';
  import Modal from '../components/Modal.svelte';
  import SearchableSelect from '../components/SearchableSelect.svelte';
  import type { JobScheduleConfig, JobSnapshot, SelectOption } from '../types';

  let {
    ontoast,
    initialOpenJobId = null,
    onconsumeopenjob,
  }: {
    ontoast: (msg: string) => void;
    initialOpenJobId?: string | null;
    onconsumeopenjob?: () => void;
  } = $props();

  let jobs = $state<JobSnapshot[]>([]);
  let loading = $state(true);
  let startingJobKey = $state<string | null>(null);
  let stoppingJobId = $state<string | null>(null);
  let confirmRunJob = $state<JobSnapshot | null>(null);
  let scheduleModalJob = $state<JobSnapshot | null>(null);
  let schedEnabled = $state(false);
  let schedPreset = $state('0 3 * * *');
  let schedCron = $state('0 3 * * *');
  let schedNotifyPolicy = $state<JobScheduleConfig['notify_policy']>('on_changes_or_error');
  let schedOptions = $state<Record<string, boolean>>({});
  let schedSaving = $state(false);
  let schedError = $state('');
  let openDetailsByJob = $state<Record<string, boolean>>({});

  $effect(() => {
    if (initialOpenJobId) {
      openDetailsByJob = { ...openDetailsByJob, [initialOpenJobId]: true };
      onconsumeopenjob?.();
    }
  });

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

  function openScheduleModal(job: JobSnapshot) {
    const cur = job.schedule ?? {
      enabled: false,
      cron: '0 3 * * *',
      notify_policy: 'on_changes_or_error' as const,
      options: {},
    };
    scheduleModalJob = job;
    schedEnabled = Boolean(cur.enabled);
    schedCron = (cur.cron || '0 3 * * *').trim();
    schedPreset = presetCronSet.has(schedCron) ? schedCron : '__custom__';
    schedNotifyPolicy = cur.notify_policy || 'on_changes_or_error';
    const nextOpts: Record<string, boolean> = {};
    for (const opt of job.options ?? []) {
      nextOpts[opt.key] = cur.options && opt.key in cur.options ? Boolean(cur.options[opt.key]) : Boolean(opt.default);
    }
    schedOptions = nextOpts;
    schedError = '';
  }

  async function saveSchedule() {
    if (!scheduleModalJob) return;
    const cronToSave = (schedPreset === '__custom__' ? schedCron : schedPreset).trim();
    schedSaving = true;
    schedError = '';
    try {
      const res = await fetch(`/api/jobs/${encodeURIComponent(scheduleModalJob.id)}/schedule`, {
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
          ? m.jobs_sched_toast_saved({ name: formatJobName(scheduleModalJob), cron: cronToSave })
          : m.jobs_sched_toast_disabled({ name: formatJobName(scheduleModalJob) })
      );
      scheduleModalJob = null;
      await fetchJobs(true);
    } catch {
      schedError = m.jobs_sched_err_network();
    } finally {
      schedSaving = false;
    }
  }

  function formatJobName(job: { id: string; name: string }): string {
    switch (job.id) {
      case 'scan_inbox': return m.job_name_scan_inbox();
      case 'process_existing_inbox': return m.job_name_process_existing_inbox();
      case 'import_existing_media': return m.job_name_import_existing_media();
      case 'refresh_metadata': return m.job_name_refresh_metadata();
      case 'reorganize_media': return m.job_name_reorganize_media();
      case 'sync_plex': return m.job_name_sync_plex();
      case 'sync_plexmatch': return m.job_name_sync_plexmatch();
      case 'sync_arr': return m.job_name_sync_arr();
      case 'sync_repair': return m.job_name_sync_repair();
      default: return job.name;
    }
  }

  function formatJobDesc(job: { id: string; description: string }): string {
    switch (job.id) {
      case 'scan_inbox': return m.job_desc_scan_inbox();
      case 'process_existing_inbox': return m.job_desc_process_existing_inbox();
      case 'import_existing_media': return m.job_desc_import_existing_media();
      case 'refresh_metadata': return m.job_desc_refresh_metadata();
      case 'reorganize_media': return m.job_desc_reorganize_media();
      case 'sync_plex': return m.job_desc_sync_plex();
      case 'sync_plexmatch': return m.job_desc_sync_plexmatch();
      case 'sync_arr': return m.job_desc_sync_arr();
      case 'sync_repair': return m.job_desc_sync_repair();
      default: return job.description;
    }
  }

  function formatJobStatus(status: JobSnapshot['status']): string {
    switch (status) {
      case 'idle': return m.jobs_status_idle();
      case 'running': return m.jobs_status_running();
      case 'completed': return m.jobs_status_completed();
      case 'cancelled': return m.jobs_status_cancelled();
      case 'failed': return m.jobs_status_failed();
      default: return status;
    }
  }

  function formatJobOptionLabel(opt: { key: string; label: string }): string {
    if (opt.key === 'incomplete_only') return m.job_opt_incomplete_only();
    if (opt.key === 'unmatched_only') return m.job_opt_unmatched_only();
    if (opt.key === 'ignore_cached_meta') return m.job_opt_ignore_cached_meta();
    if (opt.key === 'overwrite') return m.job_opt_overwrite();
    if (opt.key === 'full_sync') return m.job_opt_full_sync();
    return opt.label;
  }

  function formatJobOptionTooltip(key: string): string {
    if (key === 'incomplete_only') return m.job_opt_incomplete_only_tip();
    if (key === 'unmatched_only') return m.job_opt_unmatched_only_tip();
    if (key === 'ignore_cached_meta') return m.job_opt_ignore_cached_meta_tip();
    if (key === 'overwrite') return m.job_opt_overwrite_tip();
    if (key === 'full_sync') return m.job_opt_full_sync_tip();
    return '';
  }

  function formatFutureTime(iso: string | null | undefined, now: number): string {
    if (!iso) return '';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    const diffSec = Math.max(0, Math.round((d.getTime() - now) / 1000));
    if (diffSec < 60) return m.jobs_time_in_lt1m();
    const mins = Math.round(diffSec / 60);
    if (mins < 60) return m.jobs_time_in_m({ n: mins });
    const hrs = Math.floor(mins / 60);
    const remMins = mins % 60;
    if (hrs < 24) return remMins > 0 ? m.jobs_time_in_hm({ h: hrs, m: remMins }) : m.jobs_time_in_h({ h: hrs });
    const days = Math.floor(hrs / 24);
    return m.jobs_time_in_d({ n: days });
  }
  let openLogsByJob = $state<Record<string, boolean>>({});
  let jobOptionValues = $state<Record<string, Record<string, boolean>>>({});
  let pollTimer: ReturnType<typeof setInterval> | null = null;
  let nowMs = $state(Date.now());
  let clockTimer: ReturnType<typeof setInterval> | null = null;

  const hasRunningJob = $derived(jobs.some((j) => j.status === 'running'));

  async function fetchJobs(silent = false) {
    if (!silent) loading = true;
    try {
      const res = await fetch('/api/jobs?log_limit=1000');
      if (res.ok) {
        const data = await res.json();
        jobs = Array.isArray(data.jobs) ? data.jobs : [];
        for (const job of jobs) {
          if (job.options && job.options.length > 0 && !jobOptionValues[job.id]) {
            const initOpts: Record<string, boolean> = {};
            for (const opt of job.options) {
              initOpts[opt.key] = Boolean(opt.default);
            }
            jobOptionValues = { ...jobOptionValues, [job.id]: initOpts };
          }
          if (job.status === 'running') {
            if (openDetailsByJob[job.id] === undefined) {
              openDetailsByJob = { ...openDetailsByJob, [job.id]: true };
            }
            if (openLogsByJob[job.id] === undefined) {
              openLogsByJob = { ...openLogsByJob, [job.id]: true };
            }
          }
        }
      }
    } finally {
      if (!silent) loading = false;
    }
  }

  function syncPolling() {
    if (hasRunningJob && !pollTimer) {
      pollTimer = setInterval(() => {
        fetchJobs(true);
      }, 1500);
    } else if (!hasRunningJob && pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  $effect(() => {
    hasRunningJob;
    syncPolling();
  });

  async function triggerJob(job: JobSnapshot, dryRun: boolean) {
    const key = `${job.id}:${dryRun ? 'dry' : 'run'}`;
    startingJobKey = key;
    try {
      const res = await fetch(`/api/jobs/${encodeURIComponent(job.id)}/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          dry_run: dryRun,
          options: jobOptionValues[job.id] ?? {},
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        ontoast(data.detail || m.jobs_toast_start_failed({ name: formatJobName(job) }));
        return;
      }
      openDetailsByJob = { ...openDetailsByJob, [job.id]: true };
      openLogsByJob = { ...openLogsByJob, [job.id]: true };
      ontoast(dryRun ? m.jobs_toast_started_dry({ name: formatJobName(job) }) : m.jobs_toast_started({ name: formatJobName(job) }));
      await fetchJobs(true);
    } catch {
      ontoast(m.jobs_toast_start_network({ name: formatJobName(job) }));
    } finally {
      startingJobKey = null;
      confirmRunJob = null;
    }
  }

  async function stopJob(job: JobSnapshot) {
    stoppingJobId = job.id;
    try {
      const res = await fetch(`/api/jobs/${encodeURIComponent(job.id)}/stop`, {
        method: 'POST',
      });
      const data = await res.json();
      if (!res.ok) {
        ontoast(data.detail || m.jobs_toast_stop_failed({ name: formatJobName(job) }));
        return;
      }
      ontoast(m.jobs_toast_stopping({ name: formatJobName(job) }));
      await fetchJobs(true);
    } catch {
      ontoast(m.jobs_toast_stop_network({ name: formatJobName(job) }));
    } finally {
      stoppingJobId = null;
    }
  }

  function statusBadgeClass(status: JobSnapshot['status']): string {
    switch (status) {
      case 'running':
        return 'bg-accent-soft text-accent';
      case 'completed':
        return 'bg-success-soft text-success-ink';
      case 'cancelled':
        return 'bg-warn-soft text-warn-ink';
      case 'failed':
        return 'bg-danger-soft text-danger-ink';
      default:
        return 'bg-surface-muted text-ink-muted';
    }
  }

  function levelTextClass(level: string): string {
    if (level === 'ERROR' || level === 'CRITICAL') return 'text-danger-ink';
    if (level === 'WARNING') return 'text-warn-ink';
    return 'text-accent';
  }

  function formatTime(iso: string | null): string {
    if (!iso) return '—';
    try {
      return new Date(iso).toLocaleString();
    } catch {
      return iso;
    }
  }

  function formatRelativeTime(iso: string | null, refNowMs: number): string {
    if (!iso) return '';
    const t = Date.parse(iso);
    if (Number.isNaN(t)) return '';
    const diffSec = Math.max(0, Math.floor((refNowMs - t) / 1000));
    if (diffSec < 60) return m.jobs_time_just_now();
    const min = Math.floor(diffSec / 60);
    if (min < 60) return m.jobs_time_m_ago({ n: min });
    const hr = Math.floor(min / 60);
    if (hr < 24) return m.jobs_time_h_ago({ n: hr });
    const days = Math.floor(hr / 24);
    if (days < 30) return m.jobs_time_d_ago({ n: days });
    const months = Math.floor(days / 30);
    return m.jobs_time_mo_ago({ n: months });
  }

  interface JobResultGroup {
    label_key: string;
    kind: 'changes' | 'issues' | 'tags';
    tone?: 'default' | 'warn' | 'danger';
    items: unknown[];
  }

  function formatGroupHeading(labelKey: string, count: number): string {
    switch (labelKey) {
      case 'planned_changes':
        return m.jobs_planned_changes({ count });
      case 'created_files':
        return m.jobs_created_files({ count });
      case 'imported_items':
        return m.jobs_imported_items({ count });
      case 'moved_items':
        return m.jobs_moved_items({ count });
      case 'refreshed_items':
        return m.jobs_refreshed_items({ count });
      case 'registered_items':
        return m.jobs_registered_items({ count });
      case 'registered_items_plan':
        return m.jobs_registered_items_plan({ count });
      case 'updated_items':
        return m.jobs_updated_items({ count });
      case 'updated_items_plan':
        return m.jobs_updated_items_plan({ count });
      case 'synced_items':
        return m.jobs_synced_items({ count });
      case 'unmatched_items':
        return m.jobs_unmatched_items({ count });
      case 'unmatched_items_plan':
        return m.jobs_unmatched_items_plan({ count });
      case 'skipped_items':
        return m.jobs_skipped_items({ count });
      case 'error_items':
        return m.jobs_error_items({ count });
      case 'empty_dirs_plan':
        return m.jobs_empty_dirs_plan({ count });
      case 'empty_dirs_done':
        return m.jobs_empty_dirs_done({ count });
      default:
        return `${labelKey} (${count})`;
    }
  }

  function resolveJobGroups(job: JobSnapshot): JobResultGroup[] {
    const rawGroups = job.summary?.groups;
    if (Array.isArray(rawGroups)) {
      return (rawGroups as JobResultGroup[]).filter(
        (g) => g && Array.isArray(g.items) && g.items.length > 0
      );
    }
    // Fallback for historical job runs persisted before summary.groups existed
    const out: JobResultGroup[] = [];
    const movedItems = Array.isArray(job.summary?.moved_items) ? job.summary.moved_items : [];
    const unmatchedItems = Array.isArray(job.summary?.unmatched_items) ? job.summary.unmatched_items : [];
    const skippedItems = Array.isArray(job.summary?.skipped_items) ? job.summary.skipped_items : [];
    const removedDirs = Array.isArray(job.summary?.removed_dirs_list) ? job.summary.removed_dirs_list : [];
    if (movedItems.length > 0) {
      const legacyKey = job.dry_run
        ? 'planned_changes'
        : job.id === 'sync_plexmatch'
          ? 'created_files'
          : job.id === 'import_existing_media'
            ? 'imported_items'
            : job.id === 'refresh_metadata'
              ? 'refreshed_items'
              : job.id === 'sync_arr'
                ? 'registered_items'
                : job.id === 'sync_repair'
                  ? 'synced_items'
                  : 'moved_items';
      out.push({ label_key: legacyKey, kind: 'changes', tone: 'default', items: movedItems });
    }
    if (unmatchedItems.length > 0) {
      out.push({
        label_key: job.dry_run ? 'unmatched_items_plan' : 'unmatched_items',
        kind: 'issues',
        tone: 'warn',
        items: unmatchedItems,
      });
    }
    if (skippedItems.length > 0) {
      out.push({ label_key: 'skipped_items', kind: 'issues', tone: 'warn', items: skippedItems });
    }
    if (removedDirs.length > 0) {
      out.push({
        label_key: job.dry_run ? 'empty_dirs_plan' : 'empty_dirs_done',
        kind: 'tags',
        tone: 'default',
        items: removedDirs,
      });
    }
    return out;
  }

  onMount(() => {
    fetchJobs(false);
    clockTimer = setInterval(() => {
      nowMs = Date.now();
    }, 30000);
  });

  onDestroy(() => {
    if (pollTimer) clearInterval(pollTimer);
    if (clockTimer) clearInterval(clockTimer);
  });
</script>

<div class="space-y-4">
  <div class="flex flex-wrap items-center justify-between gap-2">
    <div>
      <h2 class="text-base font-semibold text-ink">{m.jobs_title()}</h2>
      <p class="mt-0.5 text-xs text-ink-muted">
        {m.jobs_subtitle()}
      </p>
    </div>
    <Button
      variant="secondary"
      size="sm"
      class="!px-2"
      title={m.btn_refresh()}
      disabled={loading}
      onclick={() => fetchJobs(false)}
    >
      <RefreshCw class={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
    </Button>
  </div>

  {#if loading && jobs.length === 0}
    <div class="rounded-xl border border-line-subtle bg-surface p-8 text-center text-sm text-ink-muted">
      {m.jobs_loading()}
    </div>
  {:else if jobs.length === 0}
    <div class="rounded-xl border border-line-subtle bg-surface p-8 text-center text-sm text-ink-muted">
      {m.jobs_empty()}
    </div>
  {:else}
    {#each jobs as job (job.id)}
      {@const detailsOpen = openDetailsByJob[job.id] ?? false}
      {@const logsOpen = openLogsByJob[job.id] ?? false}
      {@const isRunning = job.status === 'running'}
      <div class="rounded-xl border border-line-subtle bg-surface p-4 sm:p-5">
        <div class="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
          <div class="min-w-0 flex-1">
            <div class="flex flex-wrap items-center gap-2">
              {#if job.status !== 'idle'}
                <button
                  type="button"
                  onclick={() => { openDetailsByJob = { ...openDetailsByJob, [job.id]: !detailsOpen }; }}
                  aria-expanded={detailsOpen}
                  aria-label={m.jobs_toggle_details_aria({ name: formatJobName(job) })}
                  class="inline-flex h-6 w-6 items-center justify-center rounded-md text-ink-muted transition-colors hover:bg-surface-hover hover:text-ink"
                >
                  {#if detailsOpen}
                    <ChevronDown class="h-4 w-4" />
                  {:else}
                    <ChevronRight class="h-4 w-4" />
                  {/if}
                </button>
              {/if}
              <h3 class="text-sm font-semibold text-accent">{formatJobName(job)}</h3>
              <span class={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${statusBadgeClass(job.status)}`}>
                {formatJobStatus(job.status)}{job.dry_run && job.status !== 'idle' ? ` · ${m.jobs_dry_run()}` : ''}
              </span>
              {#if job.duration_sec !== null && !isRunning}
                <span class="text-[11px] text-ink-muted">{job.duration_sec}s</span>
              {/if}
              {#if !isRunning && (job.finished_at || job.started_at)}
                {@const lastTs = job.finished_at || job.started_at}
                <span
                  class="text-[11px] text-ink-muted"
                  data-tooltip={m.jobs_last_run_tip({ time: formatTime(lastTs) })}
                >
                  · {formatRelativeTime(lastTs, nowMs)}
                </span>
              {/if}
              {#if job.schedule?.enabled}
                <Chip
                  variant="accent"
                  size="xs"
                  title={job.next_run_at ? m.jobs_cron_next_tip({ cron: job.schedule.cron, time: formatTime(job.next_run_at) }) : m.jobs_cron_tip({ cron: job.schedule.cron })}
                >
                  <Clock class="h-3 w-3" />
                  <span>{job.next_run_at ? m.jobs_next_run_chip({ time: formatFutureTime(job.next_run_at, nowMs) }) : job.schedule.cron}</span>
                </Chip>
              {/if}
            </div>
            <p class="mt-1 text-xs text-ink-muted">{formatJobDesc(job)}</p>
            {#if job.options && job.options.length > 0}
              <div class="mt-2 flex flex-wrap items-center gap-4">
                {#each job.options as opt (opt.key)}
                  {@const checked = Boolean(jobOptionValues[job.id]?.[opt.key] ?? opt.default)}
                  <div class="flex items-center gap-2">
                    <input
                      id={`job-opt-${job.id}-${opt.key}`}
                      type="checkbox"
                      {checked}
                      disabled={isRunning}
                      onchange={(e) => {
                        const val = (e.currentTarget as HTMLInputElement).checked;
                        jobOptionValues = {
                          ...jobOptionValues,
                          [job.id]: { ...(jobOptionValues[job.id] ?? {}), [opt.key]: val },
                        };
                      }}
                      class="cursor-pointer accent-accent"
                    />
                    <label
                      for={`job-opt-${job.id}-${opt.key}`}
                      class="cursor-pointer text-xs font-medium text-ink-secondary"
                    >
                      {formatJobOptionLabel(opt)}
                    </label>
                    {#if formatJobOptionTooltip(opt.key)}
                      <span
                        data-tooltip={formatJobOptionTooltip(opt.key)}
                        aria-label={formatJobOptionTooltip(opt.key)}
                        class="inline-flex cursor-help items-center text-ink-muted transition-colors hover:text-accent"
                      >
                        <CircleHelp class="h-3.5 w-3.5" />
                      </span>
                    {/if}
                  </div>
                {/each}
              </div>
            {/if}
          </div>

          <div class="flex shrink-0 flex-wrap items-center gap-2">
            <Button
              variant="secondary"
              onclick={() => openScheduleModal(job)}
              title={m.jobs_tip_schedule()}
            >
              <Clock class="h-3.5 w-3.5" />
              <span>{m.jobs_btn_schedule()}</span>
            </Button>
            {#if isRunning}
              <button
                type="button"
                disabled={stoppingJobId === job.id}
                onclick={() => stopJob(job)}
                data-tooltip={m.jobs_tip_stop()}
                class="inline-flex h-[34px] items-center gap-1.5 rounded-lg border border-danger/40 bg-danger-soft px-3.5 text-xs font-semibold text-danger-ink transition-colors hover:bg-danger/20 disabled:opacity-50"
              >
                <Square class="h-3.5 w-3.5" />
                <span>{stoppingJobId === job.id ? m.jobs_stopping() : m.jobs_stop()}</span>
              </button>
            {:else}
              {#if job.supports_dry_run}
                <Button
                  variant="secondary"
                  disabled={startingJobKey !== null}
                  onclick={() => triggerJob(job, true)}
                  title={m.jobs_tip_dry_run()}
                >
                  <Eye class="h-3.5 w-3.5" />
                  <span>{m.jobs_dry_run()}</span>
                </Button>
              {/if}
              <Button
                variant="primary"
                disabled={startingJobKey !== null}
                title={m.jobs_tip_run_now()}
                onclick={() => {
                  if (job.supports_dry_run && job.id !== 'scan_inbox') {
                    confirmRunJob = job;
                  } else {
                    triggerJob(job, false);
                  }
                }}
              >
                <Play class="h-3.5 w-3.5" />
                <span>{m.jobs_run_now()}</span>
              </Button>
            {/if}
          </div>
        </div>

        {#if job.status !== 'idle' && detailsOpen}
          <div class="mt-4 space-y-3 border-t border-line-subtle pt-4">
            <!-- Progress bar -->
            <div class="space-y-1.5">
              <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span class="font-medium text-ink-secondary">
                  {job.progress.stage || (isRunning ? m.jobs_stage_running() : m.jobs_stage_finished())}
                  {#if job.progress.detail}
                    <span class="ml-1.5 font-mono text-[11px] text-ink-muted">{job.progress.detail}</span>
                  {/if}
                </span>
                <span class="font-mono text-[11px] text-ink-muted">
                  {#if job.progress.total > 0}
                    {job.progress.current} / {job.progress.total} ({job.progress.percent}%)
                  {:else if isRunning}
                    {m.jobs_working()}
                  {/if}
                </span>
              </div>
              <div class="h-2 w-full overflow-hidden rounded-full bg-surface-muted">
                <div
                  class={`h-full rounded-full transition-all duration-300 ${
                    job.status === 'failed'
                      ? 'bg-danger'
                      : job.status === 'cancelled'
                        ? 'bg-warn'
                        : job.status === 'completed'
                          ? 'bg-success'
                          : 'bg-accent'
                  }`}
                  style={`width: ${job.progress.total > 0 ? job.progress.percent : isRunning ? 100 : 0}%`}
                ></div>
              </div>
            </div>

            <!-- Metrics & metadata -->
            <div class="flex flex-wrap items-center gap-2">
              {#if job.started_at}
                <Chip variant="neutral" shape="tag">
                  {m.jobs_started_chip({ time: formatTime(job.started_at) })}
                </Chip>
              {/if}
              {#if job.finished_at}
                <Chip variant="neutral" shape="tag">
                  {m.jobs_finished_chip({ time: formatTime(job.finished_at) })}
                </Chip>
              {/if}
              {#each Object.entries(job.metrics) as [mKey, mVal] (mKey)}
                <Chip variant="accent" shape="tag">
                  {mKey}: {mVal}
                </Chip>
              {/each}
            </div>

            {#if job.error}
              <div class="rounded-lg border border-danger/40 bg-danger-soft px-3 py-2 text-xs text-danger-ink">
                {job.error}
              </div>
            {/if}

            <!-- Structured Results (data-driven summary.groups: changes | issues | tags) -->
            {#if !isRunning}
              {@const resultGroups = resolveJobGroups(job)}
              {#if resultGroups.length > 0}
                <div class="space-y-3 rounded-lg border border-line-subtle bg-surface-subtle p-3.5">
                  {#each resultGroups as grp, gIdx (`${grp.label_key}-${gIdx}`)}
                    <div>
                      <h4
                        class={`text-xs font-semibold ${
                          grp.tone === 'danger'
                            ? 'text-danger-ink'
                            : grp.tone === 'warn'
                              ? 'text-warn-ink'
                              : grp.kind === 'tags'
                                ? 'text-ink-secondary'
                                : 'text-ink'
                        }`}
                      >
                        {formatGroupHeading(grp.label_key, grp.items.length)}
                      </h4>
                      {#if grp.kind === 'changes'}
                        {@const changeItems = grp.items as Array<{ src: string; dst: string; reason?: string }>}
                        <div class="mt-1.5 max-h-48 divide-y divide-line-subtle/50 overflow-y-auto overflow-x-hidden text-xs">
                          {#each changeItems as item, idx (`${item.src}-${idx}`)}
                            <div class="py-1.5 first:pt-0.5 last:pb-0.5">
                              <div class="break-all font-mono text-[11px] text-ink">
                                <span class="text-ink-muted">{item.src}</span>
                                <span class="mx-1.5 text-accent">→</span>
                                <span>{item.dst}</span>
                              </div>
                              {#if item.reason}
                                <div class="mt-0.5 break-words text-[11px] text-ink-muted">{item.reason}</div>
                              {/if}
                            </div>
                          {/each}
                        </div>
                      {:else if grp.kind === 'issues'}
                        {@const issueItems = grp.items as Array<{ path: string; case?: string; reason?: string }>}
                        <div class="mt-1.5 max-h-56 divide-y divide-line-subtle/50 overflow-y-auto overflow-x-hidden text-xs">
                          {#each issueItems as item, idx (`${item.path}-${idx}`)}
                            <div class="py-1.5 first:pt-0.5 last:pb-0.5">
                              <div class="break-all font-mono text-[11px] text-ink">{item.path}</div>
                              <div class="mt-0.5 break-words text-[11px] text-ink-muted">
                                {#if item.case}
                                  <span
                                    class={`font-semibold ${
                                      grp.tone === 'danger'
                                        ? 'text-danger-ink'
                                        : grp.tone === 'warn'
                                          ? 'text-warn-ink'
                                          : 'text-accent'
                                    }`}
                                  >{item.case}</span>
                                {/if}
                                {#if item.reason}{item.case ? ' · ' : ''}{item.reason}{/if}
                              </div>
                            </div>
                          {/each}
                        </div>
                      {:else if grp.kind === 'tags'}
                        {@const tagItems = grp.items as string[]}
                        <div class="mt-1 flex flex-wrap gap-1.5">
                          {#each tagItems as tag (tag)}
                            <Chip variant="code" shape="tag">{tag}</Chip>
                          {/each}
                        </div>
                      {/if}
                    </div>
                  {/each}
                </div>
              {/if}
            {/if}

            <!-- Structured logs collapsible -->
            <div>
              <button
                type="button"
                onclick={() => { openLogsByJob = { ...openLogsByJob, [job.id]: !logsOpen }; }}
                class="inline-flex items-center gap-1 text-xs font-semibold text-ink-secondary hover:text-ink"
              >
                {#if logsOpen}
                  <ChevronDown class="h-3.5 w-3.5" />
                {:else}
                  <ChevronRight class="h-3.5 w-3.5" />
                {/if}
                <span>{m.jobs_logs({ count: job.logs.length })}</span>
              </button>

              {#if logsOpen}
                <div class="mt-2 max-h-72 overflow-y-auto rounded-lg border border-line-subtle bg-surface-subtle p-3 font-mono text-[11px] leading-relaxed">
                  {#if job.logs.length === 0}
                    <div class="text-ink-muted">{m.jobs_no_logs()}</div>
                  {:else}
                    {#each job.logs as entry, idx (`${entry.ts}-${idx}`)}
                      <div class="flex gap-2 border-b border-line-subtle/40 py-0.5 last:border-b-0">
                        <span class="shrink-0 text-ink-muted">{entry.ts.replace('T', ' ').replace('+00:00', 'Z')}</span>
                        <span class={`w-12 shrink-0 font-semibold ${levelTextClass(entry.level)}`}>{entry.level}</span>
                        <span class="min-w-0 break-all text-ink-secondary">{entry.message}</span>
                      </div>
                    {/each}
                  {/if}
                </div>
              {/if}
            </div>
          </div>
        {/if}
      </div>
    {/each}
  {/if}
</div>

<Modal
  open={Boolean(confirmRunJob)}
  title={confirmRunJob ? m.jobs_confirm_title({ name: formatJobName(confirmRunJob) }) : ''}
  onclose={() => { confirmRunJob = null; }}
>
  <p>{m.jobs_confirm_desc()}</p>
  {#snippet actions()}
    <Button variant="secondary" onclick={() => { confirmRunJob = null; }}>
      {m.btn_cancel()}
    </Button>
    <Button variant="primary" onclick={() => confirmRunJob && triggerJob(confirmRunJob, false)}>
      {m.jobs_run_now()}
    </Button>
  {/snippet}
</Modal>

<Modal
  open={Boolean(scheduleModalJob)}
  title={scheduleModalJob ? m.jobs_sched_modal_title({ name: formatJobName(scheduleModalJob) }) : m.jobs_sched_modal_default()}
  onclose={() => { scheduleModalJob = null; }}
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

      {#if scheduleModalJob?.options && scheduleModalJob.options.length > 0}
        <div class="space-y-2 border-t border-line-subtle pt-3">
          <span class="block text-xs font-medium text-ink-secondary">{m.jobs_sched_options()}</span>
          {#each scheduleModalJob.options as opt (opt.key)}
            <div class="flex items-center gap-2">
              <input
                id={`sched-opt-${opt.key}`}
                type="checkbox"
                checked={Boolean(schedOptions[opt.key])}
                onchange={(e) => {
                  schedOptions = {
                    ...schedOptions,
                    [opt.key]: (e.currentTarget as HTMLInputElement).checked,
                  };
                }}
                class="cursor-pointer accent-accent"
              />
              <label for={`sched-opt-${opt.key}`} class="cursor-pointer text-xs text-ink-secondary">
                {formatJobOptionLabel(opt)}
              </label>
              {#if formatJobOptionTooltip(opt.key)}
                <span
                  data-tooltip={formatJobOptionTooltip(opt.key)}
                  aria-label={formatJobOptionTooltip(opt.key)}
                  class="inline-flex cursor-help items-center text-ink-muted transition-colors hover:text-accent"
                >
                  <CircleHelp class="h-3.5 w-3.5" />
                </span>
              {/if}
            </div>
          {/each}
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
    <Button variant="secondary" onclick={() => { scheduleModalJob = null; }} disabled={schedSaving}>
      {m.btn_cancel()}
    </Button>
    <Button variant="primary" onclick={saveSchedule} disabled={schedSaving}>
      {schedSaving ? m.btn_saving() : m.jobs_sched_save()}
    </Button>
  {/snippet}
</Modal>
