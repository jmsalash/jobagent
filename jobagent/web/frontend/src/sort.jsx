import { useState } from 'react'
import { stageOf } from './stages.js'

// Sortable columns for every table. Click a heading to sort by it, click again to flip.
// Rows with nothing in the column go last whichever way it is sorted.

export function sortRows(list, sorters, { key, dir }) {
  const get = sorters[key]
  if (!get) return list
  const sign = dir === 'asc' ? 1 : -1
  return [...list].sort((a, b) => {
    let x = get(a), y = get(b)
    const blank = (v) => v == null || v === ''
    if (blank(x) && blank(y)) return 0
    if (blank(x)) return 1
    if (blank(y)) return -1
    if (typeof x === 'string' && typeof y === 'string') return x.localeCompare(y, undefined, { sensitivity: 'base', numeric: true }) * sign
    return (x < y ? -1 : x > y ? 1 : 0) * sign
  })
}

// Words read best A to Z first; numbers and dates best highest or newest first.
const firstDir = (key, text) => (text.includes(key) ? 'asc' : 'desc')

// `sorters`: column key -> value to sort on. `text`: keys that are words.
// Returns the sorted rows and `head(key, label, className, style)` for each heading.
// `onChange`, when given, is told the new sort instead of sorting here (for lists the
// server pages through).
export function useSort(rows, sorters, initial, { text = [], onChange } = {}) {
  const [sort, setSort] = useState(initial)
  const choose = (k) => {
    const next = { key: k, dir: sort.key === k ? (sort.dir === 'asc' ? 'desc' : 'asc') : firstDir(k, text) }
    setSort(next)
    onChange?.(next)
  }
  const shown = onChange || !rows ? rows : sortRows(rows, sorters, sort)
  const head = (key, label, className, style) => (
    <SortHead key={key} k={key} label={label} sort={sort} onSort={choose} className={className} style={style} />
  )
  return { shown, head, sort }
}

export function SortHead({ k, label, sort, onSort, className, style }) {
  const on = sort.key === k
  return (
    <th className={className} style={style} aria-sort={on ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}>
      <button type="button" className={`sort-head${on ? ' on' : ''}`} onClick={() => onSort(k)}
              title={`Sort by ${String(label).toLowerCase()}`}>
        {label}<span aria-hidden="true" className="sort-mark">{on ? (sort.dir === 'asc' ? '↑' : '↓') : '↕'}</span>
      </button>
    </th>
  )
}

// Stage as a number, so "Interview" sorts after "Sent" rather than alphabetically.
export const stageRank = (status, opts) => (status ? stageOf(status, opts).stage : null)
