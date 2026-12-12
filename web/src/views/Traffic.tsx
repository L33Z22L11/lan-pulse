import type { ColumnDef } from '@tanstack/react-table'
import { ArrowDownToLine, Cable, ChartColumn, Route, Router, X } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { DataTable } from '../components/DataTable'
import { DeviceLink, useDeviceDirectory } from '../components/DeviceIdentity'
import {
  Button,
  Card,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '../components/ui'
import { bytes } from '../device-format'
import {
  downloadReport,
  groups,
  type Period,
  presets,
  type Rank,
  savedPeriod,
  series,
  sourceName,
  type TrafficReport,
  useTraffic,
} from '../traffic'
import {
  Direction,
  HistoryChart,
  LoadState,
  percent,
  Sections,
  SectionTitle,
  UnitValue,
} from './MonitorParts'

const sorts = [
  { value: 'total_bytes', label: '总计' },
  { value: 'download_bytes', label: '下载' },
  { value: 'upload_bytes', label: '上传' },
] as const

function Ranking({
  data,
  failed,
  select,
  selection,
  device,
}: {
  data?: TrafficReport
  failed: boolean
  select: (id: string, scope: string) => void
  selection: string
  device: string
}) {
  const [group, setGroup] = useState('devices'),
    [sort, setSort] = useState<(typeof sorts)[number]['value']>('total_bytes')
  const [search, setSearch] = useState('')
  const { devices } = useDeviceDirectory()
  const isDevices = group.endsWith('devices')
  const all = [...(data?.rankings[group] ?? [])].sort((a, b) => b[sort] - a[sort] || a.id.localeCompare(b.id))
  const sum = all.reduce((n, r) => n + r[sort], 0)
  const metrics = [...sorts].sort((a, b) => Number(b.value === sort) - Number(a.value === sort))
  const columns: ColumnDef<Rank>[] = [
    {
      id: 'identity',
      size: 224,
      minSize: 140,
      header: isDevices ? '设备' : '名称',
      enableHiding: false,
      accessorFn: (r) => [r.name, r.id, devices.get(r.id)?.ip].filter(Boolean).join(' '),
      cell: ({ row }) =>
        isDevices ? (
          <DeviceLink id={row.original.id} fallback={row.original.name} />
        ) : (
          <span className="break-all">{row.original.name}</span>
        ),
    },
    ...metrics.map<ColumnDef<Rank>>(({ value, label }) => ({
      accessorKey: value,
      header: label,
      minSize: 84,
      cell: ({ row }) => {
        const amount = bytes(row.original[value])
        return value === sort ? <strong>{amount}</strong> : amount
      },
    })),
    {
      id: 'share',
      header: `占${metrics[0].label}`,
      accessorFn: (r) => (sum ? (100 * r[sort]) / sum : 0),
      cell: ({ getValue }) => `${Number(getValue()).toFixed(1)}%`,
    },
  ]
  if (isDevices)
    columns.push({
      id: 'trend',
      header: '趋势',
      size: 80,
      enableSorting: false,
      cell: ({ row }) => (
        <Button
          size="sm"
          variant={device === row.original.id ? 'secondary' : 'ghost'}
          aria-pressed={device === row.original.id}
          aria-label={`查看趋势 ${row.original.name}`}
          onClick={() => select(row.original.id, group)}
        >
          <ChartColumn size={14} />
        </Button>
      ),
    })
  return (
    <Card className="min-w-0 p-4 sm:p-5">
      <SectionTitle
        title="流量排行"
        subtitle={selection}
        trailing={
          <Sections
            label="排行维度"
            value={group}
            onChange={setGroup}
            items={Object.entries(groups).map(([value, label]) => ({ value, label }))}
          />
        }
      />
      {data ? (
        <DataTable
          key={group + sort}
          layoutKey={isDevices ? 'device-ranks' : 'other-ranks'}
          narrowColumns={{ identity: 116, [sort]: 84, trend: 54 }}
          pageSize={10}
          toolbar={
            <>
              <Input
                type="search"
                aria-label="搜索排行"
                placeholder="搜索名称或地址"
                className="min-w-28 basis-full sm:max-w-60 sm:flex-1"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
              <Sections
                label="排行依据"
                value={sort}
                items={sorts}
                onChange={(v) => setSort(v as typeof sort)}
              />
            </>
          }
          caption="流量排行"
          data={all}
          columns={columns.map((c) => ({ ...c, enableSorting: false }))}
          search={search}
          className="rank-table"
          getRowId={(r) => r.id}
          emptyMessage="此时段没有匹配的流量记录"
        />
      ) : (
        <LoadState failed={failed} />
      )}
    </Card>
  )
}
type ChartSelection = {
  selected?: string
  onSelect?: (date: string) => void
  heading?: ReactNode
  controls?: ReactNode
}
export function DeviceTrend({
  period,
  id,
  scope,
  ...selection
}: { period: Period; id: string; scope?: string } & ChartSelection) {
  const q = useTraffic(period, id, scope)
  return q.data ? (
    <HistoryChart rows={series(q.data, 'device')} {...selection} />
  ) : (
    <LoadState failed={q.isError} />
  )
}
export default function Traffic() {
  const [period, setPeriod] = useState<Period>(savedPeriod)
  const [editing, setEditing] = useState(period.preset === 'custom')
  const [start, setStart] = useState(period.start || ''),
    [end, setEnd] = useState(period.end || '')
  const [selection, setSource] = useState<string>(),
    [device, setDevice] = useState(''),
    [scope, setScope] = useState('devices')
  const [bucket, setBucket] = useState('')
  const directory = useDeviceDirectory()
  const q = useTraffic(period),
    data = q.data
  const source =
    selection ??
    (data?.totals.rd16_wan
      ? 'rd16_wan'
      : data?.totals.total
        ? 'total'
        : (Object.keys(data?.totals ?? {}).find((k) => k.startsWith('iface_') && data?.totals[k]) ??
          'rd16_wan'))
  const activeBucket = data?.buckets.some((b) => b.date === bucket) ? bucket : ''
  const ranking = useTraffic(period, undefined, 'devices', activeBucket)
  const selectBucket = (date: string) => setBucket((prev) => (prev === date ? '' : date))
  const chart: ChartSelection = {
    selected: activeBucket,
    onSelect: selectBucket,
    heading: (
      <div className="flex min-w-0 max-w-full items-center gap-2.5">
        <h2 className="shrink-0 text-base font-semibold tracking-tight">流量趋势</h2>
        {device ? (
          <div className="flex min-w-0 items-center gap-1 rounded-lg bg-muted py-0.5 pr-0.5 pl-2">
            <DeviceLink
              compact
              id={device}
              detail=""
              fallback={directory.devices.get(device)?.name || device}
            />
            <Button
              size="icon-sm"
              className="size-6"
              variant="ghost"
              aria-label="清除设备筛选"
              onClick={() => setDevice('')}
            >
              <X size={14} />
            </Button>
          </div>
        ) : (
          <span className="min-w-0 truncate text-sm text-muted-foreground">{sourceName(source)}</span>
        )}
      </div>
    ),
    controls: (
      <label className="flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
        <span className="hidden sm:inline">排行时段</span>
        <select
          aria-label="排行时段"
          value={activeBucket}
          onChange={(e) => setBucket(e.target.value)}
          className="h-8 min-w-0 max-w-36 rounded-md border bg-card px-1.5 text-foreground max-[375px]:max-w-[7rem]"
        >
          <option value="">整个时段</option>
          {data?.buckets.map((b) => (
            <option key={b.date} value={b.date}>
              {b.date.replace('T', ' ')}
            </option>
          ))}
        </select>
        {activeBucket && (
          <Button
            size="icon-sm"
            className="size-6"
            variant="ghost"
            onClick={() => setBucket('')}
            aria-label="清除排行时段"
          >
            <X size={13} />
          </Button>
        )}
      </label>
    ),
  }
  function apply(p: Period) {
    setBucket('')
    setPeriod(p)
    localStorage.setItem('lanpulse-range', JSON.stringify(p))
  }
  const selected = editing ? 'custom' : period.preset
  function selectPeriod(value: string) {
    setEditing(value === 'custom')
    if (value !== 'custom') apply({ preset: value })
    else {
      setStart(start || data?.start || '')
      setEnd(end || data?.end || '')
    }
  }
  const valid = !!start && !!end && start <= end && Date.parse(end) - Date.parse(start) < 180 * 86400000
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="hidden sm:block">
          <Sections label="统计时段" items={presets} value={selected} onChange={selectPeriod} />
        </div>
        <Select value={selected} onValueChange={selectPeriod}>
          <SelectTrigger className="flex-1 text-xs sm:hidden" aria-label="统计时段">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {presets.map((p) => (
              <SelectItem key={p.value} value={p.value}>
                {p.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <div className="flex gap-2">
          {(['csv', 'json'] as const).map((f) => (
            <Button
              variant="outline"
              size="sm"
              className="h-9"
              key={f}
              disabled={!ranking.data}
              onClick={() => ranking.data && downloadReport(ranking.data, f)}
            >
              <ArrowDownToLine />
              {f.toUpperCase()}
            </Button>
          ))}
        </div>
      </div>
      {editing && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (valid) apply({ preset: 'custom', start, end })
          }}
        >
          {[
            { label: '开始日期', value: start, change: setStart },
            { label: '结束日期', value: end, change: setEnd },
          ].map(({ label, value, change }) => (
            <label htmlFor={label} key={label} className="space-y-1 text-xs">
              {label}
              <Input
                type="date"
                id={label}
                required
                value={value}
                max={new Intl.DateTimeFormat('sv-SE', { timeZone: data?.timezone }).format(new Date())}
                onChange={(e) => change(e.target.value)}
              />
            </label>
          ))}
          <Button type="submit" disabled={!valid} size="sm">
            应用日期
          </Button>
          {!valid && <span className="text-xs text-muted-foreground">请选择连续 1 至 180 天</span>}
        </form>
      )}
      {!data ? (
        <LoadState failed={q.isError} />
      ) : (
        <>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
            <span>
              {data.start} 至 {data.end}
            </span>
            <span>统计时区 {data.timezone}</span>
            <span>按{data.granularity === 'hour' ? '小时' : '天'}</span>
            <span>代理占比 {percent(data.proxy_percent)}</span>
          </div>
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-5">
            {['rd16_wan', 'total', ...Object.keys(data.totals).filter((k) => k.startsWith('iface_'))].map(
              (key) => {
                const v = data.totals[key],
                  Icon = key === 'rd16_wan' ? Router : key === 'total' ? Route : Cable
                return (
                  <button
                    key={key}
                    type="button"
                    aria-pressed={!device && source === key}
                    onClick={() => {
                      setSource(key)
                      setDevice('')
                    }}
                    className={
                      'min-w-0 rounded-xl border bg-card p-3.5 text-left ' +
                      (!device && source === key ? 'border-primary shadow-sm' : 'hover:border-primary/50')
                    }
                  >
                    <div className="flex items-center justify-between gap-1 text-xs font-medium text-muted-foreground">
                      {sourceName(key)}
                      <Icon size={15} />
                    </div>
                    <UnitValue className="my-3 text-2xl font-semibold" value={bytes(v?.total_bytes)} />
                    <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
                      <Direction>{bytes(v?.download_bytes)}</Direction>
                      <Direction up>{bytes(v?.upload_bytes)}</Direction>
                    </div>
                  </button>
                )
              },
            )}
          </div>
          <Card aria-label="流量趋势区域" className="p-4 sm:p-5">
            <div className="h-72 sm:h-64">
              {device ? (
                <DeviceTrend period={period} id={device} scope={scope} {...chart} />
              ) : (
                <HistoryChart rows={series(data, source)} {...chart} />
              )}
            </div>
          </Card>
          <Ranking
            data={ranking.data}
            failed={ranking.isError}
            selection={activeBucket.replace('T', ' ') || `${data.start} 至 ${data.end}`}
            device={device}
            select={(id, group) => {
              setDevice(id)
              setScope(group)
              document.querySelector('[aria-label="流量趋势区域"]')?.scrollIntoView({ block: 'center' })
            }}
          />
        </>
      )}
    </div>
  )
}
