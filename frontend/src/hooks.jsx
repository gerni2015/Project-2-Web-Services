import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { useLocation, useNavigate, useOutletContext } from 'react-router-dom'
import { api, hasSession, login, logout, refresh, setOnExpired } from './api.js'

const Auth = createContext(null)
export const useAuth = () => useContext(Auth)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [state, setState] = useState(hasSession() ? 'loading' : 'ready') // loading | ready | offline

  const restore = useCallback(async () => {
    setState('loading')
    try {
      const tokens = await refresh()
      setUser(await api(`/users/${tokens.user_id}`))
      setState('ready')
    } catch (error) {
      setState(error.status === 401 ? 'ready' : 'offline')
    }
  }, [])

  useEffect(() => {
    setOnExpired(() => setUser(null))
    if (hasSession()) restore()
  }, [restore])

  const value = {
    user, setUser, state, restore,
    // `favorite`: la estacion cuya estrella pulso antes de tener sesion.
    signIn: async (email, password, favorite) => {
      const tokens = await login(email, password)
      let account = await api(`/users/${tokens.user_id}`)
      if (favorite && !account.favorites.includes(favorite)) {
        account = await saveFavorites(account, [...account.favorites, favorite]).catch(() => account)
      }
      setUser(account)
    },
    signOut: async () => { await logout(); setUser(null) },
  }
  return <Auth.Provider value={value}>{children}</Auth.Provider>
}

const saveFavorites = (user, favorites) => api(`/users/${user.id}`, { method: 'PUT', body: { favorites } })

/** Estaciones favoritas. Sin sesion, lleva a entrar y la guarda al volver. */
export function useFavorites() {
  const { user, setUser } = useAuth()
  const [error, setError] = useState(null)
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const has = (id) => Boolean(user?.favorites.includes(id))
  const toggle = async (id) => {
    if (!user) return navigate('/entrar', { state: { from: pathname, favorite: id } })
    const favorites = has(id) ? user.favorites.filter((f) => f !== id) : [...user.favorites, id]
    setUser({ ...user, favorites })
    setError(null)
    try {
      await saveFavorites(user, favorites)
    } catch (failed) {
      setUser(user)
      setError(failed)
    }
  }
  return { has, any: Boolean(user?.favorites.length), toggle, error }
}

/** Estaciones para un desplegable: primero las favoritas. */
export function resortOptions(overview, favorites) {
  const rows = (overview?.items ?? []).map(({ resort }) => [resort.id, resort.name])
  return [...rows.filter(([id]) => favorites.has(id)).map(([id, name]) => [id, `★ ${name}`]), ...rows.filter(([id]) => !favorites.has(id))]
}

/** has('pistas'): si hay datos de esa fuente. Lo que no tiene datos no se ensena. */
export function useSources() {
  const overview = useOutletContext()
  return (source) => Boolean(overview?.data?.available.includes(source))
}

/** Pide datos a la API. Mientras recarga o si falla, conserva los ultimos buenos. */
export function useApi(path) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const [turn, setTurn] = useState(0)
  useEffect(() => {
    if (!path) return undefined
    let current = true
    setState((s) => ({ ...s, loading: true }))
    api(path).then(
      (data) => current && setState({ data, error: null, loading: false }),
      (error) => current && setState((s) => ({ ...s, error, loading: false })),
    )
    return () => { current = false }
  }, [path, turn])
  return { ...state, reload: useCallback(() => setTurn((n) => n + 1), []) }
}

export function useTitle(title) {
  useEffect(() => { document.title = title ? `${title} | Pyrenees Snow` : 'Pyrenees Snow' }, [title])
}
