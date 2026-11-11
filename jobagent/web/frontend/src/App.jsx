import { useEffect, useRef } from 'react'
import { navigate, useHashRoute } from './router.jsx'
import { refreshSetup, useSetup } from './setup.js'
import Home from './pages/Home.jsx'
import Welcome from './pages/Welcome.jsx'
import Career from './pages/Career.jsx'
import Searches from './pages/Searches.jsx'
import Matches from './pages/Matches.jsx'
import Review from './pages/Review.jsx'
import Applications from './pages/Applications.jsx'
import NewCv from './pages/NewCv.jsx'
import Settings from './pages/Settings.jsx'
import Activity from './Activity.jsx'

const TABS = [
  ['home', 'Home', Home],
  ['matches', 'Matches', Matches],
  ['review', 'Pending', Review],
  ['searches', 'Searches', Searches],
  ['applications', 'Applications', Applications],
  ['career', 'My career', Career],
]
const OTHER = { new: ['New application', NewCv], welcome: ['Welcome', Welcome], settings: ['Settings', Settings] }

export default function App() {
  const { route } = useHashRoute()
  const setup = useSetup()
  const sent = useRef(false)

  useEffect(() => { refreshSetup() }, [])

  // First visit: nothing can be scored or written until there is a career record, so
  // that is where the app starts. Only on load; after that the user goes where they like.
  useEffect(() => {
    if (sent.current || setup.status === 'loading') return
    sent.current = true
    if (setup.status === 'ok' && setup.data && !setup.data.career && route !== 'welcome') {
      navigate('#/welcome')
    }
  }, [setup, route])

  const tab = TABS.find(([key]) => key === route)
  const [title, Page] = tab ? [tab[1], tab[2]] : OTHER[route] || ['Home', Home]
  const onboarding = route === 'welcome' && setup.data && !setup.data.career

  useEffect(() => { document.title = `${title} | jobagent` }, [title])
  useEffect(() => { window.scrollTo(0, 0) }, [route])

  return (
    <div className="shell">
      <a className="skip" href="#main" onClick={(e) => {
        e.preventDefault(); document.getElementById('main')?.focus()
      }}>Skip to content</a>
      <header className="topbar">
        <a className="brand" href="#/home" aria-label="jobagent, go to Home">
          <span className="brand-mark" aria-hidden="true"><i /><i /><i /><i /><i /></span>
          jobagent
        </a>
        {!onboarding && (
          <>
            <nav className="nav" aria-label="Main">
              {TABS.map(([key, label]) => (
                <a key={key} href={`#/${key}`} aria-current={route === key ? 'page' : undefined}>
                  {label}
                </a>
              ))}
            </nav>
            <a className="settings-link" href="#/settings" aria-current={route === 'settings' ? 'page' : undefined}>Settings</a>
            <a className="button primary new-cv" href="#/new"
               aria-current={route === 'new' ? 'page' : undefined}>New application</a>
          </>
        )}
      </header>
      <main id="main" tabIndex={-1} style={{ outline: 'none' }}>
        <Page key={route} />
      </main>
      <Activity />
    </div>
  )
}
