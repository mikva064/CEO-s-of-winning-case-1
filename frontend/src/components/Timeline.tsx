import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { EyeOff, Sparkles, Copy } from 'lucide-react'
import type { AnimalEvent, EventType } from '../lib/types'
import { EVENT_META } from '../lib/roles'
import { useSession } from '../lib/session'
import { fmtDate, fmtDateTime } from '../lib/format'
import { tr } from '../lib/i18n'


function Details({ e }: { e: AnimalEvent }) {
  const parts: React.ReactNode[] = []
  const v = (k: string) => e[k] as string | number | undefined | null
  switch (e.type) {
    case 'birth':
      if (v('origin')) parts.push(v('origin'))
      if (v('motherInv')) parts.push(<>{tr("мать инв.")} {v('motherInv')}</>)
      if (v('fatherName')) parts.push(<>{tr("отец")} {v('fatherName')}</>)
      break
    case 'arrival':
      parts.push(v('origin'))
      if (v('countryNo')) parts.push(<span className="font-mono">{v('countryNo')}</span>)
      break
    case 'move':
      if (v('reason')) parts.push(<>{tr("основание:")} {v('reason')}</>)
      break
    case 'insemination':
      parts.push(<>{tr("бык")} <b>{v('bull') ?? '—'}</b>{v('bullCode') ? <span className="font-mono text-ink-3"> {v('bullCode')}</span> : null}</>)
      if (e.sexed) parts.push(tr("сексированное семя"))
      if (v('method')) parts.push(tr(String(v('method'))))
      if (v('uziResult')) parts.push(<span className={`chip ${v('uziResult') === 'стельная' ? 'bg-[#e3f5e7] text-ok' : 'bg-paper-2 text-ink-2'}`}>{tr("УЗИ")} {fmtDate(v('uziDate') as string)}: {tr(String(v('uziResult')))}</span>)
      else parts.push(<span className="chip bg-[#fdf3dc] text-warn">{tr("УЗИ нет")}</span>)
      break
    case 'uzi':
      break
    case 'calving':
      if (v('lactation') != null) parts.push(<>{v('lactation')}{tr("-я лактация")}</>)
      if (v('course')) parts.push(<>{tr("ход:")} {tr(String(v('course')))}</>)
      if (v('calfId')) parts.push(<Link className="text-sky-600 font-semibold hover:underline" to={`/a/${encodeURIComponent(String(v('calfId')))}`}>{tr("телёнок инв.")} {v('calfInv')} →</Link>)
      else if (v('calfInv')) parts.push(<>{tr("телёнок инв.")} {v('calfInv')}</>)
      if (v('note')) parts.push(<b className="text-stamp">{v('note')}</b>)
      break
    case 'milk':
      parts.push(<>{tr("жир")} {v('fat') ?? '—'}%</>, <>{tr("белок")} {v('protein') ?? '—'}%</>,
        <span className={Number(v('scc')) > 200 ? 'text-stamp font-semibold' : ''}>SCC {v('scc') ?? '—'}</span>)
      if (v('dim') != null) parts.push(<>{tr("день")} {v('dim')}</>)
      break
    case 'treatment':
      parts.push(<><b>{v('drug')}</b> {v('dose')} {v('route')}</>)
      if (v('courseDays')) parts.push(<>{tr("курс")} {v('courseDays')} {tr("дн.")}</>)
      if (Number(v('milkWithdrawalDays')) > 0) parts.push(<span className="chip bg-[#fbe8eb] text-stamp">{tr("молоко не сдавать до")} {fmtDate(v('withdrawalUntil') as string)}</span>)
      break
    case 'vet':
      if (v('drug')) parts.push(v('drug'))
      if (v('series')) parts.push(<>{tr("серия")} {v('series')}</>)
      if (v('result')) parts.push(<span className={`chip ${v('result') === 'положительно' ? 'bg-stamp text-white' : 'bg-[#e3f5e7] text-ok'}`}>{tr(String(v('result')))}</span>)
      break
    case 'disposal':
      parts.push(v('reason'))
      if (v('weight')) parts.push(<>{v('weight')} {tr("кг")}</>)
      if (v('act')) parts.push(<>{tr("акт №")} {v('act')}</>)
      break
  }
  const items = parts.filter(Boolean)
  if (!items.length) return null
  return <div className="text-sm text-ink-2 mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1">{items.map((p, i) => <span key={i}>{p}</span>)}</div>
}

const SECTION_RU: Record<string, string> = { inseminations: 'осеменения и УЗИ', vet_events: 'ветмероприятия' }

