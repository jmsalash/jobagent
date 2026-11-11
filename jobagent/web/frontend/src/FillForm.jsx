import { useEffect, useRef, useState } from 'react'
import { get, patch, post } from './api.js'
import { ErrorNote, Note } from './ui.jsx'

// Fill in the employer's application form in a browser window jobagent opens. The agent
// stops before sending; signing in and the questions that are theirs stay with them.

const RUNNING = 'running'

export default function FillForm({ row }) {
  const [s, setS] = useState(null)
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [working, setWorking] = useState(false)
  const [link, setLink] = useState('')
  const [savedUrl, setSavedUrl] = useState('')
  const applyUrl = row.apply_url || savedUrl
  const timer = useRef(null)

  async function load() {
    try { setS(await get(`/api/applications/${row.id}/fill`)) } catch { /* shown on next action */ }
  }

  useEffect(() => { load(); return () => clearTimeout(timer.current) }, [row.id])
  useEffect(() => {
    clearTimeout(timer.current)
    // Live while it works, and while it waits for them: either can change any moment.
    // Always kept current: a run can start or change from elsewhere (another tab, a
    // restart), and a panel that stopped checking shows the wrong buttons.
    if (s) timer.current = setTimeout(load, s.state === RUNNING ? 1500 : 5000)
  }, [s])

  async function act(path, body) {
    setWorking(true); setError('')
    try { const r = await post(`/api/applications/${row.id}/fill${path}`, body); if (r?.state) setS(r); await load() }
    catch (e) { setError(e.message) }
    finally { setWorking(false) }
  }

  if (!s) return null
  if (!s.available) {
    return (
      <div className="stack">
        <h3>Fill in the application form</h3>
        <p className="small muted">
          jobagent can fill in the employer's form for you in a browser window. It needs the
          browser add-on: run <code>pip install -e '.[browser]'</code> and restart.
        </p>
      </div>
    )
  }

  const running = s.state === RUNNING
  const canStart = applyUrl && !running
  const fresh = !s.open
  // A filled form waiting in the window: the one moment "send it now" makes sense.
  const readyToSend = s.open && s.state === 'done'
  const go = (mode) => act('', { note: note.trim() || null, mode })

  return (
    <div className="stack">
      <h3>Fill in the application form</h3>
      {s.state === 'idle' && (
        <p className="small muted">
          Opens the ad in jobagent's browser window and fills in the form from your CV, letter and
          career record. <strong>Fill in the form</strong> stops before Submit so you can check it;
          <strong>Fill in and submit</strong> sends it too. Registering and standard answers are
          set in <a href="#/settings">Settings</a>.
        </p>
      )}
      {!applyUrl && (
        <div className="stack">
          <p className="small muted">It needs the link to the ad or the application page to open.</p>
          <div className="row">
            <input style={{ flex: 1, minWidth: 220 }} value={link} onChange={(e) => setLink(e.target.value)}
                   placeholder="https://" aria-label="Link to the ad" />
            <button disabled={!/^https?:\/\//.test(link.trim())} onClick={async () => {
              try { await patch(`/api/applications/${row.id}`, { apply_url: link.trim() }); setSavedUrl(link.trim()) }
              catch (e) { setError(e.message) }
            }}>Save link</button>
          </div>
        </div>
      )}

      {running && (
        <div className="fill-now" role="status" aria-live="polite">
          <span className="fill-pulse" aria-hidden="true" />
          <span><strong>Now:</strong> {s.now || 'Starting…'}</span>
        </div>
      )}
      {running && <p className="small muted">Watch the browser window: the bar at its bottom left says the same. Don't type in it while this runs.</p>}
      {s.state === 'needs_you' && <Note tone="warn">It needs you: {s.message} Do it in the browser window, then press Carry on.</Note>}
      {s.state === 'needs_you' && s.need === 'easy_apply' && <EasyApplyKit row={row} />}
      {s.state === 'submitted' && <Note tone="ok">Sent. {s.summary} It is filed under Applications as sent.</Note>}
      {s.state === 'done' && (
        <Note tone="ok">
          {s.summary || 'Done.'} Check the pages in the window, then press Submit there yourself,
          or <strong>Submit it now</strong> here and jobagent sends it.
        </Note>
      )}
      {(s.state === 'failed' || s.state === 'stopped') && s.message && <Note tone="bad">{s.message}</Note>}
      {s.problems?.length > 0 && (
        <div className="stack">
          <strong className="small bad">Problems so far</strong>
          <ul className="bullets small">{s.problems.map((p, i) => <li key={i}>{p}</li>)}</ul>
        </div>
      )}

      {s.left?.length > 0 && (
        <div className="stack">
          <strong className="small">Left for you</strong>
          <ul className="bullets small">{s.left.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </div>
      )}

      {!running && !s.open && s.state !== 'idle' && <p className="small muted">The browser window is closed.</p>}

      {canStart && (
        <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} aria-label="Note for this form"
                  placeholder="Optional: anything it should know, e.g. my notice period is one month." />
      )}
      <div className="row">
        {canStart && readyToSend && (
          <button className="primary" disabled={working} onClick={() => go('submit')}>Submit it now</button>
        )}
        {canStart && s.open && !readyToSend && (
          <button className="primary" disabled={working} onClick={() => go('fill')}>Carry on</button>
        )}
        {canStart && s.open && !readyToSend && (
          <button disabled={working} onClick={() => go('fill_submit')}>Carry on and submit</button>
        )}
        {canStart && fresh && (
          <button className="primary" disabled={working} onClick={() => go('fill')}>
            {s.state === 'idle' ? 'Fill in the form' : 'Fill it in again'}
          </button>
        )}
        {canStart && fresh && (
          <button disabled={working} onClick={() => go('fill_submit')}>Fill in and submit</button>
        )}
        {running && <button disabled={working} onClick={() => act('/stop')}>Stop</button>}
        {s.open && !running && <button disabled={working} onClick={() => act('/close')}>Close the browser</button>}
      </div>
      <ErrorNote>{error}</ErrorNote>

      {s.log?.length > 0 && (
        <details open={running || s.state === 'needs_you'}>
          <summary className="small">What it did ({s.log.length} steps, newest first)</summary>
          <ul className="plain small fill-log">
            {[...s.log].reverse().map((l, i) => (
              <li key={s.log.length - i} className={/^(Couldn't|Not allowed|Problem)/.test(l) ? 'bad' : /^Thinking:/.test(l) ? 'muted' : ''}>{l}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}

// Easy Apply is theirs to click through: everything it asks for, ready to hand.
function EasyApplyKit({ row }) {
  const [copied, setCopied] = useState(false)
  async function copy() {
    try { await navigator.clipboard.writeText(row.cover_letter || ''); setCopied(true); setTimeout(() => setCopied(false), 1500) }
    catch { /* clipboard blocked */ }
  }
  return (
    <div className="row small">
      <a className="button" href={`/api/packs/${row.id}/cv.pdf`}>CV (PDF)</a>
      {row.cover_letter && <a className="button" href={`/api/packs/${row.id}/letter.pdf`}>Letter (PDF)</a>}
      {row.cover_letter && <button onClick={copy}>{copied ? 'Copied' : 'Copy the letter'}</button>}
      <a href="#/settings">Your standard answers</a>
    </div>
  )
}
