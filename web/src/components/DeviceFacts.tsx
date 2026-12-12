import { ChevronDown } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import type { Device, ServicePort } from '../api'
import { seen } from '../device-format'
import { CopyValue } from './CopyValue'

const sourceLabels: Record<string, string> = {
  Bonjour: 'Bonjour 名称',
  '.local': 'mDNS 主机名',
  路由器: '网关客户端名',
  DHCP: 'DHCP 主机名',
  本机: '本机主机名',
  Tailscale: 'Tailscale 节点名',
  NetBIOS: 'NetBIOS 名称',
  UPnP: 'UPnP 友好名',
  PTR: 'DNS 反向解析',
  连接: '流量关联名',
  'DNS-SD': '服务实例名',
}
const addressLabels: Record<string, string> = {
  IPv4: 'IPv4 地址',
  GUA: 'IPv6 全球单播',
  ULA: 'IPv6 唯一本地',
  链路本地: 'IPv6 链路本地',
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2 border-t pt-4 first:border-0 first:pt-0">
      <h3 className="text-sm font-semibold">{title}</h3>
      <dl
        data-slot="device-facts"
        className="grid grid-cols-[6.25rem_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-[13px] leading-5 max-[375px]:grid-cols-[5.5rem_minmax(0,1fr)] max-[375px]:gap-x-2"
      >
        {children}
      </dl>
    </section>
  )
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="wrap-anywhere text-xs leading-5 text-muted-foreground">{label}</dt>
      <dd className="min-w-0 wrap-anywhere">{children}</dd>
    </>
  )
}

type Address = Device['addresses'][number]
function addresses(device: Device) {
  const list = [...device.addresses]
  const ip = device.ip
  if (ip && !list.some((a) => a.ip === ip)) list.push({ ip, kind: ip.includes(':') ? 'IPv6' : 'IPv4' })
  const order = Object.keys(addressLabels)
  const rank = (a: Address) => (a.ip === ip ? -1 : order.indexOf(a.kind))
  return list.sort((a, b) => rank(a) - rank(b))
}

function NetworkAddresses({ device }: { device: Device }) {
  const [expanded, setExpanded] = useState(false)
  const all = addresses(device)
  const short =
    all.length <= 5
      ? all
      : all.filter((a, i) => a.kind === 'IPv4' || all.findIndex((b) => b.kind === a.kind) === i)
  return (
    <Group title="网络地址">
      {(expanded ? all : short).map((a) => {
        const value = a.iface ? `${a.ip}%${a.iface}` : a.ip
        return (
          <Fact key={value} label={addressLabels[a.kind] ?? a.kind}>
            <CopyValue value={value} mono />
          </Fact>
        )
      })}
      {all.length > short.length && (
        <div className="col-span-2">
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded(!expanded)}
            className="inline-flex items-center gap-1 rounded-sm text-xs font-medium text-primary hover:underline focus-visible:outline-ring"
          >
            {expanded ? '收起更多地址' : `展开其余 ${all.length - short.length} 个 IPv6 地址`}
            <ChevronDown aria-hidden className={expanded ? 'size-3.5 rotate-180' : 'size-3.5'} />
          </button>
        </div>
      )}
      {device.mac && (
        <Fact label="MAC 地址">
          <CopyValue value={device.mac} mono />
        </Fact>
      )}
      {device.access && device.access !== '其他' && <Fact label="接入接口">{device.access}</Fact>}
      {device.subnet && device.subnet !== device.access && device.subnet !== '其他' && (
        <Fact label="所属子网">
          <span className="font-mono text-xs">{device.subnet}</span>
        </Fact>
      )}
    </Group>
  )
}

function DeviceNames({ device }: { device: Device }) {
  const names = device.names
  const sources = new Set([...Object.keys(sourceLabels), ...Object.keys(names)])
  const labels = [...sources].flatMap((source) => {
    if (source === '型号' || source === 'OUI') return []
    return (names[source] ?? [])
      .filter((value) => source !== 'Bonjour' || !names['DNS-SD']?.includes(value))
      .map((value) => ({ source, value }))
  })
  if (!labels.length) return null
  return (
    <Group title="名称来源">
      {labels.map(({ source, value }) => (
        <Fact key={`${source}:${value}`} label={sourceLabels[source] ?? source}>
          <CopyValue value={value} />
        </Fact>
      ))}
    </Group>
  )
}

function Service({ ports }: { ports: ServicePort[] }) {
  if (ports.length === 0) return <span className="text-xs text-muted-foreground">暂无端口记录</span>
  return (
    <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
      {ports.map((p) => (
        <span
          className="whitespace-nowrap font-mono text-xs leading-5"
          key={[p.protocol, p.port, p.origin].join('/')}
          title={`最近通告 ${seen(p.seen_at)}`}
        >
          {p.protocol.toUpperCase()} {p.port}
          {p.origin === 'ssdp' && <span className="ml-1.5 font-sans text-muted-foreground">设备描述</span>}
        </span>
      ))}
    </div>
  )
}

function Services({ device }: { device: Device }) {
  const ports = device.service_ports ?? []
  if (!device.services.length) return null
  return (
    <Group title="发现的服务">
      {device.services.map((service) => (
        <Fact label={service} key={service}>
          <Service ports={ports.filter((p) => p.service === service)} />
        </Fact>
      ))}
    </Group>
  )
}

function Identification({ device }: { device: Device }) {
  const brand = device.brand ?? device.mobile_brand
  const vendor = device.vendor
  const privateAddress = device.mac && (Number.parseInt(device.mac.slice(0, 2), 16) & 2) !== 0
  return (
    <Group title="设备识别">
      {device.platform && <Fact label="操作系统">{device.platform}</Fact>}
      {brand && brand !== vendor && (
        <Fact label={device.brand_source === 'oui' ? '网卡厂商' : '设备品牌'}>{brand}</Fact>
      )}
      {device.product_name && (
        <Fact label="产品型号">
          <CopyValue value={device.product_name} />
        </Fact>
      )}
      {device.names.型号
        ?.filter((v) => v !== device.product_name)
        .map((v) => (
          <Fact key={v} label={device.product_name ? '机型标识' : '硬件型号'}>
            <CopyValue value={v} />
          </Fact>
        ))}
      {vendor && <Fact label="OUI 登记厂商">{vendor}</Fact>}
      {!vendor && device.mac && !brand && (
        <Fact label="OUI 登记厂商">
          <span className="text-xs text-muted-foreground">
            {privateAddress ? '本地管理地址，无法按 OUI 判定' : '厂商库中暂无记录'}
          </span>
        </Fact>
      )}
      <Fact label="首次发现">{seen(device.first_seen)}</Fact>
      <Fact label="最后在线">{seen(device.last_seen)}</Fact>
    </Group>
  )
}

export function DeviceFacts({ device }: { device: Device }) {
  return (
    <>
      <NetworkAddresses device={device} />
      <Identification device={device} />
      <DeviceNames device={device} />
      <Services device={device} />
    </>
  )
}
