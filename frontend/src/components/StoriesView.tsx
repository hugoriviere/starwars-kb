import { useRef, useState } from 'react'
import { yearLabel, type Continuity, type EntityHit } from '../api'
import SearchBox from './SearchBox'

interface Story {
  facts: string
  warnings: string[]
  outline: string
  text: string
  issues: string[] | null
  status: 'preparing' | 'outlining' | 'writing' | 'done' | 'error'
}

const TONES = ['adventure', 'epic', 'dark', 'heist', 'mystery', 'humorous']

export default function StoriesView({ continuity }: { continuity: Continuity }) {
  const [era, setEra] = useState<'BBY' | 'ABY'>('BBY')
  const [yearAbs, setYearAbs] = useState(19)
  const [chars, setChars] = useState<EntityHit[]>([])
  const [place, setPlace] = useState<EntityHit | null>(null)
  const [idea, setIdea] = useState('')
  const [tone, setTone] = useState('adventure')
  const [length, setLength] = useState<'short' | 'medium'>('short')
  const [story, setStory] = useState<Story | null>(null)
  const abort = useRef<AbortController | null>(null)
  const year = era === 'BBY' ? -yearAbs : yearAbs
  const busy = story !== null && !['done', 'error'].includes(story.status)

  const run = async () => {
    setStory({ facts: '', warnings: [], outline: '', text: '', issues: null, status: 'preparing' })
    abort.current = new AbortController()
    const set = (fn: (s: Story) => Story) => setStory((s) => (s ? fn(s) : s))
    try {
      const r = await fetch('/api/stories/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ year, character_ids: chars.map((c) => c.id), place_id: place?.id ?? null, idea, tone, length, continuity }),
        signal: abort.current.signal,
      })
      if (!r.ok || !r.body) throw new Error()
      const reader = r.body.getReader()
      const dec = new TextDecoder()
      let buf = ''
      for (;;) {
        const { value, done } = await reader.read()
        if (done) break
        buf += dec.decode(value, { stream: true })
        const lines = buf.split('\n')
        buf = lines.pop() ?? ''
        for (const line of lines) {
          if (!line.trim()) continue
          const m = JSON.parse(line)
          if (m.type === 'facts') set((s) => ({ ...s, facts: m.facts, warnings: m.warnings, status: 'outlining' }))
          else if (m.type === 'outline') set((s) => ({ ...s, outline: m.outline, status: 'writing' }))
          else if (m.type === 'delta') set((s) => ({ ...s, text: s.text + m.text }))
          else if (m.type === 'check') set((s) => ({ ...s, issues: m.issues }))
          else if (m.type === 'done') set((s) => ({ ...s, status: 'done' }))
        }
      }
    } catch {
      set((s) => ({ ...s, status: s.text ? 'done' : 'error' }))
    }
  }

  return (
    <div className="stories-view">
      <section className="story-form">
        <div className="row">
          <label>When</label>
          <input type="number" min={0} max={30000} value={yearAbs} onChange={(e) => setYearAbs(Math.max(0, Number(e.target.value)))} />
          <div className="seg">
            {(['BBY', 'ABY'] as const).map((x) => (
              <button key={x} className={era === x ? 'active' : ''} onClick={() => setEra(x)}>
                {x}
              </button>
            ))}
          </div>
        </div>
        <div className="row">
          <label>Characters</label>
          <div className="chips">
            {chars.map((c) => (
              <span key={c.id} className="chip">
                {c.name} <a onClick={() => setChars(chars.filter((x) => x.id !== c.id))}>×</a>
              </span>
            ))}
          </div>
          {chars.length < 4 && (
            <SearchBox continuity={continuity} onPick={(h) => !chars.some((c) => c.id === h.id) && setChars([...chars, h])} />
          )}
        </div>
        <div className="row">
          <label>Place</label>
          {place ? (
            <span className="chip">
              {place.name} <a onClick={() => setPlace(null)}>×</a>
            </span>
          ) : (
            <SearchBox continuity={continuity} onPick={setPlace} />
          )}
        </div>
        <div className="row">
          <label>Idea</label>
          <input className="grow" value={idea} onChange={(e) => setIdea(e.target.value)} placeholder="optional — e.g. a smuggling job goes wrong" />
        </div>
        <div className="row">
          <label>Tone</label>
          <select value={tone} onChange={(e) => setTone(e.target.value)}>
            {TONES.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
          <label>Length</label>
          <select value={length} onChange={(e) => setLength(e.target.value as 'short' | 'medium')}>
            <option value="short">short (~350 words)</option>
            <option value="medium">medium (~700 words)</option>
          </select>
          {busy ? (
            <button onClick={() => abort.current?.abort()}>Stop</button>
          ) : (
            <button className="primary" onClick={run}>
              Tell me a story
            </button>
          )}
        </div>
        <p className="muted small">
          Set in {yearLabel(year)} · {continuity}. Local model: expect 1–3 minutes.
        </p>
      </section>

      {story && (
        <section className="story-out">
          {story.warnings.map((w) => (
            <p key={w} className="warn">
              ⚠ {w}
            </p>
          ))}
          {story.status === 'preparing' && <p className="muted">Gathering facts…</p>}
          {story.status === 'outlining' && <p className="muted">Planning the story…</p>}
          {story.outline && (
            <details>
              <summary className="muted small">Outline</summary>
              <pre className="outline">{story.outline}</pre>
            </details>
          )}
          {story.text && (
            <div className="story-text">
              {story.text}
              {story.status === 'writing' && <span className="cursor">▍</span>}
            </div>
          )}
          {story.issues && story.issues.length > 0 && (
            <div className="issues">
              <b>Consistency check</b>
              <ul>
                {story.issues.map((i) => (
                  <li key={i}>{i}</li>
                ))}
              </ul>
            </div>
          )}
          {story.issues && story.issues.length === 0 && <p className="muted small">✓ Consistency check: no dead or unborn characters detected.</p>}
          {story.facts && (
            <details>
              <summary className="muted small">Facts given to the model</summary>
              <pre className="outline">{story.facts}</pre>
            </details>
          )}
          {story.status === 'error' && <p className="muted">Something went wrong (is Ollama running?).</p>}
        </section>
      )}
    </div>
  )
}
