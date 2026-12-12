export type Source = string
export type Volume = { download_bytes: number; upload_bytes: number }
type Rate = { down: number | null; up: number | null }
export type DailyVolume = Volume & { date: string; recorded: boolean }
export type Ranking = Volume & {
  device?: string | null
  original_name?: string | null
  custom_name?: string | null
  icon?: string | null
  ip?: string | null
  mac?: string | null
  domain?: string
  node?: string
}

export interface HistoryPeriod {
  as_of: number
  timezone: string
  days: 1 | 7 | 30
  totals: Partial<Record<'rd16_wan' | 'total' | `iface_${string}`, Volume | null>> & {
    proxy_percent: number | null
  }
  daily: DailyVolume[]
  wan_daily: DailyVolume[]
  top_rd16_devices: Ranking[]
  top_devices: Ranking[]
  top_domains: Ranking[]
  top_nodes: Ranking[]
}

export interface Peer {
  device_id?: string
  name: string
  os: string
  exit_node: boolean
  exit_node_option: boolean
  derp: string | null
  latency_at: number | null
  ips: string[]
  online: boolean
  mode: string
  upload_bytes: number | null
  download_bytes: number | null
  latency_ms: number | null
}

export type ProbeKey = 'direct_cn' | 'proxy_global' | 'rd16_gateway' | 'tailnet'
type Probe = { disabled?: boolean; ok: boolean | null; latency_ms: number | null }
export type Storage = { total_bytes: number; used_bytes: number } | null
export type Subscription = {
  used_bytes: number | null
  remaining_bytes: number | null
  total_bytes: number | null
  expires_at: number | null
}

export interface NetSummary {
  online: number
  total: number
  direct: number
  relay: number
  latency_ms: number | null
  measured: number
}
export interface Dashboard {
  network: { hostname: string; gateway: string | null; interfaces: { name: string; role: string }[] }
  sampled_at: number
  poll_seconds: number
  window_seconds: number
  connections_ok: boolean
  timeline: ({ at: number } & Partial<Record<Source, Rate | null>>)[]
  connectivity: Partial<Record<ProbeKey, Probe>> & { sampled_at?: number }
  rd16: { state: string; name?: string; wan?: Rate }
  periods: Partial<Record<1 | 7 | 30, HistoryPeriod>>
  proxies: { state: string; providers: { name: string; subscription: Subscription | null }[] }
  tailnet: { state: string; sampled_at?: number; self?: Peer; summary?: NetSummary; peers: Peer[] }
  host: {
    cpu_percent?: number | null
    active_connections?: number | null
    rss_bytes?: number | null
    load_averages: number[] | null
    uptime_seconds: number | null
    temperature_celsius: number | null
    disk: Storage
    ram: Storage
    service_units?: Record<string, string>
    services: Record<string, string>
  }
}
