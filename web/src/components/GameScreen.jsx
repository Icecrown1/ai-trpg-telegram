import { useEffect, useRef, useState } from 'react'
import DiceOverlay from './DiceOverlay.jsx'
import { useBack } from '../platform.js'
import SceneArt from './SceneArt.jsx'
import CombatPanel from './CombatPanel.jsx'
import SceneBar from './SceneBar.jsx'
import Gains from './Gains.jsx'
import MapView from './MapView.jsx'
import { gearStats, SLOT_RU, WEAR } from './Cost.jsx'

const STAT_RU = { STR: 'СИЛ', DEX: 'ЛОВ', CON: 'ВЫН', INT: 'ИНТ', WIS: 'МДР', CHA: 'ХАР' }
const mod = (v) => { const m = Math.floor((v - 10) / 2); return m >= 0 ? `+${m}` : `${m}` }

function Roll({ r }) {
  if (!r.rolls?.length) {
    // заклинание без кубика (Сон, Свет) или удар врага, которого нет: только исход
    return (
      <span className={`roll ${r.success === false ? 'fail' : 'crit'}`}>
        ✦ {r.reason || 'Заклинание'}{r.success === false ? '' : ' — действует'}
      </span>
    )
  }
  const isD20 = r.sides === 20 && r.count === 1
  const nat = r.rolls[0]
  const hasDc = typeof r.dc === 'number'
  let cls = ''
  if (isD20 && nat === 20) cls = 'crit'
  else if (isD20 && nat === 1) cls = 'fail'
  else if (hasDc) cls = r.success ? 'crit' : 'fail'
  const modStr = r.modifier ? (r.modifier > 0 ? `+${r.modifier}` : `${r.modifier}`) : ''
  return (
    <span className={`roll ${cls}`}>
      {r.reason && <>{r.reason}: </>}
      {r.spec ? r.spec : <>{r.count}d{r.sides}{modStr}</>}
      {' '}→ [{r.rolls.join(', ')}]{modStr} = <b>{r.total}</b>
      {hasDc && <> против СЛ {r.dc} — <b>{r.success ? 'УСПЕХ' : 'ПРОВАЛ'}</b></>}
    </span>
  )
}

