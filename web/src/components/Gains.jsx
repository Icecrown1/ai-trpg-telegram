import { useEffect, useRef, useState } from 'react'

/* Всплывающие находки после хода: «🎒 +1 Железо», «+7 золота», новая вещь.
   Считаются по разнице состояния до и после хода — сервер уже всё посчитал. */

function diff(before, after, resName) {
  const out = []
  const rb = before.backpack?.res || {}
  for (const [id, n] of Object.entries(after.backpack?.res || {})) {
    const d = n - (rb[id] || 0)
    if (d > 0) out.push({ k: 'res' + id, text: `🎒 +${d} ${resName(id)}` })
  }
  const g = (after.gold || 0) - (before.gold || 0)
  if (g > 0) out.push({ k: 'gold', text: `◎ +${g} золота` })
  const xp = (after.level || 1) === (before.level || 1) ? (after.xp || 0) - (before.xp || 0) : 0
  if (xp > 0) out.push({ k: 'xp', text: `✧ +${xp} опыта` })
  const had = new Set(before.inventory || [])
  for (const it of after.inventory || []) if (!had.has(it)) out.push({ k: 'i' + it, text: `✦ ${it}` })
  const bag = new Set((before.bag || []).map((x) => x.uid))
  for (const it of after.bag || []) if (!bag.has(it.uid)) out.push({ k: 'b' + it.uid, text: `🗡 ${it.name}` })
  return out
}

export default function Gains({ state, fresh, holdMs, resName }) {
  const prev = useRef(state)
  const [items, setItems] = useState([])
  useEffect(() => {
    const before = prev.current
    prev.current = state
    if (!fresh || before === state) return
    const got = diff(before, state, resName)
    if (!got.length) return
    const show = setTimeout(() => setItems(got), holdMs)
    const hide = setTimeout(() => setItems([]), holdMs + 2600)
    return () => { clearTimeout(show); clearTimeout(hide) }
  }, [state])
  if (!items.length) return null
  return (
    <div className="gains" aria-live="polite">
      {items.slice(0, 5).map((g, i) => (
        <span key={g.k} className="gain" style={{ animationDelay: `${i * 0.12}s` }}>{g.text}</span>
      ))}
    </div>
  )
}
