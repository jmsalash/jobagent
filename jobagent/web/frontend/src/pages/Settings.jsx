import { useEffect, useState } from 'react'
import { useSort } from '../sort.jsx'
import { get, post, put } from '../api.js'
import LinkedInButton from '../LinkedInButton.jsx'
import { Check, ErrorNote, Field, Loading, Note, PageHead, Panel, Section } from '../ui.jsx'

// What jobagent may do on its own when it applies, the answers it gives to the questions
// every form asks, and LinkedIn. Passwords go to the system keychain, never to a file.

export default function Settings() {
  const [data, setData] = useState(null)
  const [f, setF] = useState(null)
  const [password, setPassword] = useState('')
  const [saved, setSaved] = useState('')
  const [error, setError] = useState('')

  async function load() {
    try { const d = await get('/api/apply-settings'); setData(d); setF(d.settings) }
    catch (e) { setError(e.message) }
  }
  useEffect(() => { load() }, [])

  const accounts = useSort(data?.accounts || [], {
    site: (a) => a.site, account: (a) => a.made_by, since: (a) => a.created, verified: (a) => (a.verified ? 1 : 0),
  }, { key: 'site', dir: 'asc' }, { text: ['site', 'account'] })

  if (!f) return <><PageHead title="Settings" />{error ? <ErrorNote>{error}</ErrorNote> : <Loading />}</>

  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  const dirty = JSON.stringify(f) !== JSON.stringify(data.settings)

  async function save() {
    setError(''); setSaved('')
    try { await put('/api/apply-settings', f); setSaved('Saved.'); await load() }
    catch (e) { setError(e.message) }
  }
  async function savePassword() {
    setError(''); setSaved('')
    // Saves the rest of the page too: reloading after the password must not throw away
    // an email or a choice they had not saved yet.
    try {
      await put('/api/apply-settings', f)
      await post('/api/apply-settings/password', { password })
      setPassword(''); setSaved('Settings saved, and the password is in your keychain.'); await load()
    }
    catch (e) { setError(e.message) }
  }
  return (
    <>
      <PageHead title="Settings">What jobagent may do for you when it applies, and the answers it gives.</PageHead>
      {!data.browser && (
        <Note tone="warn">Applying and LinkedIn need the browser add-on: run <code>pip install -e '.[browser]'</code> and restart.</Note>
      )}

      <Section title="Applying for you">
        <Panel>
          <div className="stack-lg" style={{ maxWidth: 680 }}>
            <Field label="Email for employer sites" hint="The username jobagent signs in and registers with.">
              <input type="email" value={f.email} onChange={set('email')} placeholder="you@example.com" />
            </Field>

            <div className="stack">
              <Check checked={f.register} onChange={set('register')}>
                <span><strong>Register for me.</strong> When a site needs a new account, jobagent creates one with this
                  email and your generic password.</span>
              </Check>
              {f.register && (
                <div className="stack" style={{ paddingLeft: 'var(--s5)' }}>
                  <p className="small muted">
                    Your generic password is the only password jobagent keeps: in your keychain, never in its files.
                    {data.has_default_password && ' One is saved.'}
                  </p>
                  <div className="row">
                    <input type="password" autoComplete="new-password" value={password}
                           onChange={(e) => setPassword(e.target.value)} aria-label="Generic password"
                           placeholder={data.has_default_password ? 'Enter a new one to replace it' : 'Generic password'} />
                    <button disabled={!password} onClick={savePassword}>Save password and settings</button>
                  </div>
                  {!data.keychain && <Note tone="bad">No keychain was found on this computer, so jobagent can't keep the password.</Note>}
                </div>
              )}
              <p className="small muted">
                Sites where you already have an account (a big employer's portal, a Workday site and so on): jobagent never registers
                there and keeps no password for them. When one asks you to sign in, it stops, and you sign in in its
                window; the window remembers you for next time.
              </p>
            </div>

          </div>
        </Panel>
      </Section>

      <Section title="Your standard answers" intro="Used for the questions most application forms ask. Leave one empty and jobagent leaves that question to you.">
        <Panel>
          <div className="stack-lg" style={{ maxWidth: 680 }}>
            <Field label="Notice period"><input value={f.notice_period} onChange={set('notice_period')} placeholder="For example: one month" /></Field>
            <Field label="Right to work"><input value={f.work_authorisation} onChange={set('work_authorisation')} placeholder="For example: EU citizen; UK settled status" /></Field>
            <fieldset className="stack" style={{ border: 'none', padding: 0, margin: 0 }}>
              <legend style={{ padding: 0, marginBottom: 'var(--s2)', fontWeight: 500 }}>Address (optional)</legend>
              <div style={{ display: 'grid', gap: 'var(--s3)', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))' }}>
                <Field label="Street and number"><input value={f.address_street} onChange={set('address_street')} autoComplete="street-address" /></Field>
                <Field label="Postcode"><input value={f.address_postcode} onChange={set('address_postcode')} autoComplete="postal-code" /></Field>
                <Field label="City"><input value={f.address_city} onChange={set('address_city')} autoComplete="address-level2" /></Field>
                <Field label="Province or region"><input value={f.address_region} onChange={set('address_region')} autoComplete="address-level1" /></Field>
                <Field label="Country"><input value={f.address_country} onChange={set('address_country')} autoComplete="country-name" /></Field>
              </div>
            </fieldset>
            <Field label="Salary expectation" hint="Per country if it differs.">
              <textarea rows={2} value={f.salary} onChange={set('salary')} placeholder="For example: Spain EUR 80k gross; UK GBP 110k" />
            </Field>
            <Check checked={f.decline_equality} onChange={set('decline_equality')}>
              <span>Answer equality and disability questions with "prefer not to say". Off: they are left to you.</span>
            </Check>
          </div>
        </Panel>
      </Section>

      <Section title="LinkedIn">
        <Panel>
          <div className="stack" style={{ maxWidth: 680 }}>
            <p>
              <strong>Find jobs on LinkedIn</strong> opens LinkedIn's own job search in jobagent's browser window.
              You search as usual; every job gets a <strong>+ jobagent</strong> button that sends it here to be scored.
              jobagent never searches LinkedIn by itself.
            </p>
            <Check checked={f.linkedin_stay_signed_in} onChange={set('linkedin_stay_signed_in')}>
              <span>Stay signed in to LinkedIn in jobagent's window. Off: you sign in each time it opens.</span>
            </Check>
            <div><LinkedInButton /></div>
          </div>
        </Panel>
      </Section>

      <div className="row" style={{ position: 'sticky', bottom: 0, padding: 'var(--s3) 0', background: 'var(--bg)' }}>
        <button className="primary" disabled={!dirty} onClick={save}>Save settings</button>
        {saved && <span className="small">{saved}</span>}
        <ErrorNote>{error}</ErrorNote>
      </div>

      {data.accounts.length > 0 && (
        <Section title="Employer sites" intro="Sites jobagent has met. It keeps no password for any of them except your generic one.">
          <div className="table-wrap">
            <table className="data">
              <thead><tr>{accounts.head('site', 'Site')}{accounts.head('account', 'Account')}{accounts.head('since', 'Since')}{accounts.head('verified', 'Verified')}</tr></thead>
              <tbody>
                {accounts.shown.map((a) => (
                  <tr key={a.site}>
                    <td>{a.site}</td>
                    <td>{a.made_by === 'you' ? 'Yours: you sign in' : 'Made by jobagent'}</td>
                    <td>{a.created}</td>
                    <td>{a.verified ? 'Yes' : 'Waiting for you'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      )}
    </>
  )
}
