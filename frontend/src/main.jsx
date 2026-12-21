import { StrictMode, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, NavLink, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { api } from './api.js'
import { AuthProvider, useApi, useAuth } from './hooks.jsx'
import Admin from './pages/Admin.jsx'
import Compare from './pages/Compare.jsx'
import Enter from './pages/Enter.jsx'
import Fuel from './pages/Fuel.jsx'
import Home from './pages/Home.jsx'
import MapPage from './pages/MapPage.jsx'
import Plan from './pages/Plan.jsx'
import Profile from './pages/Profile.jsx'
import Resort from './pages/Resort.jsx'
import MyRoute from './pages/Route.jsx'
import './styles.css'

function Layout() {
  const { user, state, restore, signOut } = useAuth()
  const location = useLocation()
  // Al cambiar de pantalla se empieza arriba; entre las pestanas de una estacion, no.
  const screen = location.pathname.split('/').slice(0, 3).join('/')
  useEffect(() => { window.scrollTo(0, 0) }, [screen])
  const overview = useApi(state === 'ready' ? '/analytics/overview' : null)

  if (state === 'loading') return <p className="page loading" role="status">Abriendo tu sesión…</p>
  if (state === 'offline') {
    return (
      <main className="page page-top">
        <h1>No hay conexión con el servidor</h1>
        <div className="notice bad">
          <span>Tu sesión sigue guardada. Espera unos segundos y vuelve a probar.</span>
          <button type="button" className="btn tiny" onClick={restore}>Volver a probar</button>
        </div>
      </main>
    )
  }
  return (
    <>
      <a className="skip" href="#contenido">Saltar al contenido</a>
      <DemoNotice sources={overview.data?.demo_sources} />
      <div className="top">
        <Link to="/" className="brand"><i aria-hidden="true" />Pyrenees Snow</Link>
        <nav aria-label="Principal">
          <NavLink to="/" end>Hoy</NavLink>
          <NavLink to="/mapa">Mapa</NavLink>
          <NavLink to="/ruta">Mi ruta</NavLink>
          <NavLink to="/planificar">Planificar</NavLink>
          {overview.data?.available.includes('carburantes') && <NavLink to="/carburantes">Carburantes</NavLink>}
          <NavLink to="/comparar">Comparar</NavLink>
          {user?.role === 'admin' && <NavLink to="/admin">Administración</NavLink>}
        </nav>
        {user ? (
          <>
            <Link to="/perfil" style={{ color: 'inherit' }}>{user.name}</Link>
            <button type="button" className="link" onClick={signOut}>Salir</button>
          </>
        ) : <Link to="/entrar" state={{ from: location.pathname }} style={{ color: 'inherit', fontWeight: 650 }}>Entrar o crear cuenta</Link>}
      </div>
      <main id="contenido"><Outlet context={overview} /></main>
    </>
  )
}

const DEMO = { pistas: 'pistas', meteo: 'nieve y tiempo', afluencia: 'gente', carburantes: 'gasolineras' }

function DemoNotice({ sources }) {
  if (!sources?.length) return null
  const list = new Intl.ListFormat('es').format(sources.map((s) => DEMO[s]))
  return (
    <p className="demo">
      Datos de ejemplo, inventados: {list}. No los uses para ir a esquiar.{!sources.includes('meteo') && ' La nieve y el tiempo sí son reales.'}
    </p>
  )
}

const PAGES = ['mapa', 'ruta', 'planificar', 'carburantes', 'comparar', 'estacion', 'perfil', 'entrar', 'admin']
const visit = () => {
  let id = sessionStorage.getItem('pyrenees.visit')
  if (!id) sessionStorage.setItem('pyrenees.visit', id = Array.from({ length: 16 }, () => Math.floor(Math.random() * 36).toString(36)).join(''))
  return id
}

/** Avisa a la API de cada pagina que se abre, para las estadisticas de Grafana. Si falla, no pasa nada. */
function PageViews() {
  const { user, state } = useAuth()
  const [, first, second] = useLocation().pathname.split('/')
  const page = !first ? 'hoy' : PAGES.includes(first) ? first : 'otra'
  const detail = page === 'estacion' || page === 'admin' ? second : undefined
  // Lo que redirige a otra pagina no cuenta: /admin sin pestana, o paginas para las que no hay permiso
  const allowed = page === 'admin' ? user?.role === 'admin' && Boolean(detail) : page !== 'perfil' || Boolean(user)
  const ready = state === 'ready' && allowed
  useEffect(() => {
    if (ready) api('/views', { method: 'POST', body: { page, detail, visit: visit() } }).catch(() => {})
  }, [ready, page, detail])
  return null
}

/** Paginas que necesitan sesion. El resto de la web se puede ver sin cuenta. */
function Private({ admin, children }) {
  const { user } = useAuth()
  const { pathname } = useLocation()
  if (!user) return <Navigate to="/entrar" replace state={{ from: pathname }} />
  return admin && user.role !== 'admin' ? <Navigate to="/" replace /> : children
}

const NotFound = () => (
  <div className="page page-top">
    <h1>Esta página no existe</h1>
    <p><Link to="/">Ver cómo están hoy las estaciones</Link></p>
  </div>
)

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <PageViews />
        <Routes>
          <Route path="/entrar" element={<Enter />} />
          <Route element={<Layout />}>
            <Route index element={<Home />} />
            <Route path="estacion/:id/:tab?" element={<Resort />} />
            <Route path="mapa" element={<MapPage />} />
            <Route path="ruta" element={<MyRoute />} />
            <Route path="planificar" element={<Plan />} />
            <Route path="carburantes" element={<Fuel />} />
            <Route path="comparar" element={<Compare />} />
            <Route path="perfil" element={<Private><Profile /></Private>} />
            <Route path="admin/:tab?" element={<Private admin><Admin /></Private>} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
)
