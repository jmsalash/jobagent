import RubricBar from './RubricBar.jsx'
import { Score } from './ui.jsx'

// Two numbers, because they answer two questions and the answers routinely disagree.
// The fit score weights the ad's must-haves by how central each one is, since ads pad
// that list. The screening score is the literal reading: stated years, named tools, no
// credit for adjacent experience. The first says whether you could do the job, the
// second whether you would get past the filter in front of it.
export default function FitSummary({ fit, breakdownOpen = false }) {
  if (!fit) return null
  const screening = fit.screening_score

  return (
    <div className="stack">
      <div className="row-lg" style={{ alignItems: 'flex-start' }}>
        <div style={{ minWidth: 88 }}>
          <div className="small muted">Fit score</div>
          <div style={{ marginTop: 6 }}><Score value={fit.score} size={30} /></div>
          {fit.recommendation && <div className="small muted" style={{ marginTop: 4 }}>{sentence(fit.recommendation)}</div>}
        </div>
        {screening != null && (
          <div style={{ minWidth: 88 }}>
            <div className="small muted">Screening score</div>
            <div className="score lo" style={{ fontSize: 30, marginTop: 6, display: 'block' }}>{screening}</div>
            <div className="small muted" style={{ marginTop: 4 }}>Read literally</div>
          </div>
        )}
        {fit.rationale && <p style={{ margin: 0, flex: 1, minWidth: 240, maxWidth: '68ch' }}>{fit.rationale}</p>}
      </div>

      {screening != null && fit.screening_rationale && (
        <p className="note small" style={{ maxWidth: '80ch' }}>
          What an automated screener would see: {fit.screening_rationale}
        </p>
      )}

      <details open={breakdownOpen}>
        <summary>Fit score breakdown</summary>
        <RubricBar components={fit.components} score={fit.score} notes={fit.component_notes} />
      </details>
    </div>
  )
}

function sentence(s) {
  const t = String(s).replace(/_/g, ' ')
  return t.charAt(0).toUpperCase() + t.slice(1)
}
