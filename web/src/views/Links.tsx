import { useMutation, useQueryClient } from '@tanstack/react-query'
import type { ColumnDef } from '@tanstack/react-table'
import { CircuitBoard, Cpu, HardDrive, MemoryStick, RefreshCw, Server } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { ApiError, request, useDashboard } from '../api'
import { DataTable } from '../components/DataTable'
import { DeviceLink } from '../components/DeviceIdentity'
import { Badge, Button, Card, Progress } from '../components/ui'
import { bytes, time } from '../device-format'
import type { Dashboard, Peer, Storage } from '../metrics'
import {
  LoadState,
  latency,
  percent,
  probes,
  Sections,
  SectionTitle,
  storagePercent,
  uptime,
} from './MonitorParts'

const modes: Record<string, string> = {
  direct: '直连',
  relay: '中继',
  'peer-relay': '对端中继',
  idle: '在线待机',
  offline: '离线',
  unknown: '路径未知',
}
const states: Record<string, string> = {
  active: '运行中',
  inactive: '已停止',
  activating: '启动中',
  deactivating: '停止中',
  failed: '异常',
  reloading: '重载中',
  'not-found': '未安装',
  maintenance: '维护中',
}
function exitRole(peer: Peer) {
  return peer.exit_node ? '出口节点' : peer.exit_node_option ? '可作出口' : ''
}
function PeerName({ peer }: { peer: Peer }) {
  const role = exitRole(peer)
  return (
    <div className="flex min-w-0 items-center gap-1.5">
      <DeviceLink id={peer.device_id} fallback={peer.name} online={peer.online} detail="" />
      {role && (
        <span className="shrink-0 rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground">
          {role}
        </span>
      )}
    </div>
  )
}
function peerStatus(peer: Peer) {
  if (!peer.online) return '离线'
  if (peer.mode === 'relay' && peer.derp) return `${peer.derp.toUpperCase()} 中继`
  return modes[peer.mode] ?? '路径未知'
}
function PeerTable({ data }: { data: Dashboard['tailnet'] }) {
  const [filter, setFilter] = useState('all')
  const rows = useMemo(
    () => data.peers.filter((p) => filter === 'all' || (filter === 'online') === p.online),
    [data.peers, filter],
  )
  const columns = useMemo<ColumnDef<Peer>[]>(
    () => [
      {
        accessorKey: 'name',
        size: 196,
        minSize: 140,
        enableHiding: false,
        header: '对端名称',
        cell: ({ row }) => <PeerName peer={row.original} />,
      },
      {
        id: 'mode',
        size: 128,
        minSize: 112,
        accessorFn: peerStatus,
        header: '状态',
        cell: ({ row, getValue }) => (
          <Badge
            variant={row.original.online ? 'success' : 'secondary'}
            title={row.original.mode === 'relay' ? 'DERP 中继' : undefined}
            className="max-sm:px-1 max-sm:text-[11px]"
          >
            {String(getValue())}
          </Badge>
        ),
      },
      {
        accessorKey: 'latency_ms',
        size: 115,
        minSize: 94,
        header: '延迟',
        cell: ({ row }) => (
          <span title={`上次探测 ${time(row.original.latency_at)}`}>{latency(row.original.latency_ms)}</span>
        ),
      },
      {
        id: 'ip',
        size: 270,
        minSize: 138,
        accessorFn: (r) => r.ips.join(' '),
        header: 'IP 地址',
        cell: ({ row }) => (
          <span className="flex flex-wrap gap-x-3 whitespace-normal font-mono text-xs">
            {row.original.ips.map((ip) => (
              <span key={ip} className="block break-all">
                {ip}
              </span>
            ))}
          </span>
        ),
      },
      { accessorKey: 'os', header: '系统' },
      { accessorKey: 'upload_bytes', header: '上传', cell: ({ row }) => bytes(row.original.upload_bytes) },
      {
        accessorKey: 'download_bytes',
        header: '下载',
        cell: ({ row }) => bytes(row.original.download_bytes),
      },
      {
        accessorKey: 'latency_at',
        minSize: 100,
        header: '探测时间',
        cell: ({ row }) => time(row.original.latency_at),
      },
    ],
    [],
  )
  return (
    <Card className="p-4 max-[375px]:px-3 sm:p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-base font-semibold">Tailscale 对端</h2>
        <span className="text-xs tabular-nums text-muted-foreground">
          {data.state === 'ok'
            ? `${data.peers.filter((p) => p.online).length} / ${data.peers.length} 在线`
            : '等待采样'}
        </span>
      </div>
      {data.self && (
        <div className="mt-3 flex min-w-0 flex-wrap items-center gap-x-5 gap-y-1.5 border-y py-2.5 text-xs text-muted-foreground">
          <div className="flex min-w-0 items-center gap-2">
            <span className="shrink-0">本机</span>
            <PeerName peer={data.self} />
          </div>
          <div className="flex min-w-0 flex-wrap gap-x-3 break-all font-mono max-sm:text-[11px]">
            {data.self.ips.map((ip) => (
              <span key={ip}>{ip}</span>
            ))}
          </div>
        </div>
      )}
      <div className="mt-1">
        <DataTable
          layoutKey="peers"
          narrowColumns={{ name: 104, mode: 84, latency_ms: 66 }}
          toolbar={
            <Sections
              label="对端状态"
              value={filter}
              onChange={setFilter}
              items={[
                { value: 'all', label: '全部' },
                { value: 'online', label: '在线' },
                { value: 'offline', label: '离线' },
              ]}
            />
          }
          defaultHidden={['os', 'upload_bytes', 'download_bytes', 'latency_at']}
          className="peer-table"
          data={rows}
          columns={columns}
          searchable
          searchPlaceholder="搜索名称或地址"
          getRowId={(r) => r.ips[0]}
          emptyMessage="没有匹配的对端"
        />
      </div>
    </Card>
  )
}
function StorageInfo({ name, info, icon: Icon }: { name: string; info: Storage; icon: typeof MemoryStick }) {
  const usage = storagePercent(info)
  return (
    <div className="min-w-0">
      <div className="flex items-center justify-between gap-3 text-xs">
        <span className="flex items-center gap-1.5 text-muted-foreground">
          <Icon size={14} />
          {name}
        </span>
        <span className="font-medium">{percent(usage)}</span>
      </div>
      {usage != null && (
        <Progress value={usage} aria-label={`${name}使用率`} className="my-2 h-1 [&>div]:bg-teal-600" />
      )}
      <div className="mt-1 text-xs text-muted-foreground">
        {bytes(info?.used_bytes)} / {bytes(info?.total_bytes)}
      </div>
    </div>
  )
}
function Host({ host }: { host: Dashboard['host'] }) {
  return (
    <div className="grid items-stretch gap-4 lg:grid-cols-2">
      <Card className="p-5">
        <SectionTitle
          title="主机资源"
          subtitle={`已运行 ${uptime(host.uptime_seconds)}`}
          trailing={<Server size={17} className="text-muted-foreground" />}
        />
        <div className="mt-5 grid grid-cols-2 gap-3 border-b pb-4">
          <div>
            <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Cpu size={14} />
              CPU 使用率
            </div>
            <strong className="mt-1 block text-xl">{percent(host.cpu_percent)}</strong>
          </div>
          <div>
            <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <CircuitBoard size={14} />
              CPU 温度
            </div>
            <strong className="mt-1 block text-xl">
              {host.temperature_celsius == null ? '—' : `${host.temperature_celsius.toFixed(1)} °C`}
            </strong>
          </div>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-6">
          <StorageInfo name="内存" info={host.ram} icon={MemoryStick} />
          <StorageInfo name="磁盘" info={host.disk} icon={HardDrive} />
        </div>
        <dl className="mt-4 space-y-2 border-t pt-3 text-xs">
          {[
            ['代理连接', host.active_connections ?? '—'],
            ['进程内存', bytes(host.rss_bytes)],
            ['系统负载', host.load_averages?.map((n) => n.toFixed(2)).join(' / ') ?? '—'],
          ].map(([k, v]) => (
            <div key={k} className="flex justify-between gap-2">
              <dt className="text-muted-foreground">{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      </Card>
      <Card className="p-5">
        <SectionTitle title="系统服务" />
        <div className="mt-3 divide-y">
          {!Object.keys(host.services).length && (
            <p className="py-3 text-sm text-muted-foreground">尚未读取到匹配的系统服务</p>
          )}
          {Object.entries(host.services).map(([key, state]) => {
            return (
              <div key={key} className="flex items-center justify-between gap-3 py-2 text-sm">
                <span className="min-w-0">{host.service_units?.[key] || key}</span>
                <Badge
                  variant={state === 'active' ? 'success' : state === 'failed' ? 'destructive' : 'secondary'}
                >
                  {states[state] || '未知'}
                </Badge>
              </div>
            )
          })}
        </div>
      </Card>
    </div>
  )
}
const cooldownKey = 'lanpulse.probe.availableAt'
function readCooldown() {
  try {
    const d = Number(sessionStorage.getItem(cooldownKey))
    return Number.isFinite(d) ? Math.min(d, Date.now() + 30000) : 0
  } catch {
    return 0
  }
}
export function ProbeAction({ data }: { data: Dashboard }) {
  const cache = useQueryClient()
  const sampledAt = data.connectivity.sampled_at
  const peerSample = data.tailnet.sampled_at
  const [until, setUntil] = useState(readCooldown)
  const [now, setNow] = useState(Date.now)
  const [previous, setPrevious] = useState<{ links?: number; peers?: number } | null>(null)
  const seconds = Math.max(0, Math.ceil((until - now) / 1000))
  useEffect(() => {
    if (!until || until <= Date.now()) return
    const timer = window.setInterval(() => {
      const current = Date.now()
      setNow(current)
      if (current >= until) window.clearInterval(timer)
    }, 250)
    return () => window.clearInterval(timer)
  }, [until])
  function cooldown(seconds: number) {
    const current = Date.now(),
      deadline = current + seconds * 1000
    setUntil(deadline)
    setNow(current)
    try {
      sessionStorage.setItem(cooldownKey, String(deadline))
    } catch {
      /* Session storage can be disabled. */
    }
  }
  const probe = useMutation({
    mutationFn: () => request<{ status: string }>('/api/test-delay', { method: 'POST' }),
    onSuccess: () => {
      setPrevious({ links: sampledAt, peers: peerSample })
      cooldown(30)
    },
    onError: (error) => {
      setPrevious(null)
      if (error instanceof ApiError && error.status === 429) cooldown(error.retryAfter || 30)
    },
  })
  // The peer table and the connectivity snapshot can arrive on different ticks.
  const waiting =
    previous != null &&
    seconds > 0 &&
    (sampledAt === previous.links || (data.tailnet.state === 'ok' && peerSample === previous.peers))
  // A manual probe still needs to return its result when auto-refresh is paused.
  useEffect(() => {
    if (!waiting) return
    const timer = window.setInterval(() => {
      void cache.refetchQueries({ queryKey: ['dashboard'], type: 'active' }, { cancelRefetch: false })
    }, 2000)
    return () => window.clearInterval(timer)
  }, [cache, waiting])
  const busy = probe.isPending || waiting
  const failed = probe.isError && !(probe.error instanceof ApiError && probe.error.status === 429)
  const status = failed
    ? '重测失败'
    : busy
      ? '正在探测'
      : sampledAt
        ? `最近探测 ${time(sampledAt)}`
        : '等待探测'
  const label = seconds > 0 ? `${seconds} 秒后重测` : '重测延迟'
  return (
    <div className="ml-auto flex shrink-0 items-center gap-3">
      <span
        role="status"
        className={failed ? 'text-xs text-destructive' : 'text-xs text-muted-foreground max-sm:sr-only'}
      >
        {status}
      </span>
      <Button
        variant="outline"
        size="sm"
        disabled={probe.isPending || seconds > 0}
        title={status}
        aria-label={label}
        className="max-[400px]:size-8 max-[400px]:p-0"
        onClick={() => probe.mutate()}
      >
        <RefreshCw aria-hidden className={busy ? 'motion-safe:animate-spin' : ''} />
        <span className="max-[400px]:sr-only">{label}</span>
      </Button>
    </div>
  )
}

function ProbeCards({ data }: { data: Dashboard }) {
  return (
    <section aria-label="链路状态" className="grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-4">
      {probes.map(({ key, label, hint, icon: Icon }) => {
        const p = data.connectivity[key]
        const description = key === 'rd16_gateway' ? data.rd16.name || data.network.gateway || hint : hint
        return (
          <Card key={key} className="@container">
            <div
              data-slot="probe"
              title={description}
              className="flex flex-col gap-2 p-3 @max-[10rem]:px-2.5 @min-[14.75rem]:flex-row @min-[14.75rem]:items-center @min-[14.75rem]:justify-between @min-[14.75rem]:py-4 @min-[16rem]:px-4"
            >
              <h2 className="flex shrink-0 items-center gap-2 text-sm font-medium">
                <Icon aria-hidden size={16} className="text-muted-foreground" />
                {label}
              </h2>
              <div className="flex items-center justify-between gap-1.5 text-xs tabular-nums @max-[10rem]:gap-1 @max-[10rem]:text-[11px] @min-[16rem]:gap-2">
                <Badge
                  className="px-1.5 @max-[10rem]:px-1 @max-[10rem]:text-[11px]"
                  variant={p?.ok == null ? 'secondary' : p.ok ? 'success' : 'destructive'}
                >
                  {p?.disabled ? '已关闭' : p?.ok == null ? '待探测' : p.ok ? '可达' : '不可达'}
                </Badge>
                {p?.latency_ms != null && (
                  <span className="whitespace-nowrap text-right font-medium">{latency(p.latency_ms)}</span>
                )}
              </div>
            </div>
          </Card>
        )
      })}
    </section>
  )
}

export default function Links() {
  const dashboard = useDashboard()
  const data = dashboard.data
  if (!data) return <LoadState failed={dashboard.isError} />
  return (
    <div className="space-y-4 sm:space-y-5">
      <ProbeCards data={data} />
      <PeerTable data={data.tailnet} />
      <Host host={data.host} />
    </div>
  )
}
