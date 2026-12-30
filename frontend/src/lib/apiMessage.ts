import * as m from '../paraglide/messages';

export interface ApiMessagePayload {
  code?: string;
  params?: Record<string, unknown>;
  detail?: string;
  error?: string;
}

function p(params: Record<string, unknown> | undefined, key: string): string {
  const v = params?.[key];
  return v == null ? '' : String(v);
}

/**
 * Localize a structured API response (code + params) into the active UI locale,
 * falling back to raw detail/error text or the provided fallback string.
 */
export function localizeApiMessage(
  data: ApiMessagePayload | null | undefined,
  fallback: string,
): string {
  const code = (data?.code || '').trim();
  const params = data?.params;

  switch (code) {
    case 'auth_setup_already_done':
      return m.api_err_auth_setup_already_done();
    case 'auth_setup_required':
      return m.api_err_auth_setup_required();
    case 'auth_invalid_credentials':
      return m.login_err_invalid();
    case 'auth_current_password_wrong':
      return m.api_err_auth_current_password_wrong();
    case 'settings_category_required':
      return m.api_err_settings_category_required();
    case 'integration_missing_config':
      return m.api_err_integration_missing_config({ service: p(params, 'service') });
    case 'integration_connect_failed':
      return m.api_err_integration_connect_failed({ service: p(params, 'service') });
    case 'item_actions_unavailable':
      return m.api_err_item_actions_unavailable();
    case 'item_not_found':
      return m.api_err_item_not_found();
    case 'item_not_accessible':
      return m.api_err_item_not_accessible();
    case 'plexmatch_invalid_code':
      return m.api_err_plexmatch_invalid_code({ code: p(params, 'code'), rel: p(params, 'rel') });
    case 'bots_not_initialized':
      return m.api_err_bots_not_initialized();
    case 'cron_invalid':
      return m.api_err_cron_invalid({ detail: p(params, 'detail') });
    case 'action_done_move':
      return m.api_act_moved();
    case 'action_done_ignore':
      return m.api_act_ignored();
    case 'action_done_undo':
      return m.api_act_undid();
    case 'action_done_restore_original_name':
      return m.api_act_restored();
    case 'action_done_reorganize':
      return m.api_act_reorganized();
    case 'action_done_reclassify':
      return m.api_act_reclassified();
    default:
      return String(data?.detail || data?.error || fallback);
  }
}
