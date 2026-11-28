import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, isMock, resetLocalEvents } from '../lib/api'
import * as backend from '../lib/backend'
import { EVENT_META } from '../lib/roles'
import { fmtDate, fmtDateTime } from '../lib/format'
import { Empty, Loading, Section } from '../components/ui'
import { tr } from '../lib/i18n'


const ENTITY_RU: Record<string, string> = {
  milk_tests: tr("Контрольная дойка"), calvings: tr("Отёл"), inseminations: tr("Осеменение / УЗИ"), treatments: tr("Лечение"),
  vet_events: tr("Ветмероприятие"), movements: tr("Перевод"), disposals: tr("Выбытие"), animals: tr("Животное"), import: tr("Импорт Excel"),
  passport_pdf: tr("Паспорт PDF"),
}
const ACTION_RU: Record<string, string> = { create: tr("внесено"), update: tr("исправлено"), delete: tr("удалено"), import: tr("загружено"), export: tr("выдан (с QR-кодом)") }
const HIDDEN = ['sheets', 'fixes', 'problems', 'token', 'digest', 'errors', 'id', 'animal_id']

interface Row { id: string; createdAt?: string; author?: string | null; role?: string | null; what: React.ReactNode; sub?: string; animalId: string | null }

/** Журнал изменений: кто, когда и что внёс */
export default function Journal() {
  const [rows, setRows] = useState<Row[] | null>(null)
  const [err, setErr] = useState('')
  const [tick, setTick] = useState(0)

  useEffect(() => {
    if (isMock) {
      setRows(api.recentLocalEvents().map(e => ({
        id: e.id, createdAt: e.createdAt, author: e.author, role: e.role, animalId: e.animalId,
        what: <><span className="inline-block w-2 h-2 rounded-full mr-2" style={{ background: EVENT_META[e.type].color }} />{e.title}</>,
        sub: tr('дата события {date}', { date: fmtDate(e.date) }),
      })))
    } else {
      backend.audit().then(l => setRows(l.map(x => ({
        id: String(x.id), createdAt: x.createdAt, author: x.author, role: x.role, animalId: x.animalId,
        what: <>{ENTITY_RU[x.entity] ?? x.entity}: {ACTION_RU[x.action] ?? x.action}</>,
        sub: Object.entries(x.changes || {}).filter(([k]) => !HIDDEN.includes(k)).slice(0, 4)
          .map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ').slice(0, 160),
      })))).catch(e => setErr((e as backend.ApiError).status === 403 ? tr("Журнал изменений по всему комплексу видит руководитель. Ваши записи видны в паспорте каждого животного.") : String(e.message)))
    }
  }, [tick])

  return (
    <div className="max-w-4xl mx-auto space-y-4">
      <div>
        <div className="eyebrow">{tr("Журнал изменений")}</div>
        <h1 className="text-2xl font-extrabold tracking-tight mt-1">{tr("Кто, когда и что внёс")}</h1>
      </div>
      {err ? <div className="card p-6 text-ink-2">{err}</div> : !rows ? <Loading /> : (
        <Section title={tr('Записей: {n}', { n: rows.length })} action={isMock && rows.length > 0 && (
          <button className="btn-ghost h-9" onClick={() => { if (confirm(tr("Удалить записи, внесённые в этом браузере?"))) { resetLocalEvents(); setTick(t => t + 1) } }}>{tr("Сбросить демо-записи")}</button>
        )}>
          <div className="overflow-x-auto border-t border-line">
            {rows.length ? (
              <table className="w-full text-sm">
                <thead><tr className="text-left text-xs text-ink-3 border-b border-line">
                  <th className="py-2 pl-5 font-semibold">{tr("Когда")}</th><th className="font-semibold">{tr("Кто")}</th>
                  <th className="font-semibold">{tr("Что")}</th><th className="font-semibold pr-5">{tr("Животное")}</th>
                </tr></thead>
                <tbody>
                  {rows.map(e => (
                    <tr key={e.id} className="border-b border-line last:border-0 align-top">
                      <td className="py-2.5 pl-5 font-mono text-xs whitespace-nowrap">{fmtDateTime(e.createdAt)}</td>
                      <td className="py-2.5"><div className="font-semibold">{e.author}</div><div className="text-xs text-ink-3">{e.role}</div></td>
                      <td className="py-2.5">{e.what}{e.sub && <div className="text-xs text-ink-3 break-all">{e.sub}</div>}</td>
                      <td className="pr-5 py-2.5">{e.animalId && <Link className="text-sky-600 font-semibold hover:underline" to={`/a/${encodeURIComponent(e.animalId)}`}>{tr("открыть →")}</Link>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : <Empty>{tr("Пока ничего не внесено. Импортированные записи подписаны в паспорте автором и источником.")}</Empty>}
          </div>
        </Section>
      )}
    </div>
  )
}
