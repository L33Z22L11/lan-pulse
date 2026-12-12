import { ArrowDown, ArrowUp, Cable, Globe2, type LucideIcon, Network, Router, Waypoints } from 'lucide-react'
import { type ReactNode, useId, useState } from 'react'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Tooltip as ChartTooltip,
  ResponsiveContainer,
  usePlotArea,
  XAxis,
  YAxis,
} from 'recharts'
import { Card, Tabs, TabsList, TabsTrigger } from '../components/ui'
import { bytes, time } from '../device-format'
import type { DailyVolume, Dashboard, ProbeKey, Source, Storage, Volume } from '../metrics'

export const probes: { key: ProbeKey; label: string; hint: string; icon: LucideIcon }[] = [
  { key: 'rd16_gateway', label: '本地网关', hint: '上游网关', icon: Router },
  { key: 'direct_cn', label: '直连出口', hint: 'HTTPS', icon: Globe2 },
  { key: 'proxy_global', label: '代理出口', hint: 'Mihomo HTTPS', icon: Waypoints },
  { key: 'tailnet', label: '远程组网', hint: 'Tailscale 对端', icon: Network },
]
export function sourceChoices(data: Dashboard) {
  return [
    { value: 'rd16_wan', label: '全屋 WAN' },
    { value: 'mihomo', label: 'Mihomo' },
    ...data.network.interfaces.map((i) => ({ value: i.name, label: i.name })),
  ]
}
const downColor = 'var(--chart-down)'
const upColor = 'var(--chart-up)'
const axis = { fill: 'var(--mf)', fontSize: 11 }

