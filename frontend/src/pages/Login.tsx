import { useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Stethoscope, ClipboardList, Milk, LineChart, ChevronRight } from 'lucide-react'
import { api, isMock } from '../lib/api'
import { LOGIN_FOR } from '../lib/backend'
import { useSession } from '../lib/session'
import { ROLES } from '../lib/roles'
import type { Role, Staff } from '../lib/types'
import { LangSwitch } from '../components/ui'
import { tr } from '../lib/i18n'


const ICONS: Record<Role, typeof Milk> = { zootech: ClipboardList, vet: Stethoscope, operator: Milk, manager: LineChart }
const ORDER: Role[] = ['operator', 'zootech', 'vet', 'manager']

export default function Login() {
  const [staff, setStaff] = useState<Staff[]>([])
  const [role, setRole] = useState<Role | null>(null)
  const { login } = useSession()
  const nav = useNavigate()
  const loc = useLocation() as { state?: { from?: string } }

  const [username, setUsername] = useState('')
  const [password, setPassword] = useState(import.meta.env.VITE_DEMO_PASSWORD ?? '')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (isMock) api.getHerd().then(h => setStaff(h.staff)) }, [])
  useEffect(() => { if (role) setUsername(LOGIN_FOR[role]) }, [role])

  const go = (r: Role) => nav(loc.state?.from && loc.state.from !== '/login' ? loc.state.from : ROLES[r].home, { replace: true })
  const enter = (s: Staff) => {
    login({ name: s.name, role: s.role, title: s.title })
    go(s.role)
  }
  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true); setErr('')
    try {
      const s = await api.login(username, password)
      login(s)
      go(s.role)
    } catch (x) { setErr((x as Error).message.includes('401') || (x as Error).message.toLowerCase().includes('incorrect') ? tr("Неверный логин или пароль") : (x as Error).message) }
    finally { setBusy(false) }
  }

  return (
    <div className="min-h-screen grid lg:grid-cols-[1fr_1.1fr]">
      <div className="bg-ink text-white p-8 lg:p-14 flex flex-col justify-between relative overflow-hidden">
        <div className="guilloche absolute inset-0 opacity-60" />
        <div className="relative flex items-center gap-3">
          <img src="/favicon.svg" className="w-10 h-10" alt="" />
          <span className="font-bold">{tr("ТОО «Якорь-СК»")}</span>
        </div>
        <div className="relative my-10">
          <div className="text-sky text-xs font-semibold uppercase tracking-[.2em] mb-4">{tr("Молочный комплекс · СКО")}</div>
          <h1 className="text-4xl lg:text-6xl font-extrabold tracking-tight leading-[1.02]">{tr("Цифровой")}<br />{tr("паспорт КРС")}</h1>
          <p className="mt-5 text-white/70 max-w-md text-lg">{tr("История каждой коровы от рождения до сегодня — в одном месте, а не в трёх журналах и у двух людей в памяти.")}</p>
        </div>
        <div className="relative font-mono text-sm text-white/50 tracking-[.2em] whitespace-nowrap overflow-hidden">
          {tr("ИНЖ KZT146509510")} {'< '.repeat(30)}
        </div>
      </div>

      <div className="p-6 lg:p-14 flex flex-col justify-center max-w-xl w-full mx-auto">
        <div className="flex items-center justify-between mb-2"><div className="eyebrow">{tr("Вход")}</div><LangSwitch /></div>
        <h2 className="text-2xl font-bold mb-6">{role ? (isMock ? tr("Кто вы?") : tr('Вход: {role}', { role: ROLES[role].label.toLowerCase() })) : tr("Выберите роль")}</h2>

        {!role && (
          <div className="grid gap-3">
            {ORDER.map(r => {
              const Icon = ICONS[r]
              return (
                <button key={r} onClick={() => setRole(r)}
                  className="card p-4 flex items-center gap-4 text-left hover:border-sky hover:shadow-md transition group">
                  <span className="w-12 h-12 rounded-xl bg-sky-50 text-sky-600 grid place-items-center group-hover:bg-sky group-hover:text-white transition"><Icon size={24} /></span>
                  <span className="flex-1">
                    <span className="block font-bold">{ROLES[r].label}</span>
                    <span className="block text-sm text-ink-3">{ROLES[r].who}</span>
                  </span>
                  <ChevronRight className="text-ink-3" />
                </button>
              )
            })}
          </div>
        )}

        {role && !isMock && (
          <form onSubmit={submit} className="grid gap-3">
            <label><span className="label">{tr("Логин")}</span><input className="input" value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" /></label>
            <label><span className="label">{tr("Пароль")}</span><input className="input" type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete="current-password" autoFocus /></label>
            {err && <div className="text-sm font-semibold text-stamp">{err}</div>}
            <button className="btn-sky h-12" disabled={busy}>{busy ? tr("Вход…") : tr("Войти")}</button>
            <button type="button" className="btn-ghost" onClick={() => setRole(null)}>{tr("← Другая роль")}</button>
          </form>
        )}

        {role && isMock && (
          <div className="grid gap-2">
            {staff.filter(s => s.role === role).map(s => (
              <button key={s.name} onClick={() => enter(s)} className="card px-4 py-3 text-left hover:border-sky transition flex items-center justify-between">
                <span><span className="font-semibold">{s.name}</span><span className="block text-xs text-ink-3">{s.title}</span></span>
                <ChevronRight className="text-ink-3" size={18} />
              </button>
            ))}
            <button className="btn-ghost mt-3" onClick={() => setRole(null)}>{tr("← Другая роль")}</button>
          </div>
        )}
        <p className="text-xs text-ink-3 mt-8">{isMock ? tr("Демо-режим без сервера: вход без пароля.") : tr("Учётные записи и права проверяет сервер (JWT + роли).")}</p>
      </div>
    </div>
  )
}
