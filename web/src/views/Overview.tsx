import {
  Activity,
  ArrowDownToLine,
  CircuitBoard,
  Database,
  HardDrive,
  LayoutGrid,
  ListOrdered,
  type LucideIcon,
  MemoryStick,
  Network,
  Server,
  Ticket,
} from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { type Device, useDashboard, useDevices, useHistory } from '../api'
import { DeviceIdentity } from '../components/DeviceIdentity'
import { Card, Progress } from '../components/ui'
import { bytes } from '../device-format'
import type { Dashboard, Source } from '../metrics'
import {
  Direction,
  Empty,
  Legend,
  LiveChart,
  LoadState,
  percent,
  Sections,
  SectionTitle,
  sourceChoices,
  storagePercent,
  total,
  UnitValue,
  uptime,
} from './MonitorParts'

function Metric({
  title,
  icon: Icon,
  children,
  detail,
}: {
  title: string
  icon: LucideIcon
  children: ReactNode
  detail: ReactNode
}) {
  return (
    <Card className="flex flex-col gap-3 p-3 min-[375px]:p-4 sm:p-5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-medium text-muted-foreground">{title}</span>
        <Icon
          className="hidden size-4 shrink-0 text-muted-foreground min-[380px]:block"
          strokeWidth={1.7}
          aria-hidden
        />
      </div>
      <div className="flex min-h-7 items-baseline gap-1.5 text-[clamp(1.375rem,2.1vw,2rem)] font-semibold leading-none tracking-tight min-[375px]:min-h-8 sm:gap-2">
        {children}
      </div>
      <div className="flex min-h-4 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        {detail}
      </div>
    </Card>
  )
}

function ActiveDevices({ devices, onEdit }: { devices?: Device[]; onEdit: (device: Device) => void }) {
  const speed = (d: Device) => (d.down ?? 0) + (d.up ?? 0)
  const active = (devices ?? [])
    .filter((d) => d.online && (speed(d) > 0 || d.connections > 0))
    .sort((a, b) => speed(b) - speed(a) || b.connections - a.connections)
    .slice(0, 5)
  return (
    <Card className="flex flex-col p-4 sm:p-5">
      <SectionTitle
        title="活跃设备"
        trailing={<ListOrdered aria-hidden className="mt-0.5 size-4 text-muted-foreground" />}
      />
      <div className="mt-3 flex flex-1 flex-col divide-y">
        {active.map((d) => (
          <button
            key={d.device_id}
            type="button"
            onClick={() => onEdit(d)}
            className="flex min-h-[54px] w-full flex-1 cursor-pointer items-center gap-2 rounded-sm py-2 text-left outline-ring hover:bg-muted/50 focus-visible:outline-2"
            aria-label={`编辑设备 ${d.name || d.ip}`}
          >
            <span className="min-w-0 flex-1">
              <DeviceIdentity device={d} detail={d.ip || d.mac || undefined} />
            </span>
            <span className="shrink-0 text-right text-xs font-semibold tabular-nums">
              <span className="hidden min-[425px]:inline">{bytes(speed(d), true)}</span>
              <small className="grid gap-0.5 text-[11px] font-normal text-muted-foreground min-[425px]:mt-0.5 min-[425px]:flex min-[425px]:justify-end min-[425px]:gap-2">
                <span className="max-[425px]:font-medium max-[425px]:text-foreground">
                  ↓ {bytes(d.down, true)}
                </span>
                <span>↑ {bytes(d.up, true)}</span>
              </small>
            </span>
          </button>
        ))}
        {!active.length && <Empty>{devices ? '暂无活跃设备' : '正在读取设备…'}</Empty>}
      </div>
    </Card>
  )
}

