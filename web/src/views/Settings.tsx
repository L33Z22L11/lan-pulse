import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowUp } from 'lucide-react'
import { useState } from 'react'
import { request } from '../api'
import { Button, Card } from '../components/ui'
import { publishDeviceChange } from '../device-sync'
import { refreshChoices, setPreference, themeChoices, useRefresh, useTheme } from '../preferences'
import { downloadReport, savedPeriod, type TrafficReport, trafficPath } from '../traffic'

type Settings = { sample_interval_seconds: number; name_priority: string[] }
const labels: Record<string, string> = {
  custom_name: '自定义备注名',
  bonjour: 'Bonjour / mDNS',
  router: '网关客户端名',
  dhcp: 'DHCP 主机名',
  hostname: '主机名',
  netbios: 'NetBIOS',
  upnp: 'UPnP',
  ptr: 'DNS 反向解析',
  model: '设备型号',
  oui: 'OUI 厂商',
  ip: 'IP 地址',
  mac: 'MAC 地址',
}
function Options({
  label,
  hint = '',
  value,
  options,
  disabled = false,
  change,
}: {
  label: string
  hint?: string
  value: string
  options: [string, string][]
  disabled?: boolean
  change: (v: string) => void
}) {
  return (
    <fieldset disabled={disabled} className="min-w-0">
      <legend className="text-sm font-semibold">{label}</legend>
      {hint && <p className="mt-1 text-xs leading-5 text-muted-foreground">{hint}</p>}
      <div className="segment-list mt-2 grid auto-cols-fr grid-flow-col">
        {options.map(([v, text]) => (
          <button
            type="button"
            key={v}
            aria-pressed={value === v}
            onClick={() => change(v)}
            className="segment-option"
          >
            {text}
          </button>
        ))}
      </div>
    </fieldset>
  )
}
const seconds = (values: number[]): [string, string][] =>
  values.map((v) => [String(v), v ? `${v} 秒` : '暂停'])
export default function SettingsPage() {
  const refresh = useRefresh(),
    theme = useTheme(),
    cache = useQueryClient()
  const [notice, setNotice] = useState('')
  const settings = useQuery({
    queryKey: ['settings'],
    staleTime: 0,
    queryFn: () => request<Settings>('/api/settings'),
    refetchInterval: refresh ? refresh * 1000 : false,
  })
  const save = useMutation({
    mutationFn: (patch: Partial<Settings>) =>
      request<Settings>('/api/settings', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      }),
    onSuccess: (data) => {
      cache.setQueryData(['settings'], data)
      publishDeviceChange(cache)
    },
  })
  const order = (settings.data?.name_priority ?? []).filter((k) => k !== 'custom_name')
  function move(i: number, j: number) {
    const next = [...order]
    ;[next[i], next[j]] = [next[j], next[i]]
    save.mutate({ name_priority: ['custom_name', ...next] })
  }
  async function action(kind: 'scan' | 'csv' | 'json') {
    try {
      if (kind === 'scan') {
        await request('/api/scan', { method: 'POST' })
        setNotice('已提交扫描')
        void cache.invalidateQueries({ queryKey: ['devices'] })
      } else {
        downloadReport(await request<TrafficReport>(trafficPath(savedPeriod())), kind)
        setNotice('已导出所选时段')
      }
    } catch (e) {
      setNotice(e instanceof Error ? e.message : '请求失败')
    }
  }
  return (
    <div className="grid max-w-6xl items-start gap-4 lg:grid-cols-2">
      <div className="space-y-4">
        <Card className="space-y-5 p-5">
          <h2 className="text-base font-semibold">刷新与采样</h2>
          <Options
            label="页面刷新"
            hint="间隔越短，页面更新越及时。暂停后仍可编辑设备。"
            options={seconds(refreshChoices)}
            value={String(refresh)}
            change={(v) => setPreference('refresh', v)}
          />
          <Options
            label="主机采样"
            hint="间隔越短，曲线越细，主机采集负载越高。对所有访客生效。"
            options={seconds([1, 2, 3, 5, 10])}
            disabled={!settings.data || save.isPending}
            value={String(settings.data?.sample_interval_seconds)}
            change={(v) => save.mutate({ sample_interval_seconds: Number(v) })}
          />
          {(settings.isError || save.isError) && (
            <p role="alert" className="text-xs text-destructive">
              保存失败，请重试
            </p>
          )}
        </Card>
        <Card className="p-5">
          <Options
            label="主题"
            options={Object.entries(themeChoices)}
            value={theme}
            change={(v) => setPreference('theme', v)}
          />
        </Card>
        <Card className="p-5">
          <h2 className="text-base font-semibold">扫描与导出</h2>
          <section className="flex flex-wrap gap-2 pt-3">
            {(['csv', 'json', 'scan'] as const).map((k) => (
              <Button key={k} variant="outline" size="sm" onClick={() => void action(k)}>
                {k === 'scan' ? '手动扫描' : `导出 ${k.toUpperCase()}`}
              </Button>
            ))}
          </section>
          {notice && (
            <p role="status" className="text-xs">
              {notice}
            </p>
          )}
        </Card>
      </div>
      <Card className="p-5">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold">设备名称优先级</h2>
          <Button
            variant="ghost"
            size="sm"
            disabled={!order.length || save.isPending}
            onClick={() => save.mutate({ name_priority: Object.keys(labels) })}
          >
            恢复默认
          </Button>
        </div>
        <p className="mt-2 text-xs leading-5 text-muted-foreground">
          备注名优先，Apple 设备优先用 Bonjour。其余优先采用多个来源一致的名称，同等条件下按以下顺序选择。
        </p>
        <ol className="mt-1 divide-y">
          {order.map((key, i) => (
            <li key={key} className="flex items-center gap-2 py-1.5 text-sm">
              <span className="w-4 text-muted-foreground">{i + 1}</span>
              <span className="flex-1">{labels[key]}</span>
              {[
                [-1, ArrowUp],
                [1, ArrowDown],
              ].map(([step, icon]) => {
                const delta = Number(step),
                  Icon = icon as typeof ArrowUp
                return (
                  <button
                    type="button"
                    key={delta}
                    aria-label={(delta < 0 ? '上移' : '下移') + labels[key]}
                    disabled={save.isPending || i + delta < 0 || i + delta >= order.length}
                    className="rounded p-1 hover:bg-muted disabled:opacity-25"
                    onClick={() => move(i, i + delta)}
                  >
                    <Icon size={15} />
                  </button>
                )
              })}
            </li>
          ))}
        </ol>
      </Card>
    </div>
  )
}
