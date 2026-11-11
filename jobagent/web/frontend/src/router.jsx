import { useEffect, useState } from 'react'

export function navigate(hash) { window.location.hash = hash }

// Old addresses, from before the screens were renamed. Bookmarks and links written into
// notes keep working; the id after the slash, where there is one, is carried across.
const MOVED = {
  dashboard: 'home',
  queue: 'review',
  scored: 'matches',
  alljobs: 'matches/all',
  tracker: 'applications',
  profiles: 'searches',
  ondemand: 'new',
}

function read() {
  const raw = window.location.hash.replace(/^#\/?/, '') || ''
  const [route, ...rest] = raw.split('/')
  if (MOVED[route]) {
    const target = MOVED[route]
    const next = rest.length && !target.includes('/') ? `${target}/${rest.join('/')}` : target
    window.history.replaceState(null, '', `#/${next}`)
    return next
  }
  return raw
}

export function useHashRoute() {
  const [raw, setRaw] = useState(read)
  useEffect(() => {
    const onChange = () => setRaw(read())
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  const [route, param] = raw.split('/')
  return { route: route || 'home', param }
}