function PlanCard({ dashboard }: { dashboard: Dashboard }) {
  const plans = dashboard.proxies.providers.filter((p) => p.subscription != null)
  return (
    <Card className="p-5">
      <SectionTitle
        title="订阅套餐"
        trailing={<Ticket size={17} className="text-muted-foreground" aria-hidden />}
      />
      {plans.length === 0 ? (
        <Empty>暂无订阅用量数据</Empty>
      ) : (
        <div className="mt-4 space-y-5">
          {plans.map((p) => {
            const info = p.subscription
            if (!info) return null
            const remaining =
              info.total_bytes && info.remaining_bytes != null
                ? (100 * info.remaining_bytes) / info.total_bytes
                : null
            return (
              <div className="min-w-0" key={p.name}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0 truncate text-sm font-medium">{p.name}</div>
                  <span className="text-xs text-muted-foreground">
                    剩余 <b className="font-medium text-foreground">{bytes(info.remaining_bytes)}</b>
                  </span>
                </div>
                {remaining != null && (
                  <Progress
                    aria-label={`${p.name} 剩余流量`}
                    value={remaining}
                    className="my-2.5 [&_[data-slot=progress-indicator]]:bg-teal-600 [&>div]:bg-teal-600"
                  />
                )}
                <div className="mt-2 flex flex-wrap justify-between gap-1.5 text-xs text-muted-foreground">
                  <span>
                    已用 {bytes(info.used_bytes)} / {bytes(info.total_bytes)}
                  </span>
                  {info.expires_at && (
                    <span>{new Intl.DateTimeFormat('zh-CN', {}).format(info.expires_at * 1000)} 到期</span>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}
    </Card>
  )
}

function HostCard({ host }: { host: Dashboard['host'] }) {
  const stats = [
    { name: 'CPU 使用率', value: host.cpu_percent, Icon: CircuitBoard },
    { name: '内存占用', value: storagePercent(host.ram), Icon: MemoryStick },
    { name: '磁盘占用', value: storagePercent(host.disk), Icon: HardDrive },
  ]
  const temperature =
    host.temperature_celsius == null ? '' : `，CPU 温度 ${host.temperature_celsius.toFixed(1)} °C`
  return (
    <Card className="flex flex-col p-5">
      <SectionTitle
        title="主机资源"
        subtitle={`已运行 ${uptime(host.uptime_seconds)}${temperature}`}
        trailing={<Server size={17} className="text-muted-foreground" aria-hidden />}
      />
      <div className="mt-5 flex flex-1 flex-col justify-between gap-4">
        {stats.map(({ name, value, Icon }) => (
          <div key={name} className="grid grid-cols-[5.5rem_minmax(0,1fr)_3.5rem] items-center gap-3">
            <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Icon size={14} aria-hidden />
              {name}
            </div>
            {value == null ? (
              <span />
            ) : (
              <Progress aria-label={name} value={value} className="[&>div]:bg-teal-600" />
            )}
            <span className="text-right text-sm font-medium">{percent(value)}</span>
          </div>
        ))}
      </div>
    </Card>
  )
}

export default function Overview({ onEdit }: { onEdit: (device: Device) => void }) {
  const dashboard = useDashboard()
  const [visible, setVisible] = useState([true, true])
  const history = useHistory(1)
  const inventory = useDevices()
  const [selection, setSource] = useState<Source>()
  const data = dashboard.data
  if (!data) return <LoadState failed={dashboard.isError} />
  const period = history.data ?? data.periods?.[1]
  const latest = data.timeline.at(-1)
  const uplink = data.network.interfaces.find((i) => i.role === 'uplink') ?? data.network.interfaces[0]
  const showWan = data.rd16.state !== 'unconfigured' || !!period?.totals.rd16_wan
  const featured = showWan ? 'rd16_wan' : data.connections_ok || !uplink ? 'mihomo' : uplink.name
  const title = showWan ? '全屋 WAN' : featured === 'mihomo' ? 'Mihomo' : featured
  const today = showWan
    ? period?.totals.rd16_wan
    : featured === 'mihomo'
      ? period?.totals.total
      : period?.totals[`iface_${featured}`]
  const rate = latest?.[featured]
  const choices = sourceChoices(data)
  const source = choices.find((s) => s.value === selection)?.value ?? featured
  const devices = inventory.data?.devices ?? []
  const online = devices.filter((d) => d.online).length
  const net = data.tailnet.summary
  const isInterface = !['rd16_wan', 'mihomo'].includes(source)
  const labels = isInterface ? ['接收', '发送'] : ['下载', '上传']
  return (
    <div className="space-y-4 sm:space-y-5">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 sm:gap-4">
        <Metric
          title={`${title} 网速`}
          icon={Activity}
          detail={
            <Direction up>
              {!showWan && featured !== 'mihomo' ? '发送' : '上传'} {bytes(rate?.up, true)}
            </Direction>
          }
        >
          <UnitValue value={bytes(rate?.down, true)} />
          <ArrowDownToLine
            size={16}
            className="hidden self-center text-teal-600 sm:block"
            aria-label="下载"
          />
        </Metric>
        <Metric
          title={showWan ? '今日全屋流量' : `今日 ${title} 流量`}
          icon={Database}
          detail={
            <>
              <span>↓ {bytes(today?.download_bytes)}</span>
              <span>↑ {bytes(today?.upload_bytes)}</span>
            </>
          }
        >
          <UnitValue value={bytes(total(today))} />
        </Metric>
        <Metric
          title="在线设备"
          icon={LayoutGrid}
          detail={
            <>
              <span className="size-1.5 rounded-full bg-teal-500" />
              {inventory.data ? `${devices.length - online} 台离线` : '等待数据'}
            </>
          }
        >
          <span>{inventory.data ? online : '—'}</span>
          <span className="text-base font-medium text-muted-foreground">
            / {inventory.data ? devices.length : '—'} 台
          </span>
        </Metric>
        <Metric
          title="远程组网"
          icon={Network}
          detail={
            net ? (
              <>
                <span>直连 {net.direct}</span>
                <span>中继 {net.relay}</span>
                <span>中位延迟 {net.latency_ms ?? '—'} ms</span>
              </>
            ) : (
              '等待对端'
            )
          }
        >
          <span>{net?.online ?? '—'}</span>
          <span className="text-base font-medium text-muted-foreground">/ {net?.total ?? '—'} 在线</span>
        </Metric>
      </div>
      <div className="grid items-stretch gap-4 xl:grid-cols-[minmax(0,1.6fr)_minmax(25rem,1fr)]">
        <Card className="flex flex-col p-4 sm:p-5">
          <div className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-1">
            <h2 className="text-base font-semibold tracking-tight">实时网速</h2>
            <span className="text-xs text-muted-foreground">最近 2 分钟 · 每 {data.poll_seconds} 秒采样</span>
          </div>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <Sections
              value={source}
              items={choices}
              label="实时网速来源"
              onChange={(v) => setSource(v as Source)}
            />
            <Legend
              visible={visible}
              toggle={(i) => setVisible((v) => v.map((on, j) => (i === j ? !on : on)))}
              down={labels[0]}
              up={labels[1]}
              rates={[bytes(latest?.[source]?.down, true), bytes(latest?.[source]?.up, true)]}
            />
          </div>
          <section
            className="mt-3 h-56 min-h-48 min-w-0 grow"
            aria-label={`${choices.find((s) => s.value === source)?.label} 上下行趋势`}
          >
            <LiveChart visible={visible} source={source} data={data} />
          </section>
        </Card>
        {inventory.isError && !inventory.data ? (
          <LoadState failed />
        ) : (
          <ActiveDevices devices={inventory.data?.devices} onEdit={onEdit} />
        )}
      </div>
      <div className="grid items-stretch gap-4 lg:grid-cols-2">
        <PlanCard dashboard={data} />
        <HostCard host={data.host} />
      </div>
    </div>
  )
}
