import { useEffect, useState } from 'react'
import { get, post, put } from '../api.js'
import Markdown from '../Markdown.jsx'
import { ErrorNote, Field, Note, PageHead, Panel, Section, Segmented } from '../ui.jsx'
import Proposal from './career/Proposal.jsx'
import Evidence from './career/Evidence.jsx'
import BankPanel from './career/BankPanel.jsx'
import { refreshBank } from '../level.js'
import './career/Career.css'

// The career record is the source of everything: every CV, letter and fit score is
// built from it. The screen makes a change easy to make and impossible to make blindly:
// nothing described in words is saved until the resulting text has been shown.
export default function Career() {
  const [text, setText] = useState('')
  const [saved, setSaved] = useState('')
  const [loaded, setLoaded] = useState(false)
  const [view, setView] = useState('edit')
  const [prompt, setPrompt] = useState('')
  const [proposed, setProposed] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [note, setNote] = useState(null)
  const [pending, setPending] = useState([])
  const [proposal, setProposal] = useState(null)
  const [evidence, setEvidence] = useState([])

  const loadRecord = () => get('/api/career').then(
    (r) => { setText(r.text); setSaved(r.text); setLoaded(true) },
    (e) => setError(`Your career record couldn't load: ${e.message}`),
  )
  const loadSide = () => Promise.all([get('/api/career/pending'), get('/api/evidence')]).then(
    ([p, ev]) => { setPending(p.claims); setProposal(p.proposal); setEvidence(ev) },
    (e) => setError(`Part of this page couldn't load: ${e.message}`),
  )
  useEffect(() => { loadRecord(); loadSide() }, [])

  // The suggestion is written in the background after a fact is given; check back until
  // it is there rather than asking the user to reload.
  const waiting = pending.length > 0 && !proposal
  useEffect(() => {
    if (!waiting) return
    const id = setInterval(loadSide, 4000)
    return () => clearInterval(id)
  }, [waiting])

  const dirty = text !== saved

  async function save(next) {
    setBusy('save'); setError(''); setNote(null)
    try {
      await put('/api/career', { text: next, based_on: saved })
      setText(next); setSaved(next); setProposed(null); setPrompt('')
      setNote({ tone: 'ok', text: 'Saved. Every CV and letter from now on is written from this.' })
      loadSide(); refreshBank()
    } catch (e) { setError(`Your record wasn't saved: ${e.message}. Your edits are still here.`) }
    finally { setBusy('') }
  }

  async function decide(verdict) {
    setError(''); setNote(null)
    try {
      await post(`/api/career/proposal/${verdict}`)
      setNote(verdict === 'accept'
        ? { tone: 'ok', text: "Added to your record. You won't be asked about these again." }
        : { tone: 'info', text: 'Left out of your record. Those facts still count for every job.' })
      if (verdict === 'accept') { loadRecord(); refreshBank() }
      loadSide()
    } catch (e) { setError(`That didn't work: ${e.message}`) }
  }

  async function retry() {
    setError('')
    try { await post('/api/career/proposal/retry'); setProposal(null); setTimeout(loadSide, 4000) }
    catch (e) { setError(`The suggestion couldn't be written again: ${e.message}`) }
  }

  async function draft() {
    if (!prompt.trim()) return
    setBusy('propose'); setError(''); setNote(null)
    try {
      const r = await post('/api/career/add', { text: prompt.trim() })
      setProposed(r.proposed)
    } catch (e) { setError(`That couldn't be worked in: ${e.message}`) }
    finally { setBusy('') }
  }

  const delta = proposed != null ? proposed.length - saved.length : 0

  return (
    <>
      <PageHead title="My career">
        Your career record is everything jobagent knows about you, and the only thing it is
        allowed to say about you. Anything not in here counts as made up, and the accuracy
        check will refuse it.
      </PageHead>

      <ErrorNote>{error}</ErrorNote>

      <Proposal pending={pending} proposal={proposal} onDecide={decide} onRetry={retry} />

      <Section title="Describe a change"
               intro="Say it in your own words and it is written into the right place. You see the result before anything is saved.">
        <div className="stack" style={{ maxWidth: 760 }}>
          <Field label="What should your record say?">
            <textarea rows={3} value={prompt} onChange={(e) => setPrompt(e.target.value)}
                      placeholder="For example: in my second job I also looked after the supplier contracts, worth about 2 million a year." />
          </Field>
          <div className="row">
            <button className="primary" disabled={busy === 'propose' || !prompt.trim()} onClick={draft}>
              Show me the change
            </button>
          </div>
        </div>
        {proposed != null && (
          <div className="stack" style={{ marginTop: 'var(--s4)' }}>
            <div className="row">
              <h3>Your record with the change</h3>
              <span className="small muted num">{delta >= 0 ? `${delta} characters added` : `${-delta} characters removed`}</span>
            </div>
            <textarea className="record" rows={16} value={proposed} onChange={(e) => setProposed(e.target.value)}
                      aria-label="Your record with the change" />
            <div className="row">
              <button className="primary" disabled={busy === 'save'} onClick={() => save(proposed)}>Save this version</button>
              <button disabled={busy === 'save'} onClick={() => setProposed(null)}>Discard it</button>
            </div>
          </div>
        )}
      </Section>

      <Section title="Your career record"
               actions={
                 <>
                   {dirty && <span className="small warn">Unsaved changes</span>}
                   <Segmented label="Show" value={view} onChange={setView}
                              options={[{ value: 'edit', label: 'Edit' }, { value: 'preview', label: 'Preview' }]} />
                 </>
               }>
        {note && <div style={{ marginBottom: 'var(--s3)' }}><Note tone={note.tone}>{note.text}</Note></div>}
        {!loaded && !error && <p className="muted">Loading…</p>}
        {loaded && !saved && !dirty && (
          <div style={{ marginBottom: 'var(--s3)' }}>
            <Note tone="warn">Your record is empty. <a href="#/welcome">Start from your CV</a>, or write it here.</Note>
          </div>
        )}
        {loaded && (view === 'edit' ? (
          <textarea className="record" rows={26} value={text} onChange={(e) => setText(e.target.value)}
                    spellCheck={false} aria-label="Career record, in Markdown" />
        ) : (
          <Panel><Markdown text={text} /></Panel>
        ))}
        <div className="row" style={{ marginTop: 'var(--s3)' }}>
          <button className="primary" disabled={!dirty || busy === 'save'} onClick={() => save(text)}>
            Save my record
          </button>
          <button disabled={!dirty || busy === 'save'} onClick={() => setText(saved)}>Undo my edits</button>
        </div>
      </Section>

      <BankPanel />

      <Evidence evidence={evidence} onChange={loadSide} />
    </>
  )
}
