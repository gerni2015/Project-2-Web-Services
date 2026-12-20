import { useState } from 'react'
import { FUELS } from '../format.js'
import { useApi, useAuth } from '../hooks.jsx'
import { Field, Select } from './ui.jsx'

const KEY = 'pyrenees.car'
const DEFAULT = { city: 'lleida', fuel: 'diesel', consumption: 6.5, tank: 50, people: 2 }
const LIMITS = { consumption: [2, 30], tank: [20, 150], people: [1, 9] }

function remembered() {
  try {
    return { ...DEFAULT, ...JSON.parse(localStorage.getItem(KEY)) }
  } catch {
    return DEFAULT
  }
}

export const carProblem = (car) =>
  Object.entries(LIMITS).some(([key, [min, max]]) => !(car[key] !== '' && car[key] >= min && car[key] <= max))
    ? 'Revisa los números: de 2 a 30 litros cada 100 km, depósito de 20 a 150 litros y de 1 a 9 personas.' : null

export const carBody = (car) => ({
  city: car.city, fuel: car.fuel, consumption: Number(car.consumption), tank: Number(car.tank), people: Number(car.people),
})

/** El coche de la cuenta o, sin cuenta, el ultimo usado en este navegador. */
export function useCar() {
  const { user } = useAuth()
  const [car, setCar] = useState(() => user?.car ?? remembered())
  const change = (next) => {
    setCar(next)
    if (!carProblem(next)) localStorage.setItem(KEY, JSON.stringify(carBody(next)))
  }
  return [car, change]
}

export function CitySelect(props) {
  const cities = useApi('/cities')
  return <Select label="Sales de" options={(cities.data?.items ?? [{ id: props.value, name: '…' }]).map((c) => [c.id, c.name])} {...props} />
}

export const FuelSelect = (props) => <Select label="Combustible" options={Object.entries(FUELS)} {...props} />

export function CarFields({ car, onChange, tank = true }) {
  const set = (key) => (event) => onChange({ ...car, [key]: event.target.value })
  return (
    <>
      <div className="two">
        <FuelSelect value={car.fuel} onChange={set('fuel')} />
        <Field label="Litros cada 100 km" type="number" min="2" max="30" step="0.1" value={car.consumption} onChange={set('consumption')} />
      </div>
      <div className="two">
        {tank && <Field label="Depósito (litros)" type="number" min="20" max="150" value={car.tank} onChange={set('tank')} />}
        <Field label="Personas" type="number" min="1" max="9" value={car.people} onChange={set('people')} />
      </div>
      {carProblem(car) && <p className="field-error small" role="alert">{carProblem(car)}</p>}
    </>
  )
}
