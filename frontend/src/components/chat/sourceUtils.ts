import type { SourceRecord } from "../../types/api";

/**
 * Collapses the retrieved chunks into one entry per section, keeping the
 * best-scoring member, but widening the page range across every chunk in
 * the group. Without that union a section spanning pp. 11-14 would show a
 * bare "Page 12", disagreeing with the `Pages: 11-14` header the model was
 * actually given (see context_builder_service._render_run).
 *
 * Neighbouring chunks added for context are left out: they were not ranked
 * as relevant, only read alongside.
 */
export function uniqueSources(sources: SourceRecord[]): SourceRecord[] {
  const bySection = new Map<string, SourceRecord>();
  const ranked = sources.filter((source) => !source.is_neighbor);

  for (const source of ranked.length > 0 ? ranked : sources) {
    const key = `${source.document_id}::${source.section_title ?? source.chunk_index}`;
    const best = bySection.get(key);

    if (!best) {
      bySection.set(key, { ...source });
      continue;
    }

    const merged: SourceRecord = rank(source) > rank(best) ? { ...source } : best;

    merged.page_start = minPage(best.page_start, source.page_start);
    merged.page_end = maxPage(best.page_end, source.page_end);

    bySection.set(key, merged);
  }

  return [...bySection.values()].sort((a, b) => rank(b) - rank(a));
}

function rank(source: SourceRecord): number {
  return source.score ?? source.similarity ?? 0;
}

function minPage(a?: number | null, b?: number | null): number | null {
  if (a == null) return b ?? null;
  if (b == null) return a;
  return Math.min(a, b);
}

function maxPage(a?: number | null, b?: number | null): number | null {
  if (a == null) return b ?? null;
  if (b == null) return a;
  return Math.max(a, b);
}

export function sourceName(source: SourceRecord): string {
  return source.section_title || source.filename || source.document_id;
}

/** "Page 12" / "Pages 3–4", or null when the chunk carries no page data. */
export function pageText(source: SourceRecord): string | null {
  if (source.page_start == null) {
    return null;
  }

  if (source.page_end != null && source.page_end !== source.page_start) {
    return `Pages ${source.page_start}–${source.page_end}`;
  }

  return `Page ${source.page_start}`;
}
