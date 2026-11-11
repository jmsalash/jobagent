// Which search the Matches page is looking at, shared by its two views so switching
// between "Worth a look" and "Show all found jobs" stays on the same search.
// '' means all searches; null means nothing chosen yet in this browser session.
const KEY = 'jobagent.matches.search'

export function chosenSearch() {
  const v = sessionStorage.getItem(KEY)
  return v === null ? null : v
}

export function chooseSearch(profileId) {
  sessionStorage.setItem(KEY, profileId == null ? '' : String(profileId))
}
