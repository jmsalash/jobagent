import { track } from './activity.js'

async function send(method, path, body) {
  const opts = { method, headers: {} }
  if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json'
    opts.body = JSON.stringify(body)
  }
  const r = await fetch(path, opts)
  if (!r.ok) {
    let detail = ''
    try {
      const body = await r.json()
      if (body && typeof body.detail === 'string') detail = body.detail
    } catch { /* non-JSON error body; fall back to the bare status */ }
    throw new Error(detail ? `HTTP ${r.status}: ${detail}` : `HTTP ${r.status}`)
  }
  return r.status === 204 ? null : r.json()
}

// Reads stay silent: pages poll, and a message for every poll would be noise. Anything
// that changes something goes through `track`, which gives the clicked button and the
// message bar their feedback (see activity.js).
function req(method, path, body) {
  if (method === 'GET') return send(method, path, body)
  return track(method, path, () => send(method, path, body))
}

export const get = (path) => req('GET', path)
export const post = (path, body) => req('POST', path, body)
export const patch = (path, body) => req('PATCH', path, body)
export const put = (path, body) => req('PUT', path, body)
export const del = (path) => req('DELETE', path)
