import LinkedInButton from '../LinkedInButton.jsx'
import { navigate, useHashRoute } from '../router.jsx'
import { PageHead, Segmented } from '../ui.jsx'
import ScoredJobs from './matches/ScoredJobs.jsx'
import AllJobs from './matches/AllJobs.jsx'

// Two views of the same jobs: the scored ones worth a decision, and every ad the
// searches ever fetched (#/matches/all), including what the filters cut.
export default function Matches() {
  const { param } = useHashRoute()
  const showAll = param === 'all'
  return (
    <>
      <PageHead title="Matches"
                actions={
                  <Segmented label="Which jobs" value={showAll ? 'all' : 'scored'}
                             onChange={(v) => navigate(v === 'all' ? '#/matches/all' : '#/matches')}
                             options={[{ value: 'scored', label: 'Worth a look' },
                                       { value: 'all', label: 'Show all found jobs' }]} />
                }>
        {showAll
          ? 'Every ad your searches fetched, best ranked first. Searches only score the top of this list; score anything they skipped.'
          : 'Jobs scored against your career record, best first. Nothing is written until you choose Start application.'}
      </PageHead>
      <div className="row" style={{ marginBottom: 'var(--s4)' }}><LinkedInButton /></div>
      {showAll ? <AllJobs /> : <ScoredJobs />}
    </>
  )
}
