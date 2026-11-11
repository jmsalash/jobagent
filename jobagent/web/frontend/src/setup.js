import { useSyncExternalStore } from 'react'
import { get } from './api.js'

// What the app knows about how far setup has got: GET /api/setup answers
// {career, template, name, searches, packs}. Shared, because the shell decides whether to
// send a first-time user to the welcome flow and Home decides whether to show the
// checklist, and both must agree.
//
// status: 'loading' | 'ok' | 'unavailable'. An older server has no /api/setup; then the
// app behaves as though setup were complete rather than trapping the user in onboarding.
let snapshot = { status: 'loading', data: null }
const listeners = new Set()

function set(next) {
  snapshot = next
  for (const fn of listeners) fn()
}

export async function refreshSetup() {
  try {
    set({ status: 'ok', data: await get('/api/setup') })
  } catch {
    set({ status: 'unavailable', data: null })
  }
  return snapshot
}

function subscribe(fn) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

export function useSetup() {
  return useSyncExternalStore(subscribe, () => snapshot)
}
