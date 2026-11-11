import { useId } from 'react'
import { LEVELS, useBank, useLevel } from './level.js'
import './LevelPicker.css'

// How carefully the CV and letter are written: Quick, Balanced or Best. Sits next to
// the button that starts them. With no value/onChange it reads and writes the user's
// remembered choice; a caller can pass its own (Pending defaults to the level a CV
// was made with).
export default function LevelPicker({ value, onChange, compact }) {
  const [remembered, remember] = useLevel()
  const id = useId()
  const current = value ?? remembered
  const change = (v) => { remember(v); onChange?.(v) }
  const bank = useBank()
  const spec = LEVELS.find((l) => l.value === current)
  const bankState = bank.data?.state
  const needsBank = current !== 'high' && bank.status === 'ok' && bankState && bankState !== 'ready'

  return (
    <span className={`level-picker${compact ? ' compact' : ''}`}>
      <span className="level-row">
        <label htmlFor={id} className="small muted">Quality</label>
        <select id={id} value={current} onChange={(e) => change(e.target.value)}
                aria-describedby={`${id}-about`}>
          {LEVELS.map((l) => <option key={l.value} value={l.value}>{l.label}</option>)}
        </select>
      </span>
      <span id={`${id}-about`} className="level-about small muted">
        {spec?.about}
        {needsBank && <span className="warn"> {bankState === 'building'
          ? 'Your phrase bank is being prepared; this waits for it, once.'
          : 'Your phrase bank will be prepared first, once.'}</span>}
      </span>
    </span>
  )
}
