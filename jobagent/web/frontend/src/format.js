// SQLite CURRENT_TIMESTAMP is UTC with no zone marker. Read it as UTC and show it in the
// user's own time, rather than letting "2026-11-11 09:17" be misread as local.
export function parseUtc(s) {
  if (!s) return null
  const iso = String(s).replace(' ', 'T')
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`)
  return Number.isNaN(d.getTime()) ? null : d
}

const dayFmt = new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short' })
const timeFmt = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit' })

export function when(s) {
  const d = parseUtc(s)
  if (!d) return null
  const today = new Date()
  const yesterday = new Date(today); yesterday.setDate(today.getDate() - 1)
  const same = (a, b) => a.toDateString() === b.toDateString()
  const day = same(d, today) ? 'Today' : same(d, yesterday) ? 'Yesterday' : dayFmt.format(d)
  return `${day}, ${timeFmt.format(d)}`
}

export function plural(n, one, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`
}

export function money(currency, min, max) {
  const f = (n) => (n == null || n === '' ? null : Number(n).toLocaleString())
  const lo = f(min)
  const hi = f(max)
  const range = lo && hi ? `${lo} to ${hi}` : lo || hi || ''
  return [currency, range].filter(Boolean).join(' ') || null
}

export function every(minutes) {
  const m = Number(minutes)
  if (!Number.isFinite(m) || m <= 0) return null
  if (m % 1440 === 0) return m === 1440 ? 'Daily' : `Every ${m / 1440} days`
  if (m % 60 === 0) return m === 60 ? 'Hourly' : `Every ${m / 60} hours`
  return `Every ${m} minutes`
}

export function scoreTone(score, threshold = 70) {
  if (score == null) return 'lo'
  if (score >= threshold) return 'hi'
  if (score >= threshold - 20) return 'mid'
  return 'lo'
}

// Where an ad came from, in words. 'ondemand' is an ad the user added themselves.
export function sourceLabel(source) {
  if (!source) return null
  return source === 'ondemand' ? 'Added by you' : `From ${source}`
}

export const REMOTE_LABEL = { remote: 'Remote', hybrid: 'Hybrid', onsite: 'On site', unclear: "Doesn't say" }
export const EMPLOY_LABEL = { full_time: 'Permanent', contract: 'Contract', unclear: "Doesn't say" }
