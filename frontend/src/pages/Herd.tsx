import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, isMock, LEVEL_ORDER } from '../lib/api'
import * as backend from '../lib/backend'
import { Lightbulb } from 'lucide-react'
import type { AnimalSummary, HerdStats } from '../lib/types'
import { addDays, fmtDate, fmtMonth } from '../lib/format'
import { AnimalRow, Loading, Section, Stat, LEVEL } from '../components/ui'
import { tr } from '../lib/i18n'


export const WARNING_LABELS: Record<string, string> = {
  positive_test: tr("Положительный результат исследования"),
  milk_gap: tr("Пропущена контрольная дойка"),
  vet_overdue: tr("Просрочено плановое исследование"),
  calving_overdue: tr("Не записан ожидаемый отёл"),
  no_uzi: tr("Осеменение без УЗИ"),
  inzh_invalid: tr("Нет ИНЖ / неверный формат"),
  inzh_duplicate: tr("Один ИНЖ у нескольких животных"),
  duplicate: tr("Дубль записи"),
  duplicate_record: tr("Дубль записи"),
  milk_zero: tr("Удой 0 кг"),
  not_in_registry: tr("Нет в реестре"),
  no_disposal_act: tr("Выбыло без акта"),
  status_conflict: tr("Статус противоречит акту"),
  no_mother: tr("Не указана мать"),
  no_father: tr("Не указан отец"),
  move_no_dest: tr("Перевод без группы назначения"),
  group_conflict: tr("Группа в реестре ≠ перемещениям"),
  no_group: tr("Группа не указана"),
  calf_no_weight: tr("Не записан вес телёнка"),
  inv_reused: tr("Инв. № использовался повторно"),
  inzh_fixed: tr("ИНЖ исправлен при импорте"),
  // коды бэкенда
  no_inzh: tr("Нет ИНЖ"), no_birth_date: tr("Нет даты рождения"), no_origin_number: tr("Нет номера страны происхождения"),
  status_without_disposal: tr("Выбыло без акта"), disposal_but_in_herd: tr("Акт выбытия, но числится в стаде"),
  calving_without_insemination: tr("Отёл без записи об осеменении"), calf_weight_missing: tr("Не записан вес телёнка"),
  pregnancy_result_missing: tr("Осеменение без УЗИ"), milk_test_gap: tr("Пропущена контрольная дойка"),
  related_insemination: tr("Осеменение родственным быком"), inbred_animal: tr("Животное от близкородственного спаривания"),
}
const BACKEND_LEVEL: Record<string, string> = {
  no_inzh: 'high', status_without_disposal: 'medium', disposal_but_in_herd: 'high', milk_test_gap: 'high',
  pregnancy_result_missing: 'medium', calving_without_insemination: 'medium', no_mother: 'medium', no_father: 'medium',
  positive_test: 'high', duplicate_record: 'medium', related_insemination: 'high', inbred_animal: 'medium',
}

function Tip({ active, payload, unit }: { active?: boolean; payload?: { payload: Record<string, number | string>; value: number }[]; unit: string }) {
  if (!active || !payload?.length) return null
  const p = payload[0].payload
  return <div className="card shadow-lg px-3 py-2 text-xs"><div className="font-semibold">{fmtMonth(String(p.month))}</div><div className="text-base font-bold">{payload[0].value}{unit}</div><div className="text-ink-3">{p.tests} {tr("контрольных доек")}</div></div>
}

