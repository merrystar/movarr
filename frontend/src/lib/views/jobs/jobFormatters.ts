import * as m from '../../../paraglide/messages';
import type { JobOptionFlag, JobOptionValue, JobSnapshot } from '../../types';

export interface JobResultGroup {
  label_key: string;
  kind: 'changes' | 'issues' | 'tags';
  tone?: 'default' | 'warn' | 'danger';
  items: unknown[];
}

export function defaultOptionValue(opt: JobOptionFlag): JobOptionValue {
  if (opt.type === 'categories') {
    return Array.isArray(opt.default) ? [...opt.default] : [];
  }
  return Boolean(opt.default);
}

export function normalizeOptionValue(opt: JobOptionFlag, raw: unknown): JobOptionValue {
  if (opt.type === 'categories') {
    if (Array.isArray(raw)) {
      return raw.map((v) => String(v).trim()).filter(Boolean);
    }
    return defaultOptionValue(opt);
  }
  return raw !== undefined ? Boolean(raw) : Boolean(opt.default);
}

export function formatJobName(job: { id: string; name?: string }): string {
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
    default: return job.name || job.id;
  }
}

export function formatJobDesc(job: { id: string; description: string }): string {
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

export function formatJobStatus(status: JobSnapshot['status']): string {
  switch (status) {
    case 'idle': return m.jobs_status_idle();
    case 'running': return m.jobs_status_running();
    case 'completed': return m.jobs_status_completed();
    case 'cancelled': return m.jobs_status_cancelled();
    case 'failed': return m.jobs_status_failed();
    default: return status;
  }
}

export function formatJobOptionLabel(opt: { key: string; label: string }): string {
  if (opt.key === 'incomplete_only') return m.job_opt_incomplete_only();
  if (opt.key === 'unmatched_only') return m.job_opt_unmatched_only();
  if (opt.key === 'category_ids') return m.job_opt_category_ids();
  if (opt.key === 'ignore_cached_meta') return m.job_opt_ignore_cached_meta();
  if (opt.key === 'overwrite') return m.job_opt_overwrite();
  if (opt.key === 'full_sync') return m.job_opt_full_sync();
  return opt.label;
}

export function formatJobOptionTooltip(key: string): string {
  if (key === 'incomplete_only') return m.job_opt_incomplete_only_tip();
  if (key === 'unmatched_only') return m.job_opt_unmatched_only_tip();
  if (key === 'category_ids') return m.job_opt_category_ids_tip();
  if (key === 'ignore_cached_meta') return m.job_opt_ignore_cached_meta_tip();
  if (key === 'overwrite') return m.job_opt_overwrite_tip();
  if (key === 'full_sync') return m.job_opt_full_sync_tip();
  return '';
}

export function statusBadgeClass(status: JobSnapshot['status']): string {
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

export function levelTextClass(level: string): string {
  if (level === 'ERROR' || level === 'CRITICAL') return 'text-danger-ink';
  if (level === 'WARNING') return 'text-warn-ink';
  return 'text-accent';
}

export function formatTime(iso: string | null): string {
  if (!iso) return '—';
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export function formatRelativeTime(iso: string | null, refNowMs: number): string {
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

export function formatFutureTime(iso: string | null | undefined, now: number): string {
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

export function formatGroupHeading(labelKey: string, count: number): string {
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

export function resolveJobGroups(job: JobSnapshot): JobResultGroup[] {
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
