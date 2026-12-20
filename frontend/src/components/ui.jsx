import { useEffect, useId, useRef } from 'react'
import { SOURCES, ago, lightLabel } from '../format.js'
import { useSources } from '../hooks.jsx'

const COLORS = { green: 'var(--green)', yellow: 'var(--yellow)', red: 'var(--red)', unknown: 'var(--unknown)' }
export const lightColor = (color) => COLORS[color]

/** Cada estado tiene su forma, para quien no distingue los colores. */
export function LightIcon({ color }) {
  const fill = COLORS[color]
  return (
    <svg viewBox="0 0 20 20" aria-hidden="true">
      {color === 'green' && <circle cx="10" cy="10" r="9" fill={fill} />}
      {color === 'yellow' && <path d="M10 1.5 19 18H1z" fill={fill} />}
      {color === 'red' && <rect x="1.5" y="1.5" width="17" height="17" rx="2" fill={fill} />}
      {color === 'unknown' && <circle cx="10" cy="10" r="7.5" fill="none" stroke={fill} strokeWidth="3" />}
    </svg>
  )
}

export const Light = ({ item }) => (
  <span className="light"><LightIcon color={item.light.color} />{lightLabel(item)}</span>
)

export const Bar = ({ value, max = 100 }) => (
  <span className="bar" aria-hidden="true">
    <i style={{ width: `${Math.min(100, (100 * (value ?? 0)) / max)}%` }} />
  </span>
)

export function ErrorNotice({ error, retry }) {
  if (!error) return null
  return (
    <div className="notice bad" role="alert">
      <span>
        {error.message}
        {error.requestId && error.status >= 500 && <span className="small muted"> Referencia: {error.requestId}</span>}
      </span>
      {retry && <button type="button" className="btn plain tiny" onClick={retry}>Volver a probar</button>}
    </div>
  )
}

/** Enseña los datos si los hay (aunque la ultima recarga fallara) y, si no, el motivo. */
export function Load({ state, children }) {
  return (
    <>
      <ErrorNotice error={state.error} retry={state.reload} />
      {state.data ? children(state.data) : state.loading && <p className="loading" role="status">Cargando…</p>}
    </>
  )
}

export function Field({ label, hint, error, ...input }) {
  const id = useId()
  return (
    <label>
      {label}
      <input aria-invalid={error ? true : undefined} aria-describedby={hint || error ? id : undefined} {...input} />
      {(hint || error) && <small id={id} className={error ? 'field-error' : undefined}>{error || hint}</small>}
    </label>
  )
}

export function Select({ label, options, ...props }) {
  return (
    <label>
      {label}
      <select {...props}>{options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select>
    </label>
  )
}

export function Segmented({ legend, name, value, onChange, options }) {
  return (
    <fieldset>
      <legend className="sr">{legend}</legend>
      <div className="segmented">
        {options.map(([v, text]) => (
          <label key={v}>
            <input className="sr" type="radio" name={name} value={v} checked={value === v} onChange={() => onChange(v)} />
            <span>{text}</span>
          </label>
        ))}
      </div>
    </fieldset>
  )
}

export function Freshness({ sources }) {
  const has = useSources()
  const shown = sources.filter((s) => has(s.source))
  if (!shown.length) return null
  return (
    <p className="freshness">
      <span>Última actualización</span>
      {shown.map((s) => (
        <span key={s.source} className={s.stale ? 'old' : undefined}>
          {SOURCES[s.source]}: {s.updated_at ? ago(s.age_hours) : 'sin datos'}{s.stale && s.updated_at && ' (dato antiguo)'}
        </span>
      ))}
    </p>
  )
}

export function Dialog({ title, onClose, children }) {
  const ref = useRef(null)
  useEffect(() => { ref.current.showModal() }, [])
  return (
    <dialog ref={ref} onClose={onClose} aria-label={title}>
      <h2>{title}</h2>
      {children}
    </dialog>
  )
}

export function Pager({ data, onPage }) {
  const pages = Math.max(1, Math.ceil(data.total / data.limit))
  return (
    <div className="pager">
      <button type="button" className="btn plain tiny" disabled={data.page <= 1} onClick={() => onPage(data.page - 1)}>Anterior</button>
      <span className="num">Página {data.page} de {pages} ({data.total} en total)</span>
      <button type="button" className="btn plain tiny" disabled={data.page >= pages} onClick={() => onPage(data.page + 1)}>Siguiente</button>
    </div>
  )
}

export const fieldErrors = (error) => Object.fromEntries((error?.details ?? []).map((d) => [d.field, d.message]))
