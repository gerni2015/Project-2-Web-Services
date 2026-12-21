import { useState } from 'react'
import { FUELS } from '../format.js'
import { useApi, useAuth } from '../hooks.jsx'
import { Select } from './ui.jsx'

const KEY = 'pyrenees.car'
const DEFAULT = { city: 'lleida', fuel: 'diesel' }

/** Solo la ciudad y el tipo de coche: lo que se guardaba antes (deposito, personas...) se ignora. */
export const carBody = (car) => ({ city: car.city, fuel: FUELS[car.fuel] ? car.fuel : DEFAULT.fuel })

function remembered() {
  try {
    return carBody({ ...DEFAULT, ...JSON.parse(localStorage.getItem(KEY)) })
  } catch {
    return DEFAULT
  }
}

/** El coche de la cuenta o, sin cuenta, el ultimo usado en este navegador. */
export function useCar() {
  const { user } = useAuth()
  const [car, setCar] = useState(() => (user?.car ? carBody(user.car) : remembered()))
  const change = (next) => {
    setCar(next)
    localStorage.setItem(KEY, JSON.stringify(carBody(next)))
  }
  return [car, change]
}

export function CitySelect(props) {
  const cities = useApi('/cities')
  return <Select label="Sales de" options={(cities.data?.items ?? [{ id: props.value, name: '…' }]).map((c) => [c.id, c.name])} {...props} />
}

export const FuelSelect = (props) => <Select label="Tu coche" options={Object.entries(FUELS)} {...props} />

export const isElectric = (fuel) => fuel === 'electric'
/** De qué fuente salen las paradas de ese coche. */
export const stopSource = (fuel) => (isElectric(fuel) ? 'recarga' : 'carburantes')
