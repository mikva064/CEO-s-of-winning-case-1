import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { SessionProvider, useSession } from './lib/session'
import Layout from './components/Layout'
import Login from './pages/Login'
import Home from './pages/Home'
import Search from './pages/Search'
import Passport from './pages/Passport'
import Entry from './pages/Entry'
import Herd from './pages/Herd'
import ImportPage from './pages/Import'
import PrintPassport from './pages/PrintPassport'
import Verify from './pages/Verify'
import Journal from './pages/Journal'
import Assistant from './pages/Assistant'

function Protected({ children }: { children: JSX.Element }) {
  const { session } = useSession()
  const loc = useLocation()
  if (!session) return <Navigate to="/login" state={{ from: loc.pathname + loc.search }} replace />
  return children
}

export default function App() {
  return (
    <SessionProvider>
      <Routes>
        <Route path="/login" element={<Login />} />
        {/* публичная страница по QR-коду для ветконтроля / покупателя */}
        <Route path="/verify/:id" element={<Verify />} />
        <Route path="/print/:id" element={<Protected><PrintPassport /></Protected>} />
        <Route element={<Protected><Layout /></Protected>}>
          <Route index element={<Home />} />
          <Route path="search" element={<Search />} />
          <Route path="a/:id" element={<Passport />} />
          <Route path="entry" element={<Entry />} />
          <Route path="herd" element={<Herd />} />
          <Route path="import" element={<ImportPage />} />
          <Route path="journal" element={<Journal />} />
          <Route path="assistant" element={<Assistant />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </SessionProvider>
  )
}
