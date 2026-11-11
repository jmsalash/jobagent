import SalaryField from '../SalaryField.jsx'
import LanguagePicker from '../LanguagePicker.jsx'
import ScoreNote from '../ScoreNote.jsx'
import { Fragment, useEffect, useRef, useState } from 'react'
import { stageRank, useSort } from '../sort.jsx'
import { del, get, patch, post } from '../api.js'
import { useHashRoute } from '../router.jsx'
import Progress from '../Progress.jsx'
import FitSummary from '../FitSummary.jsx'
import StageTrack from '../StageTrack.jsx'
import { CvChanges, Downloads } from '../PackParts.jsx'
import FillForm from '../FillForm.jsx'
import ReviewDecisions from '../ReviewDecisions.jsx'
import { EMPLOY_LABEL, REMOTE_LABEL, money, sourceLabel, when } from '../format.js'
import { AdLink, Empty, ErrorNote, ExpandToggle, Field, Loading, Meta, Note, PageHead, Score, Segmented } from '../ui.jsx'
import LevelPicker from '../LevelPicker.jsx'
import { levelLabel, useLevel } from '../level.js'
import './Review.css'

// Sent applications ('applied' and later) live under Applications; listing them here too
// made every job already sent keep reading as work still waiting.
const GROUPS = [
  { key: 'waiting', label: 'Ready for you', statuses: ['queued', 'ready', 'critics_unresolved'] },
  { key: 'working', label: 'Being written', statuses: ['pending', 'generating'] },
  { key: 'failed', label: "Didn't finish", statuses: ['failed', 'cv_failed', 'analysis_failed', 'cancelled'] },
  { key: 'scored', label: 'Scored, no CV yet', statuses: ['scored'] },
]
const EVERY = GROUPS.flatMap((g) => g.statuses)
const APPROVABLE_FROM = new Set(['queued', 'ready', 'critics_unresolved'])
const SENDABLE_FROM = new Set(['queued', 'ready', 'critics_unresolved', 'approved', 'needs_manual'])
const BUSY = new Set(['generating', 'pending'])
const LEVEL_OK = new Set(['low', 'mid', 'high'])

const fetchRows = () => Promise.all(EVERY.map((s) => get(`/api/queue?status=${s}`)))
  .then((lists) => lists.flat().sort((a, b) => b.id - a.id))

const groupOf = (status) => GROUPS.find((g) => g.statuses.includes(status))?.key

