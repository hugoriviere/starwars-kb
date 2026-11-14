import { useRef, useState, type ReactNode } from 'react'
import type { Continuity } from '../api'

interface Source {
  n: number
  kind: 'entity' | 'passage'
  article_id: number
  title: string
  section: string | null
  url: string
  text: string
}

interface Turn {
  question: string
  answer: string
  sources: Source[]
  status: 'searching' | 'writing' | 'done' | 'error'
  timings?: Record<string, number>
  elapsed?: number
}

const EXAMPLES = [
  'Who trained Obi-Wan Kenobi?',
  'When was the Battle of Yavin and who won it?',
  'What happened on Mustafar in 19 BBY?',
  'Which species is Grand Admiral Thrawn?',
  'What is the Kessel Run?',
]

/** Remplace les [n] du texte par des liens vers la source. */
function withCitations(text: string, sources: Source[], onOpen: (id: number) => void): ReactNode[] {
  return text.split(/(\[\d+\])/g).map((part, i) => {
    const m = part.match(/^\[(\d+)\]$/)
    const s = m ? sources.find((x) => x.n === Number(m[1])) : undefined
    return s ? (
      <a key={i} className="cite" title={s.title} onClick={() => onOpen(s.article_id)}>
        {part}
      </a>
    ) : (
      <span key={i}>{part}</span>
    )
  })
}

export default function AskView({ continuity, onOpenArticle }: { continuity: Continuity; onOpenArticle: (id: number) => void }) {
  const [q, setQ] = useState('')
  const [turns, setTurns] = useState<Turn[]>([])
  const busy = turns.length > 0 && ['searching', 'writing'].includes(turns[0].status)
  const abort = useRef<AbortController | null>(null)

  const update = (fn: (t: Turn) => Turn) => setTurns((ts) => [fn(ts[0]), ...ts.slice(1)])

  const ask = async (question: string) => {
    if (!question.trim() || busy) return
    setQ('')
    const t0 = performance.now()
    setTurns((ts) => [{ question, answer: '', sources: [], status: 'searching' }, ...ts])
    abort.current = new AbortController()
    try {
      const r = await fetch('/api/ask/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question, continuity }),
        signal: abort.current.signal,
      })
      if (!r.ok || !r.body) throw new Error(String(r.status))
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
          const msg = JSON.parse(line)
          if (msg.type === 'sources') update((t) => ({ ...t, sources: msg.sources, timings: msg.timings, status: 'writing' }))
          else if (msg.type === 'delta') update((t) => ({ ...t, answer: t.answer + msg.text }))
          else if (msg.type === 'done') update((t) => ({ ...t, status: 'done', elapsed: (performance.now() - t0) / 1000 }))
        }
      }
    } catch {
      update((t) => ({ ...t, status: t.answer ? 'done' : 'error' }))
    }
  }

  return (
    <div className="ask-view">
      <form
        className="ask-form"
        onSubmit={(e) => {
          e.preventDefault()
          ask(q)
        }}
      >
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Ask anything about Star Wars (${continuity})…`} disabled={busy} />
        {busy ? (
          <button type="button" onClick={() => abort.current?.abort()}>
            Stop
          </button>
        ) : (
          <button type="submit">Ask</button>
        )}
      </form>
      {turns.length === 0 && (
        <div className="examples">
          <span className="muted">Try:</span>
          {EXAMPLES.map((e) => (
            <button key={e} onClick={() => ask(e)}>
              {e}
            </button>
          ))}
        </div>
      )}
      <div className="turns">
        {turns.map((t, i) => (
          <article key={turns.length - i} className="turn">
            <h3>{t.question}</h3>
            {t.status === 'searching' && <p className="muted">Searching the knowledge base…</p>}
            {t.status === 'error' && <p className="muted">Something went wrong (is Ollama running?).</p>}
            {(t.answer || t.status === 'writing') && (
              <p className="answer">
                {withCitations(t.answer, t.sources, onOpenArticle)}
                {t.status === 'writing' && <span className="cursor">▍</span>}
              </p>
            )}
            {t.sources.length > 0 && (
              <details className="sources" open={t.status === 'done'}>
                <summary className="muted small">
                  {t.sources.length} sources{t.elapsed ? ` · ${t.elapsed.toFixed(0)}s` : ''}
                </summary>
                <ol>
                  {t.sources.map((s) => (
                    <li key={s.n} value={s.n}>
                      <a onClick={() => onOpenArticle(s.article_id)}>{s.title}</a>
                      {s.section && s.section !== 'Introduction' && <span className="muted"> — {s.section}</span>}
                      <span className="muted small"> {s.kind === 'entity' ? '(record)' : ''}</span>{' '}
                      <a href={s.url} target="_blank" rel="noreferrer" className="small">
                        ↗
                      </a>
                    </li>
                  ))}
                </ol>
              </details>
            )}
          </article>
        ))}
      </div>
    </div>
  )
}
