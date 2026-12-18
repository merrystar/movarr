<script lang="ts">
  import { ChevronDown, ChevronRight, Clock, Eye, Play, Square } from 'lucide-svelte';
  import * as m from '../../../paraglide/messages';
  import Button from '../../components/Button.svelte';
  import Chip from '../../components/Chip.svelte';
  import type { JobOptionValue, JobSnapshot, SelectOption } from '../../types';
  import JobOptionsInput from './JobOptionsInput.svelte';
  import {
    formatFutureTime,
    formatGroupHeading,
    formatJobDesc,
    formatJobName,
    formatJobStatus,
    formatRelativeTime,
    formatTime,
    levelTextClass,
    resolveJobGroups,
    statusBadgeClass,
  } from './jobFormatters';

  let {
    job,
    detailsOpen,
    logsOpen,
    optionValues,
    categoryOptions,
    nowMs,
    startingJobKey,
    stoppingJobId,
    ontoggledetails,
    ontogglelogs,
    onoptionchange,
    onopenschedule,
    ondryrun,
    onrun,
    onstop,
  }: {
    job: JobSnapshot;
    detailsOpen: boolean;
    logsOpen: boolean;
    optionValues: Record<string, JobOptionValue>;
    categoryOptions: SelectOption[];
    nowMs: number;
    startingJobKey: string | null;
    stoppingJobId: string | null;
    ontoggledetails: () => void;
    ontogglelogs: () => void;
    onoptionchange: (key: string, val: JobOptionValue) => void;
    onopenschedule: () => void;
    ondryrun: () => void;
    onrun: () => void;
    onstop: () => void;
  } = $props();

  const isRunning = $derived(job.status === 'running');
</script>

<div class="rounded-xl border border-line-subtle bg-surface p-4 sm:p-5">
  <div class="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
    <div class="min-w-0 flex-1">
      <div class="flex flex-wrap items-center gap-2">
        {#if job.status !== 'idle'}
          <button
            type="button"
            onclick={ontoggledetails}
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
        <JobOptionsInput
          idPrefix={`job-opt-${job.id}`}
          options={job.options}
          values={optionValues}
          {categoryOptions}
          disabled={isRunning}
          layout="inline"
          onchange={onoptionchange}
        />
      {/if}
    </div>

    <div class="flex shrink-0 flex-wrap items-start gap-2">
      <Button
        variant="secondary"
        onclick={onopenschedule}
        title={m.jobs_tip_schedule()}
      >
        <Clock class="h-3.5 w-3.5" />
        <span>{m.jobs_btn_schedule()}</span>
      </Button>
      {#if isRunning}
        <button
          type="button"
          disabled={stoppingJobId === job.id}
          onclick={onstop}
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
            onclick={ondryrun}
            title={m.jobs_tip_dry_run()}
          >
            <Eye class="h-3.5 w-3.5" />
            <span>{m.jobs_dry_run()}</span>
          </Button>
        {/if}
        <div class="flex flex-col items-center">
          <Button
            variant="primary"
            disabled={startingJobKey !== null}
            title={m.jobs_tip_run_now()}
            onclick={onrun}
          >
            <Play class="h-3.5 w-3.5" />
            <span>{m.jobs_run_now()}</span>
          </Button>
          {#if job.dry_run_cache && job.dry_run_cache.count > 0}
            {@const cacheMins = Math.max(1, Math.ceil(job.dry_run_cache.expires_in_sec / 60))}
            <span
              class="mt-0.5 cursor-help text-[10px] font-medium text-accent"
              data-tooltip={m.jobs_cached_tip({ count: job.dry_run_cache.count, minutes: cacheMins })}
            >
              {m.jobs_cached_badge({ count: job.dry_run_cache.count })}
            </span>
          {/if}
        </div>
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
          onclick={ontogglelogs}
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
