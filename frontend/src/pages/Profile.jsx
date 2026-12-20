import { useState } from 'react'
import { api, login } from '../api.js'
import { CarFields, CitySelect, carBody, carProblem, useCar } from '../components/car.jsx'
import { Dialog, ErrorNotice, Field, fieldErrors } from '../components/ui.jsx'
import { useAuth, useTitle } from '../hooks.jsx'

export default function Profile() {
  const { user, setUser, signOut } = useAuth()
  const [deleting, setDeleting] = useState(false)
  useTitle('Tu cuenta')

  const save = async ({ name, email, current_password }) => {
    const body = email === user.email ? { name } : { name, email, current_password }
    setUser(await api(`/users/${user.id}`, { method: 'PUT', body }))
  }
  const changePassword = async (form) => {
    await api(`/users/${user.id}`, { method: 'PUT', body: form })
    await login(user.email, form.password) // cambiar la clave cierra todas las sesiones: se abre otra
  }
  return (
    <div className="page page-top narrow">
      <h1>Tu cuenta</h1>
      <div className="compare" style={{ marginTop: '2rem' }}>
        <Form title="Tus datos" action="Guardar cambios" done="Cambios guardados." onSave={save}>{(fields) => (
          <>
            <Field label="Nombre" name="name" defaultValue={user.name} required maxLength={80} error={fields.name} />
            <Field label="Email" name="email" type="email" defaultValue={user.email} required error={fields.email && 'Revisa el email.'} />
            <Field label="Contraseña actual" name="current_password" type="password" autoComplete="current-password" hint="Solo si cambias el email." />
          </>
        )}</Form>
        <Form title="Cambiar contraseña" action="Cambiar contraseña" done="Contraseña cambiada. Se han cerrado tus otras sesiones." onSave={changePassword} reset>{() => (
          <>
            <Field label="Contraseña actual" name="current_password" type="password" autoComplete="current-password" required />
            <Field label="Contraseña nueva" name="password" type="password" autoComplete="new-password" required minLength={8} maxLength={128} hint="Al menos 8 caracteres." />
          </>
        )}</Form>
        <MyCar />
      </div>
      <section>
        <h2>Borrar la cuenta</h2>
        <p>Dejarás de poder entrar y perderás tus favoritas.</p>
        <p style={{ marginTop: '1rem' }}><button type="button" className="btn plain" onClick={() => setDeleting(true)}>Borrar mi cuenta</button></p>
      </section>
      {deleting && <DeleteMe user={user} onClose={() => setDeleting(false)} onDone={signOut} />}
    </div>
  )
}

function MyCar() {
  const { user, setUser } = useAuth()
  const [car, setCar] = useCar()
  const save = async () => {
    if (carProblem(car)) throw new Error(carProblem(car))
    setUser(await api(`/users/${user.id}`, { method: 'PUT', body: { car: carBody(car) } }))
  }
  return (
    <Form title="Tu ciudad y tu coche" action="Guardar coche" done="Coche guardado." onSave={save}>{() => (
      <>
        <p className="small muted">Así no tienes que escribirlos cada vez.</p>
        <CitySelect value={car.city} onChange={(e) => setCar({ ...car, city: e.target.value })} />
        <CarFields car={car} onChange={setCar} />
      </>
    )}</Form>
  )
}

function Form({ title, action, done, onSave, reset, children }) {
  const [state, setState] = useState({})
  const submit = async (event) => {
    event.preventDefault()
    const form = event.currentTarget
    setState({ busy: true })
    try {
      await onSave(Object.fromEntries(new FormData(form)))
      if (reset) form.reset()
      setState({ saved: true })
    } catch (error) {
      setState({ error })
    }
  }
  return (
    <form className="form" onSubmit={submit}>
      <h2>{title}</h2>
      {children(fieldErrors(state.error))}
      <ErrorNotice error={state.error} />
      <div className="actions"><button className="btn" disabled={state.busy}>{action}</button><span role="status">{state.saved && done}</span></div>
    </form>
  )
}

function DeleteMe({ user, onClose, onDone }) {
  const [error, setError] = useState(null)
  const remove = async () => {
    try {
      await api(`/users/${user.id}`, { method: 'DELETE' })
      onDone()
    } catch (failed) {
      setError(failed)
    }
  }
  return (
    <Dialog title="¿Borrar tu cuenta?" onClose={onClose}>
      <p>Se cerrará tu sesión y perderás tus estaciones favoritas.</p>
      <ErrorNotice error={error} />
      <div className="actions" style={{ marginTop: '1.3rem' }}>
        <button type="button" className="btn plain" onClick={onClose}>Cancelar</button>
        <button type="button" className="btn danger" onClick={remove}>Borrar mi cuenta</button>
      </div>
    </Dialog>
  )
}
