/* Слой платформы: один клиент для Telegram Mini App, браузера и Android (Capacitor).
   Нативные плагины грузятся только внутри приложения — в Telegram и браузере их код не нужен. */
import { useEffect, useRef } from 'react'
import { Capacitor } from '@capacitor/core'

export const isNative = Capacitor.isNativePlatform()

// ── Кнопка «Назад» (Android) ─────────────────────────────────────────────────
// Каждый открытый слой (лист персонажа, сборы в поход…) кладёт обработчик в стек.
// Назад закрывает верхний слой; если слоёв нет — приложение сворачивается, а не закрывается
// посреди забега.
const backStack = []

export function useBack(handler, active = true) {
  const ref = useRef(handler)
  ref.current = handler
  useEffect(() => {
    if (!active) return undefined
    const entry = () => ref.current()
    backStack.push(entry)
    return () => {
      const i = backStack.lastIndexOf(entry)
      if (i >= 0) backStack.splice(i, 1)
    }
  }, [active])
}

// ── Вибрация ─────────────────────────────────────────────────────────────────
const STYLE = { light: 'LIGHT', medium: 'MEDIUM', heavy: 'HEAVY' }

export function nativeHaptic(type) {
  import('@capacitor/haptics')
    .then(({ Haptics, ImpactStyle }) => Haptics.impact({ style: ImpactStyle[STYLE[type] || 'LIGHT'] }))
    .catch(() => {})
}

// ── Экран не гаснет, пока мастер думает над ходом ───────────────────────────
export function keepAwake(on) {
  if (!isNative) return
  import('@capacitor-community/keep-awake')
    .then(({ KeepAwake }) => (on ? KeepAwake.keepAwake() : KeepAwake.allowSleep()))
    .catch(() => {})
}

// ── Запуск ───────────────────────────────────────────────────────────────────
// onResume — вернулись из свёрнутого: состояние на сервере могло измениться (ход дошёл,
// пока телефон спал), клиент перечитывает его.
export async function initNative({ onResume } = {}) {
  if (!isNative) return
  document.documentElement.classList.add('native')
  try {
    const { StatusBar, Style } = await import('@capacitor/status-bar')
    await StatusBar.setStyle({ style: Style.Dark })
    await StatusBar.setBackgroundColor({ color: '#0a0602' }).catch(() => {})
  } catch { /* нет плагина — не страшно */ }
  const { App } = await import('@capacitor/app')
  App.addListener('backButton', () => {
    const top = backStack[backStack.length - 1]
    if (top) top()
    else App.minimizeApp()
  })
  App.addListener('resume', () => onResume?.())
}
