// Where a job is on its way from an ad to an interview, read off the statuses the server
// uses. One table so that every screen draws the same job at the same place.
//
// Server statuses (applications): pending, generating, scored, queued, ready,
// critics_unresolved, approved, needs_manual, applied, interviewing, offer, rejected,
// rejected_by_me, expired, failed, cv_failed, analysis_failed, cancelled.
// Job states (jobs with no application yet): new, analyzed, filtered.

export const STAGES = ['Found', 'Matched', 'CV ready', 'Sent', 'Interview']

export const FOUND = 0
export const MATCHED = 1
export const CV_READY = 2
export const SENT = 3
export const INTERVIEW = 4

// tone: 'current' (the normal case), 'working' (something is being written for it),
// 'attention' (it needs the user before it can move), 'problem' (it did not finish),
// 'closed' (it stopped here for good), 'won' (an offer).
const BY_STATUS = {
  new: { stage: FOUND, tone: 'current', label: 'Found' },
  filtered: { stage: FOUND, tone: 'closed', label: 'Filtered out' },
  analyzed: { stage: MATCHED, tone: 'current', label: 'Scored' },
  scored: { stage: MATCHED, tone: 'current', label: 'Scored' },
  analysis_failed: { stage: FOUND, tone: 'problem', label: "Couldn't read the ad" },
  failed: { stage: MATCHED, tone: 'problem', label: "Didn't finish" },
  cv_failed: { stage: MATCHED, tone: 'problem', label: "CV didn't finish" },
  cancelled: { stage: MATCHED, tone: 'problem', label: 'Stopped' },
  queued: { stage: CV_READY, tone: 'attention', label: 'Ready for you' },
  ready: { stage: CV_READY, tone: 'attention', label: 'Ready for you' },
  critics_unresolved: { stage: CV_READY, tone: 'flag', label: 'Needs a look' },
  approved: { stage: CV_READY, tone: 'current', label: 'Approved, not sent' },
  needs_manual: { stage: CV_READY, tone: 'current', label: 'Send it yourself' },
  rejected_by_me: { stage: CV_READY, tone: 'closed', label: 'You passed' },
  expired: { stage: CV_READY, tone: 'closed', label: 'Ad closed' },
  applied: { stage: SENT, tone: 'current', label: 'Sent' },
  rejected: { stage: SENT, tone: 'closed', label: 'Turned down' },
  interviewing: { stage: INTERVIEW, tone: 'current', label: 'Interviewing' },
  offer: { stage: INTERVIEW, tone: 'won', label: 'Offer' },
}

// `pending` and `generating` mean two different things depending on whether the ad has
// been scored yet: before a score, the ad is being read; after, the CV is being written.
export function stageOf(status, { scored = false } = {}) {
  if (status === 'pending' || status === 'generating') {
    return scored
      ? { stage: MATCHED, tone: 'working', label: 'Writing CV and letter' }
      : { stage: FOUND, tone: 'working', label: 'Reading the ad' }
  }
  return BY_STATUS[status] || { stage: FOUND, tone: 'current', label: status ? humanize(status) : 'Found' }
}

export function statusLabel(status, opts) {
  return stageOf(status, opts).label
}

export function humanize(s) {
  const t = String(s).replace(/_/g, ' ')
  return t.charAt(0).toUpperCase() + t.slice(1)
}

export const IN_FLIGHT = new Set(['pending', 'generating'])
export const FAILED = new Set(['failed', 'cv_failed', 'analysis_failed', 'cancelled'])
