import './StageTrack.css'
import { STAGES, stageOf } from './stages.js'

const GAP = 18
const R = 4.5
const PAD = 6

const TONE_COLOR = {
  current: 'var(--accent)',
  attention: 'var(--accent)',
  flag: 'var(--accent)',
  working: 'var(--accent)',
  problem: 'var(--warn)',
  closed: 'var(--bad)',
  won: 'var(--ok)',
}

function Dot({ cx, cy, kind, tone }) {
  if (kind === 'done') return <circle cx={cx} cy={cy} r={R - 0.5} fill="var(--muted)" />
  if (kind === 'future') {
    return <circle cx={cx} cy={cy} r={R - 1} fill="none" stroke="#4A5866" strokeWidth="1.25" />
  }
  const c = TONE_COLOR[tone]
  if (tone === 'closed') {
    const d = 2.4
    return (
      <g>
        <circle cx={cx} cy={cy} r={R + 0.5} fill="none" stroke={c} strokeWidth="1.5" />
        <path d={`M${cx - d} ${cy - d}L${cx + d} ${cy + d}M${cx + d} ${cy - d}L${cx - d} ${cy + d}`}
              stroke={c} strokeWidth="1.4" strokeLinecap="round" />
      </g>
    )
  }
  if (tone === 'working') {
    // Hollow with a centre: under way, not there yet.
    return (
      <g>
        <circle cx={cx} cy={cy} r={R + 0.5} fill="none" stroke={c} strokeWidth="1.5" />
        <circle cx={cx} cy={cy} r={1.8} fill={c} />
      </g>
    )
  }
  return (
    <g>
      <circle cx={cx} cy={cy} r={R + 3} fill={c} opacity="0.22" />
      <circle cx={cx} cy={cy} r={R + 0.5} fill={c} />
    </g>
  )
}

// Five dots on a line: Found, Matched, CV ready, Sent, Interview. Stages passed are
// filled, the one the job is at is in the accent colour (amber when it did not finish,
// a red cross when it stopped there for good, green for an offer), the rest are open.
export function Track({ stage, tone = 'current', size = 1 }) {
  const width = PAD * 2 + GAP * (STAGES.length - 1)
  const height = 16
  const cy = height / 2
  const x = (i) => PAD + i * GAP
  const won = tone === 'won'
  return (
    <svg width={width * size} height={height * size} viewBox={`0 0 ${width} ${height}`}
         aria-hidden="true" focusable="false" className="stage-svg">
      {STAGES.slice(1).map((_, i) => {
        const reached = i + 1 <= stage
        return (
          <line key={i} x1={x(i) + R} x2={x(i + 1) - R} y1={cy} y2={cy}
                stroke={won ? 'var(--ok)' : reached ? 'var(--muted)' : 'var(--line)'}
                strokeWidth={reached ? 1.5 : 1.25}
                strokeDasharray={!reached && tone === 'closed' ? '2 3' : undefined} />
        )
      })}
      {STAGES.map((name, i) => {
        const kind = i < stage ? 'done' : i === stage ? 'here' : 'future'
        if (won && kind === 'done') return <circle key={name} cx={x(i)} cy={cy} r={R - 0.5} fill="var(--ok)" />
        return <Dot key={name} cx={x(i)} cy={cy} kind={kind} tone={tone} />
      })}
    </svg>
  )
}

// The track as it sits on a table row: dots, then what is happening in words.
export default function StageTrack({ status, scored, label: override, hideLabel }) {
  const s = stageOf(status, { scored })
  const label = override || s.label
  const where = STAGES[s.stage]
  const spoken = label === where ? `Stage: ${where}` : `Stage: ${where}. ${label}`
  return (
    <span className={`stage-track tone-${s.tone}`} role="img" aria-label={spoken} title={spoken}>
      <Track stage={s.stage} tone={s.tone} />
      {!hideLabel && <span className="stage-label">{label}</span>}
    </span>
  )
}

// The same line across a page, with how many jobs are at each stage: the summary on Home.
export function StageSummary({ counts, links }) {
  return (
    <ol className="stage-summary" aria-label="Your jobs by stage">
      {STAGES.map((name, i) => {
        const n = counts?.[i]
        const body = (
          <>
            <span className="stage-dot" aria-hidden="true" />
            <span className="stage-name">{name}</span>
            <span className="stage-count num">{n == null ? '--' : n}</span>
          </>
        )
        return (
          <li key={name} className={n ? 'has' : ''}>
            {links?.[i] ? <a href={links[i]}>{body}</a> : <span>{body}</span>}
          </li>
        )
      })}
    </ol>
  )
}
