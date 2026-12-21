import { useEffect, useState } from 'react'
import { NavLink, Navigate, useParams } from 'react-router-dom'
import { api, events } from '../api.js'
import { UsageChart } from '../components/charts.jsx'
import { Dialog, ErrorNotice, Field, LightIcon, Load, Pager, Segmented, Select, fieldErrors } from '../components/ui.jsx'
import { dec, moment, num } from '../format.js'
import { useApi, useAuth, useTitle } from '../hooks.jsx'

const TABS = { usuarios: ['Usuarios', Users], datos: ['Datos guardados', RawData], uso: ['Uso', Usage], fuentes: ['Fuentes', Sources], estado: ['Estado', Health] }

export default function Admin() {
  const { tab } = useParams()
  useTitle(TABS[tab]?.[0])
  if (!TABS[tab]) return <Navigate to="/admin/usuarios" replace />
  const Page = TABS[tab][1]
  return (
    <div className="page page-top">
      <h1>Administración</h1>
      <nav className="tabs" aria-label="Administración">
        {Object.entries(TABS).map(([key, [label]]) => <NavLink key={key} to={`/admin/${key}`}>{label}</NavLink>)}
      </nav>
      <Page />
    </div>
  )
}

/* --- Usuarios --- */
const ROLES = [['user', 'Usuario'], ['admin', 'Administrador']]

function Users() {
  const { user: me, setUser } = useAuth()
  const [page, setPage] = useState(1)
  const [role, setRole] = useState('')
  const [text, setText] = useState('')
  const [q, setQ] = useState('')
  const [dialog, setDialog] = useState(null) // { kind: 'edit' | 'delete', user }
  useEffect(() => {
    const timer = setTimeout(() => { setQ(text.trim()); setPage(1) }, 300)
    return () => clearTimeout(timer)
  }, [text])
  const state = useApi(`/users?${new URLSearchParams({ page, limit: 15, ...(role && { role }), ...(q && { q }) })}`)
  const close = (changed) => {
    setDialog(null)
    if (changed?.id === me.id) setUser(changed)
    if (changed) state.reload()
  }
  return (
    <>
      <div className="row">
        <div className="filters" style={{ margin: 0 }}>
          <Segmented legend="Rol" name="role" value={role} onChange={(v) => { setRole(v); setPage(1) }} options={[['', 'Todos'], ...ROLES]} />
          <Field label={<span className="sr">Buscar</span>} type="search" placeholder="Buscar por nombre o email" value={text} maxLength={80}
            onChange={(e) => setText(e.target.value)} style={{ width: '17rem' }} />
        </div>
        <button type="button" className="btn" onClick={() => setDialog({ kind: 'edit' })}>Crear usuario</button>
      </div>
      <Load state={state}>{(data) => (data.items.length === 0 ? <p className="notice">Nadie coincide con esta búsqueda.</p> : (
        <>
          <div className="scroll"><table style={{ marginTop: '1rem' }}>
            <thead><tr><th>Nombre</th><th>Email</th><th>Rol</th><th>Alta</th><th><span className="sr">Acciones</span></th></tr></thead>
            <tbody>{data.items.map((u) => (
              <tr key={u.id}>
                <td><strong>{u.name}</strong>{u.id === me.id && <span className="muted"> (tú)</span>}</td>
                <td>{u.email}</td>
                <td>{u.role === 'admin' ? 'Administrador' : 'Usuario'}</td>
                <td>{moment(u.created_at)}</td>
                <td className="r"><span className="actions" style={{ justifyContent: 'end', flexWrap: 'nowrap' }}>
                  <button type="button" className="btn plain tiny" aria-label={`Editar a ${u.name}`} onClick={() => setDialog({ kind: 'edit', user: u })}>Editar</button>
                  {u.id !== me.id && <button type="button" className="btn plain tiny" aria-label={`Borrar a ${u.name}`} onClick={() => setDialog({ kind: 'delete', user: u })}>Borrar</button>}
                </span></td>
              </tr>
            ))}</tbody>
          </table></div>
          <Pager data={data} onPage={setPage} />
        </>
      ))}</Load>
      {dialog?.kind === 'edit' && <UserForm user={dialog.user} self={dialog.user?.id === me.id} onClose={close} />}
      {dialog?.kind === 'delete' && <DeleteUser user={dialog.user} onClose={close} />}
    </>
  )
}

