// Площадь города: пиксельные спрайты зданий из состояния города. Касание здания открывает его вкладку.
// Спрайты — строки 16×12, по символу на пиксель; рисуются SVG-прямоугольниками без сглаживания.

const PAL = { A: '#ffb000', D: '#b87c00', F: '#5c3d00', Y: '#ffe08a', K: '#1e1206', R: '#ff5c00' }

const SPRITES = {
  tavern: [
    '......AAAA......',
    '....AADDDDAA....',
    '...ADDDDDDDDA...',
    '..ADDDDDDDDDDA..',
    '.AAAAAAAAAAAAAA.',
    '..FFFFFFFFFFFF..',
    '..FYYFFFFFFYYF..',
    '..FYYFFAAFFYYF..',
    '..FFFFFKKFFFFF..',
    '..FFFFFKKFFFFF..',
    '..FFFFFKKFFFFF..',
    'AAAAAAAAAAAAAAAA',
  ],
  throne: [
    '.A....YYY.....A.',
    '.AA..AAAAAA..AA.',
    '.DD..DDDDDD..DD.',
    '.DD.DDDYYDDD.DD.',
    '.DDDDDDYYDDDDDD.',
    '.DDDDDDDDDDDDDD.',
    '.DYDDDDAADDDDYD.',
    '.DDDDDAKKADDDDD.',
    '.DDDDDAKKADDDDD.',
    '.DDDDDAKKADDDDD.',
    '.DDDDDAKKADDDDD.',
    'AAAAAAAAAAAAAAAA',
  ],
  forge: [
    '...........FF...',
    '..........RR....',
    '..........AAA...',
    '....AAAAAAADA...',
    '...ADDDDDDDDA...',
    '..ADDDDDDDDDDA..',
    '.AAAAAAAAAAAAAA.',
    '..FFFFFFFFFFFF..',
    '..FRRFFFFFFAAF..',
    '..FRYRFFFFFKKF..',
    '..FRRFFFFFFKKF..',
    'AAAAAAAAAAAAAAAA',
  ],
  mage_tower: [
    '........Y.......',
    '.......AAA......',
    '......ADDDA.....',
    '.....ADDDDDA....',
    '....AAAAAAAAA...',
    '......FFFFF.....',
    '......FFYFF.....',
    '......FFFFF.....',
    '......FYFFF.....',
    '......FFAFF.....',
    '......FFKFF.....',
    'AAAAAAAAAAAAAAAA',
  ],
  store: [
    '................',
    '...AAAAAAAAAA...',
    '..ADDDDDDDDDDA..',
    '.AAAAAAAAAAAAAA.',
    '..FFFFFFFFFFFF..',
    '..FKKKKKKKKKKF..',
    '..FKDDKDDKDDKF..',
    '..FKDDKDDKDDKF..',
    '..FKKKKKKKKKKF..',
    '..FKDDKDDKKKKF..',
    '..FKDDKDDKKKKF..',
    'AAAAAAAAAAAAAAAA',
  ],
  gate: [
    '....AAAAAAAA....',
    '...ADDDDDDDDA...',
    '..ADDKKKKKKDDA..',
    '..ADKKKKKKKKDA..',
    '..ADKKKKKKKKDA..',
    '..ADKKKKKKKKDA..',
    '..ADKKKKKKKKDA..',
    '..ADKKKRRKKKDA..',
    '..ADKKKKKKKKDA..',
    '..ADKKKKKKKKDA..',
    '.AADKKKKKKKKDAA.',
    'AAAAAAAAAAAAAAAA',
  ],
  ruin: [
    '................',
    '................',
    '....F...........',
    '....FF......F...',
    '...FFF.....FF...',
    '...FDF....FFF...',
    '..FFDFF...FDF...',
    '..FDDDF..FFDFF..',
    '.FFDFDFFFFDDDF..',
    '.FDDDDDDDFDFDF..',
    '.FDDDDDDDDDDDF..',
    'FFFFFFFFFFFFFFFF',
  ],
  pike: [
    '......AAA.......',
    '.....AYAYA......',
    '.....AAAAA......',
    '......AKA.......',
    '.......D........',
    '.......D........',
    '.......D........',
    '.......D........',
    '.......D........',
    '.......D........',
    '.......D........',
    '.....FFFFF......',
  ],
  pike_empty: [
    '.......F........',
    '.......F........',
    '.......D........',
    '.......D........',
    '.......D........',
    '.......D........',
    '.......D........',
    '.......D........',
    '.......D........',
    '.......D........',
    '.......D........',
    '.....FFFFF......',
  ],
}

export function Sprite({ name, dim = false, className = '' }) {
  const rows = SPRITES[name] || SPRITES.ruin
  const rects = []
  rows.forEach((row, y) => {
    let x = 0
    while (x < row.length) {
      const c = row[x]
      if (c === '.') { x++; continue }
      let w = 1
      while (row[x + w] === c) w++
      rects.push(<rect key={`${x}-${y}`} x={x} y={y} width={w} height={1} fill={dim ? PAL.F : PAL[c]} />)
      x += w
    }
  })
  return (
    <svg className={`px-sprite ${className}`} viewBox="0 0 16 12" shapeRendering="crispEdges" aria-hidden="true">
      {rects}
    </svg>
  )
}

