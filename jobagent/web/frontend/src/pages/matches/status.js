// Where a job's application has got to, shared by the scored list and the full list.

// Statuses meaning the decision this screen exists for has been made. Kept in step with
// db.HANDLED_STATUSES; such a row only shows when "show handled" is on.
export const HANDLED = new Set([
  'generating', 'pending', 'ready', 'queued', 'critics_unresolved', 'approved',
  'needs_manual', 'applied', 'interviewing', 'offer', 'rejected', 'rejected_by_me', 'expired',
])

export const WHERE_IT_WENT = {
  generating: ['Its CV and letter are being written.', '#/review'],
  pending: ['Waiting to start writing.', '#/review'],
  ready: ['Its CV and letter are waiting for you.', '#/review'],
  queued: ['Its CV and letter are waiting for you.', '#/review'],
  critics_unresolved: ['Its CV is written but needs a look.', '#/review'],
  approved: ['You approved it. Send it when ready.', '#/applications'],
  needs_manual: ['Waiting for you to send it yourself.', '#/applications'],
  applied: ['You sent this one.', '#/applications'],
  interviewing: ["You're interviewing for this one.", '#/applications'],
  offer: ['This one reached an offer.', '#/applications'],
  rejected: ['They turned this one down.', '#/applications'],
  rejected_by_me: ['You passed on this one.', '#/applications'],
  expired: ['The ad closed.', '#/applications'],
}
