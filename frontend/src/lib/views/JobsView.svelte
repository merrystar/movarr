<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { RefreshCw } from 'lucide-svelte';
  import * as m from '../../paraglide/messages';
  import Button from '../components/Button.svelte';
  import Modal from '../components/Modal.svelte';
  import type { CategoryRule, JobOptionValue, JobSnapshot, SelectOption } from '../types';
  import JobCard from './jobs/JobCard.svelte';
  import JobScheduleModal from './jobs/JobScheduleModal.svelte';
  import { defaultOptionValue, formatJobName } from './jobs/jobFormatters';

  let {
    ontoast,
    categories = [],
    initialJobFocus = null,
    onconsumefocus,
  }: {
    ontoast: (msg: string) => void;
    categories?: CategoryRule[];
    initialJobFocus?: { jobId: string; options?: Record<string, JobOptionValue> } | null;
    onconsumefocus?: () => void;
  } = $props();

  let jobs = $state<JobSnapshot[]>([]);
  let loading = $state(true);
  let startingJobKey = $state<string | null>(null);
  let stoppingJobId = $state<string | null>(null);
  let confirmRunJob = $state<JobSnapshot | null>(null);
  let scheduleModalJob = $state<JobSnapshot | null>(null);
  let openDetailsByJob = $state<Record<string, boolean>>({});
  let openLogsByJob = $state<Record<string, boolean>>({});
  let jobOptionValues = $state<Record<string, Record<string, JobOptionValue>>>({});
  let pollTimer: ReturnType<typeof setInterval> | null = null;
  let nowMs = $state(Date.now());
  let clockTimer: ReturnType<typeof setInterval> | null = null;

  const categoryOptions = $derived<SelectOption[]>(
    categories
      .filter((c) => !(c.tmdb_rule?.enabled && c.tmdb_rule?.adult === 'only') && c.tmdb_rule?.enabled)
      .map((c) => ({ value: c.id, label: `${c.emoji ? `${c.emoji} ` : ''}${c.name}` }))
  );

  const hasRunningJob = $derived(jobs.some((j) => j.status === 'running'));

  $effect(() => {
    if (initialJobFocus) {
      const { jobId, options } = initialJobFocus;
      openDetailsByJob = { ...openDetailsByJob, [jobId]: true };
      // A quick job may already be finished here, so do not rely on the running-state auto-open
      openLogsByJob = { ...openLogsByJob, [jobId]: true };
      if (options && Object.keys(options).length > 0) {
        jobOptionValues = {
          ...jobOptionValues,
          [jobId]: { ...(jobOptionValues[jobId] ?? {}), ...options },
        };
      }
      onconsumefocus?.();
    }
  });

  async function fetchJobs(silent = false) {
    if (!silent) loading = true;
    try {
      const res = await fetch('/api/jobs?log_limit=1000');
      if (res.ok) {
        const data = await res.json();
        jobs = Array.isArray(data.jobs) ? data.jobs : [];
        for (const job of jobs) {
          if (job.options && job.options.length > 0) {
            const existing = jobOptionValues[job.id] ?? {};
            let changed = !jobOptionValues[job.id];
            const merged: Record<string, JobOptionValue> = { ...existing };
            for (const opt of job.options) {
              if (!(opt.key in merged)) {
                merged[opt.key] = defaultOptionValue(opt);
                changed = true;
              }
            }
            if (changed) {
              jobOptionValues = { ...jobOptionValues, [job.id]: merged };
            }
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
        ontoast(
          res.status === 409
            ? m.jobs_toast_already_running({ name: formatJobName(job) })
            : data.detail || m.jobs_toast_start_failed({ name: formatJobName(job) })
        );
        return;
      }
      openDetailsByJob = { ...openDetailsByJob, [job.id]: true };
      openLogsByJob = { ...openLogsByJob, [job.id]: true };
      ontoast(
        dryRun
          ? m.jobs_toast_started_dry({ name: formatJobName(job) })
          : m.jobs_toast_started({ name: formatJobName(job) })
      );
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
      <JobCard
        {job}
        detailsOpen={openDetailsByJob[job.id] ?? false}
        logsOpen={openLogsByJob[job.id] ?? false}
        optionValues={jobOptionValues[job.id] ?? {}}
        {categoryOptions}
        {nowMs}
        {startingJobKey}
        {stoppingJobId}
        ontoggledetails={() => {
          openDetailsByJob = { ...openDetailsByJob, [job.id]: !(openDetailsByJob[job.id] ?? false) };
        }}
        ontogglelogs={() => {
          openLogsByJob = { ...openLogsByJob, [job.id]: !(openLogsByJob[job.id] ?? false) };
        }}
        onoptionchange={(key, val) => {
          jobOptionValues = {
            ...jobOptionValues,
            [job.id]: { ...(jobOptionValues[job.id] ?? {}), [key]: val },
          };
        }}
        onopenschedule={() => { scheduleModalJob = job; }}
        ondryrun={() => triggerJob(job, true)}
        onrun={() => {
          if (job.supports_dry_run && job.id !== 'scan_inbox') {
            confirmRunJob = job;
          } else {
            triggerJob(job, false);
          }
        }}
        onstop={() => stopJob(job)}
      />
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

<JobScheduleModal
  job={scheduleModalJob}
  {categoryOptions}
  onclose={() => { scheduleModalJob = null; }}
  onsaved={() => fetchJobs(true)}
  {ontoast}
/>
