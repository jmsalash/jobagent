import SalaryField from '../SalaryField.jsx'
import LanguagePicker from '../LanguagePicker.jsx'
import FillForm from '../FillForm.jsx'
import { Fragment, useEffect, useRef, useState } from 'react'
import { stageRank, useSort } from '../sort.jsx'
import { del, get, patch } from '../api.js'
import { useHashRoute } from '../router.jsx'
import FitSummary from '../FitSummary.jsx'
import StageTrack from '../StageTrack.jsx'
import { CvChanges, ReviewerNotes } from '../PackParts.jsx'
import { statusLabel } from '../stages.js'
import { when } from '../format.js'
import { levelLabel } from '../level.js'
import { AdLink, Empty, ErrorNote, ExpandToggle, Field, Loading, PageHead, Segmented } from '../ui.jsx'

// Roughly the order a live application moves through.
const TRACKED = ['approved', 'needs_manual', 'applied', 'interviewing', 'offer', 'rejected', 'rejected_by_me', 'expired']
const SETTABLE = ['queued', 'approved', 'needs_manual', 'applied', 'interviewing', 'offer', 'rejected', 'rejected_by_me', 'expired']
const SET_LABEL = {
  queued: 'Back to review',
  approved: 'Approved, not sent',
  needs_manual: 'Send it yourself',
  applied: 'Sent',
  interviewing: 'Interviewing',
  offer: 'Offer',
  rejected: 'Turned down',
  rejected_by_me: 'I passed',
  expired: 'Ad closed',
}
const OPEN = new Set(['approved', 'needs_manual', 'applied', 'interviewing', 'offer'])
const FILTERS = [
  { value: 'open', label: 'In progress' },
  { value: 'closed', label: 'Closed' },
  { value: 'all', label: 'All' },
]