export default function Review() {
  const { param } = useHashRoute()
  const focusId = Number(param) || null
  const [group, setGroup] = useState('waiting')
  const [rows, setRows] = useState(null)
  const [error, setError] = useState('')
  const [openId, setOpenId] = useState(focusId)

  const load = () => fetchRows().then(
    (list) => { setRows(list); setError('') },
    (e) => setError(`Your CVs couldn't load: ${e.message}`),
  )
  useEffect(() => { load() }, [])

  // Arriving with #/review/<id>: switch to the list that one is in, and open it.
  const [seenFocus, setSeenFocus] = useState(focusId)
  if (focusId !== seenFocus) { setSeenFocus(focusId); if (focusId) setOpenId(focusId) }
  useEffect(() => {
    if (!focusId) return
    get(`/api/packs/${focusId}`)
      .then((p) => { const g = groupOf(p.status); if (g) setGroup(g) })
      .catch(() => { /* deleted meanwhile: the default list is as good as any */ })
  }, [focusId])

  // Jobs arrive from outside this page too (the + jobagent button on LinkedIn, a search
  // run): refresh when they come back to this tab, and now and then while it is visible.
  useEffect(() => {
    const onBack = () => { if (document.visibilityState === 'visible') load() }
    window.addEventListener('focus', onBack)
    document.addEventListener('visibilitychange', onBack)
    const id = setInterval(onBack, 15000)
    return () => {
      window.removeEventListener('focus', onBack)
      document.removeEventListener('visibilitychange', onBack)
      clearInterval(id)
    }
  }, [])

  const anyBusy = rows?.some((r) => BUSY.has(r.status))
  useEffect(() => {
    if (!anyBusy) return
    const id = setInterval(load, 5000)
    return () => clearInterval(id)
  }, [anyBusy])

  const counts = Object.fromEntries(GROUPS.map((g) => [g.key, (rows || []).filter((r) => g.statuses.includes(r.status)).length]))
  const filtered = (rows || []).filter((r) => GROUPS.find((g) => g.key === group).statuses.includes(r.status))
  const { shown, head: header } = useSort(filtered, SORTERS, { key: 'date', dir: 'desc' }, { text: ['title'] })

  return (
    <>
      <PageHead title="Pending">
        CVs and cover letters written for you. Read them, change the letter if you like,
        then approve, send or reject them.
      </PageHead>

      <div style={{ marginBottom: 'var(--s4)' }}>
        <Segmented label="Show" value={group} onChange={setGroup}
                   options={GROUPS.filter((g) => g.key === 'waiting' || counts[g.key] > 0 || g.key === group)
                     .map((g) => ({ value: g.key, label: g.label, count: rows ? counts[g.key] : null }))} />
      </div>

      <ErrorNote>{error}</ErrorNote>
      {rows === null && !error && <Loading />}
      {rows && shown.length === 0 && (
        <Empty title={group === 'waiting' ? 'Nothing waiting for you.' : 'Nothing here.'}>
          Choose Start application on a job in <a href="#/matches">Matches</a>, or start a{' '}
          <a href="#/new">new application</a> for an ad you found. Its CV and cover letter appear here when written.
        </Empty>
      )}

      {shown.length > 0 && (
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th style={{ width: 40 }}><span className="visually-hidden">Details</span></th>
                {header('title', 'Job')}{header('stage', 'Stage')}{header('score', 'Fit', 'n')}{header('screening', 'Screening', 'n')}{header('date', 'Written')}<th />
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <ReviewRow key={r.id} row={r} open={openId === r.id} focused={r.id === focusId}
                           onToggle={() => setOpenId(openId === r.id ? null : r.id)} onDone={load} />
              ))}
            </tbody>
          </table>
          <ScoreNote />
        </div>
      )}
    </>
  )
}

// Sorted on the page: the list is small, and they choose the order. Rows with no score
// go last whichever way a score column is sorted.
const SORTERS = {
  title: (r) => (r.title || '').toLowerCase(),
  score: (r) => r.fit?.score,
  screening: (r) => r.fit?.screening_score,
  date: (r) => r.updated || r.created || '',
  stage: (r) => stageRank(r.status, { scored: true }),
}

const NEED = {
  verify: 'Verify your account', sign_in: 'Sign in needed', easy_apply: 'Easy Apply: yours to click', other: 'Form needs you',
}

