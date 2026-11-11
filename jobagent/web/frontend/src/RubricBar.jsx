// Kept in step with jobagent/core/score.py COMPONENTS by tests/test_rubric_parity.py,
// which reads this file. Used until /api/rubric answers, so a slow or failed fetch never
// leaves the page unable to say what a number is out of.
// oxlint-disable-next-line react/only-export-components -- the parity test reads it here
export const COMPONENTS = [
  { key: 'must_haves', label: 'Must haves', min: 0, max: 45 },
  { key: 'nice_to_haves', label: 'Nice to haves', min: 0, max: 12 },
  { key: 'seniority', label: 'Seniority', min: 0, max: 22 },
  { key: 'sector_affinity', label: 'Sector affinity', min: 0, max: 21 },
  { key: 'location_friction', label: 'Location friction', min: -15, max: 0 },
  { key: 'red_flags', label: 'Red flags', min: -30, max: 0 },
]

function Row({ spec, value, note }) {
  const negative = spec.min < 0
  // Both kinds fill left to right by how much of their own range they used. A negative
  // component filling the bar means it cost the most it possibly could.
  const span = negative ? Math.abs(spec.min) : spec.max
  const used = Math.min(1, Math.abs(value) / (span || 1))
  const colour = negative ? (value < 0 ? 'var(--bad)' : 'var(--ok)') : 'var(--accent)'
  const shown = negative
    ? (value < 0 ? `${value} of ${spec.min}` : 'No deduction')
    : `${value} of ${spec.max}`

  return (
    <div style={{ display: 'grid', gap: 6, padding: 'var(--s3) 0', borderTop: '1px solid var(--line)' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 'var(--s3)' }}>
        <span style={{ fontSize: 14 }}>{spec.label}</span>
        <span className="num small" style={{ color: negative && value < 0 ? 'var(--bad)' : 'var(--text)' }}>{shown}</span>
      </div>
      <div style={{ height: 4, borderRadius: 2, background: 'var(--line)', overflow: 'hidden' }}>
        <div style={{ height: '100%', width: `${used * 100}%`, background: colour }} />
      </div>
      {note?.credit && (
        <p className="small" style={{ margin: 0 }}>
          <span className="ok">What counted: </span>{note.credit}
        </p>
      )}
      {note?.gap && (
        <p className="small" style={{ margin: 0 }}>
          <span className="bad">What cost points: </span>{note.gap}
        </p>
      )}
    </div>
  )
}

// Every part of the fit score, always, with what it scored out of what it could have.
// A part scoring zero still gets its row, so a gap is visible rather than missing.
export default function RubricBar({ components, score, notes, specs }) {
  const values = components || {}
  const list = specs?.length ? specs : COMPONENTS
  const present = list.filter((c) => Number.isFinite(Number(values[c.key])))
  if (!present.length) {
    return (
      <p className="muted small" style={{ margin: 0 }}>
        {score != null ? `Fit score ${score}. ` : ''}No breakdown was recorded for this score.
      </p>
    )
  }
  const positives = present.filter((c) => c.min === 0)
  const earned = positives.reduce((s, c) => s + Number(values[c.key]), 0)
  const available = positives.reduce((s, c) => s + c.max, 0)

  return (
    <div>
      <p className="muted small" style={{ margin: '0 0 var(--s1)' }}>
        <span className="num">{earned}</span> of <span className="num">{available}</span> points
        earned{present.some((c) => c.min < 0) ? ', before the deductions at the end' : ''}.
      </p>
      {present.map((c) => (
        <Row key={c.key} spec={c} value={Number(values[c.key])} note={notes?.[c.key]} />
      ))}
    </div>
  )
}
