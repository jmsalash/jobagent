import { Fragment, useEffect, useState } from 'react'
import { get, post, put } from '../api.js'
import { useHashRoute } from '../router.jsx'
import CountryPicker, { describe } from '../CountryPicker.jsx'
import { useSort } from '../sort.jsx'
import { refreshSetup } from '../setup.js'
import { every, when } from '../format.js'
import { Check, Empty, ErrorNote, ExpandToggle, Field, Loading, Note, PageHead, Panel, Section } from '../ui.jsx'

const csv = (json) => { try { return (JSON.parse(json || '[]')).join(', ') } catch { return '' } }
const list = (json) => { try { return JSON.parse(json || '[]') } catch { return [] } }
const toJson = (text) => JSON.stringify(text.split(',').map((s) => s.trim()).filter(Boolean))

const BLANK = {
  name: '', queries: '', countries: [], min_salary: '', salary_disclosed_only: false,
  full_time: true, contract: true, remote_only: false, sources: '',
  fit_threshold: 70, max_analyze: 25, interval_minutes: 1440, active: true,
}

function fromRow(p) {
  let types = []
  try { types = JSON.parse(p.employment_types_json || '[]') } catch { types = [] }
  return {
    name: p.name || '', queries: csv(p.queries_json), countries: list(p.countries_json),
    min_salary: p.min_salary ?? '', salary_disclosed_only: !!p.salary_disclosed_only,
    full_time: types.includes('full_time'), contract: types.includes('contract'),
    remote_only: !!p.remote_only, sources: csv(p.sources_json),
    fit_threshold: p.fit_threshold, max_analyze: p.max_analyze,
    interval_minutes: p.interval_minutes, active: !!p.active,
  }
}

// Falls back to the existing/default value (rather than corrupting the search with a
// null/NaN/silent zero) whenever the raw input is blank or not a finite number.
function numberOr(raw, fallbackRaw) {
  const n = raw === '' || raw === null || raw === undefined ? NaN : Number(raw)
  if (Number.isFinite(n)) return n
  const fb = Number(fallbackRaw)
  return Number.isFinite(fb) ? fb : null
}

function toPayload(f, initial) {
  const types = [f.full_time && 'full_time', f.contract && 'contract'].filter(Boolean)
  return {
    name: f.name, queries_json: toJson(f.queries), countries_json: JSON.stringify(f.countries),
    min_salary: f.min_salary === '' ? null : numberOr(f.min_salary, initial.min_salary),
    salary_disclosed_only: f.salary_disclosed_only ? 1 : 0,
    employment_types_json: JSON.stringify(types),
    remote_only: f.remote_only ? 1 : 0, sources_json: toJson(f.sources),
    fit_threshold: numberOr(f.fit_threshold, initial.fit_threshold),
    max_analyze: numberOr(f.max_analyze, initial.max_analyze),
    interval_minutes: numberOr(f.interval_minutes, initial.interval_minutes),
    active: f.active ? 1 : 0,
  }
}

