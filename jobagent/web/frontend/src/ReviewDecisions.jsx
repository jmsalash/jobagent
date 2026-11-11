import { useState } from 'react'
import { post } from './api.js'
import { ErrorNote, Note, Segmented } from './ui.jsx'

// The reviewer notes as decisions: each must-fix point gets "fix it" (with how) or
// "it's fine", each suggestion a tick box, and one button acts on all of it.

const WHO = { authenticity: 'Accuracy check', recruiter: 'Recruiter read' }
const PREFIX = /^(blocking|improvement|overreach|too much stretch|stretch)\s*:\s*/i
const text = (n) => (typeof n === 'string' ? n : n?.note || '')

// Kept in step with pipeline._blocking: what counts as must-fix there counts here.
export function sortNotes(critiques) {
  const must = [], suggest = [], confirmed = []
  for (const c of critiques || []) {
    const notes = (c.notes || []).map(text).filter(Boolean)
    let blocking = notes.filter((n) =>
      (c.critic === 'recruiter' && /^blocking/i.test(n))
      || (c.critic === 'authenticity' && /^(overreach|too much stretch)/i.test(n)))
    if (!c.passed && !blocking.length) blocking = notes
    for (const n of notes) {
      const item = { raw: n, text: n.replace(PREFIX, ''), who: WHO[c.critic] || c.critic }
      if (blocking.includes(n)) must.push(item)
      else if (c.critic === 'recruiter' || /^stretch/i.test(n)) suggest.push(item)
      else confirmed.push(item)
    }
  }
  return { must, suggest, confirmed }
}

export default function ReviewDecisions({ row, letterUnsaved, busy, onDone }) {
  const { must, suggest, confirmed } = sortNotes(row.critiques)
  const [choice, setChoice] = useState(() => must.map(() => 'fix'))
  const [how, setHow] = useState(() => must.map(() => ''))
  const [ticked, setTicked] = useState(() => suggest.map(() => false))
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')

  if (!must.length && !suggest.length && !confirmed.length) return null

  const fix = must.map((m, i) => (choice[i] === 'fix' ? { note: m.text, comment: how[i] } : null)).filter(Boolean)
  const apply = suggest.filter((_, i) => ticked[i]).map((s) => s.text)
  const changes = fix.length + apply.length
  const needsLook = row.status === 'critics_unresolved'
  const set = (setter, i, v) => setter((xs) => xs.map((x, j) => (j === i ? v : x)))

  async function submit() {
    setWorking(true); setError('')
    try { await post(`/api/applications/${row.id}/review`, { fix, apply }); onDone() }
    catch (e) { setError(`That didn't go through: ${e.message}`) }
    finally { setWorking(false) }
  }

  return (
    <div className="stack decide">
      <h3>Reviewer notes</h3>
      <p className="small muted">
        Two automatic checks read this CV and letter: one as a recruiter would, one against
        your career record. You decide what to do with what they found.
      </p>

      {must.length > 0 && (
        <div className="stack">
          <h4>Must fix ({must.length})</h4>
          <p className="small muted">
            The checks think these are wrong. Say how to fix each one, or mark it as fine.
          </p>
          {must.map((m, i) => (
            <div key={i} className="decide-item stack">
              <p>{m.text}</p>
              <span className="small muted">{m.who}</span>
              <Segmented label={`What to do about point ${i + 1}`} value={choice[i]}
                         onChange={(v) => set(setChoice, i, v)}
                         options={[{ value: 'fix', label: 'Fix it' }, { value: 'fine', label: "It's fine as it is" }]} />
              {choice[i] === 'fix' && (
                <textarea rows={2} value={how[i]} aria-label={`How to fix point ${i + 1}`}
                          onChange={(e) => set(setHow, i, e.target.value)}
                          placeholder="How should it read? Optional: leave empty to let it decide." />
              )}
            </div>
          ))}
        </div>
      )}

      {suggest.length > 0 && (
        <div className="stack">
          <h4>Suggestions ({suggest.length})</h4>
          <p className="small muted">Optional. Tick the ones you want made; the rest are ignored.</p>
          {suggest.map((s, i) => (
            <label key={i} className="check decide-suggestion">
              <input type="checkbox" checked={ticked[i]} onChange={(e) => set(setTicked, i, e.target.checked)} />
              <span>{s.text} <span className="muted">({s.who})</span></span>
            </label>
          ))}
        </div>
      )}

      {confirmed.length > 0 && (
        <details>
          <summary className="small">What the accuracy check confirmed ({confirmed.length})</summary>
          <ul className="bullets small">{confirmed.map((c, i) => <li key={i}>{c.text}</li>)}</ul>
        </details>
      )}

      <ErrorNote>{error}</ErrorNote>
      {letterUnsaved && changes > 0 && <Note tone="warn">Save your letter first, so your edits are kept.</Note>}
      {changes > 0 ? (
        <div className="row">
          <button className="primary" disabled={working || busy || letterUnsaved} onClick={submit}>
            Make {changes} change{changes === 1 ? '' : 's'}
          </button>
          <span className="small muted">One rewrite of this CV and letter, about a minute. Nothing else changes.</span>
        </div>
      ) : needsLook ? (
        <div className="row">
          <button className="primary" disabled={working || busy} onClick={submit}>Mark as reviewed</button>
          <span className="small muted">Nothing to change. It moves to ready, with no rewrite.</span>
        </div>
      ) : null}
    </div>
  )
}
