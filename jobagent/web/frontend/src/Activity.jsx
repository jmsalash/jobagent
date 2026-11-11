import { useEffect, useState } from 'react'
import { onActivity } from './activity.js'

const OK_MS = 4000
const ERROR_MS = 12000

// The message bar: what is being sent, what was accepted, what failed. Fixed to the
// bottom right so it is visible wherever the page is scrolled.
export default function Activity() {
  const [items, setItems] = useState([])

  useEffect(() => onActivity((ev) => {
    setItems((prev) => {
      const rest = prev.filter((i) => i.id !== ev.id)
      return [...rest, ev].slice(-4)
    })
    if (ev.phase !== 'start') {
      setTimeout(() => setItems((prev) => prev.filter((i) => i !== ev && !(i.id === ev.id && i.phase === ev.phase))),
                 ev.phase === 'error' ? ERROR_MS : OK_MS)
    }
  }), [])

  if (!items.length) return null
  return (
    <div role="status" aria-live="polite" style={{
      position: 'fixed', right: 'var(--s4)', bottom: 'var(--s4)', zIndex: 50,
      display: 'flex', flexDirection: 'column', gap: 'var(--s2)', maxWidth: 420,
    }}>
      {items.map((i) => (
        <div key={i.id} className="mono" style={{
          background: 'var(--panel)', padding: 'var(--s2) var(--s3)', fontSize: 12,
          border: `1px solid ${i.phase === 'error' ? 'var(--neg)'
            : i.phase === 'ok' ? 'var(--pos)' : 'var(--signal)'}`,
          display: 'flex', gap: 'var(--s3)', alignItems: 'baseline',
        }}>
          <span style={{ flex: 1 }}>
            {i.phase === 'start' && <>Sending: {i.label}…</>}
            {i.phase === 'ok' && <>Done: {i.label}</>}
            {i.phase === 'error' && <>Failed: {i.label}. {i.error}</>}
          </span>
          {i.phase === 'error' && (
            <button className="link" aria-label="Dismiss"
                    onClick={() => setItems((prev) => prev.filter((x) => x !== i))}>close</button>
          )}
        </div>
      ))}
    </div>
  )
}
