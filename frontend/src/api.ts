export type Continuity = 'canon' | 'legends' | 'both'
export type EventKind = 'conflict' | 'battle' | 'event' | 'birth' | 'death'

export interface EventItem {
  id: number
  kind: EventKind
  title: string
  description: string | null
  date_start: number
  date_end: number
  precision: string
  continuity: 'canon' | 'legends'
  article_id: number | null
  place_id: number | null
  place_name: string | null
}

export interface EventsResponse {
  total: number
  returned: number
  items: EventItem[]
}

export interface EntityRef {
  id: number | null
  name: string
  category: string | null
}

export interface Article {
  id: number
  title: string
  name: string
  continuity: 'canon' | 'legends' | 'real'
  type: string | null
  category: string
  summary: string
  attrs: Record<string, string[]>
  relations: Record<string, EntityRef[]>
  events: { id: number; kind: EventKind; title: string; date_start: number; date_end: number; precision: string }[]
  place: { region: string | null; sector: string | null; system: string | null; grid: string | null } | null
  url: string
  eras: string[]
  other_continuity: { id: number; continuity: string } | null
}

export interface EventDetail extends EventItem {
  source: string
  source_title: string | null
  source_url: string | null
  links: { id: number; name: string; category: string; continuity: string }[]
}

export interface EntityHit {
  id: number
  name: string
  category: string
  continuity: string
  type: string | null
  matched: string
}

async function get<T>(path: string, params: Record<string, string | number | undefined> = {}): Promise<T> {
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== '') qs.set(k, String(v))
  const r = await fetch(`/api${path}${qs.size ? `?${qs}` : ''}`)
  if (!r.ok) throw new Error(`${r.status} ${path}`)
  return r.json() as Promise<T>
}

export const api = {
  events: (p: { from: number; to: number; continuity: Continuity; kinds?: string; article_id?: number; limit?: number }) =>
    get<EventsResponse>('/events', p),
  event: (id: number) => get<EventDetail>(`/events/${id}`),
  article: (id: number) => get<Article>(`/articles/${id}`),
  searchEntities: (q: string, continuity: Continuity) => get<EntityHit[]>('/entities/search', { q, continuity }),
}

/** -19 -> "19 BBY", 4 -> "4 ABY" */
export function yearLabel(y: number): string {
  const v = Number.isInteger(y) ? y : Math.round(y * 10) / 10
  return v < 0 ? `${Math.abs(v).toLocaleString('en')} BBY` : `${v.toLocaleString('en')} ABY`
}

export function dateLabel(start: number, end: number, precision: string): string {
  const prefix = precision === 'approx' ? 'c. ' : precision === 'before' ? 'before ' : precision === 'after' ? 'after ' : ''
  return start === end ? prefix + yearLabel(start) : `${prefix}${yearLabel(start)} – ${yearLabel(end)}`
}
