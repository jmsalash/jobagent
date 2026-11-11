import { useEffect, useSyncExternalStore } from 'react'
import { get } from './api.js'

// How much care goes into a CV and letter. The server takes "low" | "mid" | "high".
export const LEVELS = [
  { value: 'low', label: 'Quick', about: 'Picks from your phrase bank. About 1 minute.' },
  { value: 'mid', label: 'Balanced', about: 'Picks from your phrase bank and fits the headline and summary to the ad, with one review. About 2 to 3 minutes.' },
  { value: 'high', label: 'Best', about: 'Written fresh from your whole career record and reviewed twice. About 5 minutes.' },
]
export const DEFAULT_LEVEL = 'mid'
export const levelLabel = (v) => LEVELS.find((l) => l.value === v)?.label || null

// The user's last choice, shared by every picker on the page and kept across visits.
const KEY = 'jobagent.level'
const listeners = new Set()

function read() {
  try {
    const v = localStorage.getItem(KEY)
    return LEVELS.some((l) => l.value === v) ? v : DEFAULT_LEVEL
  } catch { return DEFAULT_LEVEL }
}
let level = read()

export function setLevel(v) {
  level = v
  try { localStorage.setItem(KEY, v) } catch { /* storage disabled: the choice lasts this visit */ }
  for (const fn of listeners) fn()
}

const subscribeLevel = (fn) => { listeners.add(fn); return () => listeners.delete(fn) }

export function useLevel() {
  return [useSyncExternalStore(subscribeLevel, () => level), setLevel]
}

// The phrase bank's state, from GET /api/bank. Shared so a page with many pickers asks
// once. status: 'loading' | 'ok' | 'unavailable' (an older server without the endpoint).
let bank = { status: 'loading', data: null }
let requested = false
const bankListeners = new Set()

function setBank(next) {
  bank = next
  for (const fn of bankListeners) fn()
}

export function refreshBank() {
  requested = true
  return get('/api/bank').then(
    (data) => { setBank({ status: 'ok', data }); return data },
    () => { setBank({ status: 'unavailable', data: null }); return null },
  )
}

const subscribeBank = (fn) => { bankListeners.add(fn); return () => bankListeners.delete(fn) }

export function useBank() {
  const snap = useSyncExternalStore(subscribeBank, () => bank)
  useEffect(() => { if (!requested) refreshBank() }, [])
  return snap
}