export default function Herd() {
  const [h, setH] = useState<HerdStats | null>(null)
  const [animals, setAnimals] = useState<AnimalSummary[] | null>(null)
  const [code, setCode] = useState<string | null>(null)
  const [cat, setCat] = useState<string | null>(null)
  const [remoteList, setRemoteList] = useState<AnimalSummary[] | null>(null)
  useEffect(() => { api.getHerd().then(setH); if (isMock) api.listAnimals().then(setAnimals) }, [])
  useEffect(() => { if (!isMock) { setRemoteList(null); backend.incomplete(code).then(setRemoteList) } }, [code])

  const herdA = useMemo(() => (animals ?? []).filter(a => a.inHerd), [animals])
  // живые подсчёты по предупреждениям (учитывают новые записи)
  const warnCounts = useMemo(() => {
    const c: Record<string, { n: number; level: string }> = {}
    for (const a of herdA) for (const w of a.warnings) {
      if (w.level === 'info') continue
      c[w.code] ??= { n: 0, level: w.level }
      c[w.code].n += 1
    }
    if (!isMock && h) for (const [k, n] of Object.entries(h.warningCounts)) c[k] = { n, level: BACKEND_LEVEL[k] ?? 'info' }
    return Object.entries(c).sort((x, y) => LEVEL_ORDER[x[1].level as 'high'] - LEVEL_ORDER[y[1].level as 'high'] || y[1].n - x[1].n)
  }, [herdA, h])
  const incomplete = herdA.filter(a => a.warnings.some(w => w.level !== 'info'))
  const listed = (!isMock ? remoteList ?? [] : code ? herdA.filter(a => a.warnings.some(w => w.code === code)) : incomplete)
    .sort((a, b) => Math.min(...a.warnings.map(w => LEVEL_ORDER[w.level])) - Math.min(...b.warnings.map(w => LEVEL_ORDER[w.level])))

  if (!h || (isMock && !animals)) return <Loading />
  const t = h.totals
  const lastMonth = h.milkTrend[h.milkTrend.length - 1]
  const prevYear = lastMonth && h.milkTrend.find(m => m.month === `${Number(lastMonth.month.slice(0, 4)) - 1}${lastMonth.month.slice(4)}`)
  const calving30 = herdA.filter(a => a.pregnant && a.expectedCalving && a.expectedCalving <= addDays(h.asOf, 30)).length
  const K = isMock
    ? { inHerd: herdA.length, lact: herdA.filter(a => a.lactating).length, preg: herdA.filter(a => a.pregnant).length, inc: incomplete.length, wd: herdA.filter(a => a.withdrawalUntil).length }
    : { inHerd: t.inHerd, lact: t.lactating, preg: t.pregnant, inc: t.incomplete, wd: t.withdrawal }
  const A = h.analytics
  const maxG = Math.max(...h.groups.map(g => g.count))
  const cats = Array.from(new Set(h.groups.map(g => g.category)))
  const trend = h.milkTrend.slice(-24)

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="eyebrow">{tr("Картина по стаду · данные на")} {fmtDate(h.asOf)}</div>
          <h1 className="text-2xl md:text-3xl font-extrabold tracking-tight mt-1">{tr("ТОО «Якорь-СК»")}</h1>
        </div>
        <Link to="/import" className="btn-ghost">{tr("Отчёт об импорте данных →")}</Link>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-6 gap-3">
        <Stat label={tr("Голов в стаде")} value={K.inHerd.toLocaleString('ru-RU')} hint={tr('{f} самок · {m} самцов', { f: t.female, m: t.male })} />
        <Stat label={tr("Дойных")} value={K.lact} hint={isMock ? tr('в лактации') : tr('в дойных группах')} tone="sky" />
        <Stat label={tr("Стельных")} value={K.preg} hint={isMock ? tr('отёл за 30 дн.: {n}', { n: calving30 }) : tr('по УЗИ')} />
        {!lastMonth && <Stat label={tr("Стельность от осеменения")} value={<>{A?.reproduction.rate_pct ?? '—'}<span className="text-base font-semibold text-ink-3">%</span></>} hint={A ? tr('{n} дозы на стельность', { n: A.reproduction.inseminations_per_pregnancy }) : ''} tone="stamp" />}
        {lastMonth && <Stat label={tr("Удой на корову")} value={<>{lastMonth.avgMilk}<span className="text-base font-semibold text-ink-3"> {tr("кг")}</span></>}
          hint={prevYear ? `${lastMonth.avgMilk >= prevYear.avgMilk ? '▲' : '▼'} ${Math.abs(Math.round((lastMonth.avgMilk - prevYear.avgMilk) * 10) / 10)} кг к ${fmtMonth(prevYear.month)}` : fmtMonth(lastMonth.month)} />}
        <Stat label={tr("Неполная история")} value={K.inc} hint={tr("есть пропуски или противоречия")} tone="stamp" />
        <Stat label={tr("Молоко не в танк")} value={K.wd} hint={tr("срок ожидания после лечения")} tone="stamp" />
      </div>

      <div className="grid lg:grid-cols-2 gap-5 items-start">
        <Section eyebrow={tr("Группы")} title={tr("Сколько голов и в каком состоянии")}
          action={<div className="flex gap-1 flex-wrap justify-end">{[null, ...cats].map(c => (
            <button key={c ?? 'all'} onClick={() => setCat(c)} className={`chip border ${cat === c ? 'bg-ink text-white border-ink' : 'border-line text-ink-2'}`}>{c ? tr(c) : tr("Все")}</button>
          ))}</div>}>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs text-ink-3 border-y border-line">
                <th className="py-2 pl-5 font-semibold">{tr("Группа")}</th><th className="font-semibold">{tr("Голов")}</th>
                <th className="font-semibold text-right">{tr("Стельных")}</th><th className="font-semibold text-right">{tr("Удой, кг")}</th>
                <th className="font-semibold text-right pr-5">{tr("С пропусками")}</th>
              </tr></thead>
              <tbody>
                {h.groups.filter(g => !cat || g.category === cat).map(g => {
                  const live = herdA.filter(a => (a.group ?? 'Группа не определена') === g.group)
                  const n = isMock ? live.length || g.count : g.count
                  const bad = isMock ? live.filter(a => a.warnings.some(w => w.level !== 'info')).length : g.withWarnings
                  return (
                    <tr key={g.group} className="border-b border-line last:border-0">
                      <td className="py-2 pl-5"><div className="font-semibold">{g.group}</div><div className="text-[11px] text-ink-3">{tr(g.category)}</div></td>
                      <td className="min-w-[130px]">
                        <div className="flex items-center gap-2">
                          <div className="h-2.5 rounded-r bg-sky" style={{ width: `${(n / maxG) * 90}px` }} />
                          <span className="tabular-nums font-semibold">{n}</span>
                        </div>
                      </td>
                      <td className="text-right tabular-nums">{g.pregnant || '—'}</td>
                      <td className="text-right tabular-nums">{g.avgMilk ?? '—'}</td>
                      <td className={`text-right tabular-nums pr-5 ${bad ? 'text-stamp font-semibold' : 'text-ink-3'}`}>{bad || '—'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </Section>

        <div className="space-y-5">
          {A && (
            <Section eyebrow={tr("Аналитика сервера")} title={<span className="inline-flex items-center gap-2"><Lightbulb size={18} className="text-warn" />{tr("Что показали данные")}</span>}>
              <div className="grid grid-cols-3 border-y border-line text-center">
                <div className="p-3"><div className="text-2xl font-extrabold">{A.reproduction.heifers_rate_pct}%</div><div className="text-[11px] text-ink-3">{tr("стельность тёлок")}</div></div>
                <div className="p-3 border-x border-line"><div className="text-2xl font-extrabold text-stamp">{A.reproduction.cows_rate_pct}%</div><div className="text-[11px] text-ink-3">{tr("стельность коров")}</div></div>
                <div className="p-3"><div className="text-2xl font-extrabold">{A.mastitis_high}</div><div className="text-[11px] text-ink-3">{tr("высокий риск мастита")}</div></div>
              </div>
              <ul className="px-5 py-3 space-y-2.5">
                {A.insights.slice(0, 5).map(i => (
                  <li key={i.code} className="text-sm flex gap-2"><span className={`mt-1.5 w-2 h-2 rounded-full shrink-0 ${i.severity === 'warning' ? 'bg-stamp' : 'bg-sky'}`} />{i.text}</li>
                ))}
              </ul>
            </Section>
          )}
          {h.milkTrend.length > 0 && <>
          <Section eyebrow={tr("Продуктивность")} title={tr("Средний удой на корову по контрольным дойкам, кг/сут")}>
            <div className="h-52 px-2 pb-4">
              <ResponsiveContainer>
                <AreaChart data={trend} margin={{ top: 8, right: 16, left: -16, bottom: 0 }}>
                  <defs><linearGradient id="g1" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor="#257de0" stopOpacity={.25} /><stop offset="1" stopColor="#257de0" stopOpacity={0} /></linearGradient></defs>
                  <CartesianGrid stroke="#e7edf3" vertical={false} />
                  <XAxis dataKey="month" tickFormatter={fmtMonth} tick={{ fontSize: 11, fill: '#6b7a8f' }} tickLine={false} axisLine={{ stroke: '#d8e1ea' }} interval={2} />
                  <YAxis domain={['dataMin - 2', 'dataMax + 2']} tick={{ fontSize: 11, fill: '#6b7a8f' }} tickLine={false} axisLine={false} tickFormatter={v => Math.round(v).toString()} />
                  <Tooltip content={<Tip unit={tr(" кг")} />} cursor={{ stroke: '#0f2440', strokeOpacity: .2 }} />
                  <Area dataKey="avgMilk" stroke="#257de0" strokeWidth={2} fill="url(#g1)" dot={false} activeDot={{ r: 5, stroke: '#fff', strokeWidth: 2 }} isAnimationActive={false} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </Section>
          <Section eyebrow={tr("Здоровье вымени")} title={tr("Доля проб с SCC > 200 тыс/мл, %")}>
            <div className="h-40 px-2 pb-4">
              <ResponsiveContainer>
                <AreaChart data={trend} margin={{ top: 8, right: 16, left: -16, bottom: 0 }}>
                  <CartesianGrid stroke="#e7edf3" vertical={false} />
                  <XAxis dataKey="month" tickFormatter={fmtMonth} tick={{ fontSize: 11, fill: '#6b7a8f' }} tickLine={false} axisLine={{ stroke: '#d8e1ea' }} interval={2} />
                  <YAxis tick={{ fontSize: 11, fill: '#6b7a8f' }} tickLine={false} axisLine={false} />
                  <Tooltip content={<Tip unit="%" />} cursor={{ stroke: '#0f2440', strokeOpacity: .2 }} />
                  <Area dataKey="highSccShare" stroke="#f47230" strokeWidth={2} fill="#f47230" fillOpacity={.12} dot={false} activeDot={{ r: 5, stroke: '#fff', strokeWidth: 2 }} isAnimationActive={false} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
            {h.milkTrend.some(m => !m.labTests) && (
              <div className="px-5 pb-4 text-xs text-stamp font-semibold">
                {tr("Нет результатов лаборатории за:")} {h.milkTrend.filter(m => !m.labTests).map(m => fmtMonth(m.month)).join(', ')} {tr("— пробы на мастит не контролировались")}
              </div>
            )}
          </Section>
          </>}
        </div>
      </div>

      <div className="grid lg:grid-cols-[1fr_1.3fr] gap-5 items-start">
        <Section eyebrow={tr("Полнота истории")} title={tr("Что не так с данными")}>
          <ul className="border-t border-line">
            {warnCounts.map(([c, v]) => {
              const L = LEVEL[v.level as 'high']
              const max = warnCounts[0] ? Math.max(...warnCounts.map(x => x[1].n)) : 1
              return (
                <li key={c}>
                  <button onClick={() => setCode(code === c ? null : c)} className={`w-full text-left px-5 py-2.5 border-b border-line flex items-center gap-3 hover:bg-paper ${code === c ? 'bg-sky-50' : ''}`}>
                    <L.Icon size={16} className={v.level === 'critical' || v.level === 'high' ? 'text-stamp' : 'text-warn'} />
                    <span className="flex-1 text-sm">{WARNING_LABELS[c] ?? c}</span>
                    <span className="w-24 h-2 rounded bg-paper-2 overflow-hidden hidden sm:block"><span className="block h-full bg-ink-3" style={{ width: `${(v.n / max) * 100}%` }} /></span>
                    <span className="tabular-nums font-bold w-10 text-right">{v.n}</span>
                  </button>
                </li>
              )
            })}
          </ul>
          <div className="px-5 py-3 text-xs text-ink-3">{tr("Нажмите на строку, чтобы увидеть животных")}</div>
        </Section>
        <Section eyebrow={code ? WARNING_LABELS[code] : tr('Все с пропусками')} title={!isMock && !remoteList ? tr('Загрузка…') : tr('Животные: {n}', { n: listed.length })}
          action={code && <button className="chip border border-line" onClick={() => setCode(null)}>{tr("сбросить")}</button>}>
          <div className="border-t border-line max-h-[520px] overflow-y-auto">
            {listed.slice(0, 150).map(a => <AnimalRow key={a.id} a={a} sub={<span className="text-stamp">{(code ? a.warnings.find(w => w.code === code) : [...a.warnings].sort((x, y) => LEVEL_ORDER[x.level] - LEVEL_ORDER[y.level])[0])?.text}</span>} />)}
          </div>
        </Section>
      </div>

      {h.disposals12m.length > 0 && <Section eyebrow={tr("Выбытие за 12 месяцев")} title={tr("Причины выбытия")}>
        <div className="border-t border-line grid sm:grid-cols-2">
          {h.disposals12m.slice(0, 12).map((d, i) => (
            <div key={i} className="px-5 py-2.5 border-b border-line flex justify-between gap-3 text-sm">
              <span><span className="font-semibold">{d.reason}</span><span className="text-ink-3"> · {d.kind}</span></span>
              <span className="tabular-nums font-bold">{d.count}</span>
            </div>
          ))}
        </div>
      </Section>}
    </div>
  )
}
