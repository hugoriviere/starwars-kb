import { useEffect, useState } from 'react'
import './App.css'
import type { Continuity } from './api'
import EntityPanel, { type Selection } from './components/EntityPanel'
import MapView from './components/MapView'
import AskView from './components/AskView'
import StoriesView from './components/StoriesView'
import SearchBox from './components/SearchBox'
import TimelineView from './components/TimelineView'

type Tab = 'timeline' | 'map' | 'ask' | 'stories'

const TABS: { id: Tab; label: string }[] = [
  { id: 'timeline', label: 'Timeline' },
  { id: 'map', label: 'Galaxy map' },
  { id: 'ask', label: 'Ask' },
  { id: 'stories', label: 'Stories' },
]

function App() {
  const [tab, setTab] = useState<Tab>('timeline')
  const [health, setHealth] = useState('checking…')
  const [continuity, setContinuity] = useState<Continuity>('canon')
  const [selection, setSelection] = useState<Selection>(null)
  const [focus, setFocus] = useState<{ id: number; name: string } | null>(null)

  useEffect(() => {
    fetch('/api/health')
      .then((r) => r.json())
      .then((d) => setHealth(d.db_exists ? '' : 'database not built yet'))
      .catch(() => setHealth('backend unreachable'))
  }, [])

  return (
    <div className="app">
      <header className="topbar">
        <h1>Star Wars KB</h1>
        <nav>
          {TABS.map((t) => (
            <button key={t.id} className={tab === t.id ? 'active' : ''} onClick={() => setTab(t.id)}>
              {t.label}
            </button>
          ))}
        </nav>
        <SearchBox continuity={continuity} onPick={(h) => setSelection({ type: 'article', id: h.id })} />
        <div className="seg">
          {(['canon', 'legends', 'both'] as Continuity[]).map((c) => (
            <button key={c} className={continuity === c ? 'active' : ''} onClick={() => setContinuity(c)}>
              {c[0].toUpperCase() + c.slice(1)}
            </button>
          ))}
        </div>
        {health && <span className="status">{health}</span>}
      </header>
      <div className="body">
        <main className="content">
          {tab === 'timeline' ? (
            <TimelineView
              continuity={continuity}
              focusArticleId={focus?.id ?? null}
              focusName={focus?.name ?? null}
              onClearFocus={() => setFocus(null)}
              onSelectEvent={(e) => setSelection({ type: 'event', id: e.id })}
            />
          ) : tab === 'map' ? (
            <MapView
              continuity={continuity}
              selectedId={selection?.type === 'article' ? selection.id : null}
              onSelect={(id) => setSelection({ type: 'article', id })}
            />
          ) : tab === 'ask' ? (
            <AskView continuity={continuity} onOpenArticle={(id) => setSelection({ type: 'article', id })} />
          ) : (
            <StoriesView continuity={continuity} />
          )}
        </main>
        <EntityPanel
          selection={selection}
          onOpenArticle={(id) => setSelection({ type: 'article', id })}
          onFollow={(id, name) => {
            setFocus({ id, name })
            setTab('timeline')
          }}
          onClose={() => setSelection(null)}
        />
      </div>
    </div>
  )
}

export default App