function axisBytes(value: number, rate = false) {
  // Keep unit labels on a single line at the edge of the plotting area.
  return bytes(value, rate).replace(' ', '\u00a0')
}
const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 1 })
export function total(volume?: Volume | null) {
  return volume ? volume.download_bytes + volume.upload_bytes : null
}
export function percent(value?: number | null) {
  return value == null ? '—' : `${number.format(value)}%`
}
export function storagePercent(storage?: Storage) {
  return storage?.total_bytes ? (100 * storage.used_bytes) / storage.total_bytes : null
}
export function latency(value?: number | null) {
  return value == null ? '—' : `${number.format(value)} ms`
}
export function uptime(seconds?: number | null) {
  if (seconds == null) return '—'
  return seconds >= 86400
    ? `${Math.floor(seconds / 86400)} 天 ${Math.floor((seconds % 86400) / 3600)} 小时`
    : seconds >= 3600
      ? `${Math.floor(seconds / 3600)} 小时`
      : `${Math.floor(seconds / 60)} 分钟`
}
export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-24 items-center justify-center gap-2 p-4 text-sm text-muted-foreground">
      <Cable size={16} aria-hidden />
      {children}
    </div>
  )
}
export function LoadState({ failed = false }: { failed?: boolean }) {
  return (
    <Card className="min-w-0 p-4" role="status">
      <Empty>{failed ? '数据暂时不可用，稍后会自动重试' : '正在读取监控数据…'}</Empty>
    </Card>
  )
}
export function Sections({
  label,
  items,
  value,
  onChange,
}: {
  label: string
  items: readonly { value: string; label: string }[]
  value: string
  onChange: (value: string) => void
}) {
  return (
    <Tabs value={value} onValueChange={onChange} className="min-w-0 max-w-full">
      <TabsList aria-label={label}>
        {items.map((item) => (
          <TabsTrigger key={item.value} value={item.value}>
            {item.label}
          </TabsTrigger>
        ))}
      </TabsList>
    </Tabs>
  )
}
export function UnitValue({ value, className = '' }: { value: string; className?: string }) {
  const [amount, unit] = value.split(' ')
  return (
    <span
      className={`inline-flex min-w-0 items-baseline gap-1.5 whitespace-nowrap tabular-nums ${className}`}
    >
      <span>{amount}</span>
      {unit && (
        <span className="text-[0.49em] font-medium tracking-normal text-muted-foreground">{unit}</span>
      )}
    </span>
  )
}
export function SectionTitle({
  title,
  subtitle,
  trailing,
}: {
  title: string
  subtitle?: string
  trailing?: ReactNode
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
      <div className="min-w-0">
        <h2 className="text-base font-semibold tracking-tight">{title}</h2>
        {subtitle && <p className="mt-1 text-xs leading-5 text-muted-foreground">{subtitle}</p>}
      </div>
      {trailing}
    </div>
  )
}
export function Direction({ up = false, children }: { up?: boolean; children: ReactNode }) {
  const Icon = up ? ArrowUp : ArrowDown
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap">
      <Icon
        aria-hidden
        size={13}
        strokeWidth={2.5}
        className={up ? 'text-blue-500' : 'text-teal-600 dark:text-teal-400'}
      />
      {children}
    </span>
  )
}
export function Legend({
  down = '下载',
  up = '上传',
  rates,
  visible,
  toggle,
}: {
  down?: string
  up?: string
  rates?: string[]
  visible: boolean[]
  toggle: (i: number) => void
}) {
  return (
    <div className="flex max-w-full flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
      {[down, up].map((name, i) => (
        <button
          type="button"
          key={name}
          aria-label={name}
          onClick={() => toggle(i)}
          aria-pressed={visible[i]}
          className={
            'inline-flex items-center gap-1.5 rounded px-1 py-1 ' +
            (visible[i] ? '' : 'opacity-60 line-through')
          }
        >
          <span className="h-2 w-2 rounded-full" style={{ backgroundColor: i ? upColor : downColor }} />
          {name}
          {rates && (
            <strong className="whitespace-nowrap font-medium tabular-nums text-foreground">{rates[i]}</strong>
          )}
        </button>
      ))}
    </div>
  )
}
function Readout({
  title,
  down,
  up,
  rate,
  names,
}: {
  title: string
  down?: number | null
  up?: number | null
  rate?: boolean
  names: string[]
}) {
  return (
    <div className="min-w-36 space-y-2 rounded-lg border bg-popover px-3 py-2.5 text-xs text-popover-foreground shadow-lg">
      <div className="font-medium">{title}</div>
      {[down, up].map((n, i) => (
        <div className="flex items-center justify-between gap-5" key={names[i]}>
          <span className="inline-flex items-center gap-1.5 text-muted-foreground">
            <i className="size-1.5 rounded-full" style={{ backgroundColor: i ? upColor : downColor }} />
            {names[i]}
          </span>
          <b className="font-medium">{bytes(n, rate)}</b>
        </div>
      ))}
      <div className="flex justify-between border-t pt-2">
        <span>{rate ? '总速率' : '总计'}</span>
        <b>{bytes(down != null && up != null ? down + up : null, rate)}</b>
      </div>
    </div>
  )
}
export function LiveChart({
  data,
  source,
  visible,
}: {
  data: Dashboard
  source: Source
  visible: boolean[]
}) {
  const id = useId()
  const points = data.timeline.map((p) => ({
    at: p.at,
    down: p[source]?.down ?? null,
    up: p[source]?.up ?? null,
  }))
  if (!points.some((p) => p.down != null || p.up != null)) return <Empty>等待此来源的速率采样</Empty>
  const networkInterface = !['rd16_wan', 'mihomo'].includes(source)
  const end = points[points.length - 1].at
  const start = end - data.window_seconds
  const single = points.length === 1
  return (
    <ResponsiveContainer width="100%" height="100%" minWidth={0} debounce={50}>
      <AreaChart data={points} margin={{ top: 10, right: 7, left: 0, bottom: 0 }}>
        <defs>
          {[downColor, upColor].map((color, i) => (
            <linearGradient key={color} id={id + i} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.24} />
              <stop offset="100%" stopColor={color} stopOpacity={0.025} />
            </linearGradient>
          ))}
        </defs>
        <CartesianGrid stroke="var(--edge)" vertical={false} strokeDasharray="3 5" />
        <XAxis
          type="number"
          dataKey="at"
          domain={[start, end]}
          ticks={Array.from({ length: 5 }, (_, i) => Math.ceil(start / 30) * 30 + i * 30).filter(
            (t) => t <= end,
          )}
          tickFormatter={time}
          tick={axis}
          axisLine={false}
          tickLine={false}
          tickMargin={9}
          interval="preserveStartEnd"
          height={31}
        />
        <YAxis
          width={78}
          tickCount={4}
          tick={axis}
          tickFormatter={(v) => axisBytes(v, true)}
          axisLine={false}
          tickLine={false}
          tickMargin={7}
        />
        <ChartTooltip
          cursor={{ stroke: 'var(--mf)', strokeDasharray: '3 3' }}
          content={({ active, payload }) => {
            const item = payload?.[0]?.payload
            return active && item ? (
              <Readout
                title={time(item.at)}
                down={item.down}
                up={item.up}
                rate
                names={networkInterface ? ['接收', '发送'] : ['下载', '上传']}
              />
            ) : null
          }}
        />
        {['down', 'up'].map((key, i) => (
          <Area
            key={key}
            hide={!visible[i]}
            type="monotone"
            dataKey={key}
            stroke={i ? upColor : downColor}
            strokeWidth={2.25}
            fill={`url(#${id}${i})`}
            dot={single ? { r: 2.5 } : false}
            activeDot={{ r: 4, stroke: 'var(--card)', strokeWidth: 2 }}
            isAnimationActive={false}
          />
        ))}
      </AreaChart>
    </ResponsiveContainer>
  )
}
function BucketTargets({ rows, select }: { rows: DailyVolume[]; select: (date: string) => void }) {
  const plot = usePlotArea()
  if (!plot || !rows.length) return null
  const width = plot.width / rows.length
  return (
    <g>
      {rows.map((row, i) => (
        // biome-ignore lint/a11y/useSemanticElements: SVG chart hit areas use native SVG geometry and support keyboard activation.
        <rect
          role="button"
          tabIndex={0}
          aria-label={`查看排行 ${row.date}`}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault()
              select(row.date)
            }
          }}
          key={row.date}
          x={plot.x + i * width}
          y={plot.y}
          width={width}
          height={plot.height}
          fill="transparent"
          onClick={() => select(row.date)}
        />
      ))}
    </g>
  )
}
export function HistoryChart({
  rows,
  heading,
  controls,
  selected,
  onSelect,
}: {
  rows: DailyVolume[]
  heading?: ReactNode
  controls?: ReactNode
  selected?: string
  onSelect?: (date: string) => void
}) {
  const [visible, setVisible] = useState([true, true])
  const points = rows.map((row) => ({
    ...row,
    down: row.recorded ? row.download_bytes : null,
    up: row.recorded ? row.upload_bytes : null,
  }))
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-x-1.5 gap-y-2">
        {heading}
        <div
          className={
            controls
              ? 'flex min-w-0 flex-wrap items-center justify-between gap-x-3 gap-y-1 max-sm:w-full'
              : 'ml-auto'
          }
        >
          <Legend
            visible={visible}
            toggle={(i) => setVisible((v) => v.map((on, j) => (i === j ? !on : on)))}
          />
          {controls}
        </div>
      </div>
      {!points.some((p) => p.recorded) ? (
        <Empty>此时段尚无流量记录</Empty>
      ) : (
        <div className="min-h-0 flex-1">
          <ResponsiveContainer width="100%" height="100%" minWidth={0} debounce={50}>
            <BarChart
              data={points}
              style={{ cursor: onSelect ? 'pointer' : undefined }}
              barGap={3}
              barCategoryGap="23%"
              margin={{ top: 8, right: 6, left: 0, bottom: 2 }}
            >
              <CartesianGrid vertical={false} stroke="var(--edge)" strokeDasharray="3 5" />
              <XAxis
                dataKey="date"
                tickFormatter={(d) => (d.includes('T') ? d.slice(11, 16) : d.slice(5).replace('-', '/'))}
                tick={axis}
                axisLine={false}
                tickLine={false}
                tickMargin={10}
                minTickGap={22}
                height={32}
              />
              <YAxis
                width={62}
                tick={axis}
                axisLine={false}
                tickLine={false}
                tickCount={4}
                tickFormatter={(v) => axisBytes(v)}
                tickMargin={8}
              />
              <ChartTooltip
                cursor={{ fill: 'var(--muted)', opacity: 0.6 }}
                filterNull={false}
                content={({ active, payload }) => {
                  const item = payload?.[0]?.payload
                  return active && item ? (
                    <Readout
                      title={item.date + (item.recorded ? '' : ' (无采样)')}
                      down={item.down}
                      up={item.up}
                      names={['下载', '上传']}
                    />
                  ) : null
                }}
              />
              {onSelect && <BucketTargets rows={rows} select={onSelect} />}
              <Bar
                onClick={onSelect ? (bar) => onSelect(points[bar.originalDataIndex].date) : undefined}
                hide={!visible[0]}
                dataKey="down"
                fill={downColor}
                radius={[3, 3, 0, 0]}
                maxBarSize={32}
                isAnimationActive={false}
              >
                {onSelect &&
                  points.map((p) => (
                    <Cell key={p.date} fillOpacity={selected && p.date !== selected ? 0.34 : 1} />
                  ))}
              </Bar>
              <Bar
                onClick={onSelect ? (bar) => onSelect(points[bar.originalDataIndex].date) : undefined}
                hide={!visible[1]}
                dataKey="up"
                fill={upColor}
                radius={[3, 3, 0, 0]}
                maxBarSize={32}
                isAnimationActive={false}
              >
                {onSelect &&
                  points.map((p) => (
                    <Cell key={p.date} fillOpacity={selected && p.date !== selected ? 0.34 : 1} />
                  ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  )
}
