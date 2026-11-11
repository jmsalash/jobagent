import ScoreNote from '../../ScoreNote.jsx'
import { Fragment, useEffect, useRef, useState } from 'react'
import { stageRank, useSort } from '../../sort.jsx'
import { chooseSearch } from './selection.js'
import { get, post } from '../../api.js'
import FitSummary from '../../FitSummary.jsx'
import StageTrack from '../../StageTrack.jsx'
import { FAILED } from '../../stages.js'
import LevelPicker from '../../LevelPicker.jsx'
import { useLevel } from '../../level.js'
import { EMPLOY_LABEL, REMOTE_LABEL, money, plural, sourceLabel, when } from '../../format.js'
import { AdLink, Empty, ErrorNote, ExpandToggle, Field, Loading, Meta, Note, Score } from '../../ui.jsx'
import { HANDLED, WHERE_IT_WENT } from './status.js'

// Everything a search scored. A search never writes a CV on its own, whatever the score,
// so this is where the decision to spend on one gets made. It opens on the newest run
// that left something to decide; anything already handled is behind a toggle.
const ALL_RUNS = ''
const PASTED = 'pasted'

function runLabel(run) {
  const name = run.profile_name || `Search ${run.profile_id}`
  return `${name}, ${when(run.started)} (${run.open_count} to decide)`
}


export default function ScoredJobs() {
  const [minScore, setMinScore] = useState(0)
  // What the list was last fetched with. Typing "70" moves minScore at once and this
  // only after a pause, so the request isn't fired for 7 and then for 70.
  const [appliedScore, setAppliedScore] = useState(0)
  const [runs, setRuns] = useState([])
  // undefined until the run list decides the default, so the first fetch isn't fired
  // against "all runs" and then immediately replaced.
  const [runId, setRunId] = useState(undefined)
  const [showHandled, setShowHandled] = useState(false)
  const [rows, setRows] = useState(null)
  const [error, setError] = useState('')
  const [busyIds, setBusyIds] = useState(() => new Set())
  const [notes, setNotes] = useState({})
  const [openId, setOpenId] = useState(null)
  const debounce = useRef(null)
  const [level] = useLevel()

  useEffect(() => {
    (async () => {
      try {
        const list = await get('/api/runs')
        setRuns(list)
        const opening = list.find((r) => r.open_count > 0)
        setRunId(opening ? String(opening.id) : ALL_RUNS)
      } catch (e) {
        setError(`The list of runs couldn't load: ${e.message}`)
        setRunId(ALL_RUNS)
      }
    })()
  }, [])

  // Remember which search this run belongs to, so "Show all found jobs" opens on it.
  useEffect(() => {
    if (runId === undefined) return
    const run = runs.find((r) => String(r.id) === runId)
    chooseSearch(run ? run.profile_id : '')
  }, [runId, runs])

  useEffect(() => {
    if (runId === undefined) return
    let live = true
    const params = new URLSearchParams({ min_score: String(appliedScore) })
    if (runId) params.set('run_id', runId)
    if (showHandled) params.set('include_handled', 'true')
    get(`/api/jobs/scored?${params}`).then(
      (list) => { if (live) { setRows(list); setError('') } },
      (e) => { if (live) setError(`Your matches couldn't load: ${e.message}`) },
    )
    return () => { live = false }
  }, [runId, showHandled, appliedScore])

  function onScoreChange(e) {
    const v = e.target.value
    setMinScore(v)
    clearTimeout(debounce.current)
    debounce.current = setTimeout(() => setAppliedScore(Number(v) || 0), 300)
  }

  // By job id: the ad is already read and scored, so the CV is built from what is stored
  // rather than fetched again, and an existing application for the ad is reused.
  async function makeCv(row, note) {
    if (busyIds.has(row.id)) return
    setBusyIds((s) => new Set(s).add(row.id))
    setNotes((n) => ({ ...n, [row.id]: null }))
    try {
      await post(`/api/jobs/${row.id}/pack`, { note: note || null, level })
      setNotes((n) => ({ ...n, [row.id]: { tone: 'ok', text: 'Writing the CV and letter now. They will be under Pending in a few minutes.' } }))
    } catch (e) {
      setNotes((n) => ({ ...n, [row.id]: { tone: 'bad', text: `The CV couldn't be started: ${e.message}` } }))
    } finally {
      setBusyIds((s) => { const next = new Set(s); next.delete(row.id); return next })
    }
  }

  const { shown: sorted, head } = useSort(rows, SORTERS, { key: 'fit', dir: 'desc' }, { text: ['job', 'where'] })
  const chosen = runs.find((r) => String(r.id) === runId)
  const hiddenHere = chosen && !showHandled ? chosen.scored_count - chosen.open_count : 0

  return (
    <>
      <div className="row-lg" style={{ marginBottom: 'var(--s4)', alignItems: 'flex-end' }}>
        <Field label="Found by">
          <select value={runId ?? ALL_RUNS} onChange={(e) => setRunId(e.target.value)} style={{ maxWidth: 360 }}>
            <option value={ALL_RUNS}>Every search and every ad you added</option>
            <option value={PASTED}>Ads you added yourself</option>
            {runs.map((r) => <option key={r.id} value={String(r.id)}>{runLabel(r)}</option>)}
          </select>
        </Field>
        <Field label="Lowest fit score">
          <input type="number" min={0} max={100} inputMode="numeric" className="num"
                 style={{ width: 90 }} value={minScore} onChange={onScoreChange} />
        </Field>
        <div className="spacer" />
        <div className="row small">
          {sorted && <span className="muted">{plural(sorted.length, 'job')}</span>}
          {/* Always offered: "every search" and "added yourself" have no count to show,
              and gating the toggle on one left handled jobs with no way to reveal them. */}
          <button className="link" onClick={() => setShowHandled(!showHandled)}>
            {showHandled ? 'Hide jobs already handled'
              : hiddenHere > 0 ? `Show ${hiddenHere} already handled` : 'Show jobs already handled'}
          </button>
        </div>
      </div>

      {sorted?.length > 0 && (
        <div className="row" style={{ marginBottom: 'var(--s3)', alignItems: 'flex-start' }}>
          <span className="small muted" style={{ paddingTop: 6 }}>When you start an application:</span>
          <LevelPicker compact />
        </div>
      )}

      <ErrorNote>{error}</ErrorNote>
      {sorted === null && !error && <Loading />}
      {sorted?.length === 0 && (
        <Empty title={runId === PASTED ? 'No ad you added is waiting on a decision.'
          : chosen ? 'Nothing left to decide from this run.' : `Nothing scored ${minScore || 0} or more right now.`}>
          Try another run above, lower the lowest fit score, or <a href="#/searches">run a search</a> to find more.
        </Empty>
      )}

      {sorted?.length > 0 && (
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th style={{ width: 40 }}><span className="visually-hidden">Details</span></th>
                {head('fit', 'Fit', 'n', { width: 64 })}
                {head('screening', 'Screening', 'n', { width: 96 })}
                {head('job', 'Job')}
                {head('where', 'Where')}
                {head('stage', 'Stage')}
                <th />
              </tr>
            </thead>
            <tbody>
              {sorted.map((row) => (
                <JobRow key={row.id} row={row} open={openId === row.id}
                        onToggle={() => setOpenId(openId === row.id ? null : row.id)}
                        busy={busyIds.has(row.id)} note={notes[row.id]}
                        onMakeCv={(text) => makeCv(row, text)} />
              ))}
            </tbody>
          </table>
          <ScoreNote />
        </div>
      )}
    </>
  )
}

