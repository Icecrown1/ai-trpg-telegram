import { useEffect, useRef, useState } from 'react'

/* Экран боя: очередь по инициативе, карточки врагов с портретами и здоровьем, свои — полосами,
   быстрые приказы. Всё строится из state.combat, который ведёт сервер; кнопки шлют мастеру
   обычный текст хода, так что свободный ввод никуда не делся. */

// враг из бестиария → иллюстрация из /art; у кого своей нет — ближайшая по духу
const PORTRAIT = {
  rat: 'rat', goblin: 'goblin', spider: 'spider', ghost: 'ghost', cultist: 'cultist',
  undead_guard: 'undead', ash_novice: 'cultist', golem_shard: 'cavein', ash_priest: 'priest',
  wolf: 'wolf', boar: 'wolf', rootwalker: 'rootwalker', swamp_light: 'swamp_lights',
  root_pastor: 'pastor', mad_novice: 'cultist', white_cultist: 'cultist', stitched: 'stitched',
  archimandrite: 'archimandrite',
}
// мастер может вывести врага без id — угадываем по имени
const BY_NAME = [
  [/крыс/i, 'rat'], [/гоблин/i, 'goblin'], [/паук/i, 'spider'], [/призрак|дух|тень/i, 'ghost'],
  [/жрец/i, 'priest'], [/культист|послушник|сектант/i, 'cultist'], [/нежит|скелет|мертв|страж/i, 'undead'],
  [/волк|пёс|пес|кабан/i, 'wolf'], [/корнев/i, 'rootwalker'], [/огон|огонь/i, 'swamp_lights'],
  [/пастыр/i, 'pastor'], [/очищенн|сшит/i, 'stitched'], [/архимандрит/i, 'archimandrite'],
  [/голем|камен/i, 'cavein'],
]
export function portraitOf(e) {
  if (e.id && PORTRAIT[e.id]) return PORTRAIT[e.id]
  const hit = BY_NAME.find(([re]) => re.test(e.name || ''))
  return hit ? hit[1] : 'skull'
}

const pct = (e) => Math.max(0, Math.min(100, Math.round(100 * (e.hp || 0) / (e.max_hp || 1))))
const POTION = /зель|эликсир|настой|снадоб/i

function Bar({ e, enemy }) {
  const p = pct(e)
  const tone = enemy ? 'enemy' : p <= 25 ? 'low' : 'ally'
  return <span className={`px-bar ${tone}`}><i style={{ width: `${p}%` }} /></span>
}

function EnemyCard({ e, selected, hit, onPick }) {
  const [imgOk, setImgOk] = useState(true)
  const tag = portraitOf(e)
  return (
    <button type="button" className={`foe-card${selected ? ' selected' : ''}${hit ? ' hit' : ''}`}
      onClick={onPick} title={`Цель: ${e.name}`}>
      <span className="foe-portrait">
        {imgOk
          ? <img src={`/art/${tag}.webp`} alt="" onError={() => setImgOk(false)} />
          : <span className="foe-glyph">☠</span>}
        <span className="foe-init" title="Инициатива">{e.init}</span>
        {hit && <span className="foe-dmg" key={hit.n}>−{hit.dmg}</span>}
      </span>
      <span className="foe-name">{e.name}</span>
      <Bar e={e} enemy />
      <span className="foe-hp">{e.hp}/{e.max_hp}</span>
    </button>
  )
}

export default function CombatPanel({ combat, state, busy, onAct, holdMs = 0 }) {
  const order = combat.order || []
  const foes = order.filter((e) => e.side === 'enemy')
  const allies = order.filter((e) => e.side === 'ally')
  const [target, setTarget] = useState(null)
  const aim = foes.find((f) => f.name === target) || foes[0]

  // кого задели с прошлого хода: всплывающее «−N» и встряска карточки
  const prev = useRef({})
  const [hits, setHits] = useState({})
  useEffect(() => {
    const fresh = {}
    for (const e of order) {
      const was = prev.current[e.name]
      if (was != null && e.hp < was) fresh[e.name] = { dmg: was - e.hp, n: Date.now() }
    }
    prev.current = Object.fromEntries(order.map((e) => [e.name, e.hp]))
    setHits({})
    if (!Object.keys(fresh).length) return
    // пока на экране крутится кубик, попадание не показываем — иначе его никто не увидит
    const show = setTimeout(() => setHits(fresh), holdMs)
    const hide = setTimeout(() => setHits({}), holdMs + 1400)
    return () => { clearTimeout(show); clearTimeout(hide) }
  }, [combat])

  const potion = (state.inventory || []).find((it) => POTION.test(it))
  const weapon = state.equipment?.weapon?.name
  const act = (t) => !busy && onAct(t)

  return (
    <div className="battle">
      <div className="battle-head">
        <span>⚔ БОЙ</span>
        <span className="battle-round">РАУНД {combat.round || 1}</span>
      </div>

      <div className="init-strip" title="Очередь ходов по инициативе">
        {order.map((e, i) => (
          <span key={e.name + i}
            className={`init-chip ${e.side}${e.you ? ' you' : ''}${aim && e.name === aim.name ? ' aim' : ''}`}>
            <b>{e.init}</b>{e.you ? 'Ты' : e.name}
          </span>
        ))}
      </div>

      <div className="foes">
        {foes.map((e) => (
          <EnemyCard key={e.name} e={e} selected={aim && aim.name === e.name}
            hit={hits[e.name]} onPick={() => setTarget(e.name)} />
        ))}
      </div>

      <div className="allies">
        {allies.map((e) => (
          <div key={e.name} className={`ally-row${e.you ? ' you' : ''}${hits[e.name] ? ' hit' : ''}`}>
            <span className="ally-name">{e.you ? '★ Ты' : `⚔ ${e.name}`}</span>
            <Bar e={e} />
            <span className="ally-hp">{e.hp}/{e.max_hp}</span>
          </div>
        ))}
      </div>

      <div className="battle-actions">
        <button disabled={busy || !aim} onClick={() => act(`Атакую: ${aim.name}${weapon ? ` (${weapon})` : ''}`)}>
          ⚔ Удар{aim && foes.length > 1 ? <small> · {aim.name}</small> : null}
        </button>
        <button disabled={busy} onClick={() => act('Ухожу в глухую оборону, жду удара')}>🛡 Блок</button>
        <button disabled={busy || !potion} title={potion || 'Зелий нет'}
          onClick={() => act(`Пью «${potion}»`)}>🧪 Зелье</button>
        <button disabled={busy} onClick={() => act('Отступаю из боя')}>🏃 Бег</button>
      </div>
      {allies.length > 1 && (
        <div className="battle-hint">Соратникам приказывай текстом — все приказы в одном сообщении.</div>
      )}
    </div>
  )
}
