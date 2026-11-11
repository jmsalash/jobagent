import { scoreTone } from './format.js'

export function PageHead({ title, children, actions }) {
  return (
    <header className="page-head">
      <div>
        <h1>{title}</h1>
        {children && <p>{children}</p>}
      </div>
      {actions && <div className="row">{actions}</div>}
    </header>
  )
}

export function Section({ title, intro, actions, children, id }) {
  return (
    <section className="section" id={id} aria-labelledby={id ? `${id}-h` : undefined}>
      {(title || actions) && (
        <header>
          {title && <h2 id={id ? `${id}-h` : undefined}>{title}</h2>}
          {actions && <div className="row">{actions}</div>}
          {intro && <div className="section-intro"><p>{intro}</p></div>}
        </header>
      )}
      {children}
    </section>
  )
}

export function Panel({ children, style }) {
  return <div className="panel" style={style}>{children}</div>
}

export function Field({ label, hint, children }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint && <small className="hint">{hint}</small>}
    </label>
  )
}

export function Check({ checked, onChange, children }) {
  return (
    <label className="check">
      <input type="checkbox" checked={checked} onChange={onChange} />
      {children}
    </label>
  )
}

// What to do next, not just "nothing here".
export function Empty({ title, children }) {
  return (
    <div className="empty">
      {title && <strong>{title}</strong>}
      {children}
    </div>
  )
}

export const Loading = () => <p className="muted">Loading…</p>

export function ErrorNote({ children }) {
  if (!children) return null
  return <p className="note bad" role="alert" style={{ marginBottom: 'var(--s3)' }}>{children}</p>
}

export function Note({ tone = 'info', children }) {
  if (!children) return null
  return <p className={`note ${tone}`}>{children}</p>
}

// Facts about a job, side by side. Each item is its own element so nothing has to be
// glued together with separators.
export function Meta({ items }) {
  // "Doesn't say" twice in a row tells the reader nothing; unknowns are simply left out.
  const shown = items.filter((it) => it && it !== "Doesn't say")
  if (!shown.length) return null
  return <ul className="meta">{shown.map((it, i) => <li key={i}>{it}</li>)}</ul>
}

export function Segmented({ label, options, value, onChange }) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} type="button" aria-pressed={o.value === value}
                onClick={() => onChange(o.value)}>
          {o.label}
          {o.count != null && <span className="count">{o.count}</span>}
        </button>
      ))}
    </div>
  )
}

export function ExpandToggle({ open, onClick, label }) {
  return (
    <button type="button" className="toggle" aria-expanded={open} onClick={onClick}
            aria-label={open ? `Hide details for ${label}` : `Show details for ${label}`}>
      <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
        <path d="M4 2l4 4-4 4" fill="none" stroke="currentColor" strokeWidth="1.6"
              strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </button>
  )
}

export function Score({ value, threshold, size }) {
  const style = size ? { fontSize: size } : undefined
  if (value == null) return <span className="score lo" style={style} aria-label="Not scored">--</span>
  return <span className={`score ${scoreTone(value, threshold)}`} style={style}>{value}</span>
}

// External links open in a new tab; say so to screen readers.
export function AdLink({ href, children = 'View the ad' }) {
  if (!href) return null
  return (
    <a href={href} target="_blank" rel="noreferrer">
      {children}<span className="visually-hidden"> (opens in a new tab)</span>
    </a>
  )
}