export default function Applications() {
  const [rows, setRows] = useState(null)
  const [error, setError] = useState('')
  const { param } = useHashRoute()
  const focusId = Number(param) || null
  const [filter, setFilter] = useState(focusId ? 'all' : 'open')
  const [openId, setOpenId] = useState(focusId)
  const focusRef = useRef(null)

  // Arriving with #/applications/<id>: that row opens, and the page goes to it once the
  // rows are in.
  const [seenFocus, setSeenFocus] = useState(focusId)
  if (focusId !== seenFocus) {
    setSeenFocus(focusId)
    if (focusId) { setOpenId(focusId); setFilter('all') }
  }
  useEffect(() => {
    if (focusId && rows) focusRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, [focusId, rows])

  const load = () => Promise.all(TRACKED.map((s) => get(`/api/queue?status=${s}`))).then(
    (lists) => { setRows(lists.flat().sort((a, b) => b.id - a.id)); setError('') },
    (e) => setError(`Your applications couldn't load: ${e.message}`),
  )
  useEffect(() => { load() }, [])

  async function save(id, fields) {
    try { await patch(`/api/applications/${id}`, fields); load() }
    catch (e) { setError(`That change wasn't saved: ${e.message}`) }
  }
  async function remove(id) {
    try { await del(`/api/applications/${id}`); setOpenId(null); load() }
    catch (e) { setError(`It couldn't be deleted: ${e.message}`) }
  }

  const counts = {
    open: (rows || []).filter((r) => OPEN.has(r.status)).length,
    closed: (rows || []).filter((r) => !OPEN.has(r.status)).length,
    all: rows?.length ?? 0,
  }
  const listed = (rows || []).filter((r) => filter === 'all' || (filter === 'open') === OPEN.has(r.status))
  const { shown, head } = useSort(listed, APP_SORTERS, { key: '', dir: 'desc' }, { text: ['job', 'status'] })

  return (
    <>
      <PageHead title="Applications">
        Jobs you approved or sent. Keep the status up to date as you hear back.
      </PageHead>

      <div style={{ marginBottom: 'var(--s4)' }}>
        <Segmented label="Show" value={filter} onChange={setFilter}
                   options={FILTERS.map((f) => ({ ...f, count: rows ? counts[f.value] : null }))} />
      </div>

      <ErrorNote>{error}</ErrorNote>
      {rows === null && !error && <Loading />}
      {rows && shown.length === 0 && (
        <Empty title={rows.length ? 'Nothing in this list.' : 'No applications yet.'}>
          {rows.length ? 'Try another list above.'
            : <>Approve or mark a CV as sent under <a href="#/review">Pending</a> and it shows here.</>}
        </Empty>
      )}

      {shown.length > 0 && (
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th style={{ width: 40 }}><span className="visually-hidden">Details</span></th>
                {head('job', 'Job')}{head('stage', 'Stage')}{head('status', 'Status')}{head('cv', 'CV')}{head('letter', 'Letter')}<th />
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => {
                const open = openId === r.id
                return (
                  <Fragment key={r.id}>
                    <tr ref={r.id === focusId ? focusRef : undefined}
                        className={[open && 'expanded', r.id === focusId && 'focus'].filter(Boolean).join(' ')}>
                      <td><ExpandToggle open={open} label={r.title || 'this application'}
                                        onClick={() => setOpenId(open ? null : r.id)} /></td>
                      <td className="wide">
                        <div className="title">{r.title || 'Untitled role'}</div>
                        <div className="sub">{r.company || 'Company not given'}</div>
                      </td>
                      <td><StageTrack status={r.status} scored hideLabel /></td>
                      <td>
                        <label className="visually-hidden" htmlFor={`st-${r.id}`}>Status of {r.title}</label>
                        <select id={`st-${r.id}`} value={r.status} onChange={(e) => save(r.id, { status: e.target.value })}>
                          {SETTABLE.map((s) => <option key={s} value={s}>{SET_LABEL[s] || statusLabel(s)}</option>)}
                        </select>
                      </td>
                      <td data-label="CV">
                        {/* The PDF is the file most portals take, so it sits on the row. */}
                        <span className="row" style={{ gap: 'var(--s3)', flexWrap: 'nowrap' }}>
                          {r.pdf_path && <a href={`/api/packs/${r.id}/cv.pdf`}>PDF</a>}
                          {r.cv_path && <a href={`/api/packs/${r.id}/cv.docx`}>Word</a>}
                          {!r.pdf_path && !r.cv_path && <span className="muted">None</span>}
                        </span>
                      </td>
                      <td data-label="Letter">
                        <span className="row" style={{ gap: 'var(--s3)', flexWrap: 'nowrap' }}>
                          {r.cover_letter?.trim() ? (
                            <>
                              <a href={`/api/packs/${r.id}/letter.pdf`}>PDF</a>
                              <a href={`/api/packs/${r.id}/letter.txt`}>Text</a>
                            </>
                          ) : <span className="muted">None</span>}
                        </span>
                      </td>
                      <td className="act">
                        {r.apply_url ? <AdLink href={r.apply_url}>Ad</AdLink> : null}
                      </td>
                    </tr>
                    {open && (
                      <tr className="detail"><td colSpan={7}>
                        <Detail row={r} onSave={(fields) => save(r.id, fields)} onDelete={() => remove(r.id)} />
                      </td></tr>
                    )}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}

// Everything known about the application: the letter, the reviewers' notes, the fit and
// the CV changes. Applying by hand is exactly when the letter needs to be readable.
function Detail({ row, onSave, onDelete }) {
  const [letter, setLetter] = useState(row.cover_letter || '')
  const [notes, setNotes] = useState(row.notes || '')
  const [link, setLink] = useState('')
  const [copied, setCopied] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const dirty = letter !== (row.cover_letter || '')

  async function copy() {
    try {
      await navigator.clipboard.writeText(letter)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch { /* clipboard blocked: the text is still there to select by hand */ }
  }

  return (
    <div className="stack-lg" style={{ paddingTop: 'var(--s3)' }}>
      <div className="row-lg small muted">
        {row.updated && <span>Last changed {when(row.updated)}</span>}
        {levelLabel(row.level) && <span>Made with: {levelLabel(row.level)}</span>}
        {row.apply_url && <AdLink href={row.apply_url} />}
      </div>

      <div style={{ display: 'grid', gap: 'var(--s5) var(--s6)', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', alignItems: 'start' }}>
        <div className="stack-lg">
          <Field label="Your notes" hint="Saved when you leave the box.">
            <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Who you spoke to, dates, next steps"
                   onBlur={() => notes !== (row.notes || '') && onSave({ notes })} />
          </Field>
          {!row.apply_url && (
            // Ads added before links were stored have none, and it can't be recovered
            // from anything on disk. It can be pasted back here.
            <div className="stack">
              <Field label="Link to the ad">
                <input value={link} onChange={(e) => setLink(e.target.value)} placeholder="https://" />
              </Field>
              <div><button disabled={!link.trim()} onClick={() => onSave({ apply_url: link.trim() })}>Save link</button></div>
            </div>
          )}
          <SalaryField row={row} />
          {row.cv_path && <LanguagePicker row={row} onChanged={() => onSave({})} />}
          {row.pdf_path && ['approved', 'needs_manual'].includes(row.status) && <FillForm row={row} />}
          <div className="stack">
            <h3>Cover letter</h3>
            {row.cover_letter ? (
              <>
                <textarea rows={12} value={letter} onChange={(e) => setLetter(e.target.value)} aria-label="Cover letter" />
                <div className="row">
                  <button onClick={copy}>{copied ? 'Copied' : 'Copy letter'}</button>
                  <button className={dirty ? 'primary' : ''} disabled={!dirty}
                          onClick={() => onSave({ cover_letter: letter })}>Save letter</button>
                </div>
              </>
            ) : <p className="muted small">No letter was written for this one.</p>}
          </div>
        </div>
        <div className="stack-lg">
          <ReviewerNotes critiques={row.critiques} />
          <CvChanges tailoring={row.tailoring} />
          {row.fit && (
            <details>
              <summary>Why it scored {row.fit.score ?? 'this'}</summary>
              <FitSummary fit={row.fit} />
            </details>
          )}
        </div>
      </div>

      <div className="row" style={{ paddingTop: 'var(--s4)', borderTop: '1px solid var(--line)' }}>
        {confirming ? (
          <>
            <span>Delete this application, its CV and letter? This can't be undone.</span>
            <button className="danger solid" onClick={onDelete}>Delete for good</button>
            <button onClick={() => setConfirming(false)}>Keep it</button>
          </>
        ) : <button className="danger" onClick={() => setConfirming(true)}>Delete application</button>}
      </div>
    </div>
  )
}

// Unsorted until they pick a column: the server's order, newest first.
const APP_SORTERS = {
  job: (r) => r.title || '',
  stage: (r) => stageRank(r.status, { scored: true }),
  status: (r) => statusLabel(r.status),
  cv: (r) => (r.pdf_path ? 2 : r.cv_path ? 1 : null),
  letter: (r) => (r.cover_letter?.trim() ? 1 : null),
}
