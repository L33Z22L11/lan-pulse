import type { ColumnDef } from '@tanstack/react-table'
import {
  ArrowDown,
  ArrowUp,
  Check,
  Grid2X2,
  List,
  LoaderCircle,
  Network,
  Radar,
  Router,
  Search,
  SlidersHorizontal,
  Wifi,
} from 'lucide-react'
import { Popover } from 'radix-ui'
import { useMemo, useState, useSyncExternalStore } from 'react'
import { type Device, useDevices } from '../api'
import { DataTable, TableToolbar } from '../components/DataTable'
import { DeviceIdentity } from '../components/DeviceIdentity'
import Events from '../components/Events'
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
import { accessName, bytes, seen, subnetName } from '../device-format'
import { Sections } from './MonitorParts'

function Identity({ d }: { d: Device }) {
  return (
    <DeviceIdentity device={d}>
      {d.services.map((s) => (
        <small
          key={s}
          className="max-w-full wrap-anywhere rounded bg-accent px-1.5 text-[11px] text-accent-foreground"
        >
          {s}
        </small>
      ))}
    </DeviceIdentity>
  )
}
function Address({ device }: { device: Device }) {
  const ipv6 = device.addresses.filter((a) => a.kind !== 'IPv4').length
  return (
    <span className="grid min-w-0 gap-0.5 whitespace-normal">
      <span className="break-all font-mono text-sm font-medium text-foreground">
        {device.ip || '暂无地址'}
      </span>
      <span className="flex flex-wrap items-baseline gap-x-2 text-[11px] text-muted-foreground">
        <span className="min-w-0 break-all font-mono">{subnetName(device.subnet)}</span>
        {ipv6 > 0 && <span className="whitespace-nowrap">IPv6 ×{ipv6}</span>}
      </span>
    </span>
  )
}
function Status({ online }: { online: boolean }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 text-xs ${online ? 'text-primary' : 'text-muted-foreground'}`}
    >
      <span className={`size-1.5 rounded-full ${online ? 'bg-emerald-500' : 'bg-zinc-400'}`} />
      {online ? '在线' : '离线'}
    </span>
  )
}
const ipOrder = new Intl.Collator('en', { numeric: true })
const identityText = (d: Device) =>
  [
    d.name,
    d.ip,
    d.mac,
    d.vendor,
    d.brand,
    d.product_name,
    d.original_name,
    d.platform,
    d.mobile_brand,
    d.note,
    d.subnet,
    ...d.services,
    ...(d.service_ports ?? []).map((p) => `${p.protocol} ${p.port}`),
    ...d.addresses.map((a) => a.ip),
    ...Object.values(d.names).flat(),
  ]
    .filter(Boolean)
    .join(' ')
const columns: ColumnDef<Device>[] = [
  {
    id: 'identity',
    size: 224,
    minSize: 140,
    enableHiding: false,
    accessorFn: identityText,
    header: '设备',
    cell: ({ row }) => <Identity d={row.original} />,
  },
  {
    id: 'ip',
    size: 194,
    minSize: 112,
    accessorKey: 'ip',
    header: 'IP 地址',
    sortingFn: (a, b) => ipOrder.compare(a.original.ip || '', b.original.ip || ''),
    cell: ({ row }) => <Address device={row.original} />,
  },
  { accessorKey: 'online', header: '状态', cell: ({ row }) => <Status online={row.original.online} /> },
  {
    id: 'speed',
    minSize: 96,
    size: 116,
    accessorFn: (d) => (d.down || 0) + (d.up || 0),
    header: '实时网速',
    cell: ({ row }) => (
      <div className="space-y-1 text-xs">
        <div className="flex items-center gap-1">
          <ArrowDown className="size-3 text-primary" />
          {bytes(row.original.down, true)}
        </div>
        <div className="flex items-center gap-1 text-muted-foreground">
          <ArrowUp className="size-3 text-blue-500" />
          {bytes(row.original.up, true)}
        </div>
      </div>
    ),
  },
  {
    accessorKey: 'today_bytes',
    size: 190,
    minSize: 100,
    header: '今日流量',
    cell: ({ row }) => (
      <span className="font-medium">
        {bytes(row.original.today_bytes)}
        <small className="mt-0.5 flex flex-wrap gap-x-2 text-xs font-normal text-muted-foreground">
          <span>↓ {bytes(row.original.today_traffic.download_bytes)}</span>
          <span>↑ {bytes(row.original.today_traffic.upload_bytes)}</span>
        </small>
      </span>
    ),
  },
  { accessorKey: 'connections', header: '连接' },
  {
    id: 'vendor',
    accessorFn: (d) => d.brand || d.vendor,
    header: '品牌 / 厂商',
    size: 160,
    minSize: 112,
    cell: ({ row, getValue }) => (
      <span
        className="whitespace-normal wrap-anywhere"
        title={row.original.vendor ? `OUI 登记厂商 ${row.original.vendor}` : undefined}
      >
        {getValue<string>() || '—'}
      </span>
    ),
  },
  {
    accessorKey: 'access',
    minSize: 100,
    header: '接入方式',
    cell: ({ row }) => accessName(row.original.access),
  },
  {
    accessorKey: 'mac',
    size: 177,
    minSize: 144,
    header: 'MAC 地址',
    cell: ({ row }) => <code className="text-xs whitespace-normal break-all">{row.original.mac || '—'}</code>,
  },
  {
    accessorKey: 'last_seen',
    size: 136,
    minSize: 104,
    header: '最后在线',
    cell: ({ row }) => <span className="whitespace-normal tabular-nums">{seen(row.original.last_seen)}</span>,
  },
  {
    accessorKey: 'week_bytes',
    minSize: 96,
    header: '近 7 天',
    cell: ({ row }) => bytes(row.original.week_bytes),
  },
  {
    accessorKey: 'note',
    header: '备注',
    cell: ({ row }) => (
      <span className="block max-w-48 truncate" title={row.original.note}>
        {row.original.note || '—'}
      </span>
    ),
  },
]

const empty: Device[] = []
const filters = ['全部', '在线', '离线'].map((v) => ({ value: v, label: v }))
const smallScreen = window.matchMedia('(max-width:767px)')
function watchScreen(update: () => void) {
  smallScreen.addEventListener('change', update)
  return () => smallScreen.removeEventListener('change', update)
}

export default function Devices({ onEdit }: { onEdit: (device: Device) => void }) {
  const query = useDevices()
  const devices = query.data?.devices ?? empty,
    scan = query.data?.scan
  const subnets = Array.from(
    new Set(devices.map((d) => d.subnet).filter((s): s is string => !!s && s !== '其他')),
  ).sort()
  const [access, setAccess] = useState('all'),
    [ipv6, setIPv6] = useState('all'),
    [subnet, setSubnet] = useState('all')
  const [filter, setFilter] = useState<string>('全部')
  const [search, setSearch] = useState(''),
    [cardOverride, setCards] = useState<boolean | null>(null)
  const isSmall = useSyncExternalStore(watchScreen, () => smallScreen.matches)
  const activeFilters = [access !== 'all', subnet !== 'all', ipv6 !== 'all'].filter(Boolean).length
  const cards = cardOverride ?? isSmall
  const filtered = useMemo(
    () =>
      devices.filter(
        (d) =>
          (filter === '全部' || (filter === '在线' && d.online) || (filter === '离线' && !d.online)) &&
          (access === 'all' || access === d.access) &&
          (subnet === 'all' || subnet === d.subnet) &&
          (ipv6 === 'all' || d.addresses.some((a) => a.kind !== 'IPv4') === (ipv6 === 'yes')),
      ),
    [devices, filter, access, ipv6, subnet],
  )
  const matches = filtered.filter((d) => identityText(d).toLowerCase().includes(search.trim().toLowerCase()))
  const active = devices.filter((d) => d.online).length
  const scanning = ['running', 'queued', 'scanning'].includes(scan?.state || '')
  const controls = (
    <>
      <div className="relative w-full min-w-24 md:max-w-60 md:flex-1">
        <Search className="absolute top-2.5 left-3 size-4 text-muted-foreground" />
        <Input
          type="search"
          className="pl-9"
          value={search}
          aria-label="搜索设备"
          placeholder="搜索设备、IP、MAC"
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>
      <Sections label="在线状态" value={filter} onChange={setFilter} items={filters} />
      <Popover.Root>
        <Popover.Trigger asChild>
          <Button size="sm" variant="outline" aria-label="筛选设备" className="relative">
            <SlidersHorizontal />
            <span className="hidden sm:inline">筛选</span>
            {activeFilters > 0 && (
              <span className="absolute -top-1 -right-1 grid size-4 place-items-center rounded-full bg-primary text-[10px] text-primary-foreground sm:static">
                {activeFilters}
              </span>
            )}
          </Button>
        </Popover.Trigger>
        <Popover.Portal>
          <Popover.Content
            aria-label="筛选设备"
            align="start"
            collisionPadding={10}
            sideOffset={6}
            className="z-50 grid w-60 gap-2 rounded-lg border bg-popover p-3 shadow-lg"
          >
            <Select value={access} onValueChange={setAccess}>
              <SelectTrigger aria-label="接入方式" className="text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">全部接入</SelectItem>
                {[...new Set(devices.map((d) => d.access))].map((k) => (
                  <SelectItem value={k} key={k}>
                    {accessName(k)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Select value={subnet} onValueChange={setSubnet}>
              <SelectTrigger aria-label="设备网段" className="text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">全部网段</SelectItem>
                {subnets.map((k) => (
                  <SelectItem key={k} value={k}>
                    {k}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Select value={ipv6} onValueChange={setIPv6}>
              <SelectTrigger aria-label="IPv6 筛选" className="text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">全部 IP</SelectItem>
                <SelectItem value="yes">有 IPv6</SelectItem>
                <SelectItem value="no">仅 IPv4</SelectItem>
              </SelectContent>
            </Select>
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>
      <div className="segment-list flex">
        {[
          { v: false, Icon: List, n: '表格视图' },
          { v: true, Icon: Grid2X2, n: '卡片视图' },
        ].map(({ v, Icon, n }) => (
          <button
            key={n}
            type="button"
            aria-label={n}
            aria-pressed={cards === v}
            onClick={() => setCards(v)}
            className="segment-option w-7"
          >
            <Icon className="size-4" />
          </button>
        ))}
      </div>
    </>
  )
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-4">
        {[
          { label: '设备总数', value: devices.length, Icon: Network, detail: '台' },
          { label: '当前在线', value: active, Icon: Radar, detail: '台' },
          {
            label: '已识别网段',
            value: subnets.filter((s) => s.includes('/')).length,
            Icon: Router,
            detail: '个',
          },
          {
            label: '有 IPv6 地址',
            value: devices.filter((d) => d.addresses.some((a) => a.kind !== 'IPv4')).length,
            Icon: Wifi,
            detail: '台',
          },
        ].map(({ label, value, Icon, detail }) => (
          <Card key={label} className="flex flex-col gap-3 p-3 min-[375px]:p-4 sm:px-5">
            <div className="flex items-center justify-between text-sm text-muted-foreground">
              <span>{label}</span>
              <Icon className="size-4" />
            </div>
            <div className="flex items-baseline gap-2">
              <strong className="text-2xl leading-tight">{query.data ? value : '—'}</strong>
              <span className="text-xs text-muted-foreground">{detail}</span>
            </div>
          </Card>
        ))}
      </div>
      <Card className="gap-0 overflow-hidden py-0">
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 sm:px-5">
          <div className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-1">
            <h2 className="text-base font-semibold">设备清单</h2>
            <p role="status" className="flex items-center gap-1.5 text-xs text-muted-foreground">
              {scanning ? (
                <>
                  <LoaderCircle className="size-3 animate-spin" />
                  扫描中…
                </>
              ) : scan?.state === 'unavailable' ? (
                '无可用扫描接口'
              ) : scan?.finished_at ? (
                <>
                  <Check className="size-3.5 text-primary" />
                  {new Date(scan.finished_at * 1000).toLocaleTimeString('zh-CN', {
                    hour: '2-digit',
                    minute: '2-digit',
                  })}{' '}
                  扫描，{scan.found} 台
                </>
              ) : (
                '每 5 分钟自动扫描'
              )}
            </p>
          </div>
          <Events />
        </div>
        {(cards || query.isPending || query.isError) && (
          <div className="border-t px-4 sm:px-5">
            <TableToolbar>{controls}</TableToolbar>
          </div>
        )}
        {query.isPending || query.isError ? (
          <div role="status" className="border-t p-10 text-center text-sm text-muted-foreground">
            {query.isError ? (
              <Button variant="outline" onClick={() => void query.refetch()}>
                重新加载
              </Button>
            ) : (
              '读取中…'
            )}
          </div>
        ) : cards ? (
          <div className="grid gap-3 border-t p-4 sm:grid-cols-2 xl:grid-cols-3">
            {matches.map((d) => (
              <button
                type="button"
                key={d.device_id}
                onClick={() => onEdit(d)}
                className="flex min-w-0 flex-col gap-3 rounded-xl border bg-card p-3.5 text-left hover:border-primary/50"
              >
                <div className="flex items-center justify-between gap-2">
                  <Identity d={d} />
                  <span className="shrink-0 leading-5">
                    <Status online={d.online} />
                  </span>
                </div>
                <Address device={d} />
                <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 border-t pt-2 text-xs text-muted-foreground">
                  <span>↓ {bytes(d.down, true)}</span>
                  <span>↑ {bytes(d.up, true)}</span>
                  <span className="ml-auto whitespace-nowrap">今日 {bytes(d.today_bytes)}</span>
                </div>
              </button>
            ))}
            {!matches.length && (
              <p className="col-span-full py-6 text-center text-sm text-muted-foreground">没有匹配的设备</p>
            )}
          </div>
        ) : (
          <DataTable
            toolbar={controls}
            className="border-t [&>fieldset]:px-4 sm:[&>fieldset]:px-5"
            layoutKey="devices"
            narrowColumns={{ identity: 140, online: 72 }}
            defaultHidden={['vendor', 'access', 'mac', 'last_seen', 'week_bytes', 'note']}
            data={filtered}
            columns={columns}
            search={search.trim()}
            caption="子网设备资产"
            getRowId={(d) => d.device_id}
            getRowLabel={(d) => `编辑设备 ${d.name}`}
            onRowClick={onEdit}
            initialSorting={[
              { id: 'online', desc: true },
              { id: 'speed', desc: true },
            ]}
            emptyMessage="没有匹配的设备"
          />
        )}
        <div className="flex items-center justify-between border-t px-4 py-3 text-xs text-muted-foreground sm:px-5">
          <span>
            {matches.length} / {devices.length} 台
          </span>
        </div>
      </Card>
    </div>
  )
}