function UserForm({ user, self, onClose }) {
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const submit = async (event) => {
    event.preventDefault()
    const { role, ...form } = Object.fromEntries(new FormData(event.currentTarget))
    setBusy(true)
    try {
      if (!user) return onClose(await api('/auth/register', { method: 'POST', body: { ...form, role } }))
      // Solo se envia lo que ha cambiado; una clave vacia significa "no cambiarla".
      const body = Object.fromEntries(Object.entries(form).filter(([key, value]) => value && value !== user[key]))
      let saved = user
      if (Object.keys(body).length) saved = await api(`/users/${user.id}`, { method: 'PUT', body })
      if (role !== user.role) saved = await api(`/users/${user.id}/role`, { method: 'PUT', body: { role } })
      return onClose(saved)
    } catch (failed) {
      setError(failed)
      return setBusy(false)
    }
  }
  const fields = fieldErrors(error)
  return (
    <Dialog title={user ? `Editar a ${user.name}` : 'Crear usuario'} onClose={() => onClose()}>
      <form className="form" onSubmit={submit}>
        <Field label="Nombre" name="name" defaultValue={user?.name} required maxLength={80} error={fields.name} />
        {!self && (
          <>
            <Field label="Email" name="email" type="email" autoComplete="off" defaultValue={user?.email} required error={fields.email && 'Revisa el email.'} />
            <Field label={user ? 'Contraseña nueva' : 'Contraseña'} name="password" type="password" autoComplete="new-password" required={!user}
              minLength={8} maxLength={128} hint={user ? 'Déjala vacía para no cambiarla.' : 'Al menos 8 caracteres.'} />
          </>
        )}
        <Select label="Rol" name="role" defaultValue={user?.role ?? 'user'} options={ROLES} />
        {self && <p className="small muted">Tu email y tu contraseña se cambian en Tu cuenta.</p>}
        <ErrorNotice error={error} />
        <div className="actions">
          <button className="btn" disabled={busy}>{user ? 'Guardar cambios' : 'Crear usuario'}</button>
          <button type="button" className="btn plain" onClick={() => onClose()}>Cancelar</button>
        </div>
      </form>
    </Dialog>
  )
}

function DeleteUser({ user, onClose }) {
  const [error, setError] = useState(null)
  const remove = async () => {
    try {
      await api(`/users/${user.id}`, { method: 'DELETE' })
      onClose({ deleted: true })
    } catch (failed) {
      setError(failed)
    }
  }
  return (
    <Dialog title={`¿Borrar a ${user.name}?`} onClose={() => onClose()}>
      <p>{user.email} no podrá volver a entrar y se cerrarán sus sesiones.</p>
      <ErrorNotice error={error} />
      <div className="actions" style={{ marginTop: '1.3rem' }}>
        <button type="button" className="btn plain" onClick={() => onClose()}>Cancelar</button>
        <button type="button" className="btn danger" onClick={remove}>Borrar usuario</button>
      </div>
    </Dialog>
  )
}

/* --- Datos guardados --- */
const COLLECTIONS = [['resort_status', 'Pistas'], ['weather_daily', 'Nieve y tiempo'], ['crowds', 'Gente'], ['fuel_prices', 'Gasolina'], ['charging_points', 'Cargadores'], ['traffic_incidents', 'Tráfico'], ['resorts', 'Estaciones']]

function cell(value) {
  if (value == null) return ''
  if (typeof value === 'boolean') return value ? 'sí' : 'no'
  if (typeof value === 'object') return JSON.stringify(value)
  return /^\d{4}-\d\d-\d\dT/.test(value) ? moment(value) : String(value)
}

