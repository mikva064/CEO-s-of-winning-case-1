import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, isMock } from '../lib/api'
import type { HerdStats } from '../lib/types'
import { fmtDate } from '../lib/format'
import { Loading, Section } from '../components/ui'
import { tr } from '../lib/i18n'


const STEPS = [
  [tr("Выгрузка"), tr("Службы сдают свои таблицы как есть — 9 листов Excel, без переделки под нас.")],
  [tr("Импорт"), tr("Скрипт приводит даты, ИНЖ, породы, группы, быков и результаты к справочникам и связывает записи с животным.")],
  [tr("Разбор"), tr("Строки, которые нельзя связать однозначно, попадают в список «требует разбора» — зоотехник решает за минуты.")],
  [tr("Работа"), tr("Дальше события вносятся сразу в систему с телефона: кто, когда и что — журналы больше не ведутся.")],
]

export default function ImportPage() {
  const [h, setH] = useState<HerdStats | null>(null)
  useEffect(() => { api.getHerd().then(setH) }, [])
  if (!h) return <Loading />
  if (!h.importReport.length) return <div className="card p-8 text-center"><p className="font-semibold">{tr("Отчёт об импорте доступен администратору")}</p><p className="text-sm text-ink-3 mt-1">{tr("Войдите под учётной записью admin, чтобы увидеть, что исправлено при переносе Excel.")}</p></div>
  const total = h.importReport.reduce((s, r) => s + r.rows, 0)
  const linked = h.importReport.reduce((s, r) => s + r.linked, 0)
  const fixed = h.importReport.reduce((s, r) => s + r.fixed, 0)

  return (
    <div className="space-y-5">
      <div>
        <div className="eyebrow">{tr("Перенос существующих данных")}</div>
        <h1 className="text-2xl md:text-3xl font-extrabold tracking-tight mt-1">{tr("Импорт «Кейс 1. Набор данных.xlsx»")}</h1>
        <p className="text-ink-2 mt-1">{tr("Девять таблиц, которые разные службы вели каждая по-своему, сведены в единую модель паспорта.")}</p>
      </div>

      <div className="grid sm:grid-cols-4 gap-3">
        <div className="card p-4"><div className="text-xs font-semibold text-ink-3">{tr("Строк в файле")}</div><div className="text-3xl font-extrabold">{total.toLocaleString('ru-RU')}</div></div>
        <div className="card p-4"><div className="text-xs font-semibold text-ink-3">{tr("Привязано к животным")}</div><div className="text-3xl font-extrabold text-ok">{(100 * linked / total).toFixed(2)}%</div></div>
        <div className="card p-4"><div className="text-xs font-semibold text-ink-3">{tr("Исправлено при импорте")}</div><div className="text-3xl font-extrabold text-sky-600">{fixed.toLocaleString('ru-RU')}</div></div>
        <div className="card p-4"><div className="text-xs font-semibold text-ink-3">{tr("Паспортов создано")}</div><div className="text-3xl font-extrabold">{h.totals.totalEver.toLocaleString('ru-RU')}</div></div>
      </div>

      <Section eyebrow={tr("По листам")} title={tr("Отчёт об импорте")}>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="text-left text-xs text-ink-3 border-y border-line">
              <th className="py-2 pl-5 font-semibold">{tr("Лист")}</th><th className="font-semibold text-right">{tr("Строк")}</th>
              <th className="font-semibold text-right">{tr("Привязано")}</th><th className="font-semibold text-right">{tr("Не привязано")}</th>
              <th className="font-semibold pl-6 pr-5">{tr("Что исправлено")}</th>
            </tr></thead>
            <tbody>
              {h.importReport.map(r => (
                <tr key={r.sheet} className="border-b border-line last:border-0 align-top">
                  <td className="py-2.5 pl-5 font-semibold">{r.sheet}</td>
                  <td className="text-right tabular-nums">{r.rows.toLocaleString('ru-RU')}</td>
                  <td className="text-right tabular-nums text-ok">{r.linked.toLocaleString('ru-RU')}</td>
                  <td className={`text-right tabular-nums ${r.unlinked ? 'text-stamp font-semibold' : 'text-ink-3'}`}>{r.unlinked || '—'}</td>
                  <td className="pl-6 pr-5 py-2.5 text-xs text-ink-2">
                    {Object.entries(r.notes).filter(([, v]) => v).map(([k, v]) => <div key={k}>{k}: <b>{v.toLocaleString('ru-RU')}</b></div>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      {h.importProblems && (
        <Section eyebrow={tr("Требует ручной проверки")} title={tr("Что сервер не стал угадывать")}>
          <div className="border-t border-line">
            {h.importProblems.map(p => (
              <details key={p.title} className="border-b border-line px-5 py-3">
                <summary className="cursor-pointer flex justify-between gap-3 font-semibold text-sm"><span>{p.title}</span><span className="tabular-nums text-stamp">{p.count}</span></summary>
                <ul className="text-xs text-ink-2 mt-2 space-y-1 list-disc pl-5">{p.examples.map((x, i) => <li key={i}>{x}</li>)}</ul>
              </details>
            ))}
          </div>
        </Section>
      )}

      {isMock && <Section eyebrow={tr("Требует ручного разбора")} title={tr('Животное указано только кличкой, а таких кличек несколько: {n}', { n: h.unresolved.length })}>
        <div className="border-t border-line max-h-96 overflow-y-auto">
          {h.unresolved.slice(0, 60).map((u, i) => (
            <div key={i} className="px-5 py-2.5 border-b border-line text-sm flex flex-wrap gap-x-4 gap-y-1">
              <span className="font-mono text-ink-3">{fmtDate(u.date)}</span>
              <span className="font-semibold">«{u.animal}»</span>
              <span>{u.what}</span>
              <span className="text-ink-3">{u.author}</span>
              <span className="w-full text-xs text-ink-3">{tr("кандидаты:")} {u.candidates.length
                ? u.candidates.map(c => <Link key={c.id} to={`/a/${encodeURIComponent(c.id)}`} className="text-sky-600 hover:underline mr-2">{tr("инв.")} {c.inv}</Link>)
                : tr("нет живых животных с такой кличкой на эту дату")}</span>
            </div>
          ))}
        </div>
      </Section>}

      <Section eyebrow={tr("Готовность к пилоту")} title={tr("Как переносим данные у заказчика")}>
        <ol className="grid md:grid-cols-4 gap-px bg-line border-t border-line">
          {STEPS.map(([t, d], i) => (
            <li key={t} className="bg-white p-5">
              <div className="w-8 h-8 rounded-full border-2 border-sky text-sky-600 font-bold grid place-items-center">{i + 1}</div>
              <div className="font-bold mt-3">{t}</div>
              <p className="text-sm text-ink-2 mt-1">{d}</p>
            </li>
          ))}
        </ol>
      </Section>
    </div>
  )
}
