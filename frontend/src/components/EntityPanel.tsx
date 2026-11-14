import { useEffect, useState } from 'react'
import { api, dateLabel, type Article, type EventDetail } from '../api'

export type Selection = { type: 'article'; id: number } | { type: 'event'; id: number } | null

interface Props {
  selection: Selection
  onOpenArticle: (id: number) => void
  onFollow: (id: number, name: string) => void
  onClose: () => void
}

const HIDDEN_ATTRS = new Set(['name', 'type', 'image', 'imagebg'])
const PRETTY: Record<string, string> = {
  homeworld: 'Homeworld', birth: 'Born', death: 'Died', species: 'Species', affiliation: 'Affiliation',
  masters: 'Masters', apprentices: 'Apprentices', parents: 'Parents', children: 'Children', partners: 'Partners',
  region: 'Region', sector: 'Sector', system: 'System', coordinates: 'Grid', conflict: 'Conflict', place: 'Place',
  date: 'Date', result: 'Result', side1: 'Side 1', side2: 'Side 2', commanders1: 'Commanders (1)',
  commanders2: 'Commanders (2)',
}

export default function EntityPanel({ selection, onOpenArticle, onFollow, onClose }: Props) {
  const [article, setArticle] = useState<Article | null>(null)
  const [event, setEvent] = useState<EventDetail | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    setArticle(null)
    setEvent(null)
    setError('')
    if (!selection) return
    const p = selection.type === 'article' ? api.article(selection.id).then(setArticle) : api.event(selection.id).then(setEvent)
    p.catch(() => setError('Not found'))
  }, [selection])

  if (!selection) return null

  return (
    <aside className="panel">
      <button className="panel-close" onClick={onClose} aria-label="Close">
        ×
      </button>
      {error && <p className="muted">{error}</p>}

      {event && (
        <div>
          <div className="panel-kicker">
            {event.kind} · {dateLabel(event.date_start, event.date_end, event.precision)} ·{' '}
            <span className={`badge ${event.continuity}`}>{event.continuity}</span>
          </div>
          <h2>{event.title}</h2>
          {event.description && <p>{event.description}</p>}
          {event.place_name && event.place_id && (
            <p>
              Place: <a onClick={() => onOpenArticle(event.place_id!)}>{event.place_name}</a>
            </p>
          )}
          {event.article_id && (
            <p>
              <button onClick={() => onOpenArticle(event.article_id!)}>Open article</button>
            </p>
          )}
          {event.links.length > 0 && (
            <>
              <h3>Mentioned</h3>
              <div className="chips">
                {event.links.map((l) => (
                  <a key={l.id} className="chip" onClick={() => onOpenArticle(l.id)}>
                    {l.name}
                  </a>
                ))}
              </div>
            </>
          )}
          {event.source_url && (
            <p className="muted small">
              Source:{' '}
              <a href={event.source_url} target="_blank" rel="noreferrer">
                {event.source_title} (Wookieepedia)
              </a>
            </p>
          )}
        </div>
      )}

      {article && (
        <div>
          <div className="panel-kicker">
            {article.type ?? article.category} · <span className={`badge ${article.continuity}`}>{article.continuity}</span>
            {article.other_continuity && (
              <>
                {' '}
                · <a onClick={() => onOpenArticle(article.other_continuity!.id)}>see {article.other_continuity.continuity} version</a>
              </>
            )}
          </div>
          <h2>{article.name}</h2>
          <p>{article.summary}</p>
          <p>
            <button onClick={() => onFollow(article.id, article.name)}>Show on timeline</button>{' '}
            <a href={article.url} target="_blank" rel="noreferrer" className="small">
              Wookieepedia ↗
            </a>
          </p>

          <dl className="attrs">
            {Object.entries(article.attrs)
              .filter(([k]) => !HIDDEN_ATTRS.has(k))
              .slice(0, 22)
              .map(([k, vals]) => {
                const rel = article.relations[k]
                return (
                  <div key={k} className="attr">
                    <dt>{PRETTY[k] ?? k}</dt>
                    <dd>
                      {rel && rel.some((r) => r.id)
                        ? rel.map((r, i) =>
                            r.id ? (
                              <a key={i} className="chip" onClick={() => onOpenArticle(r.id!)}>
                                {r.name}
                              </a>
                            ) : (
                              <span key={i} className="chip dim">
                                {r.name}
                              </span>
                            ),
                          )
                        : vals.slice(0, 6).join(' · ')}
                    </dd>
                  </div>
                )
              })}
          </dl>

          {article.events.length > 0 && (
            <>
              <h3>Dated events</h3>
              <ul className="ev-list">
                {article.events.map((e) => (
                  <li key={e.id}>
                    <span className="muted">{dateLabel(e.date_start, e.date_end, e.precision)}</span> {e.title}
                  </li>
                ))}
              </ul>
            </>
          )}
          <p className="muted small">Content from Wookieepedia, CC BY-SA.</p>
        </div>
      )}
    </aside>
  )
}
