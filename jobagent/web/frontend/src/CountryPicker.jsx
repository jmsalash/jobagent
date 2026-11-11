import { useEffect, useRef, useState } from 'react'

// The countries a search covers, as a dropdown of checkboxes. Ticking every EU country
// is stored as "eu", so the search keeps covering the EU if the list ever changes.
// Kept in step with jobagent/ingest/countries.py.

export const EU = {
  at: 'Austria', be: 'Belgium', bg: 'Bulgaria', hr: 'Croatia', cy: 'Cyprus', cz: 'Czechia',
  dk: 'Denmark', ee: 'Estonia', fi: 'Finland', fr: 'France', de: 'Germany', gr: 'Greece',
  hu: 'Hungary', ie: 'Ireland', it: 'Italy', lv: 'Latvia', lt: 'Lithuania', lu: 'Luxembourg',
  mt: 'Malta', nl: 'Netherlands', pl: 'Poland', pt: 'Portugal', ro: 'Romania', sk: 'Slovakia',
  si: 'Slovenia', es: 'Spain', se: 'Sweden',
}
export const OUTSIDE = { gb: 'United Kingdom', ch: 'Switzerland', no: 'Norway', is: 'Iceland' }
const NAMES = { ...EU, ...OUTSIDE }
const EU_CODES = Object.keys(EU)

// Stored list -> the set of ticked countries.
export function expand(codes) {
  const out = new Set()
  for (const raw of codes || []) {
    const c = String(raw).trim().toLowerCase()
    if (c === 'eu') EU_CODES.forEach((x) => out.add(x))
    else if (c) out.add(c === 'uk' ? 'gb' : c)
  }
  return out
}

// Ticked countries -> what is stored: "eu" stands in for all 27.
function compact(set) {
  const all = EU_CODES.every((c) => set.has(c))
  const rest = [...set].filter((c) => !(all && EU_CODES.includes(c)))
  return all ? ['eu', ...rest] : rest
}

// "EU and United Kingdom", "Spain, Germany", "8 countries".
export function describe(codes) {
  const set = expand(codes)
  if (!set.size) return ''
  const all = EU_CODES.every((c) => set.has(c))
  const names = [...set].filter((c) => !(all && EU_CODES.includes(c))).map((c) => NAMES[c] || c.toUpperCase())
  if (all) return names.length ? `EU and ${names.join(', ')}` : 'All of the EU'
  return names.length > 3 ? `${names.length} countries` : names.join(', ')
}

export default function CountryPicker({ value, onChange, id }) {
  const [open, setOpen] = useState(false)
  const box = useRef(null)
  const set = expand(value)
  const allEu = EU_CODES.every((c) => set.has(c))
  const someEu = !allEu && EU_CODES.some((c) => set.has(c))

  useEffect(() => {
    if (!open) return
    const away = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false) }
    const esc = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc) }
  }, [open])

  const toggle = (c) => { const s = new Set(set); s.has(c) ? s.delete(c) : s.add(c); onChange(compact(s)) }
  const toggleEu = () => {
    const s = new Set(set)
    EU_CODES.forEach((c) => (allEu ? s.delete(c) : s.add(c)))
    onChange(compact(s))
  }
  const item = (c) => (
    <label key={c} className="picker-item">
      <input type="checkbox" checked={set.has(c)} onChange={() => toggle(c)} /> {NAMES[c]}
    </label>
  )

  return (
    <div className="picker" ref={box}>
      <button type="button" id={id} className="picker-button" aria-haspopup="true" aria-expanded={open}
              onClick={() => setOpen(!open)}>
        <span className={set.size ? '' : 'muted'}>{describe(value) || 'Choose countries'}</span>
        <span aria-hidden="true" className="picker-caret">▾</span>
      </button>
      {open && (
        <div className="picker-panel" role="group" aria-label="Countries">
          <label className="picker-item picker-all">
            <input type="checkbox" checked={allEu} ref={(el) => { if (el) el.indeterminate = someEu }}
                   onChange={toggleEu} /> All of the EU <span className="muted small">(27 countries)</span>
          </label>
          <div className="picker-head small muted">EU</div>
          <div className="picker-grid">{EU_CODES.map(item)}</div>
          <div className="picker-head small muted">Outside the EU</div>
          <div className="picker-grid">{Object.keys(OUTSIDE).map(item)}</div>
          <div className="row picker-foot">
            {set.size > 0 && <button type="button" className="quiet" onClick={() => onChange([])}>Clear</button>}
            <button type="button" onClick={() => setOpen(false)}>Done</button>
          </div>
        </div>
      )}
    </div>
  )
}
