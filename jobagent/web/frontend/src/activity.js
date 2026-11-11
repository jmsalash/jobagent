// Feedback for every action, in one place.
//
// He clicked Regenerate and nothing visibly happened: the request went out, the server
// accepted it, and the page gave no sign of either. Rather than wiring a busy state into
// each of the fifty-odd buttons, every request that changes something (anything but GET)
// goes through `track` in api.js, which:
// - finds the button whose click started it (the last button clicked, if that click was
//   moments ago) and marks it pending: dimmed, a progress cursor, aria-busy, and further
//   clicks on it swallowed;
// - keeps it pending for at least MIN_PENDING_MS, so a fast answer is still visible;
// - announces start, success and failure to the message bar (Activity.jsx).
// A button React has already disabled keeps its own state; this only adds to it.

export const MIN_PENDING_MS = 1000
const CLICK_WINDOW_MS = 1500

let lastClick = null
let seq = 0
const listeners = new Set()

if (typeof document !== 'undefined') {
  document.addEventListener('click', (e) => {
    const b = e.target instanceof Element ? e.target.closest('button') : null
    if (!b) return
    if (b.dataset.pending) {
      // Already sent; a second click would send it twice.
      e.preventDefault()
      e.stopImmediatePropagation()
      return
    }
    lastClick = { el: b, t: performance.now() }
  }, true)
}

export function onActivity(fn) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

function emit(event) {
  for (const fn of listeners) fn(event)
}

function labelOf(button, method) {
  const text = button?.textContent?.replace(/\s+/g, ' ').trim()
  if (text) return text
  // A change made from a dropdown or a field rather than a button.
  return { PATCH: 'Saving your change', PUT: 'Saving', DELETE: 'Deleting' }[method]
    || 'Sending your request'
}

function markPending(b) {
  const n = Number(b.dataset.pending || 0) + 1
  b.dataset.pending = String(n)
  b.setAttribute('aria-busy', 'true')
}

function clearPending(b) {
  const n = Number(b.dataset.pending || 0) - 1
  if (n > 0) {
    b.dataset.pending = String(n)
    return
  }
  delete b.dataset.pending
  b.removeAttribute('aria-busy')
}

const wait = (ms) => new Promise((r) => setTimeout(r, ms))

export async function track(method, path, run) {
  const recent = lastClick && performance.now() - lastClick.t < CLICK_WINDOW_MS
  const button = recent && lastClick.el.isConnected ? lastClick.el : null
  if (button) lastClick = null       // one click, one request to own it
  const id = ++seq
  const label = labelOf(button, method)
  const started = performance.now()
  if (button) markPending(button)
  emit({ id, phase: 'start', label })
  try {
    const result = await run()
    await wait(MIN_PENDING_MS - (performance.now() - started))
    emit({ id, phase: 'ok', label, result })
    return result
  } catch (err) {
    await wait(MIN_PENDING_MS - (performance.now() - started))
    emit({ id, phase: 'error', label, error: err?.message || String(err) })
    throw err
  } finally {
    if (button) clearPending(button)
  }
}
