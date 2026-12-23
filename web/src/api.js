import { isNative, nativeHaptic } from './platform.js'

const tg = window.Telegram?.WebApp

// Адрес сервера. В Telegram и браузере клиент лежит на том же домене, что и API, — пусто.
// В Android-приложении страница открыта с https://localhost, поэтому адрес абсолютный
// (задаётся при сборке: VITE_API_BASE=https://kar-mord.replit.app).
export const API_BASE = (import.meta.env.VITE_API_BASE || '').replace(/\/$/, '')

export function initTelegram() {
  if (!tg) return
  tg.ready()
  tg.expand()
  tg.setHeaderColor?.('#0a0602')
  tg.setBackgroundColor?.('#0a0602')
}

// Вход: внутри Telegram — его подпись initData; вне Telegram (Android, браузер) — гостевой
// токен сервера. Скрипт Telegram в браузере тоже создаёт WebApp, но с пустым initData.
export const inTelegram = () => !!tg?.initData

const TOKEN_KEY = 'tlk_token'
let guestPromise = null

export const getToken = () => localStorage.getItem(TOKEN_KEY)
export const setToken = (t) => localStorage.setItem(TOKEN_KEY, t)

async function ensureToken() {
  const have = getToken()
  if (have) return have
  // первые запросы идут параллельно — гостевой аккаунт создаётся один раз на всех
  guestPromise ||= (async () => {
    const res = await fetch(`${API_BASE}/api/auth/guest`, { method: 'POST' })
    let body = {}
    try { body = await res.json() } catch { /* пусто */ }
    if (!res.ok) throw new Error(body.detail || `Вход не удался (${res.status})`)
    setToken(body.token)
    return body.token
  })().finally(() => { guestPromise = null })
  return guestPromise
}

async function authHeaders() {
  if (inTelegram()) return { 'X-Telegram-Init-Data': tg.initData }
  return { Authorization: `Bearer ${await ensureToken()}` }
}

async function req(path, options = {}) {
  const res = await fetch(API_BASE + path, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(await authHeaders()),
      ...options.headers,
    },
  })
  if (!res.ok) {
    let detail = `Ошибка ${res.status}`
    try {
      detail = (await res.json()).detail || detail
    } catch { /* keep default */ }
    throw new Error(detail)
  }
  return res.json()
}

export const api = {
  meta: () => req('/api/meta'),
  me: () => req('/api/me'),
  newRun: (body) => req('/api/run/new', { method: 'POST', body: JSON.stringify(body) }),
  turn: (runId, text) =>
    req(`/api/run/${runId}/turn`, { method: 'POST', body: JSON.stringify({ text }) }),
  abandon: (runId) => req(`/api/run/${runId}/abandon`, { method: 'POST' }),
  city: () => req('/api/city'),
  build: (building) => req('/api/city/build', { method: 'POST', body: JSON.stringify({ building }) }),
  hire: (name) => req('/api/city/hire', { method: 'POST', body: JSON.stringify({ name }) }),
  craft: (item_id, seeker_id) => req('/api/city/craft', { method: 'POST', body: JSON.stringify({ item_id, seeker_id }) }),
  enchant: (item_id, seeker_id) => req('/api/city/enchant', { method: 'POST', body: JSON.stringify({ item_id, seeker_id }) }),
  dailyClaim: () => req('/api/city/daily_claim', { method: 'POST' }),
  crown: () => req('/api/city/crown', { method: 'POST' }),
  newNight: () => req('/api/city/new_night', { method: 'POST' }),
  prologueDone: () => req('/api/city/prologue_done', { method: 'POST' }),
  demolish: (ruin_id) => req('/api/city/demolish', { method: 'POST', body: JSON.stringify({ ruin_id }) }),
  adminCheck: () => req('/api/admin/check'),
  adminReset: (what) => req(`/api/admin/${what}`, { method: 'POST' }),
  levelup: (runId, stat) => req(`/api/run/${runId}/levelup`, { method: 'POST', body: JSON.stringify({ stat }) }),
  gear: (runId, body) => req(`/api/run/${runId}/gear`, { method: 'POST', body: JSON.stringify(body) }),
  chest: (body) => req('/api/city/chest', { method: 'POST', body: JSON.stringify(body) }),
  refine: (recipe_id, times = 1) => req('/api/city/refine', { method: 'POST', body: JSON.stringify({ recipe_id, times }) }),
  pack: (runId, body) => req(`/api/run/${runId}/pack`, { method: 'POST', body: JSON.stringify(body) }),
  talent: (runId, talent_id) => req(`/api/run/${runId}/talent`, { method: 'POST', body: JSON.stringify({ talent_id }) }),
  account: () => req('/api/auth/account'),
  // idToken — от Google Sign-In (кнопка появится в фазе 1, Android). switched=true — это
  // вход в другой, уже существующий аккаунт: клиенту нужно перезагрузить данные.
  linkGoogle: async (id_token) => {
    const r = await req('/api/auth/google', { method: 'POST', body: JSON.stringify({ id_token }) })
    if (!inTelegram()) setToken(r.token)
    return r
  },
}

export function haptic(type = 'light') {
  if (isNative) nativeHaptic(type)
  else tg?.HapticFeedback?.impactOccurred?.(type)
}
