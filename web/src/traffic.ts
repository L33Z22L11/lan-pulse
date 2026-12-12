import { useQuery } from '@tanstack/react-query'
import { request } from './api'
import type { DailyVolume, Volume } from './metrics'
import { useRefresh } from './preferences'

export const presets = [
  ['today', '今日'],
  ['yesterday', '昨日'],
  ['this_week', '本周'],
  ['last_week', '上周'],
  ['this_month', '本月'],
  ['last_month', '上月'],
  ['7d', '近7天'],
  ['30d', '近30天'],
  ['custom', '自定义'],
].map(([value, label]) => ({ value, label }))
export type Period = { preset: string; start?: string; end?: string }
export type Amount = Volume & { total_bytes: number }
export type Rank = Amount & { id: string; name: string }
export type TrafficReport = {
  proxy_percent: number | null
  start: string
  end: string
  timezone: string
  granularity: 'day' | 'hour'
  totals: Record<string, Amount | null>
  buckets: { date: string; sources: Record<string, Amount> }[]
  rankings: Record<string, Rank[]>
}
export const groups: Record<string, string> = {
  devices: '子网设备',
  rd16_devices: '路由器设备',
  proxy_devices: '代理设备',
  domains: '域名',
  nodes: '节点',
}
export const sourceName = (key: string) =>
  ({ rd16_wan: '全屋 WAN', total: 'Mihomo 代理', device: '设备流量' })[key] ?? key.replace(/^iface_/, '')
export function savedPeriod(): Period {
  try {
    const p = JSON.parse(localStorage.getItem('lanpulse-range') || 'null')
    if (p && presets.some((item) => item.value === p.preset)) return p
  } catch {
    /* Use the default when browser storage is unavailable. */
  }
  return { preset: '7d' }
}
export function trafficPath(period: Period, device?: string, scope = 'devices', bucket = '') {
  const params = new URLSearchParams({ preset: period.preset })
  if (period.preset === 'custom') {
    params.set('start', period.start || '')
    params.set('end', period.end || '')
  }
  if (bucket) params.set('bucket', bucket)
  if (device) {
    params.set('device_id', device)
    params.set('device_scope', scope)
  }
  return `/api/traffic?${params}`
}
export function useTraffic(period: Period, device?: string, scope = 'devices', bucket = '') {
  const seconds = useRefresh()
  return useQuery({
    queryKey: ['traffic', period, device ?? '', scope, bucket],
    queryFn: ({ signal }) => request<TrafficReport>(trafficPath(period, device, scope, bucket), { signal }),
    refetchInterval: seconds ? seconds * 1000 : false,
  })
}
export function series(data: TrafficReport, source: string): DailyVolume[] {
  return data.buckets.map(({ date, sources }) => ({
    date,
    recorded: !!sources[source],
    upload_bytes: sources[source]?.upload_bytes ?? 0,
    download_bytes: sources[source]?.download_bytes ?? 0,
  }))
}
export function downloadReport(data: TrafficReport, format: 'json' | 'csv') {
  let content: string
  if (format === 'json') content = JSON.stringify(data, null, 2)
  else {
    const rows: (string | number)[][] = [
      [
        '起始日期',
        '结束日期',
        '维度',
        '时间桶',
        '来源或标识',
        '名称',
        '上传 Bytes',
        '下载 Bytes',
        '总计 Bytes',
      ],
    ]
    function append(group: string, at: string, key: string, name: string, v?: Amount | null) {
      rows.push([
        data.start,
        data.end,
        group,
        at,
        key,
        name,
        v?.upload_bytes ?? '',
        v?.download_bytes ?? '',
        v?.total_bytes ?? '',
      ])
    }
    for (const [key, v] of Object.entries(data.totals)) append('汇总', '', key, sourceName(key), v)
    for (const b of data.buckets)
      for (const key of Object.keys(data.totals)) append('趋势', b.date, key, sourceName(key), b.sources[key])
    for (const [group, list] of Object.entries(data.rankings))
      for (const r of list) append(groups[group], '', r.id, r.name, r)
    content =
      '\uFEFF' +
      rows
        .map((row) =>
          row
            .map(
              (v) =>
                '"' +
                String(v)
                  .replace(/^[=+@-]/, "'$&")
                  .replaceAll('"', '""') +
                '"',
            )
            .join(','),
        )
        .join('\r\n')
  }
  const url = URL.createObjectURL(
    new Blob([content], { type: format === 'json' ? 'application/json' : 'text/csv;charset=utf-8' }),
  )
  const a = document.createElement('a')
  a.href = url
  a.download = `LanPulse_${data.start}_${data.end}.${format}`
  a.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
