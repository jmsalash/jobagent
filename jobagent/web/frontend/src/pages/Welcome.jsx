import { useCallback, useEffect, useRef, useState } from 'react'
import { get, post } from '../api.js'
import { refreshSetup, useSetup } from '../setup.js'
import Markdown from '../Markdown.jsx'
import { Check, ErrorNote, Field, Note, Panel } from '../ui.jsx'
import './Welcome.css'

const ACCEPT = '.pdf,.docx,.txt,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain'
const OK_EXT = /\.(pdf|docx|txt)$/i
const POLL_MS = 3000

function readAsBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(String(r.result).replace(/^data:[^,]*,/, ''))
    r.onerror = () => reject(r.error || new Error('The file could not be read.'))
    r.readAsDataURL(file)
  })
}

// First run: the user's CV becomes their career record, one step at a time.
// upload -> working (server drafts the record) -> review (edit and save) -> done.
export default function Welcome() {
  const setup = useSetup()
  const [step, setStep] = useState('loading')
  const [draft, setDraft] = useState('')
  const [failure, setFailure] = useState('')

  const apply = useCallback((s) => {
    if (s.state === 'working') setStep('working')
    else if (s.state === 'ready') { setDraft(s.draft || ''); setStep('review') }
    else if (s.state === 'failed') { setFailure(s.error || 'Something went wrong while reading your CV.'); setStep('failed') }
    else setStep('upload')
  }, [])

  // Pick up where the user left off: a draft may already be in progress or waiting.
  useEffect(() => {
    let live = true
    get('/api/onboarding')
      .then((s) => { if (live) apply(s) })
      .catch(() => { if (live) setStep('upload') })
    return () => { live = false }
  }, [apply])

  const hasRecord = setup.data?.career

  return (
    <div className="welcome">
      <Steps step={step} />
      {step === 'loading' && <p className="muted">Loading…</p>}
      {step === 'upload' && <Upload hasRecord={hasRecord} onStarted={() => setStep('working')} />}
      {step === 'working' && <Working onDone={apply} />}
      {step === 'failed' && <Failed error={failure} onRetry={() => setStep('upload')} />}
      {step === 'review' && (
        <Review draft={draft} setDraft={setDraft} hasRecord={hasRecord}
                onSaved={() => { refreshSetup(); setStep('done') }}
                onDiscarded={() => { setDraft(''); setStep('upload') }} />
      )}
      {step === 'done' && <Done />}
    </div>
  )
}

const STEP_NAMES = [['upload', 'Your CV'], ['working', 'Reading it'], ['review', 'Check it'], ['done', 'Next steps']]

function Steps({ step }) {
  const at = step === 'failed' ? 1 : Math.max(0, STEP_NAMES.findIndex(([k]) => k === step))
  if (step === 'loading') return null
  return (
    <ol className="welcome-steps" aria-label="Setup steps">
      {STEP_NAMES.map(([key, label], i) => (
        <li key={key} className={i < at ? 'done' : i === at ? 'here' : ''}
            aria-current={i === at ? 'step' : undefined}>
          <span className="dot" aria-hidden="true" />{label}
        </li>
      ))}
    </ol>
  )
}

