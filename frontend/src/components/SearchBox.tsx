import { useEffect, useRef, useState } from 'react'
import { api, type Continuity, type EntityHit } from '../api'

interface Props {
  continuity: Continuity
  onPick: (hit: EntityHit) => void
}

export default function SearchBox({ continuity, onPick }: Props) {
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<EntityHit[]>([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (q.trim().length < 2) {
      setHits([])
      return
    }
    const t = setTimeout(() => {
      api
        .searchEntities(q, continuity)
        .then((h) => {
          setHits(h)
          setActive(0)
          setOpen(true)
        })
        .catch(() => setHits([]))
    }, 200)
    return () => clearTimeout(t)
  }, [q, continuity])

  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [])

  const pick = (h: EntityHit) => {
    onPick(h)
    setOpen(false)
    setQ('')
  }

  return (
    <div className="search" ref={box}>
      <input
        value={q}
        placeholder="Search a character, planet, battle…"
        onChange={(e) => setQ(e.target.value)}
        onFocus={() => hits.length && setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') setActive((a) => Math.min(a + 1, hits.length - 1))
          else if (e.key === 'ArrowUp') setActive((a) => Math.max(a - 1, 0))
          else if (e.key === 'Enter' && hits[active]) pick(hits[active])
          else if (e.key === 'Escape') setOpen(false)
        }}
      />
      {open && hits.length > 0 && (
        <ul className="search-results">
          {hits.map((h, i) => (
            <li key={h.id} className={i === active ? 'active' : ''} onMouseDown={() => pick(h)}>
              <span>{h.name}</span>
              <span className="muted small">
                {h.type ?? h.category} · <span className={`badge ${h.continuity}`}>{h.continuity}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
