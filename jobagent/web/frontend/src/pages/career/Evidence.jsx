import { useState } from 'react'
import { del, patch, post } from '../../api.js'
import { plural } from '../../format.js'
import { Empty, ErrorNote, Field, Note, Section } from '../../ui.jsx'

// What the user has said about themselves outside the record: in the box below, or while
// arguing with a reviewer about one ad. Remarks about one ad are split from facts about
// their background on entry and shown apart, because the first reach only that job and
// the second reach every job.
export default function Evidence({ evidence, onChange }) {
  const [fact, setFact] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [error, setError] = useState('')

  async function addFact() {
    const text = fact.trim()
    if (!text) return
    setBusy(true); setError(''); setMsg('')
    try {
      const res = await post('/api/evidence', { text })
      setFact('')
      const n = res.claims?.length || 0
      setMsg(`Saved ${plural(n, 'fact')}. ${n === 1 ? 'It counts' : 'They count'} for every job from now on, and a suggested addition to your record will appear at the top of this page.`)
      onChange()
    } catch (e) { setError(`That wasn't saved: ${e.message}`) }
    finally { setBusy(false) }
  }

  const act = (fn, what) => async () => {
    setError('')
    try { await fn(); onChange() } catch (e) { setError(`${what}: ${e.message}`) }
  }
  const remove = (id) => act(() => del(`/api/evidence/${id}`), "It couldn't be removed")
  const rescope = (id, scope) => act(() => patch(`/api/evidence/${id}`, { scope }), "It couldn't be moved")

  const career = evidence.filter((e) => e.scope === 'career' || !e.scope)
  const jobScoped = evidence.filter((e) => e.scope === 'job')
  const archived = evidence.filter((e) => e.scope === 'archived')

  return (
    <Section id="told-us" title="Things you've told us"
             intro="Facts you added here or while answering a reviewer. They are used when scoring and writing for every job, even before they are in your record.">
      <div className="stack" style={{ maxWidth: 760, marginBottom: 'var(--s5)' }}>
        <Field label="Add a fact about yourself">
          <textarea rows={3} value={fact} onChange={(e) => setFact(e.target.value)}
                    placeholder="For example: in my last role I ran the hiring for a team of five and onboarded all of them." />
        </Field>
        <div><button className="primary" disabled={busy || !fact.trim()} onClick={addFact}>Save this fact</button></div>
        {msg && <Note tone="ok">{msg}</Note>}
        <ErrorNote>{error}</ErrorNote>
      </div>

      <List title="About your background" items={career}
            empty="Nothing yet. Add a fact above, or answer a reviewer on a CV under Pending."
            actions={(e) => (
              <>
                {/* Narrowing means "only for that application", so it is only offered for
                    a fact that came in against one. */}
                {e.application_id && <button onClick={rescope(e.id, 'job')}>Only about one job</button>}
                <button className="danger" onClick={remove(e.id)}>Remove</button>
              </>
            )} />

      <List title="About one job"
            intro="Things said about a specific ad, like 'their site says this one is remote'. Used only for that job, so they can't skew any other score."
            items={jobScoped} empty="Nothing yet."
            sub={(e) => [e.job_title, e.job_company].filter(Boolean).join(' at ')}
            actions={(e) => (
              <>
                <button onClick={rescope(e.id, 'career')}>It's about my background</button>
                <button className="danger" onClick={remove(e.id)}>Remove</button>
              </>
            )} />

      {archived.length > 0 && (
        <List title="From applications you deleted"
              intro="Notes about ads that are gone. Nothing reads them. Keep anything that is really about your background, and remove the rest."
              items={archived}
              actions={(e) => (
                <>
                  <button onClick={rescope(e.id, 'career')}>It's about my background</button>
                  <button className="danger" onClick={remove(e.id)}>Remove</button>
                </>
              )} />
      )}
    </Section>
  )
}

function List({ title, intro, items, empty, actions, sub }) {
  return (
    <div className="stack" style={{ marginBottom: 'var(--s5)' }}>
      <h3>{title} <span className="muted num" style={{ fontFamily: 'var(--body)', fontWeight: 400, fontSize: 14 }}>{items.length || ''}</span></h3>
      {intro && <p className="small muted" style={{ maxWidth: '70ch' }}>{intro}</p>}
      {items.length === 0 ? (empty && <Empty>{empty}</Empty>) : (
        <ul className="plain evidence-list">
          {items.map((e) => (
            <li key={e.id}>
              <div style={{ minWidth: 0 }}>
                <div>{e.text}</div>
                {sub && sub(e) && <div className="small muted">{sub(e)}</div>}
              </div>
              <div className="row" style={{ flexShrink: 0 }}>{actions(e)}</div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
