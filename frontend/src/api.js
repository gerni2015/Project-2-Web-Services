// Cliente de la API. El access token vive solo en memoria; el refresh token, en
// localStorage, para no tener que entrar cada vez que se recarga la pagina.
const KEY = 'pyrenees.refresh'
let access = null
let refreshing = null
let onExpired = () => {}

export class ApiError extends Error {
  constructor(status, body) {
    super(body?.error?.message ?? 'No se puede conectar con el servidor.')
    this.status = status
    this.details = body?.error?.details ?? []
    this.requestId = body?.error?.request_id
  }
}

export const hasSession = () => Boolean(localStorage.getItem(KEY))
export const setOnExpired = (fn) => { onExpired = fn }

function keep(tokens) {
  access = tokens?.access_token ?? null
  if (tokens) localStorage.setItem(KEY, tokens.refresh_token)
  else localStorage.removeItem(KEY)
}

async function send(path, { method = 'GET', body, headers } = {}) {
  let response
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: { ...headers, ...(body && { 'Content-Type': 'application/json' }), ...(access && { Authorization: `Bearer ${access}` }) },
      body: body && JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0)
  }
  const data = response.status === 204 ? null : await response.json().catch(() => null)
  if (!response.ok) throw new ApiError(response.status, data)
  return data
}

async function doRefresh() {
  const token = localStorage.getItem(KEY)
  if (!token) throw new ApiError(401, { error: { message: 'Tu sesión ha caducado. Vuelve a entrar.' } })
  access = null
  try {
    const tokens = await send('/auth/refresh', { method: 'POST', body: { refresh_token: token } })
    keep(tokens)
    return tokens
  } catch (error) {
    if (error.status === 401) keep(null)
    throw error
  }
}

// Cada refresh token vale una vez: varias llamadas a la vez (o varias pestanas)
// comparten la misma renovacion.
export function refresh() {
  refreshing ??= (navigator.locks ? navigator.locks.request('pyrenees-refresh', doRefresh) : doRefresh())
    .finally(() => { refreshing = null })
  return refreshing
}

export async function api(path, options) {
  const used = access
  try {
    return await send(path, options)
  } catch (error) {
    if (error.status !== 401 || !used) throw error
    try {
      if (access === used) await refresh()
    } catch (failed) {
      if (failed.status !== 401) throw failed
      onExpired() // la sesion ha caducado: se repite sin ella, porque casi todo es publico
    }
    return send(path, options)
  }
}

export async function login(email, password) {
  access = null
  const tokens = await send('/auth/login', { method: 'POST', body: { email, password } })
  keep(tokens)
  return tokens
}

export async function logout() {
  const token = localStorage.getItem(KEY)
  keep(null)
  if (token) await send('/auth/logout', { method: 'POST', body: { refresh_token: token } }).catch(() => {})
}

/** Eventos del servidor (SSE) con el token: EventSource no deja mandarlo, asi que se leen con fetch.
 *  Llama a onEvent(nombre, datos) por cada evento y acaba cuando el servidor cierra. */
export async function events(path, onEvent, signal) {
  const open = () => fetch(`/api${path}`, { headers: { Accept: 'text/event-stream', ...(access && { Authorization: `Bearer ${access}` }) }, signal })
  let response = await open().catch(() => { throw new ApiError(0) })
  if (response.status === 401) { await refresh(); response = await open() }
  if (!response.ok) throw new ApiError(response.status, await response.json().catch(() => null))
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) return
    buffer += value
    let end
    while ((end = buffer.indexOf('\n\n')) >= 0) {
      const block = buffer.slice(0, end)
      buffer = buffer.slice(end + 2)
      const name = block.match(/^event: (.*)$/m)?.[1] ?? 'message'
      const data = block.match(/^data: (.*)$/m)?.[1]
      if (data) onEvent(name, JSON.parse(data))
    }
  }
}
