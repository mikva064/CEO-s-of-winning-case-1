import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { ShieldCheck, ShieldAlert, Droplets } from 'lucide-react'
import { api } from '../lib/api'
import type { AnimalDetail } from '../lib/types'
import { age, fmtDate } from '../lib/format'
import { vetStatus } from '../lib/passport'
import { Mrz } from '../components/ui'
import { tr } from '../lib/i18n'


/** Публичная страница по QR-коду: ветконтроль или покупатель видят ключевые данные без входа */
export default function Verify() {
  const { id = '' } = useParams()
  const [a, setA] = useState<AnimalDetail | null>(null)
  const [asOf, setAsOf] = useState('2026-10-31')
  const [err, setErr] = useState(false)
  useEffect(() => { api.getAnimal(id).then(setA).catch(() => setErr(true)); api.getHerd().then(h => setAsOf(h.asOf)) }, [id])

  if (err) return <div className="p-10 text-center"><ShieldAlert className="mx-auto text-stamp" size={48} /><p className="font-bold mt-3">{tr("Паспорт не найден")}</p></div>
  if (!a) return <div className="p-10 text-center text-ink-3">{tr("Проверка…")}</div>
  const v = vetStatus(a, asOf)
  const ok = v.positive.length === 0

  return (
    <div className="min-h-screen bg-paper">
      <div className={`${ok ? 'bg-ok' : 'bg-stamp'} text-white px-5 py-6 text-center`}>
        {ok ? <ShieldCheck size={44} className="mx-auto" /> : <ShieldAlert size={44} className="mx-auto" />}
        <div className="text-xl font-extrabold mt-2">{ok ? tr("Паспорт подтверждён") : tr("Есть положительный результат исследования")}</div>
        <div className="text-sm text-white/80 mt-1">{tr("ТОО «Якорь-СК» · данные учёта на")} {fmtDate(asOf)}</div>
      </div>
      <div className="max-w-md mx-auto p-4 space-y-4">
        <div className="card overflow-hidden">
          <div className="p-5">
            <div className="text-2xl font-extrabold">{a.name ?? tr("Без клички")} <span className="font-mono text-ink-2 text-lg">{tr("инв.")} {a.inv}</span></div>
            <dl className="grid grid-cols-2 gap-3 mt-4 text-sm">
              <div><dt className="text-ink-3 text-xs">{tr("Пол / порода")}</dt><dd className="font-semibold">{a.sex === 'female' ? tr("самка") : tr("самец")}, {a.breed ?? '—'}</dd></div>
              <div><dt className="text-ink-3 text-xs">{tr("Рождение")}</dt><dd className="font-semibold">{fmtDate(a.birth)} ({age(a.birth, asOf)})</dd></div>
              <div><dt className="text-ink-3 text-xs">{tr("Происхождение")}</dt><dd className="font-semibold">{a.origin ?? '—'}</dd></div>
              <div><dt className="text-ink-3 text-xs">{tr("Статус")}</dt><dd className="font-semibold">{a.status}</dd></div>
              <div><dt className="text-ink-3 text-xs">{tr("Мать")}</dt><dd className="font-semibold">{a.mother ? tr('инв. {n}', { n: a.mother.inv }) : '—'}</dd></div>
              <div><dt className="text-ink-3 text-xs">{tr("Отец")}</dt><dd className="font-semibold">{a.father ? `${a.father.name} ${a.father.code ?? ''}` : '—'}</dd></div>
            </dl>
            {a.withdrawalUntil && <div className="mt-4 chip bg-[#fbe8eb] text-stamp"><Droplets size={13} />{tr("Срок ожидания по молоку до")} {fmtDate(a.withdrawalUntil)}</div>}
          </div>
          <Mrz inzh={a.inzh} inv={a.inv} />
        </div>
        <div className="card p-5">
          <div className="font-bold mb-2">{tr("Исследования и вакцинации")}</div>
          <ul className="divide-y divide-line text-sm">
            {v.rows.map(r => (
              <li key={r.title} className="py-2 flex justify-between gap-3">
                <span>{r.title}</span>
                <span className={`text-right font-semibold ${r.result === 'положительно' ? 'text-stamp' : r.overdue ? 'text-warn' : 'text-ok'}`}>
                  {r.last ? fmtDate(r.last) : tr("нет")}{r.isTest && r.result && r.result !== '—' ? ` · ${r.result}` : ''}
                </span>
              </li>
            ))}
          </ul>
          <div className="text-xs text-ink-3 mt-3">{tr("Лечений за 12 мес.:")} {v.treatments12m.length}</div>
        </div>
        <p className="text-xs text-ink-3 text-center">{tr("Страница формируется из единой базы комплекса и всегда показывает актуальные данные.")}</p>
      </div>
    </div>
  )
}