function Upload({ hasRecord, onStarted }) {
  const [file, setFile] = useState(null)
  const [notes, setNotes] = useState('')
  const [drag, setDrag] = useState(false)
  const [error, setError] = useState('')
  const [sending, setSending] = useState(false)
  const [useDesign, setUseDesign] = useState(false)
  const input = useRef(null)
  const isWord = !!file && /\.docx$/i.test(file.name)

  function choose(f) {
    setError('')
    if (!f) return
    if (!OK_EXT.test(f.name)) {
      setError(`${f.name} isn't a PDF, Word (.docx) or text file. Save your CV in one of those formats and try again.`)
      return
    }
    setFile(f)
  }

  async function submit(e) {
    e.preventDefault()
    if (!file) { setError('Choose your CV file first.'); return }
    setSending(true); setError('')
    try {
      const content_base64 = await readAsBase64(file)
      if (isWord && useDesign) {
        try { await post('/api/cv-template', { filename: file.name, content_base64 }) }
        catch (err) {
          setError(`${err.message.replace(/^HTTP \d+: /, '')} Or untick "Use this file's design" to use the standard design; you can change it later in Settings.`)
          return
        }
      }
      await post('/api/onboarding/cv', { filename: file.name, content_base64, notes: notes.trim() })
      onStarted()
    } catch (err) {
      setError(`Your CV couldn't be sent: ${err.message}. Check the app is still running, then try again.`)
    } finally { setSending(false) }
  }

  return (
    <form onSubmit={submit} className="stack-lg">
      <div>
        <h1>Start with your CV</h1>
        <p className="lede">
          Upload the CV you use today. jobagent turns it into your career record: one long,
          plain document of everything you have done. Every CV and letter it writes later is
          built from that record and nothing else, so the more it holds, the better they get.
        </p>
      </div>

      {hasRecord && (
        <Note tone="warn">
          You already have a career record. Saving a new one at the end of this replaces it.
        </Note>
      )}

      <div
        className={`drop ${drag ? 'over' : ''} ${file ? 'has' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); choose(e.dataTransfer.files?.[0]) }}
      >
        <input ref={input} id="cv-file" type="file" accept={ACCEPT} className="visually-hidden"
               onChange={(e) => choose(e.target.files?.[0])} />
        {file ? (
          <div className="stack" style={{ justifyItems: 'center' }}>
            <strong className="file-name">{file.name}</strong>
            <span className="muted small">{Math.max(1, Math.round(file.size / 1024))} KB</span>
            <button type="button" onClick={() => input.current?.click()}>Choose a different file</button>
          </div>
        ) : (
          <div className="stack" style={{ justifyItems: 'center' }}>
            <span>Drop your CV here</span>
            <span className="muted small">PDF, Word (.docx) or plain text</span>
            <button type="button" onClick={() => input.current?.click()}>Choose a file</button>
          </div>
        )}
      </div>

      {isWord && (
        <div className="stack">
          <Check checked={useDesign} onChange={(e) => setUseDesign(e.target.checked)}>
            <span><strong>Use this file's design for my CVs.</strong> Your fonts, colours and header are kept in
              every CV jobagent writes. Off: they use jobagent's standard design.</span>
          </Check>
          {useDesign && (
            <p className="small muted" style={{ paddingLeft: 'var(--s5)' }}>
              The file needs the headings PROFESSIONAL SUMMARY, CORE SKILLS, PROFESSIONAL EXPERIENCE and EDUCATION,
              each on its own line; each role on one line as title, employer, a tab, then the dates; and bullets
              that start with •. If it doesn't, you'll be told what to change.
            </p>
          )}
        </div>
      )}

      <Field label="Anything your CV leaves out"
             hint="Write as much as you like. Projects, numbers, tools, dates, side work, things you cut to fit two pages. It all goes into your record, and nothing is invented from it.">
        <textarea rows={8} value={notes} onChange={(e) => setNotes(e.target.value)}
                  placeholder={'For example: led the move to a new data platform in 2021, team of 6, cut report time from 2 days to 2 hours. Also built an internal tool in Python used by 40 people. Volunteer mentor since 2019.'} />
      </Field>

      <ErrorNote>{error}</ErrorNote>

      <div className="row">
        <button className="primary" type="submit" disabled={sending || !file}>
          Read my CV
        </button>
        {!file && <span className="small muted">Choose a file to continue.</span>}
      </div>
    </form>
  )
}

function Working({ onDone }) {
  const [seconds, setSeconds] = useState(0)
  const [trouble, setTrouble] = useState('')

  useEffect(() => {
    let live = true
    let failures = 0
    let t
    async function poll() {
      try {
        const s = await get('/api/onboarding')
        if (!live) return
        failures = 0; setTrouble('')
        if (s.state !== 'working') { onDone(s); return }
      } catch (e) {
        failures += 1
        if (failures >= 3) setTrouble(`Can't reach the app right now (${e.message}). Still trying.`)
      }
      if (live) t = setTimeout(poll, POLL_MS)
    }
    t = setTimeout(poll, POLL_MS)
    const clock = setInterval(() => setSeconds((n) => n + 1), 1000)
    return () => { live = false; clearTimeout(t); clearInterval(clock) }
  }, [onDone])

  const line = seconds < 40
    ? 'Reading your CV and pulling out each role, project and skill.'
    : seconds < 100
      ? 'Writing your career record. This is the slow part.'
      : 'Nearly there. Longer CVs take a little more time.'

  return (
    <div className="stack-lg" aria-live="polite">
      <div>
        <h1>Reading your CV</h1>
        <p className="lede">This usually takes one to three minutes. You can leave this page open, or come back to it later: the draft will be waiting.</p>
      </div>
      <Panel>
        <div className="stack">
          <span>{line}</span>
          <div className="working-bar" role="progressbar" aria-label="Reading your CV"><i /></div>
          <span className="small muted num">{Math.floor(seconds / 60)}m {String(seconds % 60).padStart(2, '0')}s</span>
        </div>
      </Panel>
      {trouble && <Note tone="warn">{trouble}</Note>}
    </div>
  )
}

