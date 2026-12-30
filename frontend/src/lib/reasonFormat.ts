import * as m from '../paraglide/messages';

export interface ReasonSource {
  reason?: string;
  reason_code?: string;
  reason_params?: Record<string, unknown>;
}

export interface FormattedReason {
  summary: string;
  detail: string;
}

export interface ReasonWarning {
  label: string;
  cls: string;
}

function strParam(params: Record<string, unknown> | undefined, key: string): string {
  const val = params?.[key];
  return val == null ? '' : String(val);
}

function splitLongPlainReason(raw: string): FormattedReason {
  const text = (raw || '').trim();
  if (!text) return { summary: '', detail: '' };
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  const first = lines[0] ?? text;
  if (lines.length > 1 || first.length > 180) {
    const summary = first.length > 180 ? `${first.slice(0, 180).trimEnd()}…` : first;
    return { summary, detail: text };
  }
  return { summary: first, detail: '' };
}

/** Render a TrackedItem's classification/status reason in the active UI locale. */
export function formatItemReason(item: ReasonSource): FormattedReason {
  const code = (item.reason_code || '').trim();
  const p = item.reason_params ?? {};
  const detail = strParam(p, 'detail');

  switch (code) {
    case 'hidden_or_ignored':
      return { summary: m.reason_hidden_or_ignored(), detail: '' };
    case 'no_video_files':
      return { summary: m.reason_no_video_files(), detail: '' };
    case 'adult_keyword_auto':
      return { summary: m.reason_adult_keyword_auto(), detail: '' };
    case 'adult_keyword_skipped_api':
      return { summary: m.reason_adult_keyword_skipped_api(), detail: '' };
    case 'adult_keyword':
      return { summary: m.reason_adult_keyword(), detail: '' };
    case 'provider_not_configured':
      return {
        summary: m.reason_provider_not_configured({
          provider: strParam(p, 'provider'),
          query: strParam(p, 'query'),
        }),
        detail: '',
      };
    case 'no_results':
      return {
        summary: m.reason_no_results({
          provider: strParam(p, 'provider'),
          query: strParam(p, 'query'),
        }),
        detail: '',
      };
    case 'adult_metadata':
      return {
        summary: m.reason_adult_metadata({
          provider: strParam(p, 'provider'),
          title: strParam(p, 'title'),
        }),
        detail: '',
      };
    case 'metadata_match':
      return {
        summary: m.reason_metadata_match({
          kind: strParam(p, 'kind'),
          title: strParam(p, 'title'),
          score: strParam(p, 'score'),
          via: strParam(p, 'via'),
        }),
        detail: '',
      };
    case 'low_confidence':
      return {
        summary: m.reason_low_confidence({
          provider: strParam(p, 'provider'),
          title: strParam(p, 'title'),
          score: strParam(p, 'score'),
          threshold: strParam(p, 'threshold'),
        }),
        detail: '',
      };
    case 'ai_match':
      return {
        summary: m.reason_ai_match({
          provider: strParam(p, 'provider'),
          detail: strParam(p, 'detail'),
          score: strParam(p, 'score'),
        }),
        detail: '',
      };
    case 'ai_low_confidence':
      return {
        summary: m.reason_ai_low_confidence({
          provider: strParam(p, 'provider'),
          suggested: strParam(p, 'suggested'),
          detail: strParam(p, 'detail'),
          score: strParam(p, 'score'),
          threshold: strParam(p, 'threshold'),
        }),
        detail: '',
      };
    case 'duplicate_inbox':
      return {
        summary: m.reason_duplicate_inbox({ dst: strParam(p, 'dst') }),
        detail: '',
      };
    case 'reverted_to_inbox':
      return { summary: m.reason_reverted_to_inbox(), detail: '' };
    case 'split_interrupted':
      return { summary: m.reason_split_interrupted(), detail: '' };
    case 'split_failed':
      return {
        summary: m.reason_split_failed({ summary: strParam(p, 'summary') || item.reason || '' }),
        detail,
      };
    case 'move_failed':
      return {
        summary: m.reason_move_failed({ summary: strParam(p, 'summary') || item.reason || '' }),
        detail,
      };
    default:
      return splitLongPlainReason(item.reason || '');
  }
}

/** Determine warning badge category from structured reason_code, falling back to legacy plain text. */
export function classifyReasonWarning(item: ReasonSource): ReasonWarning | null {
  const code = (item.reason_code || '').trim();
  if (code === 'duplicate_inbox' || code === 'duplicate_folder') {
    return {
      label: m.queue_warn_duplicate(),
      cls: 'border-warn-ink/20 bg-warn-soft text-warn-ink',
    };
  }
  if (code === 'missing_token') {
    return {
      label: m.queue_warn_missing_token(),
      cls: 'border-warn-ink/20 bg-warn-soft text-warn-ink',
    };
  }
  if (
    code === 'adult_keyword' ||
    code === 'adult_keyword_auto' ||
    code === 'adult_keyword_skipped_api' ||
    code === 'adult_metadata'
  ) {
    return {
      label: m.queue_warn_adult(),
      cls: 'border-warn-ink/20 bg-warn-soft text-warn-ink',
    };
  }
  if (code === 'move_failed' || code === 'split_failed') {
    return {
      label: m.queue_warn_error(),
      cls: 'border-danger/30 bg-danger-soft text-danger-ink',
    };
  }

  // Legacy plain-text fallback for pre-migration DB records
  const low = (item.reason || '').toLowerCase();
  if (!low) return null;
  if (
    low.includes('duplicate item detected') ||
    low.includes('duplicate folder') ||
    low.includes('already exists')
  ) {
    return {
      label: m.queue_warn_duplicate(),
      cls: 'border-warn-ink/20 bg-warn-soft text-warn-ink',
    };
  }
  if (low.includes('missing token:')) {
    return {
      label: m.queue_warn_missing_token(),
      cls: 'border-warn-ink/20 bg-warn-soft text-warn-ink',
    };
  }
  if (
    low.includes('adult keyword') ||
    low.includes('adult=true') ||
    low.includes('adult content')
  ) {
    return {
      label: m.queue_warn_adult(),
      cls: 'border-warn-ink/20 bg-warn-soft text-warn-ink',
    };
  }
  if (low.startsWith('split failed:') || low.startsWith('move failed:')) {
    return {
      label: m.queue_warn_error(),
      cls: 'border-danger/30 bg-danger-soft text-danger-ink',
    };
  }
  return null;
}
