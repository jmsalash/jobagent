import LinkedInButton from '../LinkedInButton.jsx'
import { useEffect, useRef, useState } from 'react'
import { stageRank, useSort } from '../sort.jsx'
import { del, get, post } from '../api.js'
import { navigate } from '../router.jsx'
import Progress from '../Progress.jsx'
import FitSummary from '../FitSummary.jsx'
import StageTrack from '../StageTrack.jsx'
import { Downloads, ReviewerNotes } from '../PackParts.jsx'
import LevelPicker from '../LevelPicker.jsx'
import { levelLabel, useLevel } from '../level.js'
import { AdLink, ErrorNote, Field, Note, PageHead, Panel, Score, Section, Segmented } from '../ui.jsx'

const BUSY = ['pending', 'generating']
// Once a CV exists, its own screen is where the files, the letter and the actions are.
const APPLICATION_STATUSES = new Set(['approved', 'applied', 'interviewing', 'offer', 'rejected',
                                      'rejected_by_me', 'needs_manual', 'expired'])

function homeOf(row) {
  if (!row || BUSY.includes(row.status) || row.status === 'scored') return null
  return APPLICATION_STATUSES.has(row.status) ? `#/applications/${row.id}` : `#/review/${row.id}`
}
const APPROVABLE = new Set(['queued', 'ready', 'critics_unresolved'])
const MAX_POLL_FAILURES = 5
// Everything added from this screen stays listed until it is deleted or cleared, and
// survives a reload. Storage keys predate the rename; kept so nothing is lost.
const STORAGE_KEY = 'jobagent.ondemand.trackedIds'
const SELECTED_KEY = 'jobagent.ondemand.selectedId'

function readTrackedIds() {
  try {
    const arr = JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]')
    return Array.isArray(arr) ? arr.filter((n) => Number.isInteger(n) && n > 0) : []
  } catch { return [] }
}
function writeTrackedIds(ids) {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(ids)) } catch { /* storage disabled */ }
}
function readSelectedId() {
  try {
    const n = Number(localStorage.getItem(SELECTED_KEY))
    return Number.isInteger(n) && n > 0 ? n : null
  } catch { return null }
}
function writeSelectedId(id) {
  try {
    if (id) localStorage.setItem(SELECTED_KEY, String(id))
    else localStorage.removeItem(SELECTED_KEY)
  } catch { /* storage disabled */ }
}

const isUrlLike = (line) => /^https?:\/\//i.test(line.trim())

// Only a batch when there is more than one non-blank line and every one is a link: a
// pasted ad is one entry even when it wraps over many lines.
function splitBatch(text) {
  const lines = text.split('\n').map((l) => l.trim()).filter(Boolean)
  if (lines.length > 1 && lines.every(isUrlLike)) return lines
  return null
}

const titleOf = (row) => (row && row.title && row.title !== '(queued)' ? row.title : null)

