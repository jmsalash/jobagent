import { useEffect, useState } from 'react'

function clock(seconds) {
  if (seconds == null || seconds < 0) return null
  const m = Math.floor(seconds / 60)
  const s = Math.floor(seconds % 60)
  return m ? `${m}m ${String(s).padStart(2, '0')}s` : `${s}s`
}

// Writing a CV and letter is minutes of work with nothing to look at. This says which
// step it is on, how long it has been going, and how long these usually take here, so a
// slow run and a stuck run look different.
export default function Progress({ row }) {
  const base = row.elapsed_seconds
  const [elapsed, setElapsed] = useState(base ?? 0)

  // The server reports elapsed on each poll; count locally between polls so the clock
  // moves every second rather than jumping every few.
  const [seenBase, setSeenBase] = useState(base)
  if (base !== seenBase) { setSeenBase(base); setElapsed(base ?? 0) }
  useEffect(() => {
    const id = setInterval(() => setElapsed((e) => e + 1), 1000)
    return () => clearInterval(id)
  }, [])

  const no = row.stage_no
  const total = row.stage_total
  const known = Number.isInteger(no) && Number.isInteger(total) && total > 0
  // Steps are of very different lengths, so the bar reads the step it is ON as half
  // done. It never claims 100% while the row is still running.
  const fraction = known ? Math.min(0.97, (no - 0.5) / total) : null
  const typical = row.typical_seconds

  let remaining = null
  if (typical && elapsed != null) {
    const left = typical - elapsed
    remaining = left > 30 ? `About ${clock(left)} left.` : 'Any moment now.'
  }

  return (
    <div className="stack" style={{ gap: 6 }}>
      <div className="row" style={{ justifyContent: 'space-between' }}>
        <span style={{ fontSize: 14 }}>
          {row.stage || 'Starting'}
          {known && <span className="muted">{` (step ${no} of ${total})`}</span>}
        </span>
        <span className="small muted num">
          {clock(elapsed)} so far. {remaining || (typical ? '' : 'No estimate yet.')}
        </span>
      </div>
      <div
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={known ? total : undefined}
        aria-valuenow={known ? no : undefined}
        aria-label={row.stage || 'Working'}
        style={{ height: 4, borderRadius: 2, background: 'var(--line)', overflow: 'hidden' }}
      >
        <div style={{
          height: '100%',
          width: known ? `${fraction * 100}%` : '100%',
          background: 'var(--accent)',
          transition: 'width 400ms ease',
          // Nothing is known about where it is, so pulse rather than imply a position.
          animation: known ? undefined : 'jobagent-pulse 1.6s ease-in-out infinite',
          opacity: known ? 1 : 0.5,
        }} />
      </div>
    </div>
  )
}