const RES_ICON = {
  wood: '🪵', wood_hard: '🪵', wood_enchanted: '🌿', stone: '🪨', iron: '⛏', mithril: '💎',
  leather: '🧥', cloth: '🧵', bone: '🦴', ash_essence: '🔥', soul_shard: '💠', living_gold: '✨',
  beam: '🪚', iron_ingot: '🔩', cut_stone: '🧱', enchanted_cloth: '🪄', rune_stone: '🗿',
}

/** Доля собранного для следующего уровня: золото и материалы, каждая позиция не больше нужного. */
export function buildProgress(costList) {
  const need = (costList || []).reduce((s, c) => s + c.need, 0)
  if (!need) return 1
  return (costList || []).reduce((s, c) => s + Math.min(c.have, c.need), 0) / need
}

const SHORT = { tavern: 'Таверна', throne: 'Трон', forge: 'Кузница', mage_tower: 'Башня' }

function Pips({ lvl, max }) {
  if (!max) return null
  return (
    <span className="pips" aria-label={`уровень ${lvl} из ${max}`}>
      {Array.from({ length: max }, (_, i) => <i key={i} className={i < lvl ? 'on' : ''} />)}
    </span>
  )
}

function Tile({ id, label, sprite, dim, selected, onPick, children, badge }) {
  return (
    <button type="button" className={`sq-tile${selected ? ' sel' : ''}${dim ? ' dim' : ''}`} onClick={() => onPick(id)}>
      {badge && <span className={`sq-badge ${badge.kind}`}>{badge.text}</span>}
      <Sprite name={sprite} dim={dim} />
      <span className="sq-name">{label}</span>
      {children}
    </button>
  )
}

export default function CitySquare({ city, tutorial, selected, onPick }) {
  const b = city.buildings || {}
  const ups = city.upgrades || {}
  const maxes = city.building_max || {}
  const names = city.resource_names || {}
  const order = tutorial ? ['tavern'] : ['tavern', 'throne', 'forge', 'mage_tower']

  const tiles = order.map((bid) => {
    const lvl = b[bid] || 0
    const up = ups[bid]
    const locked = !!up?.locked
    const built = lvl > 0
    const pct = up && !locked ? buildProgress(up.cost_list) : null
    let badge = null
    if (locked) badge = { kind: 'lock', text: '🔒' }
    else if (up?.affordable) badge = { kind: 'up', text: '▲' }
    if (bid === 'throne' && city.daily && !city.daily.done && city.daily.can_claim) badge = { kind: 'up', text: '!' }
    return (
      <Tile key={bid} id={bid} label={SHORT[bid] || city.building_names?.[bid]}
        sprite={built ? bid : 'ruin'} dim={locked} selected={selected === bid} onPick={onPick} badge={badge}>
        <Pips lvl={lvl} max={maxes[bid]} />
        {pct !== null && !up.affordable && (
          <span className="px-bar build" title={`собрано ${Math.round(pct * 100)}%`}>
            <i style={{ width: `${Math.round(pct * 100)}%` }} />
          </span>
        )}
        {locked && <span className="sq-note">заперто</span>}
        {!locked && !up && built && <span className="sq-note">предел</span>}
      </Tile>
    )
  })

  const ruins = tutorial ? (city.ruins || []).filter((r) => !r.cleared) : []
  ruins.forEach((r) => tiles.push(
    <Tile key={r.id} id={`ruin:${r.id}`} label="Руины" sprite="ruin" selected={selected === `ruin:${r.id}`}
      onPick={onPick} badge={{ kind: 'up', text: '⚒' }}>
      <span className="sq-note">разобрать</span>
    </Tile>,
  ))

  const resCount = Object.values(city.resources || {}).reduce((s, n) => s + n, 0)
  tiles.push(
    <Tile key="store" id="store" label="Склад" sprite="store" selected={selected === 'store'} onPick={onPick}>
      <span className="sq-note">{resCount} ед.</span>
    </Tile>,
  )
  if (!tutorial) {
    const blocked = city.runs_left === 0
    tiles.push(
      <Tile key="gate" id="gate" label="Врата" sprite="gate" selected={selected === 'gate'} onPick={onPick}
        badge={blocked ? { kind: 'lock', text: '⏳' } : null}>
        <span className="sq-note">{blocked ? city.next_run_in || 'закрыты' : `${city.runs_left}/${city.runs_per_window}`}</span>
      </Tile>,
    )
  }

  const res = Object.entries(city.resources || {}).filter(([, n]) => n > 0)

  return (
    <div className="square">
      <div className="sq-res" onClick={() => onPick('store')}>
        <span className="sq-chip gold" title="Казна">◉ {city.gold || 0}</span>
        {res.map(([rid, n]) => (
          <span key={rid} className="sq-chip" title={names[rid] || rid}>
            <span className="ico">{RES_ICON[rid] || '▪'}</span>{n}
          </span>
        ))}
        {res.length === 0 && <span className="sq-chip muted">склад пуст</span>}
      </div>
      <div className="sq-grid">{tiles}</div>
      {!tutorial && city.trophies?.length > 0 && (
        <div className="sq-pikes" title="Хозяева подземелий. Убей и вернись живым — голова встанет на площади">
          {city.trophies.map((t) => (
            <div key={t.dungeon} className={`sq-pike${t.defeated ? ' done' : ''}`}>
              <Sprite name={t.defeated ? 'pike' : 'pike_empty'} />
              <span>{t.boss}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
