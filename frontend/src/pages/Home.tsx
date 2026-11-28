import { useEffect, useMemo, useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { Droplets, Baby, Stethoscope, ScanLine, AlertOctagon, Hospital, Milk, CalendarClock, FileWarning, ChevronDown, AlertTriangle } from 'lucide-react'

const ICONS: Record<string, typeof Milk> = { drop: Droplets, baby: Baby, scan: ScanLine, alert: AlertTriangle, hospital: Hospital, calendar: CalendarClock, milk: Milk, octagon: AlertOctagon, steth: Stethoscope, file: FileWarning }
import { api, isMock } from '../lib/api'
import * as backend from '../lib/backend'
import type { WLData } from '../lib/backend'
import { useSession } from '../lib/session'
import { ROLES, EVENT_META } from '../lib/roles'
import type { AnimalSummary, EventType, HerdStats } from '../lib/types'
import { addDays, daysBetween, fmtDate } from '../lib/format'
import { AnimalRow, Empty, Loading } from '../components/ui'
import SearchBox from '../components/SearchBox'

interface WL { key: string; title: string; hint: string; Icon: typeof Milk; tone: string; items: AnimalSummary[]; sub: (a: AnimalSummary) => React.ReactNode }

function fromMock(wl: WL): WLView {
  return { ...wl, rows: wl.items.map(a => ({ a, sub: wl.sub(a) })) }
}
function fromBackend(d: WLData): WLView {
  return { key: d.key, title: d.title, hint: d.hint, Icon: ICONS[d.icon] ?? Milk, tone: d.tone,
    rows: d.items.map(i => ({ a: i.a, sub: i.alert ? <b className="text-stamp">{i.sub}</b> : i.sub })) }
}
interface WLView { key: string; title: string; hint: string; Icon: typeof Milk; tone: string; rows: { a: AnimalSummary; sub: React.ReactNode }[] }

function WorkList({ wl }: { wl: WLView }) {
  const [all, setAll] = useState(false)
  const shown = all ? wl.rows : wl.rows.slice(0, 6)
  return (
    <section className="card overflow-hidden">
      <header className="px-5 pt-4 pb-3 flex items-start gap-3">
        <span className={`w-10 h-10 rounded-xl grid place-items-center shrink-0 ${wl.tone}`}><wl.Icon size={20} /></span>
        <div className="flex-1 min-w-0">
          <h2 className="font-bold leading-tight">{wl.title}</h2>
          <p className="text-xs text-ink-3 mt-0.5">{wl.hint}</p>
        </div>
        <span className="text-2xl font-extrabold tabular-nums">{wl.rows.length}</span>
      </header>
      <div className="border-t border-line">
        {shown.length ? shown.map(r => <AnimalRow key={r.a.id} a={r.a} sub={r.sub} right={<span />} />) : <Empty>Всё сделано</Empty>}
      </div>
      {wl.rows.length > 6 && (
        <button onClick={() => setAll(!all)} className="w-full py-2.5 text-sm font-semibold text-sky-600 hover:bg-paper border-t border-line flex items-center justify-center gap-1">
          {all ? 'Свернуть' : `Показать все ${wl.rows.length}`}<ChevronDown size={16} className={all ? 'rotate-180' : ''} />
        </button>
      )}
    </section>
  )
}

export default function Home() {
  const { session } = useSession()
  const [animals, setAnimals] = useState<AnimalSummary[] | null>(null)
  const [herd, setHerd] = useState<HerdStats | null>(null)
  const [remote, setRemote] = useState<WLView[] | null>(null)
  const [err, setErr] = useState('')
  useEffect(() => {
    if (isMock) { api.getHerd().then(setHerd).catch(e => setErr(String(e.message))); api.listAnimals().then(setAnimals) }
    else if (session && session.role !== 'manager') {
      setHerd({ asOf: '' } as HerdStats)  // главной на сервере нужны только задачи
      backend.workLists(session.role).then(l => setRemote(l.map(fromBackend))).catch(e => setErr(String(e.message)))
    }
  }, [session])

  const mockLists = useMemo<WL[]>(() => {
    if (!animals || !herd || !session) return []
    const today = herd.asOf
    const herdA = animals.filter(a => a.inHerd)
    const withdrawal: WL = {
      key: 'wd', title: 'Молоко — не в общий танк', hint: 'Идёт срок ожидания после лечения антибиотиками',
      Icon: Droplets, tone: 'bg-[#fbe8eb] text-stamp',
      items: herdA.filter(a => a.withdrawalUntil).sort((a, b) => a.withdrawalUntil!.localeCompare(b.withdrawalUntil!)),
      sub: a => <b className="text-stamp">до {fmtDate(a.withdrawalUntil)} · {a.withdrawalDrug}</b>,
    }
    const calving = (days: number): WL => ({
      key: 'calv', title: `Отёл в ближайшие ${days} дней`, hint: 'По дате осеменения и УЗИ «стельная» (+280 дн.)',
      Icon: Baby, tone: 'bg-[#fbe9f1] text-[#d0679a]',
      items: herdA.filter(a => a.pregnant && a.expectedCalving && a.expectedCalving <= addDays(today, days))
        .sort((a, b) => a.expectedCalving!.localeCompare(b.expectedCalving!)),
      sub: a => {
        const d = daysBetween(today, a.expectedCalving!)
        return d < 0 ? <b className="text-stamp">просрочен на {-d} дн. ({fmtDate(a.expectedCalving)})</b> : <>ожидается {fmtDate(a.expectedCalving)} · через {d} дн.</>
      },
    })
    const monthStart = today.slice(0, 8) + '01'
    const noMilk: WL = {
      key: 'nomilk', title: 'Контрольная дойка в этом месяце', hint: `Дойные без записи с ${fmtDate(monthStart)}`,
      Icon: Milk, tone: 'bg-sky-50 text-sky-600',
      items: herdA.filter(a => a.lactating && (!a.lastMilk || a.lastMilk.date < monthStart) && (a.dim ?? 0) > 7),
      sub: a => <>последняя {fmtDate(a.lastMilk?.date)} · {a.lastMilk?.kg ?? '—'} кг</>,
    }
    const uzi: WL = {
      key: 'uzi', title: 'Ждут УЗИ на стельность', hint: 'Осеменены 28+ дней назад, результата нет',
      Icon: ScanLine, tone: 'bg-[#eeeafc] text-[#6a4ce2]',
      items: herdA.filter(a => a.lastInsemination && !a.lastInsemination.uziResult && daysBetween(a.lastInsemination.date, today) >= 28),
      sub: a => <>осеменение {fmtDate(a.lastInsemination!.date)} · {a.lastInsemination!.bull}</>,
    }
    const open: WL = {
      key: 'open', title: 'Не стельные > 100 дней после отёла', hint: 'Сервис-период затянулся — каждый день стоит денег',
      Icon: CalendarClock, tone: 'bg-[#fdf3dc] text-warn',
      items: herdA.filter(a => a.lactating && !a.pregnant && (a.dim ?? 0) > 100).sort((a, b) => (b.dim ?? 0) - (a.dim ?? 0)),
      sub: a => <>{a.dim} дн. в лактации · осеменений: {a.inseminationsSinceCalving}</>,
    }
    const positive: WL = {
      key: 'pos', title: 'Положительные результаты исследований', hint: 'Лейкоз / бруцеллёз / туберкулёз — изоляция и решение',
      Icon: AlertOctagon, tone: 'bg-stamp text-white',
      items: herdA.filter(a => a.warnings.some(w => w.code === 'positive_test')),
      sub: a => <b className="text-stamp">{a.warnings.find(w => w.code === 'positive_test')!.text}</b>,
    }
    const hospital: WL = {
      key: 'hosp', title: 'В госпитале', hint: 'Текущая группа «Госпиталь»', Icon: Hospital, tone: 'bg-[#fbe8eb] text-stamp',
      items: herdA.filter(a => a.group === 'Госпиталь'), sub: a => <>{a.lactation ? `${a.lactation}-я лактация` : 'тёлка'}</>,
    }
    const fresh: WL = {
      key: 'fresh', title: 'Новотельные — первые 10 дней', hint: 'Риск: задержание последа, кетоз, парез', Icon: Stethoscope,
      tone: 'bg-[#fbe9f1] text-[#d0679a]',
      items: herdA.filter(a => a.lastCalving && daysBetween(a.lastCalving, today) <= 10),
      sub: a => <>отёл {fmtDate(a.lastCalving)}</>,
    }
    const overdue: WL = {
      key: 'vetover', title: 'Просрочены плановые исследования', hint: 'Туберкулинизация / бруцеллёз — раз в год', Icon: FileWarning,
      tone: 'bg-[#fdf3dc] text-warn', items: herdA.filter(a => a.warnings.some(w => w.code === 'vet_overdue')),
      sub: a => <>{a.warnings.filter(w => w.code === 'vet_overdue').map(w => w.text.split(':')[0]).join(', ')}</>,
    }
    switch (session.role) {
      case 'operator': return [withdrawal, calving(14), noMilk]
      case 'zootech': return [calving(30), uzi, open, noMilk]
      case 'vet': return [positive, withdrawal, hospital, fresh, overdue]
      default: return []
    }
  }, [animals, herd, session])

  if (session?.role === 'manager') return <Navigate to="/herd" replace />
  if (err) return <div className="card p-6 text-stamp font-semibold">Не удалось загрузить данные: {err}</div>
  const lists: WLView[] | null = isMock ? (animals ? mockLists.map(fromMock) : null) : remote
  if (!lists || !herd || !session) return <Loading />
  const role = ROLES[session.role]

  return (
    <div className="space-y-5">
      <div className="flex flex-col md:flex-row md:items-end gap-4 justify-between">
        <div>
          <div className="eyebrow">{role.label}{herd.asOf ? ` · данные на ${fmtDate(herd.asOf)}` : ''}</div>
          <h1 className="text-2xl md:text-3xl font-extrabold tracking-tight mt-1">Задачи на сегодня</h1>
        </div>
        <div className="md:w-96"><SearchBox big placeholder="Найти корову: инв. №, ИНЖ, кличка" /></div>
      </div>

      <div className="flex gap-2 overflow-x-auto pb-1 -mx-4 px-4">
        {role.adds.map((t: EventType) => (
          <Link key={t} to={`/entry?type=${t}`} className="btn-ghost shrink-0 h-12"
            style={{ borderColor: EVENT_META[t].color + '55' }}>
            <span className="w-2.5 h-2.5 rounded-full" style={{ background: EVENT_META[t].color }} />
            + {EVENT_META[t].label}
          </Link>
        ))}
      </div>

      <div className="grid md:grid-cols-2 gap-5">
        {lists.map(l => <WorkList key={l.key} wl={l} />)}
      </div>
    </div>
  )
}
