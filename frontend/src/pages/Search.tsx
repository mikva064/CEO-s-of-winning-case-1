import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../lib/api'
import type { AnimalSummary } from '../lib/types'
import { AnimalRow, Empty } from '../components/ui'
import { tr } from '../lib/i18n'


export default function Search() {
  const [p, setP] = useSearchParams()
  const q = p.get('q') ?? ''
  const [res, setRes] = useState<AnimalSummary[]>([])
  const [herdOnly, setHerdOnly] = useState(false)

  useEffect(() => { api.search(q, 100).then(setRes) }, [q])
  const list = herdOnly ? res.filter(a => a.inHerd) : res

  return (
    <div className="max-w-3xl mx-auto space-y-4">
      <h1 className="text-2xl font-extrabold tracking-tight">{tr("Поиск животного")}</h1>
      <input className="input h-14 text-lg" autoFocus value={q} onChange={e => setP(e.target.value ? { q: e.target.value } : {})}
        placeholder={tr("Инв. № (1001), ИНЖ (KZT146509510) или кличка (Thea)")} />
      <div className="flex items-center justify-between text-sm">
        <span className="text-ink-3">{q ? tr('Найдено: {n}', { n: list.length }) : tr("Поиск понимает ИНЖ, записанный с ошибками: «kzt…», «KZ T1 …», «T…»")}</span>
        <label className="flex items-center gap-2"><input type="checkbox" className="accent-[#00aeef] w-4 h-4" checked={herdOnly} onChange={e => setHerdOnly(e.target.checked)} />{tr("только в стаде")}</label>
      </div>
      {q && (
        <div className="card overflow-hidden">
          {list.length ? list.map(a => <AnimalRow key={a.id} a={a} sub={<>{a.birth?.slice(0, 4)} {tr("г.р.")}</>} />) : <Empty>{tr("Ничего не найдено")}</Empty>}
        </div>
      )}
      {res.some(a => a.inv != null && String(a.inv) === q.trim()) && res.filter(a => String(a.inv) === q.trim()).length > 1 && (
        <p className="text-xs text-ink-3">{tr("Этот инв. № носили несколько животных в разные годы — в паспорте события привязаны к тому, кто носил номер на дату события.")}</p>
      )}
    </div>
  )
}
