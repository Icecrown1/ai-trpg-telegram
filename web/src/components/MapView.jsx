import { useMemo, useState } from 'react'
import { useBack } from '../platform.js'

/* Карта яруса: схема мест и переходов, которую сервер пишет из scene (state.map).
   Не клетки, а связи: ряды — сколько переходов от входа на ярус. Неизведанные выходы — «?». */

const W = 340
const ROW = 74
const TOP = 34
const MARK = { fight: '⚔', boss: '♛', down: '⇩', lift: '⇧' }
const MARK_RU = { fight: 'здесь был бой', boss: 'здесь пал хозяин подземелья', down: 'отсюда спуск глубже', lift: 'подъёмник наверх' }

const short = (t, n = 15) => (t.length > n ? t.slice(0, n - 1) + '…' : t)

// неизведанные выходы: не отмечены как пройденные. Переход, выход которого не распознан ни с одной
// стороны, «съедает» один из них — иначе на карте висел бы лишний «?»
export function unexplored(node, edges, all) {
  const used = node.used || {}
  const open = (node.exits || []).filter((e) => !(e in used))
  const mine = new Set(Object.values(used))
  const unknown = edges.filter(([a, b]) => a === node.id || b === node.id)
    .map(([a, b]) => (a === node.id ? b : a))
    .filter((nb) => !mine.has(nb) && !Object.values(all[nb]?.used || {}).includes(node.id)).length
  return open.slice(0, Math.max(0, open.length - unknown))
}

function layout(map, depth) {
  const nodes = map.nodes.filter((n) => n.depth === depth)
  const ids = new Set(nodes.map((n) => n.id))
  const edges = (map.edges || []).filter(([a, b]) => ids.has(a) && ids.has(b))
  const adj = new Map(nodes.map((n) => [n.id, []]))
  edges.forEach(([a, b]) => { adj.get(a).push(b); adj.get(b).push(a) })
  const dist = new Map()
  const queue = []
  for (const n of nodes) { // вход на ярус — первое записанное место; несвязные — свои «острова»
    if (dist.has(n.id)) continue
    const base = dist.size ? Math.max(...dist.values()) + 1 : 0
    dist.set(n.id, base); queue.push(n.id)
    while (queue.length) {
      const cur = queue.shift()
      for (const nb of adj.get(cur)) if (!dist.has(nb)) { dist.set(nb, dist.get(cur) + 1); queue.push(nb) }
    }
  }
  const rows = []
  nodes.forEach((n) => { const r = dist.get(n.id); (rows[r] = rows[r] || []).push(n) })
  const pos = new Map()
  rows.forEach((row, r) => (row || []).forEach((n, i) => {
    pos.set(n.id, { x: Math.round(((i + 1) * W) / (row.length + 1)), y: TOP + r * ROW })
  }))
  return { nodes, edges, pos, height: TOP + Math.max(1, rows.length) * ROW + 10 }
}

export default function MapView({ map, depthLabel, busy, onGo, onClose }) {
  useBack(onClose, true)
  const cur = map?.nodes?.[map.cur]
  const depths = [...new Set((map?.nodes || []).map((n) => n.depth))].sort((a, b) => a - b)
  const [depth, setDepth] = useState(cur?.depth ?? depths[0])
  const [pick, setPick] = useState(cur?.id ?? null)
  const g = useMemo(() => (map ? layout(map, depth) : null), [map, depth])
  const sel = map?.nodes?.find((n) => n.id === pick && n.depth === depth)

  return (
    <div className="map-overlay" role="dialog" aria-label="Карта">
      <div className="map-head">
        <span>🗺 КАРТА</span>
        <button onClick={onClose} aria-label="Закрыть">✕</button>
      </div>
      {depths.length > 1 && (
        <div className="map-tabs">
          {depths.map((d) => (
            <button key={d} className={d === depth ? 'on' : ''} onClick={() => { setDepth(d); setPick(null) }}>
              {depthLabel} {d}
            </button>
          ))}
        </div>
      )}
      {!g || !g.nodes.length ? (
        <p className="muted" style={{ padding: 12 }}>Карта пуста: сделай первый шаг.</p>
      ) : (
        <div className="map-scroll">
          <svg viewBox={`0 0 ${W} ${g.height}`} width="100%" className="map-svg">
            {g.edges.map(([a, b]) => {
              const p = g.pos.get(a), q = g.pos.get(b)
              return <line key={a + '-' + b} x1={p.x} y1={p.y} x2={q.x} y2={q.y} className="map-edge" />
            })}
            {g.nodes.map((n) => {
              const p = g.pos.get(n.id)
              const fog = unexplored(n, g.edges, map.nodes)
              return fog.map((ex, i) => {
                const x = p.x + 32 + i * 20 // «?» цепочкой справа от места: не путаются с переходами
                const y = p.y
                return (
                  <g key={n.id + 'f' + i} className="map-fog">
                    <line x1={i ? x - 13 : p.x + 10} y1={y} x2={x - 7} y2={y} />
                    <rect x={x - 7} y={y - 7} width="14" height="14" />
                    <text x={x} y={y + 4} textAnchor="middle">?</text>
                  </g>
                )
              })
            })}
            {g.nodes.map((n) => {
              const p = g.pos.get(n.id)
              const here = cur && n.id === cur.id
              return (
                <g key={n.id} className={`map-node${here ? ' here' : ''}${pick === n.id ? ' pick' : ''}`}
                  onClick={() => setPick(n.id)}>
                  <rect x={p.x - 10} y={p.y - 10} width="20" height="20" />
                  <text x={p.x} y={p.y + 4} textAnchor="middle" className="map-glyph">
                    {here ? '★' : (n.marks || []).map((m) => MARK[m]).find(Boolean) || ''}
                  </text>
                  <text x={p.x} y={p.y + 24} textAnchor="middle" className="map-label">{short(n.name)}</text>
                </g>
              )
            })}
          </svg>
        </div>
      )}
      {sel && (
        <div className="map-info">
          <b>{sel.name}</b>{cur && sel.id === cur.id && <span className="muted"> · ты здесь</span>}
          {(sel.marks || []).length > 0 && (
            <div className="muted">{sel.marks.map((m) => `${MARK[m]} ${MARK_RU[m]}`).join(' · ')}</div>
          )}
          {(sel.exits || []).map((ex) => {
            const to = sel.used?.[ex]
            const toNode = to != null ? map.nodes[to] : null
            return (
              <div key={ex} className="map-exit">
                <span>➜ {ex}{toNode ? <i className="muted"> → {toNode.name}</i> : <i className="fogtxt"> · ?</i>}</span>
                {cur && sel.id === cur.id && (
                  <button disabled={busy} onClick={() => { onClose(); onGo(`Иду: ${ex}`) }}>идти</button>
                )}
              </div>
            )
          })}
        </div>
      )}
      <div className="map-legend muted">★ ты · ? неизведанный выход · ⚔ бой · ♛ хозяин · ⇩ спуск · ⇧ подъёмник</div>
    </div>
  )
}
