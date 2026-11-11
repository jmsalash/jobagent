import { plural } from '../../format.js'
import { Note, Panel, Section } from '../../ui.jsx'

// A suggested addition to the record, built from facts the user has given. They already
// count everywhere; this is only about writing them into the record for good.
export default function Proposal({ pending, proposal, onDecide, onRetry }) {
  if (!pending.length) return null
  const diff = proposal?.diff || {}
  const added = diff.added || []
  const duplicates = diff.duplicates || []
  const removed = diff.removed || []

  return (
    <Section title="Suggested addition to your record"
             intro={`Based on ${plural(pending.length, 'fact')} you gave. They already count for every job; accepting writes them into your record for good.`}>
      <Panel>
        <div className="stack-lg">
          <ul className="bullets small">{pending.map((c) => <li key={c.id}>{c.text}</li>)}</ul>

          {proposal?.error && (
            <div className="stack">
              <Note tone="bad">The suggestion couldn't be written: {proposal.error}</Note>
              <div><button onClick={onRetry}>Try again</button></div>
            </div>
          )}

          {!proposal && <Note tone="info">Writing the suggestion now. It appears here in a few seconds.</Note>}

          {proposal?.proposed && (
            <>
              <div className="stack">
                <h3>What would be added</h3>
                {added.length ? (
                  <div className="diff">{added.map((line, i) => <div key={i} className="add">{line}</div>)}</div>
                ) : <p className="muted small">Nothing new: your record already says this.</p>}
              </div>

              {duplicates.length > 0 && (
                <div className="stack">
                  <Note tone="warn">
                    {duplicates.length} of these repeat something your record already says. Accepting would
                    say it twice.
                  </Note>
                  {duplicates.map((d, i) => (
                    <div key={i} className="small diff">
                      <div><span className="muted">New: </span>{d.added}</div>
                      <div><span className="muted">Already there: </span>{d.existing}</div>
                    </div>
                  ))}
                </div>
              )}

              {removed.length > 0 && (
                <div className="stack">
                  <Note tone="bad">
                    This would also remove {plural(removed.length, 'line')} from your record, which it
                    shouldn't. Read them before accepting.
                  </Note>
                  <div className="diff">{removed.map((line, i) => <div key={i} className="del">{line}</div>)}</div>
                </div>
              )}

              <details>
                <summary>See the whole record as it would be</summary>
                <textarea className="record" rows={16} readOnly value={proposal.proposed} aria-label="Record with the addition" />
              </details>

              <div className="row">
                <button className="primary" onClick={() => onDecide('accept')}>Add to my record</button>
                <button onClick={() => onDecide('reject')}>Leave it out</button>
                <button className="quiet" onClick={onRetry}>Write it again</button>
              </div>
            </>
          )}
        </div>
      </Panel>
    </Section>
  )
}
