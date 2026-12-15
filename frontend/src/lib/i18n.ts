import { locales } from '../paraglide/runtime';
import type { SelectOption } from './types';

export function buildUiLanguageOptions(): SelectOption[] {
  return locales.map((code) => {
    let label: string = code;
    try {
      const dn = new Intl.DisplayNames([code], { type: 'language' });
      const localized = dn.of(code);
      if (localized) {
        label = localized.charAt(0).toUpperCase() + localized.slice(1);
      }
    } catch {
      // Fallback to locale code
    }
    return { value: code, label };
  });
}
