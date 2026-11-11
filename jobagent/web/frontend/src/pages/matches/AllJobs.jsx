import ScoreNote from '../../ScoreNote.jsx'
import { useEffect, useState } from 'react'
import { useSort } from '../../sort.jsx'
import { chosenSearch, chooseSearch } from './selection.js'
import { HANDLED, WHERE_IT_WENT } from './status.js'
import { get, post } from '../../api.js'
import StageTrack from '../../StageTrack.jsx'
import { EMPLOY_LABEL, REMOTE_LABEL, plural } from '../../format.js'
import { AdLink, Empty, ErrorNote, Loading, Note, Score, Segmented } from '../../ui.jsx'

// The states a job can be in. 'new' is the one worth a look: fetched, past the filters,
// and simply never reached by a search's scoring budget.
const STATES = [
  ['', 'Everything'],
  ['new', 'Not scored yet'],
  ['analyzed', 'Scored'],
  ['filtered', 'Filtered out'],
]
const PAGE = 100
const EMPTY = { city: '', country: '', remote: '', employment: '', min_salary: '' }

export default function AllJobs() {
  // undefined until the default search is known, so the first fetch isn't fired against
  // every search and then replaced.
  const [profileId, setProfileId] = useState(() => chosenSearch() ?? undefined)
  const [searches, setSearches] = useState([])
  const [state, setState] = useState('')
  const [q, setQ] = useState('')
  const [appliedQ, setAppliedQ] = useState('')
  const [f, setF] = useState(EMPTY)
  const [facets, setFacets] = useState(null)
  const [data, setData] = useState(null)
  const [offset, setOffset] = useState(0)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(null)
  const [note, setNote] = useState('')
  const [order, setOrder] = useState({ key: 'rank', dir: 'desc' })
  // Sorted by the server, so the order holds across pages: a new order starts at page one.
  const { head } = useSort(null, {}, order, { text: ['title', 'where'], onChange: (o) => { setOffset(0); setOrder(o) } })

  useEffect(() => {
    get('/api/profiles').then(setSearches).catch(() => setSearches([]))
    if (profileId !== undefined) return
    // First visit this session: open on the search that ran most recently.
    get('/api/runs').then(
      (runs) => setProfileId(runs.length ? String(runs[0].profile_id) : ''),
      () => setProfileId(''),
    )
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  function pickSearch(value) {
    setOffset(0)
    setProfileId(value)
    chooseSearch(value)
  }

  // A search word applies when the form is submitted, not on every keystroke.
  const [reload, setReload] = useState(0)
  useEffect(() => {
    if (profileId === undefined) return
    let live = true
    const params = new URLSearchParams({ limit: PAGE, offset, sort: order.key, direction: order.dir })
    if (profileId) params.set('profile_id', profileId)
    if (state) params.set('state', state)
    if (appliedQ.trim()) params.set('q', appliedQ.trim())
    for (const [k, v] of Object.entries(f)) if (v) params.set(k, v)
    get(`/api/jobs/all?${params}`).then(
      (d) => { if (live) { setData(d); setError('') } },
      (e) => { if (live) setError(`The job list couldn't load: ${e.message}`) },
    )
    return () => { live = false }
  }, [profileId, state, offset, f, appliedQ, reload, order])
  // Refetched whenever the country changes, because the city list is scoped to it.
  useEffect(() => {
    if (profileId === undefined) return
    const params = new URLSearchParams()
    if (profileId) params.set('profile_id', profileId)
    if (f.country) params.set('country', f.country)
    get(`/api/jobs/facets?${params}`).then(setFacets).catch(() => setFacets(null))
  }, [profileId, f.country])

  // Changing a filter always returns to the first page: staying on page 4 of a result
  // set that now has two rows shows an empty table and looks like a bug.
  function setFilter(key, value) { setOffset(0); setF({ ...f, [key]: value }) }

  // Choosing a country drops a city that isn't in it, rather than leaving a filter
  // combination that can never match.
  function setCountry(value) {
    const stillValid = !f.city || !value
    setOffset(0)
    setF({ ...f, country: value, city: stillValid ? f.city : '' })
  }
  const active = Object.values(f).filter(Boolean).length

  async function scoreOne(id) {
    setBusy(id); setNote(''); setError('')
    try {
      await post(`/api/jobs/${id}/score`)
      setNote('Scoring it now. It will show under Worth a look when it is done.')
    } catch (e) { setError(`That job couldn't be scored: ${e.message}`) }
    finally { setBusy(null) }
  }

  const jobs = data?.jobs || []
  const total = data?.total || 0

  return (
    <>
      <div className="stack" style={{ marginBottom: 'var(--s4)' }}>
        <div className="row-lg">
          <Segmented label="Job state" value={state}
                     onChange={(v) => { setOffset(0); setState(v) }}
                     options={STATES.map(([value, label]) => ({ value, label }))} />
          <form role="search" onSubmit={(e) => { e.preventDefault(); setOffset(0); setAppliedQ(q); setReload((n) => n + 1) }}
                className="row">
            <label className="visually-hidden" htmlFor="alljobs-q">Search by title or company</label>
            <input id="alljobs-q" type="search" value={q} onChange={(e) => setQ(e.target.value)}
                   placeholder="Title or company" style={{ width: 220 }} />
            <button type="submit">Search</button>
          </form>
        </div>

        <div className="row">
          <select aria-label="Search" value={profileId ?? ''} onChange={(e) => pickSearch(e.target.value)}>
            <option value="">All searches</option>
            {searches.map((p) => <option key={p.id} value={String(p.id)}>{p.name}</option>)}
          </select>
          <select aria-label="City" value={f.city} onChange={(e) => setFilter('city', e.target.value)}>
            <option value="">Any city</option>
            {(facets?.cities || []).map((c) => <option key={c.value} value={c.value}>{c.label} ({c.count})</option>)}
          </select>
          <select aria-label="Country" value={f.country} onChange={(e) => setCountry(e.target.value)}>
            <option value="">Any country</option>
            {(facets?.countries || []).map((c) => <option key={c.value} value={c.value}>{c.value.toUpperCase()} ({c.count})</option>)}
          </select>
          <select aria-label="Remote" value={f.remote} onChange={(e) => setFilter('remote', e.target.value)}>
            <option value="">Remote or not</option>
            {(facets?.remote || []).map((c) => (
              <option key={c.value} value={c.value}>{REMOTE_LABEL[c.value] || c.value} ({c.count})</option>
            ))}
          </select>
          <select aria-label="Contract type" value={f.employment} onChange={(e) => setFilter('employment', e.target.value)}>
            <option value="">Any contract type</option>
            {(facets?.employment || []).map((c) => (
              <option key={c.value} value={c.value}>{EMPLOY_LABEL[c.value] || c.value} ({c.count})</option>
            ))}
          </select>
          <input type="number" step="5000" value={f.min_salary} placeholder="Lowest salary" aria-label="Lowest salary"
                 onChange={(e) => setFilter('min_salary', e.target.value)} style={{ width: 130 }} />
          {active > 0 && <button className="quiet" onClick={() => { setOffset(0); setF(EMPTY) }}>Clear filters</button>}
        </div>

        {/* Most ads state neither remote policy nor contract type, so a filter on either
            silently hides most of the list. Saying so is the difference between a useful
            filter and one that looks broken. */}
        {(f.remote || f.employment) && (
          <p className="small muted">Most ads don't say this. Those are listed under "Doesn't say" rather than guessed; clear the filter to see them.</p>
        )}
        {f.min_salary && (
          <p className="small muted">Only ads that publish a salary can match this. Ads with no salary are left out rather than assumed to qualify.</p>
        )}
      </div>

      <ErrorNote>{error}</ErrorNote>
      {note && <div style={{ marginBottom: 'var(--s3)' }}><Note tone="ok">{note}</Note></div>}
      {data === null && !error && <Loading />}
      {data && jobs.length === 0 && (
        <Empty title="No jobs match these filters.">Clear a filter or two, or try a different search word.</Empty>
      )}

      {jobs.length > 0 && (
        <>
          <p className="small muted" style={{ marginBottom: 'var(--s2)' }}>
            {plural(total, 'job')}{total > PAGE && `, showing ${offset + 1} to ${Math.min(offset + PAGE, total)}`}
          </p>
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr>
                  {head('rank', 'Rank', 'n', { width: 72 })}
                  {head('title', 'Job')}{head('where', 'Where')}{head('stage', 'Stage')}
                  {head('fit', 'Fit', 'n')}{head('screening', 'Screening', 'n')}<th />
                </tr>
              </thead>
              <tbody>
                {jobs.map((j) => (
                  <tr key={j.id}>
                    <td className="n" data-label="Rank">{j.rank_score ?? '--'}</td>
                    <td className="wide">
                      <div className="title">
                        {j.apply_url ? <AdLink href={j.apply_url}>{j.title}</AdLink> : j.title}
                      </div>
                      <div className="sub">{j.company}</div>
                      {/* The rank is only useful if a surprising position can be argued
                          with, so every signal that fired is on the row. */}
                      {((j.rank_why || []).length > 0 || j.filtered_reason) && (
                        <div className="sub small">
                          {(j.rank_why || []).join(', ')}
                          {j.filtered_reason && (
                            <span className="bad">{(j.rank_why || []).length ? '. ' : ''}Filtered out: {j.filtered_reason}</span>
                          )}
                        </div>
                      )}
                    </td>
                    <td data-label="Where">
                      {j.city || j.country_norm?.toUpperCase() || <span className="muted">Not given</span>}
                      <div className="sub">
                        {[REMOTE_LABEL[j.remote_policy || 'unclear'], EMPLOY_LABEL[j.employment_type || 'unclear']]
                          .filter((x) => x && x !== "Doesn't say").join(', ')}
                      </div>
                    </td>
                    <td data-label="Stage">
                      {j.application_status
                        ? <StageTrack status={j.application_status} scored />
                        : <StageTrack status={j.job_state} />}
                    </td>
                    <td className="n" data-label="Fit">{j.fit?.score != null ? <Score value={j.fit.score} /> : <span className="muted">--</span>}</td>
                    <td className="n" data-label="Screening">{j.fit?.screening_score != null ? <Score value={j.fit.screening_score} /> : <span className="muted">--</span>}</td>
                    <td className="act">
                      {HANDLED.has(j.application_status) ? (
                        <a href={WHERE_IT_WENT[j.application_status]?.[1] || '#/applications'}
                           title={WHERE_IT_WENT[j.application_status]?.[0]}>Open</a>
                      ) : j.job_state !== 'analyzed' && (
                        <button disabled={busy === j.id} onClick={() => scoreOne(j.id)}>
                          Score this
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <ScoreNote />
          </div>
        </>
      )}

      {total > PAGE && (
        <div className="row" style={{ marginTop: 'var(--s4)' }}>
          <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous page</button>
          <button disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>Next page</button>
        </div>
      )}
    </>
  )
}