export default function NewCv() {
  const [input, setInput] = useState('')
  // 'ad': check an ad's fit, then write on request. 'brief': no ad, just the kind of role
  // in their own words; the CV is written straight away and has no fit score.
  const [mode, setMode] = useState('ad')
  const [note, setNote] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [trackedIds, setTrackedIds] = useState(() => readTrackedIds())
  const [rows, setRows] = useState({})
  const [storedId, setSelectedId] = useState(() => readSelectedId())
  const [error, setError] = useState('')
  const [listError, setListError] = useState('')
  const [approved, setApproved] = useState({})
  const [busyId, setBusyId] = useState(null)
  const [confirmDelete, setConfirmDelete] = useState(null)
  const [packNote, setPackNote] = useState('')
  const [level] = useLevel()
  const timer = useRef(null)
  const detailRef = useRef(null)

  function persist(ids) { writeTrackedIds(ids); setTrackedIds(ids) }
  function select(id) { writeSelectedId(id); setSelectedId(id) }

  function open(id) {
    const home = homeOf(rows[id] && { ...rows[id], id })
    select(id)
    if (home) { navigate(home); return }
    detailRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  function forget(id) {
    persist(trackedIds.filter((n) => n !== id))
    setRows((r) => { const copy = { ...r }; delete copy[id]; return copy })
    if (storedId === id) select(null)
  }

  async function submit(e) {
    e.preventDefault()
    setError('')
    setSubmitting(true)
    const batch = mode === 'ad' ? splitBatch(input) : null
    try {
      const body = note.trim() ? { note: note.trim() } : {}
      if (mode === 'brief') Object.assign(body, { brief: true, level })
      const res = batch
        ? await post('/api/packs', { ...body, inputs: batch })
        : await post('/api/packs', { ...body, input })
      const ids = batch ? res.application_ids : [res.application_id]
      persist([...ids, ...trackedIds.filter((n) => !ids.includes(n))])
      select(ids[0])
      setInput('')
      setNote('')
    } catch (err) {
      setError(mode === 'brief' ? `The CV couldn't be started: ${err.message}` : `The ad couldn't be checked: ${err.message}`)
    }
    finally { setSubmitting(false) }
  }

  // Step two. Checking only reads and scores the ad; nothing is written until the user
  // has seen the score and asked. Anything added here is read before the CV is written.
  async function makeCv(id) {
    setBusyId(id); setError('')
    try {
      await post(`/api/applications/${id}/pack`, { note: packNote.trim() || null, level })
      setPackNote('')
    } catch (err) { setError(`The CV couldn't be started: ${err.message}`) }
    finally { setBusyId(null) }
  }

  async function approve(id) {
    setBusyId(id); setError('')
    try {
      await post(`/api/applications/${id}/action`, { action: 'approve' })
      setApproved((a) => ({ ...a, [id]: true }))
    } catch (err) { setError(`It couldn't be approved: ${err.message}`) }
    finally { setBusyId(null) }
  }

  async function cancel(id) {
    setBusyId(id); setListError('')
    try { await post(`/api/applications/${id}/cancel`) }
    catch (err) { setListError(`It couldn't be stopped: ${err.message}`) }
    finally { setBusyId(null) }
  }

  // Two clicks, no browser dialog: the second is the confirmation.
  async function remove(id) {
    if (confirmDelete !== id) { setConfirmDelete(id); return }
    setConfirmDelete(null); setBusyId(id); setListError('')
    try { await del(`/api/applications/${id}`); forget(id) }
    catch (err) { setListError(`It couldn't be deleted: ${err.message}`) }
    finally { setBusyId(null) }
  }

  useEffect(() => {
    if (trackedIds.length === 0) return
    let failures = 0
    let stopped = false

    async function poll() {
      const results = await Promise.allSettled(trackedIds.map((id) => get(`/api/packs/${id}`).then((p) => [id, p])))
      if (stopped) return
      const gone = []
      const next = {}
      let networkTrouble = false
      results.forEach((r, i) => {
        if (r.status === 'fulfilled') { next[r.value[0]] = r.value[1]; return }
        // Deleted from another screen: not an error, just no longer ours to show.
        if (String(r.reason?.message || '').includes('404')) gone.push(trackedIds[i])
        else networkTrouble = true
      })
      setRows(next)
      if (gone.length) { persist(trackedIds.filter((n) => !gone.includes(n))); return }
      if (networkTrouble) {
        failures += 1
        if (failures >= MAX_POLL_FAILURES) { setListError("Can't reach the app. Check it is still running, then reload."); return }
      } else { failures = 0; setListError('') }
      if (Object.values(next).some((p) => BUSY.includes(p.status)) || networkTrouble) {
        timer.current = setTimeout(poll, 3000)
      }
    }

    poll()
    return () => { stopped = true; clearTimeout(timer.current) }
  }, [trackedIds])

  // The selection always names something on the list: the remembered one if it is still
  // there, otherwise the newest.
  const { shown: trackedShown, head: trackedHead } = useSort(trackedIds, {
    job: (id) => titleOf(rows[id]) || '',
    stage: (id) => stageRank(rows[id]?.status, { scored: rows[id]?.fit?.score != null }),
    fit: (id) => rows[id]?.fit?.score,
  }, { key: '', dir: 'desc' }, { text: ['job'] })
  const shownId = trackedIds.includes(storedId) ? storedId : (trackedIds[0] ?? null)
  const selectedId = shownId
  const selected = selectedId ? rows[selectedId] : null
  const batchCount = mode === 'ad' ? splitBatch(input)?.length : undefined
  const brief = mode === 'brief'

  return (
    <>
      <PageHead title="New application">
        Paste a job ad or its link: you get a fit score first, then a CV and cover letter
        written for it when you ask. No ad yet? Describe the kind of role instead.
      </PageHead>
      <div className="row" style={{ marginBottom: 'var(--s4)' }}><LinkedInButton /></div>

      <Section>
        <Panel>
          <form onSubmit={submit} className="stack-lg">
            <Segmented label="What you have" value={mode} onChange={setMode}
                       options={[{ value: 'ad', label: 'A job ad' }, { value: 'brief', label: 'A description of the role' }]} />
            {brief ? (
              <Field label="What kind of role is this CV for?"
                     hint="In your own words. The CV is shaped for roles like this, using only what is in your career record.">
                <textarea rows={4} value={input} onChange={(e) => setInput(e.target.value)}
                          placeholder="For example: a consultancy role in data and AI strategy, for clients in banking." />
              </Field>
            ) : (
              <Field label="Link to the ad, or the full ad text"
                     hint="Several links, one per line, are checked together. If a site blocks fetching, paste the ad's text instead.">
                <textarea rows={6} value={input} onChange={(e) => setInput(e.target.value)}
                          placeholder="https://example.com/jobs/12345" />
              </Field>
            )}
            <Field label={brief ? 'Anything to stress or leave out? (optional)' : "Anything the ad doesn't say? (optional)"}
                   hint={batchCount ? `Applies to all ${batchCount} ads.` : 'Read before the CV is written.'}>
              <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)}
                        placeholder={brief ? 'For example: lead with the client-facing work.' : 'For example: their careers page says this one is remote.'} />
            </Field>
            {brief && <LevelPicker compact />}
            <div className="row">
              <button className="primary" disabled={!input.trim() || submitting}>
                {brief ? 'Write CV and letter' : batchCount ? `Check the fit of ${batchCount} ads` : 'Check the fit'}
              </button>
              <span className="small muted">
                {brief ? 'There is no fit score without an ad. ' : 'Takes about a minute. '}You can leave this page; it keeps going.
              </span>
            </div>
            <ErrorNote>{error}</ErrorNote>
          </form>
        </Panel>
      </Section>

      {trackedIds.length > 0 && (
        <Section title="Applications started here"
                 actions={<button className="quiet" onClick={() => { persist([]); setRows({}); select(null) }}>Clear this list</button>}
                 intro="Clearing only empties this list. Anything already written stays under Pending.">
          <ErrorNote>{listError}</ErrorNote>
          {trackedIds.some((id) => rows[id]?.status === 'scored') && (
            <div className="row" style={{ marginBottom: 'var(--s3)', alignItems: 'flex-start' }}>
              <span className="small muted" style={{ paddingTop: 6 }}>When you write a CV and letter:</span>
              <LevelPicker compact />
            </div>
          )}
          <div className="table-wrap">
            <table className="data">
              <thead><tr>{trackedHead('job', 'Job')}{trackedHead('stage', 'Stage')}{trackedHead('fit', 'Fit', 'n')}<th /></tr></thead>
              <tbody>
                {trackedShown.map((id) => {
                  const row = rows[id]
                  const title = titleOf(row)
                  return (
                    <tr key={id} className={id === selectedId ? 'expanded' : ''}>
                      <td className="wide">
                        <button className="link title" onClick={() => open(id)}
                                aria-current={id === selectedId ? 'true' : undefined}>
                          {title || (row ? 'Reading…' : 'Loading…')}
                        </button>
                        <div className="sub">
                          {row?.company || ''}
                          {row?.apply_url && <> <AdLink href={row.apply_url}>View the ad</AdLink></>}
                        </div>
                      </td>
                      <td>{row ? <StageTrack status={row.status} scored={row.fit?.score != null} /> : <span className="muted small">Loading…</span>}</td>
                      <td className="n" data-label="Fit"><Score value={row?.fit?.score} /></td>
                      <td className="act">
                        <div className="row" style={{ justifyContent: 'flex-end' }}>
                          {row?.status === 'scored' && (
                            <button className="primary" disabled={busyId === id} onClick={() => { select(id); makeCv(id) }}>Write CV and letter</button>
                          )}
                          {row && BUSY.includes(row.status) && (
                            <button disabled={busyId === id} onClick={() => cancel(id)}>Stop</button>
                          )}
                          {row && !BUSY.includes(row.status) && (
                            <button className="danger" disabled={busyId === id} onClick={() => remove(id)}>
                              {confirmDelete === id ? 'Confirm delete' : 'Delete'}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </Section>
      )}

      {selected && (
        <div ref={detailRef}>
          <Section title={titleOf(selected) || 'Reading…'}>
            <Panel>
              <div className="stack-lg">
                <div className="row-lg" style={{ justifyContent: 'space-between' }}>
                  <div className="row-lg small muted">
                    {selected.company && <span>{selected.company}</span>}
                    <AdLink href={selected.apply_url} />
                  </div>
                  <StageTrack status={selected.status} scored={selected.fit?.score != null} />
                </div>

                {BUSY.includes(selected.status) && (
                  <div className="stack">
                    <Progress row={selected} />
                    <div><button disabled={busyId === selectedId} onClick={() => cancel(selectedId)}>Stop</button></div>
                  </div>
                )}
                {selected.error && <Note tone="bad">{selected.error}</Note>}

                <FitSummary fit={selected.fit} />

                {selected.status === 'scored' && (
                  <div className="stack" style={{ maxWidth: 720 }}>
                    <Field label="Anything else before the CV is written? (optional)">
                      <textarea rows={2} value={packNote} onChange={(e) => setPackNote(e.target.value)}
                                placeholder="For example: I would relocate for this one." />
                    </Field>
                    <div className="row" style={{ alignItems: 'flex-start' }}>
                      <LevelPicker compact />
                      <button className="primary" disabled={busyId === selectedId} onClick={() => makeCv(selectedId)}>Write CV and letter</button>
                    </div>
                  </div>
                )}

                {levelLabel(selected.level) && <p className="small muted">Made with: {levelLabel(selected.level)}</p>}
                <ReviewerNotes critiques={selected.critiques} />
                {selected.cover_letter && (
                  <details open>
                    <summary>Cover letter</summary>
                    <p style={{ whiteSpace: 'pre-wrap', maxWidth: '72ch' }}>{selected.cover_letter}</p>
                  </details>
                )}
                <Downloads row={{ ...selected, id: selectedId }} />

                {homeOf({ ...selected, id: selectedId }) && (
                  <div className="row">
                    <a className="button" href={homeOf({ ...selected, id: selectedId })}>Open it to edit and send</a>
                    {!approved[selectedId] && APPROVABLE.has(selected.status) && (
                      <button disabled={busyId === selectedId} onClick={() => approve(selectedId)}>Approve</button>
                    )}
                  </div>
                )}
                {approved[selectedId] && (
                  <Note tone="ok">Approved. It is under <a href="#/applications">Applications</a>.</Note>
                )}
              </div>
            </Panel>
          </Section>
        </div>
      )}
    </>
  )
}