export default function GameScreen({ run, user, meta, busy, error, onTurn, onAbandon, onSpendStat, onPickTalent, onPack, onGear }) {
  const depthLabel = meta?.dungeons?.find((d) => d.id === run.dungeon)?.depth_label || 'ЯРУС' 
  const [text, setText] = useState('')
  const [showInv, setShowInv] = useState(false)
  const [pendingRolls, setPendingRolls] = useState(null)
  const [showActions, setShowActions] = useState(false)
  const [showPack, setShowPack] = useState(false)
  const [showMap, setShowMap] = useState(false)
  const logRef = useRef(null)
  const s = run.state
  const log = run.log || []
  const lastActions = log.length ? log[log.length - 1].suggested_actions || [] : []
  const hpPct = Math.round((s.hp / s.max_hp) * 100)
  const resName = (id) => meta?.resources?.[id] || id
  // факел: сколько ходов до темноты (после — выход вслепую с половиной рюкзака)
  const maxTurns = meta?.max_turns_per_run || 60
  const torchLeft = Math.max(0, maxTurns - (run.turn_count || 0))
  const torchPct = Math.round((100 * torchLeft) / maxTurns)
  const lastTurn = log[log.length - 1]
  const fresh = !!lastTurn?.justArrived
  // всплывающее после хода ждёт, пока отыграет кубик
  const holdMs = fresh && lastTurn?.rolls?.length ? 1800 : 0
  const packRes = Object.entries(s.backpack?.res || {}).filter(([, n]) => n > 0)
  const stack = s.backpack?.stack || 3
  const slotsOf = (n) => Math.ceil(n / stack)
  const packLoad = packRes.reduce((a, [, n]) => a + slotsOf(n), 0)
  const combat = s.combat
  const floorGear = (s.floor && s.floor.place === (s.scene?.place || s.location) ? s.floor.gear : null) || []
  const here = s.scene?.place || s.location
  const floor = s.floor && s.floor.place === here ? s.floor : null
  const floorRes = Object.entries(floor?.res || {}).filter(([, n]) => n > 0)
  const floorItems = floor?.items || []

  useEffect(() => { setShowActions(false) }, [log.length])
  // Android «Назад»: закрыть открытую панель (лист персонажа, рюкзак, варианты действий)
  useBack(() => { setShowInv(false); setShowPack(false); setShowActions(false) },
    showInv || showPack || showActions)

  // Новая запись: влезает целиком — показать её от начала до конца. Не влезает (телефон, бой,
  // большой арт) — главное текст мастера: его начало вверху экрана, над ним краешек картинки.
  // Повторяется, когда догружается картинка: до загрузки у неё нулевая высота.
  const scrollToNewest = () => {
    const el = logRef.current
    if (!el) return
    const bottom = el.scrollHeight - el.clientHeight
    const entries = el.querySelectorAll('.log-entry')
    const lastEntry = entries[entries.length - 1]
    let top = bottom
    if (!busy && lastEntry) {
      const box = el.getBoundingClientRect().top
      const entryTop = el.scrollTop + lastEntry.getBoundingClientRect().top - box - 8
      const narr = lastEntry.querySelector('.log-narration')
      const narrTop = narr ? el.scrollTop + narr.getBoundingClientRect().top - box : entryTop
      top = entryTop >= bottom ? bottom : Math.min(bottom, Math.max(entryTop, narrTop - 120))
    }
    el.scrollTo({ top: Math.max(0, top), behavior: 'smooth' })
  }
  useEffect(scrollToNewest, [log.length, busy])

  // show the dice overlay when a new turn arrives with rolls
  useEffect(() => {
    const last = log[log.length - 1]
    const diced = (last?.rolls || []).filter((r) => r.rolls?.length)
    if (last?.justArrived && diced.length) {
      setPendingRolls(diced)
    }
  }, [log])

  const submit = (t) => {
    const value = (t ?? text).trim()
    if (!value || busy) return
    setText('')
    onTurn(value)
  }

  return (
    <div className="screen">
      <div className="panel">
        <span className="panel-title">
          {s.name} · {meta?.races?.[s.race] || s.race} · {meta?.classes?.[s.class]?.name || s.class} · ур.{s.level}
        </span>
        <div className="vitals">
          <div className={`vital${hpPct <= 25 ? ' low' : ''}`} title="Здоровье">
            <span className="vital-ico">❤</span>
            <span className={`px-bar ${hpPct <= 25 ? 'low' : 'ally'}`}><i style={{ width: `${hpPct}%` }} /></span>
            <b>{s.hp}/{s.max_hp}</b>
          </div>
          <div className={`vital torch${torchLeft <= 10 ? ' low' : ''}`}
            title="Ходов до темноты. Факел погаснет — выберешься вслепую и бросишь половину рюкзака">
            <span className="vital-ico">🔥</span>
            <span className={`px-bar ${torchLeft <= 10 ? 'low' : 'torch'}`}><i style={{ width: `${torchPct}%` }} /></span>
            <b>{torchLeft}</b>
          </div>
        </div>
        <div className="stats">
          <span>ЗОЛ <b>{s.gold}</b></span>
          <span title="Опыт до следующего уровня">ОПЫТ <b>{s.xp}/{s.level * 100}</b></span>
          <span>{depthLabel} <b>{s.depth}</b></span>
          {s.fate > 0 && <span title="Очко судьбы: спасёт от смерти один раз">СУДЬБА <b>◆</b></span>}
          {s.ward > 0 && <span className="ward" title="Синие сердца: каждое гасит один пропущенный удар">{'💙'.repeat(Math.min(6, s.ward))}</span>}
          {s.backpack && (
            <span className="pack-toggle" onClick={() => setShowPack((v) => !v)} title="Открыть рюкзак">
              🎒 <b>{packLoad}/{s.backpack.capacity}</b> {showPack ? '▾' : '▸'}
            </span>
          )}
          {s.map?.nodes?.length > 0 && (
            <span className="pack-toggle" onClick={() => setShowMap(true)} title="Карта яруса">🗺 <b>карта</b></span>
          )}
        </div>
        {showPack && (
          <div className="pack">
            {packRes.length === 0 && <p className="muted">Рюкзак пуст.</p>}
            {packRes.map(([id, n]) => (
              <div className="pack-row" key={id}>
                <span>{resName(id)} ×{n} <i className="muted">({slotsOf(n)} сл.)</i></span>
                <button disabled={busy} onClick={() => onPack({ action: 'drop', res: id })}>выбросить 1</button>
              </div>
            ))}
            {(floorRes.length > 0 || floorItems.length > 0 || floorGear.length > 0) && (
              <>
                <p className="muted" style={{ margin: '6px 0 2px' }}>На полу здесь:</p>
                {floorRes.map(([id, n]) => (
                  <div className="pack-row" key={'f' + id}>
                    <span>{resName(id)} ×{n}</span>
                    <button disabled={busy || packLoad >= s.backpack.capacity}
                      onClick={() => onPack({ action: 'take', res: id })}>подобрать</button>
                  </div>
                ))}
                {floorGear.map((it) => (
                  <div className="pack-row" key={'fg' + it.uid}>
                    <span>{it.name} <i className="muted">{gearStats(it)}</i></span>
                    <button disabled={busy} onClick={() => onGear({ action: 'take', uid: it.uid })}>подобрать</button>
                  </div>
                ))}
                {floorItems.map((it, i) => (
                  <div className="pack-row" key={'fi' + i}>
                    <span>{it}</span>
                    <button disabled={busy} onClick={() => onPack({ action: 'take', item: it })}>подобрать</button>
                  </div>
                ))}
              </>
            )}
            <p className="muted" style={{ fontSize: 11, marginTop: 4 }}>
              Слот держит стопку до {stack} одинаковых. Брошенное остаётся на этом месте. Уйдёшь дальше — не вернёшь.
            </p>
          </div>
        )}
        <button
          className="inv-toggle"
          onClick={() => setShowInv((v) => !v)}
        >
          {showInv ? '▾' : '▸'} персонаж и снаряжение ({s.inventory.length})
          {(s.stat_points > 0 || s.talent_points > 0) && <b> · ⬆ прокачка!</b>}
        </button>
        {combat && <CombatPanel combat={combat} state={s} busy={busy} onAct={submit}
          holdMs={holdMs} />}
        {!combat && (s.party || []).length > 0 && (
          <div className="inv" style={{ marginTop: 4 }}>
            {s.party.map((m) => (
              <span key={m.name} className="inv-item">
                ⚔ {m.name} · {m.cls_name || m.cls} · ❤{m.hp}/{m.max_hp}
              </span>
            ))}
          </div>
        )}
        {showInv && (
          <div className="inv sheet">
            <div style={{ marginBottom: 6 }}>
              {WEAR.map((sl) => {
                const it = s.equipment?.[sl]
                return (
                  <div className="pack-row" key={sl}>
                    <span>{SLOT_RU[sl]}: {it ? <><b>{it.name}</b> <i className="muted">{gearStats(it)}</i></> : <i className="muted">пусто</i>}</span>
                    {it && <button disabled={busy} onClick={() => onGear({ action: 'unequip', slot: sl })}>снять</button>}
                  </div>
                )
              })}
              {(s.bag || []).length > 0 && <p className="muted" style={{ margin: '6px 0 2px' }}>Сумка ({s.bag.length}/6):</p>}
              {(s.bag || []).map((it) => (
                <div className="pack-row" key={it.uid}>
                  <span>{it.name} <i className="muted">{gearStats(it)}</i></span>
                  <span className="row-btns">
                    <button disabled={busy} onClick={() => onGear({ action: 'equip', uid: it.uid })}>надеть</button>
                    <button disabled={busy} onClick={() => window.confirm(`Бросить «${it.name}» здесь?`) && onGear({ action: 'drop', uid: it.uid })}>бросить</button>
                  </span>
                </div>
              ))}
            </div>
            {s.stat_points > 0 && (
              <p className="muted" style={{ marginBottom: 4 }}>Свободных очков характеристик: <b>{s.stat_points}</b> — жми ⊕</p>
            )}
            <div className="char-stats">
              {Object.entries(s.stats || {}).map(([k, v]) => (
                <span key={k}>
                  {STAT_RU[k] || k} <b>{v}</b> <i>({mod(v)})</i>
                  {s.stat_points > 0 && (
                    <button className="plus-btn" disabled={busy} onClick={() => onSpendStat(k)}>⊕</button>
                  )}
                </span>
              ))}
            </div>
            {(s.talents || []).length > 0 && (
              <div style={{ marginBottom: 6 }}>
                {s.talents.map((t) => (
                  <span key={t} className="inv-item spell" title={meta?.talents?.[t]?.desc}>
                    ✦ {meta?.talents?.[t]?.name || t}
                  </span>
                ))}
              </div>
            )}
            {s.talent_points > 0 && (
              <div className="panel" style={{ marginBottom: 8 }}>
                <span className="panel-title">Выбор таланта ({s.talent_points})</span>
                {Object.entries(meta?.talents || {})
                  .filter(([id]) => !(s.talents || []).includes(id))
                  .map(([id, t]) => (
                    <div key={id} style={{ marginBottom: 6 }}>
                      <button disabled={busy} onClick={() => onPickTalent(id)}>{t.name}</button>
                      <span className="muted" style={{ marginLeft: 8, fontSize: 12 }}>{t.desc}</span>
                    </div>
                  ))}
              </div>
            )}
            {s.inventory.map((it, i) => {
              const artDesc = meta?.artifacts?.[it]
              return artDesc
                ? <span key={i} className="inv-item artifact" title={artDesc}
                    onClick={() => window.alert(`◈ ${it}\n\n${artDesc}`)}>◈ {it}</span>
                : <span key={i} className="inv-item" onClick={() => !busy &&
                    window.confirm(`Выбросить «${it}» на пол?`) && onPack({ action: 'drop', item: it })}>{it}</span>
            })}
            {s.spells?.length > 0 && (
              <div style={{ marginTop: 4 }}>
                {s.spells.map((sp, i) => {
                  const left = s.charges?.[sp]
                  return <span key={i} className={`inv-item spell${left === 0 ? ' spent' : ''}`}
                    title={left == null ? 'без зарядов' : `зарядов на поход: ${left}`}>
                    ✦ {sp}{left != null && <b> ·{left}</b>}</span>
                })}
              </div>
            )}
          </div>
        )}
      </div>

      {!combat && <SceneBar scene={s.scene} busy={busy} onAct={submit} />}

      <div className="panel log-outer">
        <span className="panel-title">{here}</span>
        <div className="log-scroll" ref={logRef}>
        {log.map((t, i) => (
          <div className="log-entry" key={i}>
            {t.player_input !== '[начало забега]' && (
              <div className="log-player">{t.player_input}</div>
            )}
            {t.rolls?.length > 0 && (
              <div>{t.rolls.map((r, j) => <Roll r={r} key={j} />)}</div>
            )}
            {t.scene_art && <SceneArt tag={t.scene_art} onLoad={i === log.length - 1 ? scrollToNewest : undefined} />}
            <div className="log-narration">{t.narration}</div>
          </div>
        ))}
        {busy && <div className="typing">Мастер подземелья думает</div>}
        {error && <p className="error">{error}</p>}
        </div>
      </div>

      {lastActions.length > 0 && (
        <button className="actions-toggle" onClick={() => setShowActions((v) => !v)}>
          {showActions ? '▾' : '▸'} варианты действий ({lastActions.length})
        </button>
      )}
      {showActions && (
        <div className="actions">
          {lastActions.map((a, i) => (
            <button key={i} disabled={busy}
              onClick={() => { setShowActions(false); submit(a) }}>{a}</button>
          ))}
        </div>
      )}

      <div className="input-row">
        <input
          type="text"
          placeholder="Что ты делаешь?"
          value={text}
          maxLength={500}
          disabled={busy}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && submit()}
        />
        <button className="primary" disabled={busy || !text.trim()} onClick={() => submit()}>
          ▸
        </button>
      </div>

      <button className="muted" style={{ border: 'none', alignSelf: 'center', fontSize: 12 }}
        onClick={onAbandon} disabled={busy}>
        покинуть подземелье (забег будет потерян)
      </button>

      <Gains state={s} fresh={fresh} holdMs={holdMs} resName={resName} />

      {showMap && <MapView map={s.map} depthLabel={depthLabel} busy={busy} onGo={submit}
        onClose={() => setShowMap(false)} />}

      {pendingRolls && (
        <DiceOverlay rolls={pendingRolls} onDone={() => setPendingRolls(null)} />
      )}
    </div>
  )
}
