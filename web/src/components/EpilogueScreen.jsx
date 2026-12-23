import { useState } from 'react'
import SceneArt from './SceneArt.jsx'
import { useBack } from '../platform.js'

/* Коронация и летопись правления. Тексты скриптованные, как в прологе: ноль LLM. */

const STEPS = [
  {
    art: 'city',
    text: 'Три пики на площади больше не пустуют. Люди обходят их стороной, но каждый поднимает глаза: ' +
      'Жрец, Пастырь, Архимандрит. Те самые имена, которые Одо велел тебе запомнить.\n\n' +
      'Одо этого не увидел. Его кружка стоит на стойке вверх дном, и Пип никому не даёт её трогать.',
    next: 'Войти в Тронный зал',
  },
  {
    art: 'crown',
    text: 'Корону Пип несёт на том самом полотенце, которым протирал стойку старик. ' +
      'Тёмные пятна на зубцах так никто и не оттёр.\n\n' +
      '«Он говорил, мёртвому королю она не нужна, — Пип сглатывает. — Говорил: живому городу нужна. ' +
      'Город живой. Так что вот».',
    next: 'Надеть корону',
  },
  {
    text: 'Она всё ещё тяжелее, чем выглядит. Теперь ты знаешь, чем.\n\n' +
      'Снаружи сначала тихо. Потом кто-то стучит кружкой о стол, второй подхватывает, ' +
      'и вот уже стучит вся площадь: кружками, молотами, древками.\n\n' +
      'Последний король пал лицом к врагу. Следующий вернулся.',
    next: 'Открыть летопись',
  },
]

const People = ({ title, list, empty }) => (
  <div className="panel" style={{ width: '100%' }}>
    <span className="panel-title">{title}</span>
    {list.length === 0 && <p className="muted" style={{ margin: 0 }}>{empty}</p>}
    {list.map((p, i) => (
      <span key={i} className="inv-item">{p.name} · {p.rank || `${p.cls_name} · ур.${p.level}`}</span>
    ))}
  </div>
)

export default function EpilogueScreen({ chronicle, cycle, skipScene, onClose }) {
  const [step, setStep] = useState(skipScene ? STEPS.length : 0)
  useBack(onClose, true)
  const s = STEPS[step]

  if (s) {
    return (
      <div className="screen">
        <div className="panel log-outer">
          <span className="panel-title">The Last King · коронация</span>
          <div className="log-scroll">
            {s.art && <SceneArt tag={s.art} />}
            <div className="log-entry"><div className="log-narration">{s.text}</div></div>
          </div>
        </div>
        <div className="actions">
          <button className="primary" onClick={() => setStep(step + 1)}>▸ {s.next}</button>
        </div>
      </div>
    )
  }

  const c = chronicle || {}
  return (
    <div className="screen scrollable">
      <div className="death epilogue">
        <SceneArt tag="crown" />
        <h1>ЛЕТОПИСЬ ПРАВЛЕНИЯ</h1>
        <p className="muted">{cycle > 0 ? `Новая ночь ${cycle} пережита.` : 'Тьма под Кар-Мордом отступила.'}</p>
        <div className="panel" style={{ width: '100%' }}>
          <span className="panel-title">Счёт короны</span>
          <table className="stat-table">
            <tbody>
              <tr><td>Походов вниз</td><td>{c.runs}</td></tr>
              <tr><td>Самая большая глубина</td><td>{c.deepest}</td></tr>
              {(c.bosses || []).map((b) => <tr key={b}><td>{b}</td><td>☠</td></tr>)}
            </tbody>
          </table>
        </div>
        <People title="Остались внизу" list={c.fallen || []} empty="Никто. Такого летопись ещё не знала." />
        <People title="Увидели коронацию" list={[...(c.living || []), ...(c.companions || [])]}
          empty="Зал был пуст, но корона на месте." />
        <button className="primary" onClick={onClose}>▸ В ГОРОД</button>
      </div>
    </div>
  )
}
