import type { QueryClient } from '@tanstack/react-query'
import type { Assets, Device } from './api'

const changeKey = 'lanpulse-device-change'
const related = ['devices', 'dashboard', 'traffic', 'history', 'events', 'settings']
function invalidate(client: QueryClient) {
  for (const key of related) void client.invalidateQueries({ queryKey: [key] })
}
export function publishDeviceChange(client: QueryClient, device?: Device) {
  if (device)
    client.setQueryData<Assets>(['devices'], (prev) => {
      if (!prev) return prev
      const update = (rows: Device[]) => rows.map((d) => (d.device_id === device.device_id ? device : d))
      return { ...prev, devices: update(prev.devices), remote_devices: update(prev.remote_devices ?? []) }
    })
  invalidate(client)
  // Other windows refetch from the same origin even while periodic polling is paused.
  localStorage.setItem(changeKey, `${Date.now()}-${Math.random()}`)
}
export function listenForDeviceChanges(client: QueryClient) {
  window.addEventListener('storage', (event) => {
    if (event.key === changeKey) invalidate(client)
  })
}