function Failed({ error, onRetry }) {
  const [busy, setBusy] = useState(false)
  async function retry() {
    setBusy(true)
    try { await post('/api/onboarding/discard') } catch { /* nothing to discard is fine */ }
    setBusy(false)
    onRetry()
  }
  return (
    <div className="stack-lg">
      <div>
        <h1>Your CV couldn't be read</h1>
        <p className="lede">Nothing was saved. You can try again with the same file or another format.</p>
      </div>
      <ErrorNote>{error}</ErrorNote>
      <p className="muted">
        If it keeps failing, try saving your CV as a Word (.docx) or plain text file. Scanned
        PDFs (pictures of pages) often can't be read.
      </p>
      <div className="row"><button className="primary" disabled={busy} onClick={retry}>Try again</button></div>
    </div>
  )
}

function Review({ draft, setDraft, hasRecord, onSaved, onDiscarded }) {
  const [view, setView] = useState('both')
  const [error, setError] = useState('')
  const [confirmStartOver, setConfirmStartOver] = useState(false)

  async function save() {
    setError('')
    try { await post('/api/onboarding/accept', { text: draft }); onSaved() }
    catch (e) { setError(`Your career record wasn't saved: ${e.message}. Your edits are still here; try again.`) }
  }
  async function startOver() {
    setError('')
    try { await post('/api/onboarding/discard'); onDiscarded() }
    catch (e) { setError(`Couldn't start over: ${e.message}`) }
  }

  return (
    <div className="stack-lg">
      <div>
        <h1>Check your career record</h1>
        <p className="lede">
          This is the draft built from your CV. Fix anything that is wrong and add anything
          missing: dates, numbers, tools, results. You can keep editing it later under My career.
        </p>
      </div>

      <div className="row">
        <div className="segmented" role="group" aria-label="Show">
          {[['both', 'Edit and preview'], ['edit', 'Edit'], ['preview', 'Preview']].map(([k, l]) => (
            <button key={k} type="button" aria-pressed={view === k} onClick={() => setView(k)}
                    className={k === 'both' ? 'wide-only' : ''}>{l}</button>
          ))}
        </div>
        <span className="small muted num">{draft.length.toLocaleString()} characters</span>
      </div>

      <div className={`review-grid view-${view}`}>
        <label className="edit-pane">
          <span className="visually-hidden">Career record, in Markdown</span>
          <textarea className="record" rows={28} value={draft} spellCheck
                    onChange={(e) => setDraft(e.target.value)} />
        </label>
        <div className="preview-pane panel" aria-label="Preview">
          <Markdown text={draft} />
        </div>
      </div>

      <ErrorNote>{error}</ErrorNote>

      <div className="row">
        <button className="primary" disabled={!draft.trim()} onClick={save}>Save my career record</button>
        {confirmStartOver ? (
          <>
            <span className="small">Throw this draft away and upload again?</span>
            <button className="danger" onClick={startOver}>Yes, start over</button>
            <button onClick={() => setConfirmStartOver(false)}>Keep the draft</button>
          </>
        ) : (
          <button onClick={() => setConfirmStartOver(true)}>Start over</button>
        )}
      </div>
      {hasRecord && <p className="small muted">Saving replaces the career record you already have.</p>}
    </div>
  )
}

function Done() {
  return (
    <div className="stack-lg">
      <div>
        <h1>Your career record is saved</h1>
        <p className="lede">Now pick how you want to find work. You can do both.</p>
      </div>
      <div className="next-steps">
        <a className="next" href="#/searches/new">
          <strong>Set up a job search</strong>
          <span>Tell it which roles and countries to look in. It checks job sites on a schedule and scores every ad against your record.</span>
        </a>
        <a className="next" href="#/new">
          <strong>Start an application</strong>
          <span>Already found a job you like? Paste the link or the ad text. You get a fit score, then a CV and cover letter written for it.</span>
        </a>
      </div>
      <p><a href="#/home">Go to Home</a></p>
    </div>
  )
}
