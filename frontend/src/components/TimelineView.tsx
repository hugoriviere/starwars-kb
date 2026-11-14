import { useEffect, useRef, useState } from 'react'
import { DataSet } from 'vis-data/peer'
import { Timeline } from 'vis-timeline/peer'
import 'vis-timeline/styles/vis-timeline-graph2d.css'
import { api, dateLabel, yearLabel, type Continuity, type EventItem } from '../api'

/* vis-timeline travaille avec des Date JS : on encode l'année galactique y
   comme l'année calendaire y (0 BBY = an 0). L'axe affiche ensuite BBY/ABY. */
function toDate(y: number): Date {
  const d = new Date(Date.UTC(2000, 0, 1))
  const whole = Math.floor(y)
  d.setUTCFullYear(whole)
  return new Date(d.getTime() + (y - whole) * 365.25 * 86400000)
}
function fromDate(d: Date): number {
  const y = d.getUTCFullYear()
  const start = new Date(Date.UTC(2000, 0, 1))
  start.setUTCFullYear(y)
  return y + (d.getTime() - start.getTime()) / (365.25 * 86400000)
}

const GROUPS = [
  { id: 'conflict', content: 'Wars' },
  { id: 'battle', content: 'Battles' },
  { id: 'event', content: 'Events' },
  { id: 'birth', content: 'Births' },
  { id: 'death', content: 'Deaths' },
]

interface Props {
  continuity: Continuity
  focusArticleId: number | null
  focusName: string | null
  onClearFocus: () => void
  onSelectEvent: (e: EventItem) => void
}

export default function TimelineView({ continuity, focusArticleId, focusName, onClearFocus, onSelectEvent }: Props) {
  const container = useRef<HTMLDivElement>(null)
  const timeline = useRef<Timeline | null>(null)
  const items = useRef(new DataSet<{ id: number; content: string; start: Date; end?: Date; group: string; type: string; title: string; className: string }>())
  const cache = useRef(new Map<number, EventItem>())
  const [range, setRange] = useState<[number, number]>([-35, 10])
  const [info, setInfo] = useState('')
  const [hidden, setHidden] = useState<Set<string>>(new Set(['birth', 'death']))
  const onSelectRef = useRef(onSelectEvent)
  onSelectRef.current = onSelectEvent

  // création unique de la timeline
  useEffect(() => {
    if (!container.current) return
    const groups = new DataSet(GROUPS)
    const tl = new Timeline(container.current, items.current, groups, {
      start: toDate(-35),
      end: toDate(10),
      min: toDate(-40000),
      max: toDate(200),
      zoomMin: 1000 * 60 * 60 * 24 * 365 * 2,
      stack: true,
      maxHeight: '100%',
      height: '100%',
      showCurrentTime: false,
      orientation: 'top',
      tooltip: { followMouse: true },
      format: {
        minorLabels: (date: Date) => yearLabel(fromDate(new Date(date.valueOf()))),
        majorLabels: () => '',
      },
      timeAxis: { scale: 'year', step: 1 },
    })
    // l'échelle s'adapte au zoom : 1 an, 5, 10, 100, 1000…
    tl.on('rangechanged', ({ start, end }: { start: Date; end: Date }) => {
      const a = fromDate(start)
      const b = fromDate(end)
      const span = b - a
      const steps = [1, 2, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000]
      const step = steps.find((s) => span / s <= 14) ?? 10000
      tl.setOptions({ timeAxis: { scale: 'year', step } })
      setRange([Math.floor(a), Math.ceil(b)])
    })
    tl.on('select', ({ items: sel }: { items: number[] }) => {
      const ev = sel.length ? cache.current.get(sel[0]) : undefined
      if (ev) onSelectRef.current(ev)
    })
    timeline.current = tl
    return () => tl.destroy()
  }, [])

  // groupes visibles
  useEffect(() => {
    timeline.current?.setGroups(new DataSet(GROUPS.filter((g) => !hidden.has(g.id))))
  }, [hidden])

  // chargement des événements de la fenêtre visible (avec marge)
  useEffect(() => {
    const [a, b] = range
    const margin = Math.max(5, (b - a) * 0.5)
    const kinds = GROUPS.map((g) => g.id).filter((k) => !hidden.has(k)).join(',')
    if (!kinds) return
    let cancelled = false
    const t = setTimeout(() => {
      api
        .events({ from: a - margin, to: b + margin, continuity, kinds, article_id: focusArticleId ?? undefined, limit: 1200 })
        .then((res) => {
          if (cancelled) return
          cache.current.clear()
          const rows = res.items.map((e) => {
            cache.current.set(e.id, e)
            const ranged = e.date_end > e.date_start
            return {
              id: e.id,
              content: e.title,
              start: toDate(e.date_start),
              end: ranged ? toDate(e.date_end) : undefined,
              type: ranged ? 'range' : 'box',
              group: e.kind,
              title: `${dateLabel(e.date_start, e.date_end, e.precision)} — ${e.description ?? e.title}`.slice(0, 400),
              className: `ev-${e.kind} ev-${e.continuity}${e.precision === 'approx' ? ' ev-approx' : ''}`,
            }
          })
          items.current.clear()
          items.current.add(rows)
          setInfo(
            res.total > res.returned
              ? `${res.returned} of ${res.total} events shown — zoom in to see more`
              : `${res.total} events`,
          )
        })
        .catch(() => setInfo('Could not load events (is the database built?)'))
    }, 250)
    return () => {
      cancelled = true
      clearTimeout(t)
    }
  }, [range, continuity, hidden, focusArticleId])

  // recentrage sur l'entité suivie
  useEffect(() => {
    if (focusArticleId == null) return
    api.events({ from: -40000, to: 200, continuity, article_id: focusArticleId, limit: 500 }).then((res) => {
      if (!res.items.length) return
      const ys = res.items.map((e) => e.date_start)
      const lo = Math.min(...ys)
      const hi = Math.max(...res.items.map((e) => e.date_end))
      const pad = Math.max(3, (hi - lo) * 0.15)
      timeline.current?.setWindow(toDate(lo - pad), toDate(hi + pad))
    })
  }, [focusArticleId, continuity])

  const toggle = (k: string) =>
    setHidden((h) => {
      const n = new Set(h)
      if (n.has(k)) n.delete(k)
      else n.add(k)
      return n
    })

  const jump = (a: number, b: number) => timeline.current?.setWindow(toDate(a), toDate(b))

  return (
    <div className="timeline-view">
      <div className="toolbar">
        {GROUPS.map((g) => (
          <label key={g.id} className="chk">
            <input type="checkbox" checked={!hidden.has(g.id)} onChange={() => toggle(g.id)} /> {g.content}
          </label>
        ))}
        <span className="sep" />
        <span className="muted">Jump to:</span>
        <button onClick={() => jump(-25500, -1000)}>Old Republic</button>
        <button onClick={() => jump(-400, -150)}>High Republic</button>
        <button onClick={() => jump(-35, -15)}>Prequels</button>
        <button onClick={() => jump(-20, 6)}>Empire</button>
        <button onClick={() => jump(3, 40)}>New Republic</button>
        {focusName && (
          <span className="focus-chip">
            Following: {focusName} <button onClick={onClearFocus}>×</button>
          </span>
        )}
        <span className="muted right">{info}</span>
      </div>
      <div ref={container} className="timeline-container" />
    </div>
  )
}
