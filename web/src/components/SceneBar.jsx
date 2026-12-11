import { useEffect, useState } from 'react'

/* Сцена значками: выходы, заметные предметы и кто здесь есть — из state.scene, который ведёт мастер.
   Касание открывает пару действий; выбранное уходит мастеру обычным текстом хода. */

const ICONS = [
  [/двер|врат|ворот|решётк|решетк/i, '🚪'], [/сундук|ларец|ящик|бочк/i, '📦'],
  [/жил|руд|самород|кристалл|золот/i, '⛏'], [/алтар|свеч|лампад|кадил/i, '🕯'],
  [/кост|череп|скелет|труп|тело/i, '💀'], [/колод|шахт|провал|яма|дыр/i, '🕳'],
  [/лестниц|ступен|спуск|вниз|подъёмник|подъемник|клеть/i, '⇩'], [/факел|костёр|костер|огон|горн/i, '🔥'],
  [/книг|свиток|письм|записк|карт/i, '📜'], [/ключ/i, '🗝'], [/зель|флакон|склянк/i, '🧪'],
  [/оруж|меч|топор|кинжал|лук|копь/i, '🗡'], [/вода|озер|ручей|лужа|затоп/i, '💧'],
  [/статуя|идол|изваян/i, '🗿'], [/рычаг|механизм|ворот\b/i, '⚙'], [/дерев|дуб|корн|куст/i, '🌳'],
]
const iconFor = (t, fallback) => (ICONS.find(([re]) => re.test(t)) || [null, fallback])[1]
const MINE = /жил|руд|самород|кристалл/i

function verbs(kind, name) {
  if (kind === 'exit') return [['Идти', `Иду: ${name}`], ['Прислушаться', `Прислушиваюсь у прохода: ${name}`]]
  if (kind === 'being') return [['Заговорить', `Заговариваю: ${name}`], ['Напасть', `Нападаю: ${name}`]]
  const out = [['Осмотреть', `Осматриваю: ${name}`]]
  if (MINE.test(name)) out.push(['Добыть', `Добываю: ${name}`])
  else out.push(['Взять', `Беру: ${name}`])
  out.push(['Использовать', `Использую: ${name}`])
  return out
}

export default function SceneBar({ scene, busy, onAct }) {
  const [open, setOpen] = useState(null) // {kind, name}
  useEffect(() => { setOpen(null) }, [scene])
  const exits = scene?.exits || []
  const objects = scene?.objects || []
  const beings = scene?.beings || []
  if (!exits.length && !objects.length && !beings.length) return null

  const chip = (kind, name, icon) => {
    const on = open && open.kind === kind && open.name === name
    return (
      <button type="button" key={kind + name} className={`scene-chip ${kind}${on ? ' on' : ''}`}
        disabled={busy} onClick={() => setOpen(on ? null : { kind, name })}>
        <span className="ico">{icon}</span>{name}
      </button>
    )
  }

  return (
    <div className="scene-bar">
      {(beings.length > 0 || objects.length > 0) && (
        <div className="scene-chips">
          {beings.map((b) => chip('being', b, '☻'))}
          {objects.map((o) => chip('object', o, iconFor(o, '✦')))}
        </div>
      )}
      {exits.length > 0 && (
        <div className="scene-chips exits">
          {exits.map((x) => chip('exit', x, '➜'))}
        </div>
      )}
      {open && (
        <div className="scene-verbs">
          <span className="muted">{open.name}:</span>
          {verbs(open.kind, open.name).map(([label, text]) => (
            <button key={label} disabled={busy} onClick={() => { setOpen(null); onAct(text) }}>{label}</button>
          ))}
        </div>
      )}
    </div>
  )
}
