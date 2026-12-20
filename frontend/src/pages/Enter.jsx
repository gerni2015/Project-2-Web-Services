import { useState } from 'react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { api } from '../api.js'
import Range from '../components/Range.jsx'
import { ErrorNotice, Field, fieldErrors } from '../components/ui.jsx'
import { useApi, useAuth, useTitle } from '../hooks.jsx'

export default function Enter() {
  const { user, signIn } = useAuth()
  const location = useLocation()
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const resorts = useApi('/resorts')
  const action = creating ? 'Crear cuenta' : 'Entrar'
  useTitle(action)

  if (user) return <Navigate to={location.state?.from ?? '/'} replace />

  const submit = async (event) => {
    event.preventDefault()
    const form = Object.fromEntries(new FormData(event.currentTarget))
    setBusy(true)
    setError(null)
    try {
      if (creating) await api('/auth/register', { method: 'POST', body: form })
      await signIn(form.email, form.password, location.state?.favorite)
    } catch (failed) {
      setError(failed)
      setBusy(false)
    }
  }
  const fields = fieldErrors(error)
  return (
    <div className="enter">
      <div className="top"><Link to="/" className="brand"><i aria-hidden="true" />Pyrenees Snow</Link></div>
      <main className="enter-body">
        <div>
          <h1>Tus estaciones, lo primero</h1>
          <p className="lead">Con una cuenta guardas tus estaciones favoritas y ves cómo están nada más entrar.</p>
          <p className="lead"><Link to="/" style={{ color: 'inherit' }}>Ver la web sin cuenta</Link></p>
        </div>
        <div className="panel">
          <h2>{action}</h2>
          {location.state?.favorite && <p style={{ marginBottom: '1rem' }}>Entra o crea una cuenta y guardaremos esta estación en tus favoritas.</p>}
          <form className="form" onSubmit={submit}>
            {creating && <Field label="Nombre" name="name" autoComplete="name" required maxLength={80} error={fields.name} />}
            <Field label="Email" name="email" type="email" autoComplete="email" required error={fields.email && 'Revisa el email.'} />
            <Field label="Contraseña" name="password" type="password" required minLength={creating ? 8 : undefined} maxLength={128}
              autoComplete={creating ? 'new-password' : 'current-password'} hint={creating ? 'Al menos 8 caracteres.' : undefined} />
            <ErrorNotice error={error} />
            <button className="btn" disabled={busy}>{action}</button>
          </form>
          <p style={{ marginTop: '1.1rem' }}>
            {creating ? '¿Ya tienes cuenta? ' : '¿Es tu primera vez? '}
            <button type="button" className="link" onClick={() => { setCreating(!creating); setError(null) }}>
              {creating ? 'Entrar' : 'Crear cuenta'}
            </button>
          </p>
        </div>
      </main>
      {resorts.data ? <Range items={resorts.data.items.map((resort) => ({ resort }))} /> : <div />}
    </div>
  )
}