export default function Timeline({ events, hiddenSections = [] }: { events: AnimalEvent[]; hiddenSections?: string[] }) {
  const { sees } = useSession()
  const visible = events.filter(e => sees(e.type))
  const hidden = events.length - visible.length
  const types = useMemo(() => Array.from(new Set(visible.map(e => e.type))) as EventType[], [visible])
  const [off, setOff] = useState<Set<EventType>>(new Set(['milk']))
  const [desc, setDesc] = useState(true)

  const [limit, setLimit] = useState(25)
  const list = visible.filter(e => !off.has(e.type) || e.local)
  const ordered = (desc ? [...list].reverse() : list).slice(0, limit)
  const byYear: [string, AnimalEvent[]][] = []
  for (const e of ordered) {
    const y = e.date.slice(0, 4)
    if (byYear[byYear.length - 1]?.[0] !== y) byYear.push([y, []])
    byYear[byYear.length - 1][1].push(e)
  }

  const toggle = (t: EventType) => setOff(s => { const n = new Set(s); n.has(t) ? n.delete(t) : n.add(t); return n })

  return (
    <div>
      <div className="px-5 pb-3 flex flex-wrap gap-1.5 items-center">
        {types.map(t => {
          const on = !off.has(t)
          const n = visible.filter(e => e.type === t).length
          return (
            <button key={t} onClick={() => toggle(t)}
              className={`chip border transition ${on ? '' : 'opacity-50 bg-white'}`}
              style={on ? { background: EVENT_META[t].bg, color: EVENT_META[t].color, borderColor: 'transparent' } : { borderColor: '#d8e1ea', color: '#6b7a8f' }}>
              <span className="w-2 h-2 rounded-full" style={{ background: EVENT_META[t].color }} />{EVENT_META[t].label} · {n}
            </button>
          )
        })}
        <button onClick={() => setDesc(!desc)} className="chip border border-line text-ink-2 ml-auto">{desc ? tr("Сначала новые") : tr("С рождения")}</button>
      </div>
      {hiddenSections.length > 0 && (
        <div className="mx-5 mb-3 text-xs text-ink-3 flex items-center gap-1.5"><EyeOff size={13} />
          {tr("Не входит в работу вашей роли:")} {hiddenSections.map(s => tr(SECTION_RU[s] ?? s)).join(', ')}
        </div>
      )}
      {hidden > 0 && (
        <div className="mx-5 mb-3 text-xs text-ink-3 flex items-center gap-1.5"><EyeOff size={13} />{tr("Скрыто для вашей роли:")} {hidden} {tr("записей")}</div>
      )}
      <div className="px-5 pb-5">
        {byYear.map(([y, evs]) => (
          <div key={y}>
            <div className="sticky top-16 z-10 bg-white/95 backdrop-blur py-1.5 text-sm font-extrabold text-ink-3">{y}</div>
            <ol className="relative border-l-2 border-line ml-2">
              {evs.map(e => {
                const m = EVENT_META[e.type]
                return (
                  <li key={e.id} className={`relative pl-6 pb-4 ${e.local ? 'animate-[pulse_1.5s_ease-in-out_2]' : ''}`}>
                    <span className="absolute -left-[7px] top-1.5 w-3 h-3 rounded-full ring-4 ring-white" style={{ background: m.color }} />
                    <div className={`rounded-xl ${e.local ? 'bg-sky-50 -mx-2 px-2 py-1.5' : ''}`}>
                      <div className="flex items-baseline gap-2 flex-wrap">
                        <span className="text-xs font-mono text-ink-3 w-[74px] shrink-0">{fmtDate(e.date)}</span>
                        <span className="font-semibold">{e.title}</span>
                        {e.local && <span className="chip bg-sky text-white"><Sparkles size={11} />{tr("новая запись")}</span>}
                        {e.duplicate && <span className="chip bg-[#fdf3dc] text-warn"><Copy size={11} />{tr("дубль")}</span>}
                        {e.inferred && <span className="chip bg-paper-2 text-ink-2">{tr("восстановлено")}</span>}
                      </div>
                      <div className="sm:pl-[82px]">
                        <Details e={e} />
                        <div className="text-[11px] text-ink-3 mt-1">
                          {[e.author, e.role, e.source].filter(Boolean).join(' · ')}
                          {e.createdAt && <> {tr("· внесено")} {fmtDateTime(e.createdAt)}</>}
                        </div>
                      </div>
                    </div>
                  </li>
                )
              })}
            </ol>
          </div>
        ))}
        {!list.length && <div className="text-sm text-ink-3 py-4">{tr("Нет событий выбранных типов")}</div>}
        {list.length > limit && (
          <div className="flex gap-2 pt-2">
            <button className="btn-ghost flex-1" onClick={() => setLimit(l => l + 50)}>{tr("Показать ещё (")}{list.length - limit})</button>
            <button className="btn-ghost" onClick={() => setLimit(100000)}>{tr("Всю историю")}</button>
          </div>
        )}
      </div>
    </div>
  )
}
