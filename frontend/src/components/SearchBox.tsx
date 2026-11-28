import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Search, X } from 'lucide-react'
import { api } from '../lib/api'
import type { AnimalSummary } from '../lib/types'
import { tr } from '../lib/i18n'


interface Props {
  onPick?: (a: AnimalSummary) => void
  autoFocus?: boolean
  big?: boolean
  placeholder?: string
  inHerdOnly?: boolean
}

/** Поиск по инв. №, ИНЖ (в т.ч. записанному с ошибками) или кличке */
export default function SearchBox({ onPick, autoFocus, big, placeholder, inHerdOnly }: Props) {
  const [q, setQ] = useState('')
  const [res, setRes] = useState<AnimalSummary[]>([])
  const [open, setOpen] = useState(false)
  const [hi, setHi] = useState(0)
  const nav = useNavigate()
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let alive = true
    const t = setTimeout(async () => {
      const r = await api.search(q, 12)
      if (alive) { setRes(inHerdOnly ? r.filter(a => a.inHerd) : r); setHi(0) }
    }, 120)
    return () => { alive = false; clearTimeout(t) }
  }, [q, inHerdOnly])

  useEffect(() => {
    const h = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [])

  const pick = (a: AnimalSummary) => {
    setOpen(false)
    setQ('')
    if (onPick) onPick(a)
    else nav(`/a/${encodeURIComponent(a.id)}`)
  }

  return (
    <div ref={box} className="relative w-full">
      <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-3 pointer-events-none" size={big ? 22 : 18} />
      <input
        className={`input pl-11 pr-10 ${big ? 'h-14 text-lg' : 'h-10 text-sm'}`}
        value={q}
        autoFocus={autoFocus}
        placeholder={placeholder ?? tr('Инв. №, ИНЖ или кличка')}
        onChange={e => { setQ(e.target.value); setOpen(true) }}
        onFocus={() => setOpen(true)}
        onKeyDown={e => {
          if (e.key === 'ArrowDown') { e.preventDefault(); setHi(h => Math.min(h + 1, res.length - 1)) }
          if (e.key === 'ArrowUp') { e.preventDefault(); setHi(h => Math.max(h - 1, 0)) }
          if (e.key === 'Enter') {
            if (res[hi]) pick(res[hi])
            else if (!onPick && q.trim()) nav(`/search?q=${encodeURIComponent(q)}`)
          }
          if (e.key === 'Escape') setOpen(false)
        }}
        enterKeyHint="search"
        autoComplete="off"
      />
      {q && (
        <button className="absolute right-3 top-1/2 -translate-y-1/2 text-ink-3 hover:text-ink" onClick={() => setQ('')} aria-label={tr("Очистить")}>
          <X size={18} />
        </button>
      )}
      {open && q.trim() && (
        <div className="absolute z-40 mt-2 w-full card shadow-xl overflow-hidden max-h-[60vh] overflow-y-auto">
          {res.length === 0 && <div className="px-4 py-3 text-sm text-ink-3">{tr("Ничего не найдено")}</div>}
          {res.map((a, i) => (
            <button key={a.id} onMouseEnter={() => setHi(i)} onClick={() => pick(a)}
              className={`w-full text-left px-4 py-2.5 flex items-center gap-3 border-b border-line last:border-0 ${i === hi ? 'bg-sky-50' : ''}`}>
              <span className="font-mono font-bold w-12 shrink-0">{a.inv ?? '—'}</span>
              <span className="min-w-0 flex-1">
                <span className="font-semibold">{a.name ?? tr("без клички")}</span>
                <span className="block text-xs text-ink-3 font-mono truncate">
                  {a.inzh ?? a.inzhRaw ?? '—'} · {a.birth?.slice(0, 4) ?? '?'} {tr("г.р. ·")} {a.inHerd ? a.group ?? tr("в стаде") : a.status}
                </span>
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
