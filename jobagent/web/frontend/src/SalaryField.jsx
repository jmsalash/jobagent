import { useEffect, useState } from 'react'
import { get, patch } from './api.js'

// What they will ask for in this job. Empty until they write it: the ad's figure or an
// estimate is shown under the box as a suggestion, never filled in for them. Used for
// salary questions when jobagent fills in this job's form.
export default function SalaryField({ row }) {
  const [value, setValue] = useState(row.salary || '')
  const [saved, setSaved] = useState(row.salary || '')
  const [hint, setHint] = useState(null)

  useEffect(() => {
    let gone = false
    get(`/api/applications/${row.id}/salary`).then((h) => !gone && setHint(h), () => !gone && setHint({}))
    return () => { gone = true }
  }, [row.id])

  async function save(v) {
    if (v === saved) return
    try { await patch(`/api/applications/${row.id}`, { salary: v }); setSaved(v) } catch { /* kept in the box */ }
  }
  const suggestion = hint?.advertised || hint?.estimate?.text

  return (
    <div className="stack" style={{ gap: 'var(--s1)' }}>
      <label className="small" htmlFor={`salary-${row.id}`}>Salary to ask for</label>
      <input id={`salary-${row.id}`} value={value} onChange={(e) => setValue(e.target.value)}
             onBlur={() => save(value.trim())} placeholder="Your figure for this job" />
      <span className="small muted">
        {hint === null ? 'Looking up what it pays…'
          : hint.advertised ? <>Advertised: {hint.advertised}. </>
            : hint.estimate ? <>Estimate: {hint.estimate.text}. {hint.estimate.basis} </>
              : 'No estimate for this one. '}
        {suggestion && value.trim() !== suggestion && (
          <button className="link" onClick={() => { setValue(suggestion); save(suggestion) }}>Use this</button>
        )}
        {' '}Used for salary questions when jobagent fills in the form.
      </span>
    </div>
  )
}
