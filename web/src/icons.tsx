import {
  Box,
  Camera,
  Cpu,
  Gamepad2,
  Globe,
  HardDrive,
  Headphones,
  Headset,
  Laptop,
  Lightbulb,
  type LucideIcon,
  type LucideProps,
  Monitor,
  Plug,
  Printer,
  Router,
  Server,
  Shield,
  Smartphone,
  Speaker,
  Tablet,
  Tv,
  Watch,
  Wifi,
} from 'lucide-react'
import type { IconType } from 'react-icons'
import { RiAndroidFill, RiAppleFill, RiFinderFill, RiWindowsFill } from 'react-icons/ri'
import {
  SiFreebsd,
  SiGoogle,
  SiHonor,
  SiHuawei,
  SiLinux,
  SiMeizu,
  SiMotorola,
  SiOneplus,
  SiOppo,
  SiSamsung,
  SiVivo,
  SiXiaomi,
} from 'react-icons/si'
import type { Device } from './api'

export const deviceIcons = {
  laptop: Laptop,
  smartphone: Smartphone,
  tablet: Tablet,
  router: Router,
  server: Server,
  tv: Tv,
  'gamepad-2': Gamepad2,
  headset: Headset,
  speaker: Speaker,
  cpu: Cpu,
  lightbulb: Lightbulb,
  plug: Plug,
  'hard-drive': HardDrive,
  wifi: Wifi,
  printer: Printer,
  watch: Watch,
  camera: Camera,
  shield: Shield,
  globe: Globe,
  box: Box,
  monitor: Monitor,
  headphones: Headphones,
} satisfies Record<string, LucideIcon>
export type DeviceIconName = keyof typeof deviceIcons
const labels: Record<DeviceIconName, string> = {
  laptop: '笔记本',
  smartphone: '手机',
  tablet: '平板',
  router: '路由器',
  server: '服务器',
  tv: '电视',
  'gamepad-2': '游戏机',
  headset: '通话耳机',
  speaker: '音箱',
  cpu: '处理器',
  lightbulb: '灯具',
  plug: '插座',
  'hard-drive': '存储',
  wifi: '无线接入点',
  printer: '打印机',
  watch: '手表',
  camera: '摄像头',
  shield: '网关',
  globe: '互联网',
  box: '其他设备',
  monitor: '台式机',
  headphones: '耳机',
}
export const iconOptions = (Object.keys(labels) as DeviceIconName[]).map((value) => ({
  value,
  label: labels[value],
}))

export function DeviceIcon({ name, ...props }: LucideProps & { name?: string | null }) {
  const Icon = name && Object.hasOwn(deviceIcons, name) ? deviceIcons[name as DeviceIconName] : Box
  return <Icon aria-hidden="true" {...props} />
}

const platformIcons = new Map<string, IconType>(
  [
    ['macOS', RiFinderFill],
    ['Apple', RiAppleFill],
    ['iOS', RiAppleFill],
    ['iPadOS', RiAppleFill],
    ['tvOS', RiAppleFill],
    ['watchOS', RiAppleFill],
    ['Windows', RiWindowsFill],
    ['Android', RiAndroidFill],
    ['Linux', SiLinux],
    ['FreeBSD', SiFreebsd],
    ['Redmi', SiXiaomi],
    ['Xiaomi', SiXiaomi],
    ['Huawei', SiHuawei],
    ['Honor', SiHonor],
    ['OnePlus', SiOneplus],
    ['Google Pixel', SiGoogle],
    ['Google', SiGoogle],
    ['Motorola', SiMotorola],
    ['Samsung', SiSamsung],
    ['OPPO', SiOppo],
    ['vivo', SiVivo],
    ['Meizu', SiMeizu],
  ].map(([key, icon]) => [String(key).toLowerCase(), icon as IconType] as const),
)

export function platformMark(device: Device, compact: boolean) {
  const brand = device.brand ?? device.mobile_brand
  const iconFor = (key?: string | null) => platformIcons.get(key?.toLowerCase() ?? '')
  const Icon = iconFor(device.mobile_brand) ?? iconFor(device.platform) ?? iconFor(brand)
  if (!Icon) return null
  const label = [device.platform, device.brand_source === 'oui' ? `OUI 厂商 ${brand}` : brand]
    .filter(Boolean)
    .join('，')
  const wordmark =
    brand &&
    Icon === iconFor(brand) &&
    ['vivo', 'samsung', 'oppo', 'honor', 'meizu'].includes(brand.toLowerCase())
  return { Icon, label, size: wordmark ? 24 : compact ? 13 : 15 }
}
