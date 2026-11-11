import { useEffect, useState } from 'react'
import { post } from './api.js'
import { ErrorNote, Note, Section } from './ui.jsx'

// Complaints the reviewers made on more than one CV, each with the jobs it came from and
// one short fix to approve as it is, edit, or dismiss.

const KIND = {
  rule: { label: 'New writing rule', hint: 'Added to the rules every future CV is written with.', cta: 'Add the rule' },
  record: { label: 'Add to your career record', hint: 'Goes to My career as a change for you to accept.', cta: 'Add to my record' },
  none: { label: 'No wording fix', hint: 'This is a real gap in experience; better wording would only overclaim.' },
}

export default function Patterns({ patterns, onChange }) {
  if (!patterns.length) return null
  return (
    <Section title="What reviewers keep flagging"
             intro="Complaints that came up on more than one CV, with a fix for each. Approve it, edit it first, or dismiss it.">
      <ul className="plain patterns stack-lg">
        {patterns.map((p) => <Pattern key={p.key} p={p} onChange={onChange} />)}
      </ul>
    </Section>
  )
}

function Pattern({ p, onChange }) {
  const [proposal, setProposal] = useState(p.proposal)
  const [fix, setFix] = useState(p.proposal?.fix || '')
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState('')

  useEffect(() => {
    if (proposal) return
    let gone = false
    post('/api/insights/propose', { key: p.key })
      .then((r) => { if (!gone) { setProposal(r); setFix(r.fix || '') } })
      .catch((e) => !gone && setError(e.message))
    return () => { gone = true }
  }, [p.key])

  async function act(path, body) {
    setWorking(true); setError('')
    try {
      const r = await post(`/api/insights/${path}`, { key: p.key, ...body })
      setDone(path === 'dismiss' ? 'Dismissed.'
        : r.kind === 'rule' ? 'Added to your writing rules. Every CV from now on follows it.'
          : 'Sent to My career. Accept the change there and every CV after uses it.')
      setTimeout(onChange, 2500)
    } catch (e) { setError(e.message) }
    finally { setWorking(false) }
  }

  const kind = proposal && KIND[proposal.kind]
  return (
    <li className="stack">
      <div className="row" style={{ alignItems: 'baseline' }}>
        <span className="num pattern-count">{p.count}</span>
        <strong>{p.label}</strong>
      </div>
      <p className="small muted">
        On: {p.jobs.map((j, i) => (
          <span key={j.id}>{i > 0 && ', '}<a href={`#/review/${j.id}`}>{j.title || 'Untitled'}{j.company && ` (${j.company})`}</a></span>
        ))}
      </p>

      {done ? <Note tone="ok">{done}</Note> : !proposal ? (
        !error && <p className="small muted">Working out a fix…</p>
      ) : (
        <div className="decide-item stack">
          <span className="small muted">{kind.label}. {kind.hint}</span>
          {proposal.kind === 'none' ? (
            <p>{proposal.fix}</p>
          ) : (
            <textarea rows={2} value={fix} onChange={(e) => setFix(e.target.value)}
                      aria-label={`Fix for: ${p.label}`} />
          )}
          {proposal.why && <span className="small muted">{proposal.why}</span>}
          <div className="row">
            {proposal.kind !== 'none' && (
              <button className="primary" disabled={working || !fix.trim()}
                      onClick={() => act('apply', { kind: proposal.kind, fix: fix.trim() })}>
                {fix.trim() !== (proposal.fix || '') ? 'Use my version' : kind.cta}
              </button>
            )}
            <button disabled={working} onClick={() => act('dismiss')}>Dismiss</button>
          </div>
        </div>
      )}
      <ErrorNote>{error}</ErrorNote>

      <details>
        <summary className="small">What the reviewers said</summary>
        <ul className="plain stack small">
          {p.jobs.map((j) => (
            <li key={j.id}>
              <strong>{j.title}{j.company && `, ${j.company}`}</strong>
              <ul className="bullets">{j.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
            </li>
          ))}
        </ul>
      </details>
    </li>
  )
}
