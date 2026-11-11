import { useState } from 'react'
import { post } from './api.js'

// Opens LinkedIn's own job search in jobagent's browser window. They search there; every
// job has a "+ jobagent" button that sends it here to be scored.
export default function LinkedInButton({ className = '' }) {
  const [state, setState] = useState('')
  async function open() {
    setState('opening')
    try { await post('/api/linkedin/open'); setState('open') }
    catch (e) { setState(e.message) }
  }
  return (
    <span className="row" style={{ gap: 'var(--s2)' }}>
      <button className={className} disabled={state === 'opening'} onClick={open}>Find jobs on LinkedIn</button>
      {state === 'open' && <span className="small muted">Open in jobagent's browser window. Press + jobagent on any job to have it scored.</span>}
      {state && !['open', 'opening'].includes(state) && <span className="small bad">{state}</span>}
    </span>
  )
}
