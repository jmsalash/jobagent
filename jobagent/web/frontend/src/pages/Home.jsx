import { useEffect, useState } from 'react'
import { stageRank, useSort } from '../sort.jsx'
import { get, post } from '../api.js'
import { useSetup } from '../setup.js'
import { StageSummary } from '../StageTrack.jsx'
import StageTrack from '../StageTrack.jsx'
import { every, plural, when } from '../format.js'
import { Empty, ErrorNote, Note, PageHead, Score, Section } from '../ui.jsx'
import Patterns from '../Patterns.jsx'
import './Home.css'

async function fetchHome() {
  // One request for the counts and lists, plus the two the run panel needs.
  const [home, profiles, runs] = await Promise.all([
    get('/api/home'), get('/api/profiles'), get('/api/runs'),
  ])
  const c = home.counts
  return {
    counts: [c.found, c.matched, c.to_review, c.sent, c.interviews],
    review: home.review,
    busy: home.busy, profiles, runs,
  }
}

export default function Home() {
  const setup = useSetup()
  const [data, setData] = useState(null)
  const [patterns, setPatterns] = useState([])
  const loadPatterns = () => get('/api/insights').then((i) => setPatterns(i.patterns || []), () => setPatterns([]))
  const [error, setError] = useState('')
  const [runNote, setRunNote] = useState(null)

  function load() {
    fetchHome().then(
      (d) => { setData(d); setError('') },
      (e) => setError(`Home couldn't load: ${e.message}. Check the app is running, then reload.`),
    )
    // Separate: a failure here must never take the rest of the page with it.
    loadPatterns()
  }
  useEffect(() => { load() }, [])
  // Refreshed when they come back to this tab: jobs added from LinkedIn or by a search
  // run meanwhile show up without a reload.
  useEffect(() => {
    const onBack = () => { if (document.visibilityState === 'visible') load() }
    window.addEventListener('focus', onBack)
    document.addEventListener('visibilitychange', onBack)
    return () => { window.removeEventListener('focus', onBack); document.removeEventListener('visibilitychange', onBack) }
  }, [])

  async function runNow(p) {
    setRunNote(null)
    try {
      const res = await post(`/api/profiles/${p.id}/run`)
      setRunNote(res.started
        ? { tone: 'ok', text: `"${p.name}" is running. New matches appear under Matches as they are scored.` }
        : { tone: 'warn', text: `"${p.name}" didn't start: ${res.reason}.` })
      setTimeout(load, 1500)
    } catch (e) { setRunNote({ tone: 'bad', text: `"${p.name}" couldn't start: ${e.message}` }) }
  }

  const s = setup.data
  const incomplete = setup.status === 'ok' && s && (!s.career || !s.searches)

  const lastRun = (p) => data?.runs.find((r) => r.profile_id === p.id)
  const review = useSort(data?.review || [], {
    job: (r) => r.title || '', stage: (r) => stageRank(r.status, { scored: true }), fit: (r) => r.fit?.score,
  }, { key: '', dir: 'desc' }, { text: ['job'] })
  const searches = useSort(data?.profiles || [], {
    search: (p) => p.name || '',
    last: (p) => lastRun(p)?.started,
    scored: (p) => { const l = lastRun(p); return l ? (l.counts?._totals?.scored ?? l.scored_count ?? 0) : null },
  }, { key: '', dir: 'desc' }, { text: ['search'] })

  return (
    <>
      <PageHead title={s?.name ? `Hello, ${s.name.split(' ')[0]}` : 'Home'}>
        {incomplete ? 'A couple of things to set up, then jobagent can start finding and applying for jobs with you.'
          : 'What needs you next.'}
      </PageHead>

      {incomplete && <Checklist setup={s} />}
      <ErrorNote>{error}</ErrorNote>

      {data && !incomplete && (
        <Section title="Where your jobs are">
          <div className="home-summary">
            <StageSummary counts={data.counts}
                          links={['#/matches/all', '#/matches', '#/review', '#/applications', '#/applications']} />
          </div>
        </Section>
      )}

      {data && (data.review.length > 0 || data.busy.length > 0 || !incomplete) && (
        <Section title="Waiting for you"
                 actions={data.review.length > 0 && <a href="#/review">See all {data.review.length}</a>}>
          {data.busy.length > 0 && (
            <p className="small muted" style={{ marginBottom: 'var(--s3)' }}>
              {plural(data.busy.length, 'CV and letter is', 'CVs and letters are')} being written now.{' '}
              <a href="#/review">Follow progress</a>
            </p>
          )}
          {data.review.length === 0 ? (
            <Empty title="Nothing to review right now.">
              Pick a job from <a href="#/matches">Matches</a> and choose Start application, or start a{' '}
              <a href="#/new">new application</a> for an ad you found yourself.
            </Empty>
          ) : (
            <div className="table-wrap">
              <table className="data">
                <thead><tr>{review.head('job', 'Job')}{review.head('stage', 'Stage')}{review.head('fit', 'Fit', 'n')}<th /></tr></thead>
                <tbody>
                  {review.shown.slice(0, 6).map((r) => (
                    <tr key={r.id}>
                      <td className="wide">
                        <div className="title">{r.title || 'Untitled role'}</div>
                        <div className="sub">{r.company || 'Company not given'}</div>
                      </td>
                      <td><StageTrack status={r.status} scored /></td>
                      <td className="n"><Score value={r.fit?.score} /></td>
                      <td className="act"><a className="button" href={`#/review/${r.id}`}>Review</a></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Section>
      )}

      {data && data.profiles.length > 0 && (
        <Section title="Your searches"
                 actions={<a href="#/searches">Manage searches</a>}>
          {runNote && <div style={{ marginBottom: 'var(--s3)' }}><Note tone={runNote.tone}>{runNote.text}</Note></div>}
          <div className="table-wrap">
            <table className="data">
              <thead><tr>{searches.head('search', 'Search')}{searches.head('last', 'Last run')}{searches.head('scored', 'Scored', 'n')}<th /></tr></thead>
              <tbody>
                {searches.shown.map((p) => {
                  const last = data.runs.find((r) => r.profile_id === p.id)
                  const t = last?.counts?._totals || {}
                  return (
                    <tr key={p.id}>
                      <td className="wide">
                        <div className="title">{p.name}</div>
                        <div className="sub">{p.active ? every(p.interval_minutes) : 'Paused'}</div>
                      </td>
                      <td data-label="Last run">
                        {last ? (last.finished ? when(last.started) : <span className="warn">Running now</span>)
                          : <span className="muted">Never</span>}
                      </td>
                      <td className="n" data-label="Scored">{last ? (t.scored ?? last.scored_count ?? 0) : '--'}</td>
                      <td className="act"><button onClick={() => runNow(p)}>Run now</button></td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </Section>
      )}

      <Patterns patterns={patterns} onChange={loadPatterns} />
    </>
  )
}

function Checklist({ setup }) {
  const items = [
    {
      done: setup.career, title: 'Add your career record',
      body: 'Upload your CV and tell jobagent what it leaves out. Everything it writes comes from this.',
      href: '#/welcome', cta: 'Upload your CV',
    },
    {
      done: setup.searches > 0, title: 'Set up your first job search',
      body: 'Choose roles and countries. It fetches ads on a schedule and scores each one against your record.',
      href: '#/searches/new', cta: 'Create a search', locked: !setup.career,
    },
  ]
  return (
    <Section title="Get set up">
      <ol className="checklist">
        {items.map((it, i) => (
          <li key={it.title} className={it.done ? 'done' : ''}>
            <span className="check-dot" aria-hidden="true">{it.done ? '' : i + 1}</span>
            <div className="stack" style={{ gap: 'var(--s1)' }}>
              <strong>{it.title}{it.done && <span className="visually-hidden"> (done)</span>}</strong>
              <span className="muted">{it.done ? 'Done.' : it.body}</span>
            </div>
            {!it.done && (
              <a className={`button ${it.locked ? '' : 'primary'}`} href={it.href}>{it.cta}</a>
            )}
          </li>
        ))}
      </ol>
      {setup.career && (
        <p className="small muted" style={{ marginTop: 'var(--s3)' }}>
          Found a job already? <a href="#/new">Start an application</a> without setting up a search.
        </p>
      )}
    </Section>
  )
}
