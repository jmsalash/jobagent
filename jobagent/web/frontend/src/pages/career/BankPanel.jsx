import { useEffect, useState } from 'react'
import { post } from '../../api.js'
import { refreshBank, useBank } from '../../level.js'
import { plural, when } from '../../format.js'
import { ErrorNote, Note, Section } from '../../ui.jsx'

const POLL_MS = 4000

function statusLine(data) {
  switch (data?.state) {
    case 'ready': return { tone: 'ok', text: data.built ? `Ready, built ${when(data.built)}.` : 'Ready.' }
    case 'stale': return { tone: 'warn', text: 'Out of date: your career record changed since it was built.' }
    case 'building': return { tone: 'info', text: 'Building, this takes a few minutes. You can leave this page.' }
    case 'failed': return { tone: 'bad', text: `The last build didn't finish${data.error ? `: ${data.error}` : '.'} Try building it again.` }
    default: return { tone: 'info', text: 'Not built yet.' }
  }
}

// The phrase bank: approved wording written once from the career record, which Quick
// and Balanced CVs are assembled from. Read-only here; rebuilding refreshes it.
export default function BankPanel() {
  const bank = useBank()
  const [error, setError] = useState('')
  const data = bank.data
  const building = data?.state === 'building'

  useEffect(() => {
    if (!building) return
    const id = setInterval(refreshBank, POLL_MS)
    return () => clearInterval(id)
  }, [building])

  async function build() {
    setError('')
    try { await post('/api/bank/build'); refreshBank() }
    catch (e) { setError(`The build couldn't start: ${e.message}`) }
  }

  if (bank.status === 'unavailable') return null
  const status = statusLine(data)
  const counts = data?.counts || {}
  const hasBank = Boolean(data?.bank)

  return (
    <Section id="bank" title="Phrase bank"
             intro="Approved wording written once from your career record. Quick and Balanced CVs are assembled from it, so every line can be traced back to something you did."
             actions={data && !building && (
               <button className={data.state === 'ready' ? '' : 'primary'} onClick={build}>
                 {data.state === 'missing' ? 'Build phrase bank' : 'Rebuild phrase bank'}
               </button>
             )}>
      {bank.status === 'loading' && <p className="muted">Loading…</p>}
      {data && (
        <div className="stack">
          <Note tone={status.tone}>{status.text}</Note>
          <ErrorNote>{error}</ErrorNote>
          {(data.state === 'ready' || data.state === 'stale') && (
            <p className="small muted">
              {[plural(counts.headlines ?? 0, 'headline'), plural(counts.summaries ?? 0, 'summary', 'summaries'),
                plural(counts.skills ?? 0, 'skills line'), plural(counts.bullets ?? 0, 'bullet')].join(', ')}.
            </p>
          )}
          {hasBank && (
            <details>
              <summary>See your phrase bank</summary>
              <BankView bank={data.bank} />
            </details>
          )}
        </div>
      )}
    </Section>
  )
}

function Angle({ children }) {
  return children ? <div className="small muted">{children}</div> : null
}

function BankView({ bank }) {
  const headlines = bank.headlines || []
  const summaries = bank.summaries || []
  const skills = bank.skills || []
  const roles = bank.roles || []
  return (
    <div className="bank stack-lg">
      {headlines.length > 0 && (
        <div className="stack">
          <h3>Headlines</h3>
          <ul className="plain bank-list">
            {headlines.map((h) => <li key={h.id}><div>{h.text}</div><Angle>{h.angle}</Angle></li>)}
          </ul>
        </div>
      )}
      {summaries.length > 0 && (
        <div className="stack">
          <h3>Summaries</h3>
          <ul className="plain bank-list">
            {summaries.map((s) => (
              <li key={s.id}>
                {(s.paragraphs || []).map((p, i) => <p key={i} style={{ margin: '0 0 var(--s2)' }}>{p}</p>)}
                <Angle>{s.angle}</Angle>
              </li>
            ))}
          </ul>
        </div>
      )}
      {skills.length > 0 && (
        <div className="stack">
          <h3>Skills</h3>
          <ul className="plain bank-list">
            {skills.map((s) => (
              <li key={s.id}><span className="muted">{s.label}: </span>{s.text}</li>
            ))}
          </ul>
        </div>
      )}
      {roles.length > 0 && (
        <div className="stack">
          <h3>Roles</h3>
          {roles.map((r, i) => (
            <details key={`${r.company}-${r.title}-${i}`} className="bank-role">
              <summary>
                {[r.title, r.company].filter(Boolean).join(' at ')}
                {r.dates && <span className="muted"> ({r.dates})</span>}
                <span className="muted"> {plural((r.bullets || []).length, 'bullet')}</span>
              </summary>
              <div className="stack">
                {(r.scopes || []).length > 0 && (
                  <div className="stack" style={{ gap: 'var(--s1)' }}>
                    <span className="small muted">Scope lines</span>
                    <ul className="bullets small">{r.scopes.map((s) => <li key={s.id}>{s.text}</li>)}</ul>
                  </div>
                )}
                <ul className="plain bank-list">
                  {(r.bullets || []).map((b) => (
                    <li key={b.id}>
                      <div>{b.text}</div>
                      {(b.tags || []).length > 0 && <div className="small muted">{b.tags.join(', ')}</div>}
                    </li>
                  ))}
                </ul>
              </div>
            </details>
          ))}
        </div>
      )}
    </div>
  )
}
