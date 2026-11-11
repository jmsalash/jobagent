import { humanize } from './stages.js'

// Pieces of a finished CV and letter that more than one screen shows.

const REVIEWER = {
  authenticity: { name: 'Accuracy check', about: 'Is everything in the CV backed by your career record?' },
  recruiter: { name: 'Recruiter read', about: 'Would a recruiter for this ad shortlist it?' },
}

const noteText = (n) => (typeof n === 'string' ? n : n?.note || '')

export function ReviewerNotes({ critiques }) {
  const list = critiques || []
  if (!list.length) return null
  return (
    <div className="stack">
      <h3>Reviewer notes</h3>
      {list.map((c) => {
        const who = REVIEWER[c.critic] || { name: humanize(c.critic) }
        const notes = (c.notes || []).map(noteText).filter(Boolean)
        return (
          <div key={c.critic} className="stack" style={{ gap: 'var(--s1)' }}>
            <div className="row">
              <strong style={{ fontWeight: 500 }}>{who.name}</strong>
              <span className={c.passed ? 'ok small' : 'warn small'}>
                {c.passed ? 'Happy with it' : 'Has concerns'}
              </span>
            </div>
            {who.about && <span className="small muted">{who.about}</span>}
            {notes.length > 0 && (
              <ul className="bullets small">{notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
            )}
          </div>
        )
      })}
    </div>
  )
}

export function CvChanges({ tailoring }) {
  if (!tailoring) return null
  const applied = tailoring.applied || []
  const failed = tailoring.failed || []
  if (!applied.length && !failed.length) return null
  return (
    <details>
      <summary>
        What was changed in your CV ({applied.length} made
        {failed.length ? `, ${failed.length} couldn't be made` : ''})
      </summary>
      <ul className="bullets small">
        {applied.map((c, i) => <li key={i}>{c}</li>)}
        {failed.map((c, i) => <li key={`f${i}`} className="warn">Not made: {c}</li>)}
      </ul>
    </details>
  )
}

export function Downloads({ row }) {
  const hasCv = row?.cv_path || row?.pdf_path
  const hasLetter = !!row?.cover_letter?.trim()
  if (!hasCv && !hasLetter) return null
  return (
    <div className="stack" style={{ gap: 'var(--s1)' }}>
      {hasCv && (
        <div className="row" style={{ gap: 'var(--s3)' }}>
          <span className="small muted">Download your CV</span>
          {row.pdf_path && <a href={`/api/packs/${row.id}/cv.pdf`}>PDF</a>}
          {row.cv_path && <a href={`/api/packs/${row.id}/cv.docx`}>Word</a>}
        </div>
      )}
      {hasLetter && (
        <div className="row" style={{ gap: 'var(--s3)' }}>
          <span className="small muted">Download your cover letter</span>
          <a href={`/api/packs/${row.id}/letter.pdf`}>PDF</a>
          <a href={`/api/packs/${row.id}/letter.txt`}>Text</a>
        </div>
      )}
      {hasLetter && (
        <span className="small muted">The letter downloads as last saved: save your edits first.</span>
      )}
    </div>
  )
}
