import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { Home, Search, PlusCircle, BarChart3, FileSpreadsheet, History, LogOut, Bot } from 'lucide-react'
import { useSession } from '../lib/session'
import { ROLES } from '../lib/roles'
import { isMock } from '../lib/api'
import SearchBox from './SearchBox'
import { LangSwitch } from './ui'
import { tr } from '../lib/i18n'


export function Logo() {
  return (
    <div className="flex items-center gap-2.5">
      <img src="/favicon.svg" alt="" className="w-9 h-9" />
      <div className="leading-tight">
        <div className="font-extrabold tracking-tight">{tr("Паспорт КРС")}</div>
        <div className="text-[11px] text-ink-3">{tr("ТОО «Якорь-СК»")}</div>
      </div>
    </div>
  )
}

export default function Layout() {
  const { session, logout } = useSession()
  const nav = useNavigate()
  if (!session) return null
  const role = ROLES[session.role]
  const canAdd = role.adds.length > 0

  const items = [
    session.role !== 'manager' && { to: '/', label: tr("Главная"), Icon: Home, end: true },
    { to: '/search', label: tr("Поиск"), Icon: Search },
    canAdd && { to: '/entry', label: tr("Внести"), Icon: PlusCircle, primary: true },
    !isMock && { to: '/assistant', label: tr("Ассистент"), Icon: Bot },
    (session.role === 'manager' || session.role === 'zootech') && { to: '/herd', label: tr("Стадо"), Icon: BarChart3 },
    { to: '/journal', label: tr("Журнал"), Icon: History },
    session.role === 'manager' && { to: '/import', label: tr("Импорт"), Icon: FileSpreadsheet },
  ].filter(Boolean) as { to: string; label: string; Icon: typeof Home; end?: boolean; primary?: boolean }[]

  return (
    <div className="min-h-screen pb-24 md:pb-10">
      <header className="sticky top-0 z-30 bg-white/90 backdrop-blur border-b border-line no-print">
        <div className="max-w-7xl mx-auto px-4 h-16 flex items-center gap-3">
          <NavLink to={role.home} className="shrink-0"><Logo /></NavLink>
          <nav className="hidden md:flex items-center gap-0.5 ml-1 min-w-0">
            {items.map(it => (
              <NavLink key={it.to} to={it.to} end={it.end} title={it.label}
                className={({ isActive }) => `px-2.5 xl:px-3 h-9 rounded-lg text-sm font-semibold flex items-center gap-1.5 whitespace-nowrap transition ${isActive ? 'bg-ink text-white' : 'text-ink-2 hover:bg-paper'}`}>
                <it.Icon size={16} /><span className="hidden lg:inline">{it.label}</span>
              </NavLink>
            ))}
          </nav>
          <div className="hidden 2xl:block flex-1 max-w-xs ml-auto"><SearchBox /></div>
          <div className="ml-auto 2xl:ml-0 flex items-center gap-3 shrink-0">
            <LangSwitch />
            <div className="text-right leading-tight hidden sm:block max-w-[160px]">
              <div className="text-sm font-semibold truncate" title={session.name}>{session.name}</div>
              <div className="text-[11px] text-sky-600 font-semibold uppercase tracking-wide">{role.label}</div>
            </div>
            <button className="w-9 h-9 rounded-lg grid place-items-center text-ink-3 hover:bg-paper hover:text-ink" title={tr("Сменить роль")}
              onClick={() => { logout(); nav('/login') }}>
              <LogOut size={18} />
            </button>
          </div>
        </div>
        {isMock && (
          <div className="bg-sky-50 text-[11px] text-ink-2 text-center py-1">
            {tr("Прототип: данные импортированы из «Кейс 1. Набор данных.xlsx» · новые записи сохраняются в этом браузере")}
          </div>
        )}
      </header>

      <main className="max-w-7xl mx-auto px-4 py-5">
        <Outlet />
      </main>

      {/* нижняя панель для телефона в коровнике */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 z-30 bg-white border-t border-line grid no-print"
        style={{ gridTemplateColumns: `repeat(${items.length}, 1fr)` }}>
        {items.map(it => (
          <NavLink key={it.to} to={it.to} end={it.end}
            className={({ isActive }) => `flex flex-col items-center justify-center gap-0.5 h-16 text-[11px] font-semibold ${isActive ? 'text-sky-600' : 'text-ink-3'}`}>
            {it.primary
              ? <span className="w-11 h-11 -mt-5 rounded-full bg-sky text-white grid place-items-center shadow-lg shadow-sky/30"><it.Icon size={24} /></span>
              : <it.Icon size={22} />}
            {it.label}
          </NavLink>
        ))}
      </nav>
    </div>
  )
}
