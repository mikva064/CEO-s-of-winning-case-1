import { createContext, useContext, useState, type ReactNode } from 'react'
import { getSession, setSession, type Session } from './api'
import { ROLES } from './roles'
import type { EventType } from './types'

interface Ctx {
  session: Session | null
  login: (s: Session) => void
  logout: () => void
  can: (t: EventType) => boolean
  sees: (t: EventType) => boolean
}

const SessionCtx = createContext<Ctx>(null as unknown as Ctx)

export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, set] = useState<Session | null>(getSession())
  const value: Ctx = {
    session,
    login: s => { setSession(s); set(s) },
    logout: () => { setSession(null); set(null) },
    can: t => !!session && ROLES[session.role].adds.includes(t),
    sees: t => !!session && ROLES[session.role].sees.includes(t),
  }
  return <SessionCtx.Provider value={value}>{children}</SessionCtx.Provider>
}

export const useSession = () => useContext(SessionCtx)