function ReviewRow({ row, open, focused, onToggle, onDone }) {
  const ref = useRef(null)
  useEffect(() => {
    if (focused) ref.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, [focused])
  const busy = BUSY.has(row.status)
  return (
    <Fragment>
      <tr ref={ref} className={[open && 'expanded', focused && 'focus'].filter(Boolean).join(' ')}>
        <td><ExpandToggle open={open} onClick={onToggle} label={row.title || 'this job'} /></td>
        <td className="wide">
          <div className="title">{row.title && row.title !== '(queued)' ? row.title : 'Reading the ad…'}</div>
          <div className="sub">
            {row.company || 'Company not given'}
            {row.form_need && <span className="need-badge">{NEED[row.form_need] || NEED.other}</span>}
          </div>
        </td>
        <td><StageTrack status={row.status} scored={row.fit?.score != null} /></td>
        <td className="n" data-label="Fit"><Score value={row.fit?.score} /></td>
        <td className="n" data-label="Screening"><Score value={row.fit?.screening_score} /></td>
        <td data-label="Written" className="small muted">{busy ? (row.stage || 'Starting') : when(row.updated || row.created)}</td>
        <td className="act">{!open && <button onClick={onToggle}>{busy ? 'Follow' : 'Open'}</button>}</td>
      </tr>
      {open && (
        <tr className="detail"><td colSpan={7}><Detail key={`${row.id}-${row.updated}`} row={row} onDone={onDone} /></td></tr>
      )}
    </Fragment>
  )
}

function Detail({ row, onDone }) {
  const [letter, setLetter] = useState(row.cover_letter || '')
  const [notes, setNotes] = useState(row.notes || '')
  const [reason, setReason] = useState('')
  const [mode, setMode] = useState(null) // 'regen' | 'reject' | 'delete' | null
  const [addingLink, setAddingLink] = useState(false)
  const [link, setLink] = useState('')
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const analysis = row.analysis || {}
  const busy = BUSY.has(row.status)
  const dirty = letter !== (row.cover_letter || '') || notes !== (row.notes || '')

  async function run(fn, what) {
    setWorking(true); setError('')
    try { await fn(); onDone() }
    catch (e) { setError(`${what}: ${e.message}`) }
    finally { setWorking(false) }
  }

  const act = (action, extra = {}) => run(
    () => post(`/api/applications/${row.id}/action`, { action, ...extra }),
    { approve: "It couldn't be approved", reject: "It couldn't be rejected", applied: "It couldn't be marked as sent" }[action],
  )
  const save = () => run(() => {
    const body = { notes }
    if (letter !== (row.cover_letter || '')) body.cover_letter = letter
    return patch(`/api/applications/${row.id}`, body)
  }, "Your changes weren't saved")
  const saveLink = () => run(async () => {
    await patch(`/api/applications/${row.id}`, { apply_url: link.trim() })
    setAddingLink(false); setLink('')
  }, "The link wasn't saved")
  const remove = () => run(() => del(`/api/applications/${row.id}`), "It couldn't be deleted")
  const cancel = () => run(() => post(`/api/applications/${row.id}/cancel`), "It couldn't be stopped")
  // Written again at the level it was made with unless the user picks another.
  const [remembered] = useLevel()
  const [regenLevel, setRegenLevel] = useState(LEVEL_OK.has(row.level) ? row.level : null)
  const level = regenLevel ?? remembered
  // Scored but never written: the first write, which keeps the score it already has.
  const firstWrite = row.status === 'scored'
  const regenerate = () => run(() => firstWrite
    ? post(`/api/applications/${row.id}/pack`, { level })
    : post(`/api/applications/${row.id}/regenerate`, { level }),
  firstWrite ? "The CV couldn't be started" : "It couldn't be started again")

  const salary = analysis.salary_disclosed ? money(analysis.salary_currency, analysis.salary_min, analysis.salary_max) : null

  return (
    <div className="review-detail">
      <Meta items={[
        analysis.location || 'Location not given',
        analysis.remote_policy && REMOTE_LABEL[analysis.remote_policy],
        salary ? `Salary ${salary}` : 'Salary not given',
        analysis.employment_type && EMPLOY_LABEL[analysis.employment_type],
        sourceLabel(row.source),
        levelLabel(row.level) && `Made with: ${levelLabel(row.level)}`,
        row.apply_url ? <AdLink key="ad" href={row.apply_url} />
          : <button key="add" className="link" onClick={() => setAddingLink(true)}>Add the ad's link</button>,
      ]} />

      {addingLink && (
        <div className="row">
          <label className="visually-hidden" htmlFor={`link-${row.id}`}>Link to the ad</label>
          <input id={`link-${row.id}`} style={{ flex: 1, minWidth: 220 }} autoFocus value={link}
                 onChange={(e) => setLink(e.target.value)} placeholder="https://" />
          <button disabled={working || !link.trim()} onClick={saveLink}>Save link</button>
          <button onClick={() => setAddingLink(false)}>Cancel</button>
        </div>
      )}

      {busy && (
        <div className="stack">
          <Progress row={row} />
          <div><button disabled={working} onClick={cancel}>Stop writing</button></div>
        </div>
      )}

      {row.error && <Note tone="bad">{row.error}</Note>}

      <div className="review-cols">
        <div className="stack-lg">
          <div className="stack">
            <h3>Cover letter</h3>
            {row.cover_letter || letter ? (
              <textarea rows={14} value={letter} onChange={(e) => setLetter(e.target.value)}
                        aria-label="Cover letter" />
            ) : <p className="muted small">{busy ? 'The letter appears here once it is written.' : 'No letter was written for this one.'}</p>}
          </div>
          {row.analysis && !busy && <SalaryField row={row} />}
          <Field label="Your notes" hint="Only for you. Kept with this application.">
            <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Anything you want to remember about this one" />
          </Field>
          <div className="row">
            <button disabled={working || !dirty} onClick={save}>{letter !== (row.cover_letter || '') ? 'Save letter' : 'Save notes'}</button>
            {dirty && <span className="small warn">Unsaved changes</span>}
          </div>
          <Downloads row={row} />
          {!busy && row.cv_path && <LanguagePicker row={row} onChanged={onDone} />}
          {!busy && row.pdf_path && <FillForm row={row} />}
        </div>

        <div className="stack-lg">
          <ReviewDecisions key={JSON.stringify(row.critiques || [])} row={row} busy={busy}
                           letterUnsaved={letter !== (row.cover_letter || '')} onDone={onDone} />
          <CvChanges tailoring={row.tailoring} />
          {row.fit && (
            <details>
              <summary>Why it scored {row.fit.score ?? 'this'}</summary>
              <FitSummary fit={row.fit} />
            </details>
          )}
        </div>
      </div>

      <ErrorNote>{error}</ErrorNote>

      <div className="review-actions">
        {mode === 'delete' ? (
          <>
            <span className="spacer" />
            <span>Delete this application, its CV, letter and reviewer notes? This can't be undone.</span>
            <button className="danger solid" disabled={working} onClick={remove}>Delete for good</button>
            <button onClick={() => setMode(null)}>Keep it</button>
          </>
        ) : mode === 'regen' ? (
          <>
            <LevelPicker compact value={level} onChange={setRegenLevel} />
            <button className="primary" disabled={working || busy}
                    onClick={async () => { await regenerate(); setMode(null) }}>{firstWrite ? 'Write CV and letter' : 'Write it again'}</button>
            <button onClick={() => setMode(null)}>Cancel</button>
          </>
        ) : mode === 'reject' ? (
          <>
            <label className="visually-hidden" htmlFor={`why-${row.id}`}>Why are you rejecting it?</label>
            <input id={`why-${row.id}`} style={{ flex: 1, minWidth: 220 }} autoFocus value={reason}
                   onChange={(e) => setReason(e.target.value)}
                   placeholder="Why? This helps future scores (for example: agency ad, salary too low)" />
            <button className="danger" disabled={working} onClick={() => act('reject', { reason })}>Reject it</button>
            <button onClick={() => setMode(null)}>Cancel</button>
          </>
        ) : (
          <>
            {firstWrite && (
              <button className="primary" disabled={working || busy} onClick={() => setMode('regen')}
                      title="Nothing has been written for this ad yet">Write CV and letter…</button>
            )}
            {!firstWrite && <button className="primary" disabled={working || !APPROVABLE_FROM.has(row.status)}
                    title={APPROVABLE_FROM.has(row.status) ? 'Happy with it. Moves it to Applications, ready to send.' : "This one can't be approved yet"}
                    onClick={() => act('approve', { notes })}>Approve</button>}
            <button disabled={working || !SENDABLE_FROM.has(row.status)}
                    title="You have sent it yourself. Moves it to Applications."
                    onClick={() => act('applied', { notes })}>Mark as sent</button>
            {!firstWrite && !row.analysis && (
              <button disabled={working || busy} onClick={regenerate}
                      title="Reading the ad failed. Read it again from the saved text or link.">Read the ad again</button>
            )}
            {!firstWrite && row.analysis && <button disabled={working || busy} onClick={() => setMode('regen')}
                    title="Write the CV and letter again from the same ad">Write it again…</button>}
            <span className="spacer" />
            <button disabled={working} onClick={() => setMode('reject')}>Reject</button>
            <button className="danger" disabled={working || busy}
                    title={busy ? 'Wait for it to finish, or stop it first' : undefined}
                    onClick={() => setMode('delete')}>Delete</button>
          </>
        )}
      </div>
    </div>
  )
}
