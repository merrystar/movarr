import type { TrackedItem } from './types';

export interface ParsedSearchQuery {
  text: string;
  tmdbIds: string[];
  imdbIds: string[];
}

const FIELD_RE = /(^|\s)(tmdb|imdb):[ \t]*(\S*)/gi;

function normalizeImdbId(raw: string): string {
  const id = raw.trim().toLowerCase();
  return /^\d+$/.test(id) ? `tt${id}` : id;
}

/** Split a search string into field filters (tmdb:129, imdb:tt0245429) and the remaining free text. */
export function parseSearchQuery(raw: string): ParsedSearchQuery {
  const tmdbIds: string[] = [];
  const imdbIds: string[] = [];
  const text = raw
    .replace(FIELD_RE, (_match, _lead: string, field: string, value: string) => {
      // An empty value (user is still typing "tmdb:") must not hide every row
      if (value) {
        if (field.toLowerCase() === 'tmdb') tmdbIds.push(value.toLowerCase());
        else imdbIds.push(normalizeImdbId(value));
      }
      return ' ';
    })
    .replace(/\s+/g, ' ')
    .trim()
    .toLowerCase();
  return { text, tmdbIds, imdbIds };
}

/** IDs match exactly (repeating a field means "any of"); free text keeps partial matching. */
export function matchesSearchQuery(it: TrackedItem, q: ParsedSearchQuery): boolean {
  if (q.tmdbIds.length > 0 && !q.tmdbIds.includes(String(it.tmdb_id ?? ''))) return false;
  if (q.imdbIds.length > 0 && !q.imdbIds.includes(normalizeImdbId(String(it.imdb_id ?? '')))) return false;
  if (!q.text) return true;
  const hay = `${it.name} ${it.category} ${it.matched_title} ${it.tmdb_id ?? ''} ${it.imdb_id ?? ''} ${it.reason}`.toLowerCase();
  return hay.includes(q.text);
}