function SearchForm({ initial, onSubmit, submitLabel, onCancel }) {
  const [f, setF] = useState(initial)
  const [missing, setMissing] = useState(false)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  const grid = { display: 'grid', gap: 'var(--s4)', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))' }
  return (
    <form onSubmit={(e) => {
      e.preventDefault()
      if (!f.countries.length) { setMissing(true); return }
      onSubmit(toPayload(f, initial))
    }} className="stack-lg">
      <fieldset className="stack" style={{ border: 'none', padding: 0, margin: 0 }}>
        <legend className="visually-hidden">What to look for</legend>
        <div style={grid}>
          <Field label="Name"><input value={f.name} onChange={set('name')} required placeholder="For example: Data roles in Spain" /></Field>
          <Field label="Job titles or keywords" hint="Separate with commas.">
            <input value={f.queries} onChange={set('queries')} placeholder="data engineer, analytics lead" />
          </Field>
          <div className="field">
            <span>Countries</span>
            <CountryPicker value={f.countries} onChange={(countries) => { setF({ ...f, countries }); setMissing(false) }} />
            <small className={missing ? 'hint bad' : 'hint'}>{missing ? 'Choose at least one country.' : 'One search across all of them.'}</small>
          </div>
          <Field label="Job sites" hint="Leave blank to use every site.">
            <input value={f.sources} onChange={set('sources')} placeholder="adzuna, reed" />
          </Field>
        </div>

      </fieldset>

      <fieldset className="stack" style={{ border: 'none', padding: 0, margin: 0 }}>
        <legend style={{ padding: 0, marginBottom: 'var(--s2)', fontWeight: 500 }}>Filters</legend>
        <div style={grid}>
          <Field label="Minimum salary" hint="Leave blank for no minimum.">
            <input type="number" min="0" step="1000" value={f.min_salary} onChange={set('min_salary')} />
          </Field>
          <div className="stack" style={{ gap: 'var(--s2)', alignContent: 'end' }}>
            <Check checked={f.salary_disclosed_only} onChange={set('salary_disclosed_only')}>Only ads that show a salary</Check>
            <Check checked={f.remote_only} onChange={set('remote_only')}>Fully remote only</Check>
          </div>
          <div className="stack" style={{ gap: 'var(--s2)', alignContent: 'end' }}>
            <Check checked={f.full_time} onChange={set('full_time')}>Permanent roles</Check>
            <Check checked={f.contract} onChange={set('contract')}>Contract roles</Check>
          </div>
        </div>
      </fieldset>

      <fieldset className="stack" style={{ border: 'none', padding: 0, margin: 0 }}>
        <legend style={{ padding: 0, marginBottom: 'var(--s2)', fontWeight: 500 }}>Scoring and schedule</legend>
        <div style={grid}>
          <Field label="Highlight jobs scoring at least"
                 hint="Changes what stands out in Matches. It never starts an application on its own.">
            <input type="number" min="0" max="100" step="1" value={f.fit_threshold} onChange={set('fit_threshold')} />
          </Field>
          <Field label="Ads to score per run" hint="Each one scored costs a few AI calls.">
            <input type="number" min="1" step="1" value={f.max_analyze} onChange={set('max_analyze')} />
          </Field>
          <Field label="Run every (minutes)" hint={every(f.interval_minutes) ? `${every(f.interval_minutes)}. 1440 is once a day.` : '1440 is once a day.'}>
            <input type="number" min="1" step="1" value={f.interval_minutes} onChange={set('interval_minutes')} />
          </Field>
          <div style={{ alignSelf: 'end', paddingBottom: 8 }}>
            <Check checked={f.active} onChange={set('active')}>Run on schedule</Check>
          </div>
        </div>
      </fieldset>

      <div className="row">
        <button className="primary" type="submit">{submitLabel}</button>
        {onCancel && <button type="button" onClick={onCancel}>Cancel</button>}
      </div>
    </form>
  )
}


