import { useQuery } from '@tanstack/react-query'
import type { Dashboard, HistoryPeriod } from './metrics'
import { useRefresh } from './preferences'

export type NameLabel = { source: string; value: string }
export interface ServicePort {
  service: string
  protocol: 'tcp' | 'udp'
  port: number
  origin: 'mdns' | 'ssdp' | 'plugin'
  seen_at: number
}
export interface Device {
  auto_name_policy: 'apple_bonjour' | 'global'
  name_source: string
  name_options: NameLabel[]
  name_choice: NameLabel | null
  access: string
  today_traffic: import('./traffic').Amount
  week_traffic: import('./traffic').Amount
  month_traffic: import('./traffic').Amount
  addresses: { ip: string; kind: string; iface?: string }[]
  services: string[]
  service_ports?: ServicePort[]
  names: Record<string, string[]>
  fallback_name: string
  device_id: string
  mac: string | null
  ip: string | null
  last_ip: string | null
  subnet: string | null
  online: boolean
  original_name: string | null
  custom_name: string
  name: string
  icon: string
  auto_icon?: boolean
  platform?: string | null
  mobile_brand?: string | null
  brand?: string | null
  brand_source?: 'platform' | 'model' | 'name' | 'oui' | null
  product_name?: string | null
  product_source?: 'apple' | 'android' | null
  note: string
  vendor: string | null
  first_seen: number | null
  last_seen: number | null
  updated_at: number | null
  up: number | null
  down: number | null
  connections: number
  today_bytes: number
  week_bytes: number
  month_bytes: number
}

export interface Assets {
  remote_devices: Device[]
  devices: Device[]
  scan: {
    state: string
    started_at: number | null
    finished_at: number | null
    found: number
    retry_after_seconds: number
  }
}
export class ApiError extends Error {
  constructor(
    public status: number,
    public retryAfter: number,
  ) {
    super(status === 429 ? '操作过于频繁' : status === 400 ? '请检查字段内容和长度' : '请求未成功')
  }
}
export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { ...init, credentials: 'same-origin' })
  if (!response.ok) throw new ApiError(response.status, Number(response.headers.get('Retry-After')) || 0)
  return response.json()
}
function useInterval() {
  const seconds = useRefresh()
  return seconds ? seconds * 1000 : (false as const)
}
export function useDevices() {
  return useQuery({
    queryKey: ['devices'],
    queryFn: ({ signal }) => request<Assets>('/api/devices', { signal }),
    refetchInterval: useInterval(),
  })
}
export function useDashboard() {
  return useQuery({
    queryKey: ['dashboard'],
    queryFn: ({ signal }) => request<Dashboard>('/api/dashboard', { signal }),
    refetchInterval: useInterval(),
  })
}
export function useHistory(days: 1 | 7 | 30) {
  return useQuery({
    queryKey: ['history', days],
    queryFn: () => request<HistoryPeriod>(`/api/history?days=${days}`),
    refetchInterval: useInterval(),
  })
}
