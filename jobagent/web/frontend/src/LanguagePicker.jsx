import { useState } from 'react'
import { post } from './api.js'

// The language this application's CV and letter are in. "As the ad" follows the ad;
// anything else is their choice. Changing it translates the finished pack as it is, from
// the copy in the master CV's language; nothing is written again.
const LANGS = [['', 'As the ad'], ['en', 'English'], ['es', 'Spanish'], ['fr', 'French'], ['de', 'German'],
  ['it', 'Italian'], ['pt', 'Portuguese'], ['nl', 'Dutch'], ['ca', 'Catalan']]

export default function LanguagePicker({ row, onChanged }) {
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  async function change(e) {
    const language = e.target.value
    setBusy(true); setMsg(row.cv_path ? 'Translating… up to a minute.' : '')
    try {
      const r = await post(`/api/applications/${row.id}/language`, { language })
      setMsg(row.cv_path ? `Now in ${LANGS.find(([c]) => c === r.language)?.[1] || r.language}.` : 'Saved. Used when the CV is written.')
      onChanged?.()
    } catch (err) { setMsg(err.message) }
    finally { setBusy(false) }
  }
  return (
    <div className="row small" style={{ gap: 'var(--s2)' }}>
      <label htmlFor={`lang-${row.id}`}>CV and letter language</label>
      <select id={`lang-${row.id}`} value={row.language || ''} disabled={busy} onChange={change}>
        {LANGS.map(([c, l]) => <option key={c} value={c}>{l}</option>)}
      </select>
      {msg && <span className="muted">{msg}</span>}
    </div>
  )
}
