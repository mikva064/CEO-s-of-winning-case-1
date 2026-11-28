import { useMemo, useState } from 'react'
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { AnimalEvent } from '../lib/types'
import { fmtDate } from '../lib/format'
import { tr } from '../lib/i18n'


// валидированная категориальная палитра (фиксированный порядок, не по кругу)
const SERIES = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647']

export interface Lactation {
  no: number
  calving: string
  tests: AnimalEvent[]
  peak: number
  avg: number
  days: number
  est305: number
  avgScc: number
}

export function buildLactations(events: AnimalEvent[]): { lacts: Lactation[]; beforeFirst: AnimalEvent[] } {
  const calvings: AnimalEvent[] = []
  for (const e of events) if (e.type === 'calving' && !e.duplicate && calvings[calvings.length - 1]?.date !== e.date) calvings.push(e)
  const milks = events.filter(e => e.type === 'milk' && !e.duplicate)
  const lacts: Lactation[] = calvings.map((c, i) => ({
    no: (c.lactation as number) || i + 1, calving: c.date, tests: [], peak: 0, avg: 0, days: 0, est305: 0, avgScc: 0,
  }))
  const beforeFirst: AnimalEvent[] = []
  for (const m of milks) {
    let idx = -1
    for (let i = 0; i < calvings.length; i++) if (calvings[i].date <= m.date) idx = i
    if (idx < 0) beforeFirst.push(m)
    else lacts[idx].tests.push(m)
  }
  for (const l of lacts) {
    const kg = l.tests.map(t => Number(t.milk) || 0)
    if (!kg.length) continue
    l.peak = Math.max(...kg)
    l.avg = Math.round((kg.reduce((s, x) => s + x, 0) / kg.length) * 10) / 10
    l.days = Math.max(...l.tests.map(t => Number(t.dim) || 0))
    l.est305 = Math.round(l.avg * Math.min(l.days, 305))
    const sc = l.tests.map(t => Number(t.scc)).filter(x => x > 0)
    l.avgScc = sc.length ? Math.round(sc.reduce((s, x) => s + x, 0) / sc.length) : 0
  }
  return { lacts: lacts.filter(l => l.tests.length), beforeFirst }
}

type Mode = 'milk' | 'scc'

export default function MilkChart({ events }: { events: AnimalEvent[] }) {
  const { lacts } = useMemo(() => buildLactations(events), [events])
  const [mode, setMode] = useState<Mode>('milk')

  // ось X — день лактации, чтобы лактации накладывались и сравнивались
  const data = useMemo(() => {
    const rows: Record<string, number | string>[] = []
    lacts.forEach((l, i) => l.tests.forEach(t => {
      rows.push({ dim: Number(t.dim) || 0, [`l${i}`]: Number(mode === 'milk' ? t.milk : t.scc) || 0, date: t.date, lact: l.no })
    }))
    return rows.sort((a, b) => Number(a.dim) - Number(b.dim))
  }, [lacts, mode])

  if (!lacts.length) return <div className="px-5 pb-5 text-sm text-ink-3">{tr("Контрольных доек нет — животное ещё не телилось или данных нет.")}</div>

  return (
    <div className="px-2 sm:px-5 pb-5">
      <div className="flex items-center justify-between flex-wrap gap-2 px-3 sm:px-0 mb-2">
        <div className="inline-flex rounded-lg bg-paper p-1 text-sm font-semibold">
          {(['milk', 'scc'] as Mode[]).map(m => (
            <button key={m} onClick={() => setMode(m)} className={`px-3 h-8 rounded-md ${mode === m ? 'bg-white shadow-sm' : 'text-ink-3'}`}>
              {m === 'milk' ? tr("Удой, кг/сут") : tr("Соматические клетки, тыс/мл")}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-ink-2">
          {lacts.map((l, i) => (
            <span key={l.no + l.calving} className="inline-flex items-center gap-1.5">
              <span className="w-3 h-[3px] rounded" style={{ background: SERIES[i % SERIES.length] }} />{l.no}{tr("-я лактация")}
            </span>
          ))}
        </div>
      </div>
      <div className="h-64">
        <ResponsiveContainer>
          <LineChart data={data} margin={{ top: 10, right: 16, left: -12, bottom: 0 }}>
            <CartesianGrid stroke="#e7edf3" vertical={false} />
            <XAxis dataKey="dim" type="number" domain={[0, 'dataMax']} tick={{ fontSize: 11, fill: '#6b7a8f' }} tickLine={false} axisLine={{ stroke: '#d8e1ea' }}
              label={{ value: tr("день лактации"), position: 'insideBottomRight', offset: -2, fontSize: 11, fill: '#6b7a8f' }} />
            <YAxis tick={{ fontSize: 11, fill: '#6b7a8f' }} tickLine={false} axisLine={false} />
            {mode === 'scc' && <ReferenceLine y={200} stroke="#dc3c3d" strokeDasharray="4 4" label={{ value: tr("200 — риск мастита"), fontSize: 10, fill: '#dc3c3d', position: 'insideTopRight' }} />}
            <Tooltip
              cursor={{ stroke: '#0f2440', strokeOpacity: .2 }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null
                const p = payload[0].payload as Record<string, number | string>
                const v = payload[0].value as number
                return (
                  <div className="card shadow-lg px-3 py-2 text-xs">
                    <div className="font-semibold">{fmtDate(String(p.date))} · {p.lact}{tr("-я лактация")}</div>
                    <div className="text-ink-3">{tr("день")} {p.dim}</div>
                    <div className="text-base font-bold mt-0.5">{v} {mode === 'milk' ? tr("кг") : tr("тыс/мл")}</div>
                  </div>
                )
              }} />
            {lacts.map((l, i) => (
              <Line key={i} dataKey={`l${i}`} stroke={SERIES[i % SERIES.length]} strokeWidth={2} connectNulls
                dot={{ r: 3, strokeWidth: 0, fill: SERIES[i % SERIES.length] }} activeDot={{ r: 5, stroke: '#fff', strokeWidth: 2 }} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>

      <div className="overflow-x-auto mt-3">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-ink-3 border-b border-line">
              <th className="py-2 px-3 font-semibold">{tr("Лактация")}</th><th className="font-semibold">{tr("Отёл")}</th>
              <th className="font-semibold text-right">{tr("Доек")}</th><th className="font-semibold text-right">{tr("Пик, кг")}</th>
              <th className="font-semibold text-right">{tr("Средний, кг")}</th><th className="font-semibold text-right">{tr("≈ за 305 дн., кг")}</th>
              <th className="font-semibold text-right pr-3">{tr("SCC ср.")}</th>
            </tr>
          </thead>
          <tbody>
            {lacts.map((l, i) => (
              <tr key={i} className="border-b border-line last:border-0">
                <td className="py-2 px-3 font-semibold"><span className="inline-block w-2.5 h-2.5 rounded-full mr-2" style={{ background: SERIES[i % SERIES.length] }} />{l.no}{tr("-я")}</td>
                <td>{fmtDate(l.calving)}</td>
                <td className="text-right tabular-nums">{l.tests.length}</td>
                <td className="text-right tabular-nums">{l.peak}</td>
                <td className="text-right tabular-nums">{l.avg}</td>
                <td className="text-right tabular-nums font-semibold">{l.est305.toLocaleString('ru-RU')}</td>
                <td className={`text-right tabular-nums pr-3 ${l.avgScc > 200 ? 'text-stamp font-semibold' : ''}`}>{l.avgScc || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