const SORTERS = {
  fit: (r) => r.fit?.score,
  screening: (r) => r.fit?.screening_score,
  job: (r) => r.title || '',
  where: (r) => r.location || '',
  stage: (r) => stageRank(r.application_status || 'analyzed', { scored: true }),
}

function JobRow({ row, open, onToggle, busy, note, onMakeCv }) {
  const [text, setText] = useState('')
  const fit = row.fit || {}
  const status = row.application_status
  const handled = HANDLED.has(status)
  const where = WHERE_IT_WENT[status]
  const salary = row.salary_disclosed ? money(row.salary_currency, row.salary_min, row.salary_max) : null

  return (
    <Fragment>
      <tr className={[open && 'expanded', handled && 'dim'].filter(Boolean).join(' ')}>
        <td><ExpandToggle open={open} onClick={onToggle} label={row.title || 'this job'} /></td>
        <td className="n" data-label="Fit"><Score value={fit.score} /></td>
        <td className="n" data-label="Screening"><Score value={fit.screening_score} /></td>
        <td className="wide">
          <div className="title">{row.title || 'Untitled role'}</div>
          <div className="sub">{row.company || 'Company not given'}</div>
        </td>
        <td data-label="Where" className="hide-sm">
          <div>{row.location || <span className="muted">Not given</span>}</div>
          {row.remote_policy && row.remote_policy !== 'unclear' && (
            <div className="sub">{REMOTE_LABEL[row.remote_policy] || row.remote_policy}</div>
          )}
        </td>
        <td className="keep">
          <StageTrack status={status || 'analyzed'} scored />
        </td>
        <td className="act keep">
          {handled
            ? <a href={where?.[1] || '#/review'}>Open</a>
            : <button className="primary" disabled={busy} onClick={() => onMakeCv('')}>Start application</button>}
        </td>
      </tr>
      {(open || note) && (
        <tr className="detail">
          <td colSpan={7}>
            <div className="stack-lg" style={{ paddingTop: 'var(--s3)' }}>
              {note && <Note tone={note.tone}>{note.text}</Note>}
              {open && (
                <>
                  <Meta items={[
                    row.location,
                    row.remote_policy && REMOTE_LABEL[row.remote_policy],
                    salary ? `Salary ${salary}` : 'Salary not given',
                    row.employment_type && EMPLOY_LABEL[row.employment_type],
                    row.scored_run_id ? `${sourceLabel(row.source) || 'Found'}, run ${row.scored_run_id}` : 'Added by you',
                    <AdLink key="ad" href={row.apply_url} />,
                  ]} />
                  {(fit.score != null || fit.rationale) && <FitSummary fit={fit} />}
                  {handled ? (
                    <p>{where?.[0] || 'Already handled.'} {where && <a href={where[1]}>Go there</a>}</p>
                  ) : (
                    <div className="stack" style={{ maxWidth: 720 }}>
                      <Field label="Anything the ad doesn't say? (optional)"
                             hint="Read before the CV is written, so the reviewers take it into account first time.">
                        <textarea rows={2} value={text} onChange={(e) => setText(e.target.value)}
                                  placeholder="For example: their careers page says this one is remote. I have the tool they ask for from a side project." />
                      </Field>
                      <div className="row" style={{ alignItems: 'flex-start' }}>
                        <LevelPicker compact />
                        <button className="primary" disabled={busy || !text.trim()} onClick={() => onMakeCv(text.trim())}>
                          Start application with this note
                        </button>
                        {FAILED.has(status) && (
                          <span className="small warn">The last attempt for this job didn't finish.</span>
                        )}
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          </td>
        </tr>
      )}
    </Fragment>
  )
}