function RawData() {
  const [name, setName] = useState('resort_status')
  const [resort, setResort] = useState('')
  const [page, setPage] = useState(1)
  const resorts = useApi('/resorts')
  const byResort = !['fuel_prices', 'charging_points'].includes(name)
  const state = useApi(`/admin/data/${name}?page=${page}&limit=20${byResort && resort ? `&resort_id=${resort}` : ''}`)
  const change = (set) => (value) => { set(value); setPage(1) }
  return (
    <>
      <div className="filters">
        <Segmented legend="Datos" name="collection" value={name} onChange={change(setName)} options={COLLECTIONS} />
        {byResort && <Select label={<span className="sr">Estación</span>} value={resort} onChange={(e) => change(setResort)(e.target.value)}
          options={[['', 'Todas las estaciones'], ...(resorts.data?.items ?? []).map((r) => [r.id, r.name])]} />}
      </div>
      <Load state={state}>{(data) => {
        if (!data.items.length) return <p className="notice">Todavía no hay nada guardado aquí.</p>
        const columns = [...new Set(data.items.flatMap(Object.keys))].filter((c) => c !== '_id' || name === 'resorts')
        return (
          <>
            <div className="scroll"><table className="small">
              <thead><tr>{columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
              <tbody>{data.items.map((d) => (
                <tr key={d._id}>{columns.map((c) => <td key={c} className="wrap-cell" title={cell(d[c])}>{cell(d[c])}</td>)}</tr>
              ))}</tbody>
            </table></div>
            <Pager data={data} onPage={setPage} />
          </>
        )
      }}</Load>
    </>
  )
}

/* --- Fuentes --- */
const FEEDS = {
  meteo: ['Nieve y tiempo: Open-Meteo', 'Se actualiza cada hora.'],
  pistas: ['Pistas: LiftRadar', 'Pistas, remontes y aludes. Cada hora: LiftRadar pide no leerlo más.'],
  dgt: ['Tráfico: DGT', 'Incidencias de Aragón (y las pocas de Cataluña que da la DGT). Cada 15 minutos.'],
  sct: ['Tráfico: Servei Català de Trànsit', 'Incidencias de Cataluña. Cada 15 minutos.'],
  carburantes: ['Carburantes: Ministerio', 'Precios de las gasolineras de Aragón y Cataluña. Cada 6 horas.'],
  recarga: ['Puntos de recarga: DGT', 'Cargadores eléctricos de Aragón y Cataluña, con potencia y conectores. Una vez al día.'],
}

/** El progreso de una ejecucion: tres pasos (descargar, guardar, acabar) y lo que lleva traido y guardado. */
function RunProgress({ progress: p }) {
  const done = p.status !== 'running'
  const step = done ? 3 : p.fetched == null ? 1 : 2
  return (
    <div className={`run-progress${p.status === 'error' ? ' warn' : ''}`} role="status" aria-live="polite">
      <span className="bar" aria-hidden="true"><i style={{ width: `${(step / 3) * 100}%` }} /></span>
      <span><strong>{p.status === 'ok' ? 'Acabada' : p.status === 'error' ? 'Ha fallado' : 'En marcha'}</strong>
        {p.message && p.status !== 'ok' && ` · ${p.message}`}
        {p.fetched != null && ` · ${num(p.fetched)} traídos`}{done && p.status === 'ok' && ` · ${num(p.saved)} guardados`}</span>
    </div>
  )
}

function Sources() {
  const [feed, setFeed] = useState('meteo')
  const [page, setPage] = useState(1)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const state = useApi(`/etl/${feed}/history?page=${page}&limit=10`)
  const pick = (value) => { setFeed(value); setPage(1); setError(null) }
  const [progress, setProgress] = useState(null)
  // La API contesta al momento (202) y el ETL sigue en el servicio de ingesta: su progreso llega en directo
  // (WatchRun por gRPC, pasado a eventos del servidor).
  const update = async () => {
    setBusy(true)
    setError(null)
    setProgress({ message: 'Empezando…', status: 'running' })
    try {
      const { run_id: id } = await api(`/etl/${feed}/run`, { method: 'POST', headers: { 'Idempotency-Key': crypto.randomUUID() } })
      setPage(1)
      state.reload()
      await events(`/etl/${feed}/runs/${id}/events`, (name, data) => {
        if (name === 'progress') setProgress(data)
        else setProgress({ status: 'error', message: data.message })
      })
    } catch (failed) {
      setError(failed)
      setProgress(null)
    }
    setBusy(false)
    state.reload()
  }
  return (
    <section>
      <Segmented legend="Fuente" name="feed" value={feed} onChange={pick} options={[['meteo', 'Tiempo'], ['pistas', 'Pistas'], ['dgt', 'DGT'], ['sct', 'SCT'], ['carburantes', 'Carburantes'], ['recarga', 'Recarga']]} />
      <div className="row">
        <h2>{FEEDS[feed][0]}</h2>
        <button type="button" className="btn" disabled={busy} onClick={update}>{busy ? 'Actualizando…' : 'Actualizar ahora'}</button>
      </div>
      <p className="prose">{FEEDS[feed][1]} Se actualiza sola. Si falla, la web sigue enseñando los últimos datos buenos.</p>
      <ErrorNotice error={error} />
      {progress && <RunProgress progress={progress} />}
      <Load state={state}>{(data) => (data.items.length === 0 ? <p className="notice">Todavía no se ha actualizado nunca.</p> : (
        <>
          <div className="scroll"><table>
            <thead><tr><th>Cuándo</th><th>Cómo</th><th>Resultado</th><th className="r">Datos traídos</th><th className="r">Guardados</th><th className="r">Duración</th></tr></thead>
            <tbody>{data.items.map((r) => (
              <tr key={r._id}>
                <td>{moment(r.started_at)}</td><td>{r.trigger === 'manual' ? 'A mano' : 'Automática'}</td>
                <td>{{ ok: 'Bien', running: 'En marcha…' }[r.status] ?? <>Ha fallado<div className="small muted">{r.error}</div></>}</td>
                <td className="r">{r.fetched == null ? '' : num(r.fetched)}</td><td className="r">{num(r.saved)}</td>
                <td className="r">{r.duration_ms == null ? '' : `${num(r.duration_ms)} ms`}</td>
              </tr>
            ))}</tbody>
          </table></div>
          <Pager data={data} onPage={setPage} />
        </>
      ))}</Load>
    </section>
  )
}

/* --- Uso --- */
function Usage() {
  const [hours, setHours] = useState('24')
  const state = useApi(`/admin/usage?hours=${hours}`)
  return (
    <>
      <div className="row">
        <Segmented legend="Periodo" name="hours" value={hours} onChange={setHours} options={[['1', 'Última hora'], ['24', 'Último día'], ['168', 'Última semana']]} />
        <button type="button" className="btn plain" onClick={state.reload}>Actualizar</button>
      </div>
      <Load state={state}>{(data) => (!data.total ? <p className="notice">Nadie ha usado la plataforma en este periodo.</p> : (
        <>
          <dl className="facts">
            <div><dt>Peticiones</dt><dd>{num(data.total.requests)}</dd></div>
            <div><dt>Usuarios activos</dt><dd>{num(data.total.active_users)}</dd></div>
            <div><dt>Con error</dt><dd>{dec(data.total.error_pct, ' %')}<small>{num(data.total.server_errors)} por fallo del servidor</small></dd></div>
            <div><dt>Tiempo medio</dt><dd>{num(data.total.avg_ms)} ms<small>el 95 % tarda menos de {num(data.total.p95_ms)} ms</small></dd></div>
          </dl>
          <section><h2>Peticiones por {data.unit === 'hour' ? 'hora' : 'día'}</h2><UsageChart timeline={data.timeline} unit={data.unit} /></section>
          <section><h2>Por endpoint</h2>
            <Stats rows={data.endpoints} head="Endpoint" id={(e) => e.method + e.route} name={(e) => <><strong>{e.method}</strong> {e.route}</>} /></section>
          <section><h2>Por usuario</h2>
            <Stats rows={data.users} head="Usuario" id={(u) => u.user_id ?? 'anon'} name={(u) => u.email ?? (u.user_id ? 'Cuenta borrada' : 'Sin iniciar sesión')} /></section>
        </>
      ))}</Load>
    </>
  )
}

const Stats = ({ rows, head, name, id }) => (
  <div className="scroll"><table>
    <thead><tr><th>{head}</th><th className="r">Peticiones</th><th className="r">Con error</th><th className="r">Tiempo medio</th><th className="r">El 95 % tarda menos de</th></tr></thead>
    <tbody>{rows.map((r) => (
      <tr key={id(r)}><td>{name(r)}</td><td className="r">{num(r.requests)}</td><td className="r">{dec(r.error_pct, ' %')}</td><td className="r">{num(r.avg_ms)} ms</td><td className="r">{num(r.p95_ms)} ms</td></tr>
    ))}</tbody>
  </table></div>
)

/* --- Estado --- */
const HEADLINE = { ok: ['green', 'Todo funciona'], degraded: ['yellow', 'Funciona, pero hay algo caído'], down: ['red', 'La base de datos no responde'] }
const NODE = {
  primary: ['green', 'Principal: recibe las escrituras'],
  secondary: ['green', 'Copia: puede sustituir al principal'],
  down: ['red', 'Caído'],
}
const clock = (iso) => new Date(iso).toLocaleTimeString('es-ES', { hour: '2-digit', minute: '2-digit' })
const SOURCE_STATE = { ok: ['green', 'Bien'], running: ['yellow', 'Actualizando'], error: ['red', 'La última vez falló'], never: ['yellow', 'Todavía no se ha actualizado'] }
const OFFLINE = { offline: true, status: 'down', database: { nodes: [] }, cache: { status: 'down' } }

function Health() {
  const [health, setHealth] = useState(null)
  useEffect(() => {
    let current = true
    // Cuando algo falla, /health responde 503 con el detalle: se lee siempre el cuerpo.
    const check = async () => {
      const data = await fetch('/api/health').then((r) => r.json()).catch(() => OFFLINE)
      if (current) setHealth(data)
    }
    check()
    const timer = setInterval(check, 3000)
    return () => { current = false; clearInterval(timer) }
  }, [])
  if (!health) return <p className="loading" role="status">Comprobando…</p>
  if (health.offline) return <p className="light" style={{ fontSize: '1.4rem' }} role="status"><LightIcon color="red" />La API no responde</p>
  const noPrimary = health.status === 'down' && health.database.nodes.length > 0
  const [color, text] = noPrimary ? ['red', 'No hay nodo principal: se puede consultar, pero no guardar'] : HEADLINE[health.status]
  const cacheOk = health.cache.status === 'ok'
  return (
    <>
      <p className="light" style={{ fontSize: '1.4rem' }} role="status"><LightIcon color={color} />{text}</p>
      <p className="muted">Se comprueba solo cada 3 segundos.</p>
      <section>
        <h2>Base de datos</h2>
        <p className="prose">Tres nodos con los mismos datos. Si cae el principal, los otros dos eligen a uno nuevo en unos segundos.</p>
        {health.database.nodes.length === 0 ? <p className="notice bad">No se puede consultar ningún nodo.</p> : (
          <div className="nodes">{health.database.nodes.map((n) => {
            const [nodeColor, label] = NODE[n.state] ?? ['yellow', `Arrancando (${n.state})`]
            return <div key={n.name} className="node"><h3>{n.name.split(':')[0]}</h3><p className="light"><LightIcon color={nodeColor} />{label}</p></div>
          })}</div>
        )}
      </section>
      <section>
        <h2>Fuentes externas</h2>
        <p className="prose">Si una falla, la web sigue enseñando sus últimos datos buenos y dice de cuándo son. Tras 3 fallos seguidos se deja de llamarla 30 minutos; luego se prueba una vez.</p>
        <div className="scroll"><table>
          <thead><tr><th>Fuente</th><th>Estado</th><th>Última vez bien</th><th>Último error</th></tr></thead>
          <tbody>{Object.entries(health.sources ?? {}).map(([name, s]) => {
            const [sourceColor, label] = s.circuit === 'open' ? ['red', `En pausa hasta las ${clock(s.paused_until)}: ha fallado 3 veces seguidas`]
              : s.circuit === 'half_open' ? ['yellow', 'La siguiente llamada es de prueba']
                : SOURCE_STATE[s.status] ?? ['yellow', s.status]
            return (
              <tr key={name}>
                <td>{FEEDS[name]?.[0] ?? name}</td>
                <td><span className="light"><LightIcon color={sourceColor} />{label}</span></td>
                <td>{s.last_success ? moment(s.last_success) : 'Nunca'}</td>
                <td>{s.last_error ? <>{moment(s.last_error.at)}<div className="small muted">{s.last_error.message}</div></> : 'Ninguno'}</td>
              </tr>
            )
          })}</tbody>
        </table></div>
      </section>
      {health.ingestion && (
        <section>
          <h2>Servicio de ingesta</h2>
          <p className="prose">Ejecuta los ETL. La API le habla por gRPC.</p>
          <p className="light">{health.ingestion.status === 'ok'
            ? <><LightIcon color="green" />Funciona</>
            : <><LightIcon color="yellow" />Caído: la web enseña los datos guardados, pero no se pueden actualizar a mano</>}</p>
        </section>
      )}
      <section>
        <h2>Caché</h2>
        <p className="light"><LightIcon color={cacheOk ? 'green' : 'yellow'} />{cacheOk ? 'Redis funciona' : 'Redis está caído: la web funciona igual, pero más lenta'}</p>
      </section>
    </>
  )
}