export default function Searches() {
  const { param } = useHashRoute()
  const [profiles, setProfiles] = useState(null)
  const [companies, setCompanies] = useState([])
  const [runs, setRuns] = useState([])
  const [error, setError] = useState('')
  const [creating, setCreating] = useState(param === 'new')
  const [openId, setOpenId] = useState(null)
  const [note, setNote] = useState(null)

  const [seenParam, setSeenParam] = useState(param)
  if (param !== seenParam) { setSeenParam(param); if (param === 'new') setCreating(true) }

  const load = () => Promise.all([get('/api/profiles'), get('/api/companies'), get('/api/runs')]).then(
    ([p, c, r]) => { setProfiles(p); setCompanies(c); setRuns(r); setError('') },
    (e) => setError(`Your searches couldn't load: ${e.message}`),
  )
  useEffect(() => { load() }, [])
  // While a search runs, check back so its row flips from Stop to Run now on its own.
  const anyRunning = runs.some((r) => r.running)
  useEffect(() => {
    if (!anyRunning) return
    const id = setInterval(load, 5000)
    return () => clearInterval(id)
  }, [anyRunning])

  const create = async (payload) => {
    setError('')
    try {
      await post('/api/profiles', payload)
      setCreating(false)
      setNote({ tone: 'ok', text: `"${payload.name}" is saved. Choose Run now to fetch ads straight away, or wait for its schedule.` })
      if (param === 'new') window.history.replaceState(null, '', '#/searches')
      load(); refreshSetup()
    } catch (e) { setError(`The search wasn't saved: ${e.message}`) }
  }
  const update = (id) => async (payload) => {
    setError('')
    try { await put(`/api/profiles/${id}`, payload); setOpenId(null); load() }
    catch (e) { setError(`Your changes weren't saved: ${e.message}`) }
  }
  async function runNow(p) {
    setNote(null)
    try {
      const res = await post(`/api/profiles/${p.id}/run`)
      setNote(res.started
        ? { tone: 'ok', text: `"${p.name}" is running. Scored jobs appear under Matches as they come in.` }
        : { tone: 'warn', text: `"${p.name}" didn't start: ${res.reason}.` })
      setTimeout(load, 1500)
    } catch (e) { setNote({ tone: 'bad', text: `"${p.name}" couldn't start: ${e.message}` }) }
  }

  async function stopRun(p) {
    setNote(null)
    try {
      const res = await post(`/api/profiles/${p.id}/cancel`)
      setNote(res.stopped
        ? { tone: 'ok', text: `"${p.name}" was stopped. Jobs it had already scored stay under Matches.` }
        : { tone: 'warn', text: `"${p.name}" wasn't running.` })
      setTimeout(load, 1000)
    } catch (e) { setNote({ tone: 'bad', text: `"${p.name}" couldn't be stopped: ${e.message}` }) }
  }

  const searchSort = useSort(profiles || [], {
    search: (p) => p.name, where: (p) => describe(list(p.countries_json)),
    schedule: (p) => (p.active ? p.interval_minutes : null),
    last: (p) => runs.find((r) => r.profile_id === p.id)?.started,
  }, { key: '', dir: 'desc' }, { text: ['search', 'where'] })

  return (
    <>
      <PageHead title="Searches"
                actions={!creating && <button className="primary" onClick={() => setCreating(true)}>New search</button>}>
        Saved searches fetch job ads on a schedule and score each one against your career
        record. The best show up under Matches.
      </PageHead>

      <ErrorNote>{error}</ErrorNote>
      {note && <div style={{ marginBottom: 'var(--s4)' }}><Note tone={note.tone}>{note.text}</Note></div>}

      {creating && (
        <Section title="New search">
          <Panel>
            <SearchForm initial={BLANK} onSubmit={create} submitLabel="Save search"
                        onCancel={() => setCreating(false)} />
          </Panel>
        </Section>
      )}

      <Section title="Your searches">
        {profiles === null && !error && <Loading />}
        {profiles?.length === 0 && !creating && (
          <Empty title="You have no searches yet.">
            Create one to have jobagent look for jobs for you. <button className="link" onClick={() => setCreating(true)}>New search</button>
          </Empty>
        )}
        {profiles?.length > 0 && (
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr><th style={{ width: 40 }}><span className="visually-hidden">Details</span></th>
                  {searchSort.head('search', 'Search')}{searchSort.head('where', 'Where')}{searchSort.head('schedule', 'Schedule')}{searchSort.head('last', 'Last run')}<th /></tr>
              </thead>
              <tbody>
                {searchSort.shown.map((p) => {
                  const open = openId === p.id
                  const last = runs.find((r) => r.profile_id === p.id)
                  return (
                    <Fragment key={p.id}>
                      <tr className={open ? 'expanded' : ''}>
                        <td><ExpandToggle open={open} label={p.name} onClick={() => setOpenId(open ? null : p.id)} /></td>
                        <td className="wide">
                          <div className="title">{p.name}</div>
                          <div className="sub">{csv(p.queries_json) || 'No keywords'}</div>
                        </td>
                        <td data-label="Where">{describe(list(p.countries_json)) || 'Anywhere'}</td>
                        <td data-label="Schedule">{p.active ? every(p.interval_minutes) : <span className="muted">Paused</span>}</td>
                        <td data-label="Last run">{last ? (last.finished ? when(last.started) : last.running ? <span className="warn">Running now</span> : <span className="muted">Interrupted</span>) : <span className="muted">Never</span>}</td>
                        <td className="act">
                          <div className="row" style={{ justifyContent: 'flex-end' }}>
                            <button onClick={() => setOpenId(open ? null : p.id)}>{open ? 'Close' : 'Edit'}</button>
                            {last?.running
                              ? <button className="danger" onClick={() => stopRun(p)}>Stop</button>
                              : <button onClick={() => runNow(p)}>Run now</button>}
                          </div>
                        </td>
                      </tr>
                      {open && (
                        <tr className="detail"><td colSpan={6}>
                          <div style={{ paddingTop: 'var(--s4)' }}>
                            <SearchForm initial={fromRow(p)} onSubmit={update(p.id)} submitLabel="Save changes"
                                        onCancel={() => setOpenId(null)} />
                          </div>
                        </td></tr>
                      )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Companies companies={companies} onAdded={load} onError={setError} />
      <RunHistory runs={runs} profiles={profiles || []} />
    </>
  )
}

function Companies({ companies, onAdded, onError }) {
  const companySort = useSort(companies, {
    company: (c) => c.name, system: (c) => c.ats_type, board: (c) => c.board_token,
  }, { key: 'company', dir: 'asc' }, { text: ['company', 'system', 'board'] })
  const [company, setCompany] = useState({ name: '', ats_type: 'greenhouse', board_token: '' })
  const addCompany = async (e) => {
    e.preventDefault()
    try {
      await post('/api/companies', company)
      setCompany({ ...company, name: '', board_token: '' })
      onAdded()
    } catch (er) { onError(`The company wasn't added: ${er.message}`) }
  }
  return (
    <Section title="Company job boards"
             intro="Watch a company's own careers page as well as the job sites. The board name is the company's part of its careers address, for example acme in boards.greenhouse.io/acme.">
      {companies.length > 0 && (
        <div className="table-wrap" style={{ marginBottom: 'var(--s4)' }}>
          <table className="data">
            <thead><tr>{companySort.head('company', 'Company')}{companySort.head('system', 'Careers system')}{companySort.head('board', 'Board name')}</tr></thead>
            <tbody>
              {companySort.shown.map((c) => (
                <tr key={c.id}>
                  <td className="wide"><span className="title">{c.name}</span></td>
                  <td data-label="Careers system" style={{ textTransform: 'capitalize' }}>{c.ats_type}</td>
                  <td data-label="Board name">{c.board_token}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <form onSubmit={addCompany} className="row" style={{ alignItems: 'flex-end', gap: 'var(--s3)' }}>
        <Field label="Company">
          <input value={company.name} required onChange={(e) => setCompany({ ...company, name: e.target.value })} />
        </Field>
        <Field label="Careers system">
          <select value={company.ats_type} onChange={(e) => setCompany({ ...company, ats_type: e.target.value })}>
            {[['greenhouse', 'Greenhouse'], ['lever', 'Lever'], ['ashby', 'Ashby'], ['workable', 'Workable']]
              .map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </Field>
        <Field label="Board name">
          <input value={company.board_token} required placeholder="acme"
                 onChange={(e) => setCompany({ ...company, board_token: e.target.value })} />
        </Field>
        <button type="submit">Add company</button>
      </form>
    </Section>
  )
}

// What the last runs fetched, per job site, and every run with its numbers.
function RunHistory({ runs, profiles }) {
  const names = Object.fromEntries(profiles.map((p) => [p.id, p.name]))
  // The newest run that actually produced a breakdown by site. An interrupted run
  // finishes with no counts; skipping it is the difference between stale numbers shown
  // as fresh and the last real numbers, dated.
  const latestCounted = runs.find((r) => r.finished && Object.keys(r.counts || {}).length > 0)
  const newest = runs[0]
  const stale = latestCounted && newest && latestCounted.id !== newest.id
  const sources = Object.entries(latestCounted?.counts || {}).filter(([k]) => k !== '_totals')
  const errorsFor = (name) => (latestCounted?.errors || []).filter((e) => e.startsWith(`${name}: `))
  const siteSort = useSort(sources, {
    site: ([n]) => n, fetched: ([, c]) => c.fetched ?? 0, new: ([, c]) => c.new ?? 0,
    state: ([n, c]) => (c.skipped ? 'skipped' : errorsFor(n).length ? 'error' : 'worked'),
  }, { key: '', dir: 'desc' }, { text: ['site', 'state'] })
  const total = (r, k) => r.counts?._totals?.[k] ?? 0
  const runSort = useSort(runs, {
    when: (r) => r.started, search: (r) => r.profile_name || names[r.profile_id] || '',
    filtered: (r) => total(r, 'filtered'), read: (r) => total(r, 'analyzed'), scored: (r) => total(r, 'scored'),
  }, { key: 'when', dir: 'desc' }, { text: ['search'] })
  if (!runs.length) return null

  return (
    <Section title="Run history">
      {sources.length > 0 && (
        <div className="stack" style={{ marginBottom: 'var(--s5)' }}>
          <h3>Job sites on the run of {when(latestCounted.started)}</h3>
          {stale && (
            <p className="small muted">
              A newer run started since but didn't finish, so these are the last complete
              numbers. Run a search to refresh them.
            </p>
          )}
          <div className="table-wrap">
            <table className="data">
              <thead><tr>{siteSort.head('site', 'Site')}{siteSort.head('fetched', 'Fetched', 'n')}{siteSort.head('new', 'New', 'n')}{siteSort.head('state', 'State')}</tr></thead>
              <tbody>
                {siteSort.shown.map(([name, c]) => {
                  const errs = errorsFor(name)
                  return (
                    <tr key={name}>
                      <td className="wide"><span className="title">{name}</span></td>
                      <td className="n" data-label="Fetched">{c.fetched ?? 0}</td>
                      <td className="n" data-label="New">{c.new ?? 0}</td>
                      <td data-label="State" title={errs[0] || undefined}>
                        {c.skipped ? <span className="muted">Skipped: {c.skipped}</span>
                          : errs.length ? <span className="bad">Error</span> : <span className="ok">Worked</span>}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <details>
        <summary>Every run ({runs.length})</summary>
        <div className="table-wrap">
          <table className="data">
            <thead><tr>{runSort.head('when', 'When')}{runSort.head('search', 'Search')}{runSort.head('filtered', 'Filtered out', 'n')}{runSort.head('read', 'Read', 'n')}{runSort.head('scored', 'Scored', 'n')}</tr></thead>
            <tbody>
              {runSort.shown.map((r) => {
                const t = r.counts?._totals || {}
                return (
                  <tr key={r.id}>
                    <td className="wide">
                      {when(r.started)}{!r.finished && <span className="warn">{r.running ? ' (running)' : ' (interrupted)'}</span>}
                      {(r.errors || []).map((e, i) => <div key={i} className="small bad">{e}</div>)}
                    </td>
                    <td data-label="Search">{r.profile_name || names[r.profile_id] || `Search ${r.profile_id}`}</td>
                    <td className="n" data-label="Filtered out">{t.filtered ?? 0}</td>
                    <td className="n" data-label="Read">{t.analyzed ?? 0}</td>
                    <td className="n" data-label="Scored">{t.scored ?? 0}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </details>
    </Section>
  )
}
