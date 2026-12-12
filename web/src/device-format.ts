const volumeNumber = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 1 })
export function bytes(value: number | null | undefined, rate = false) {
  if (value == null || !Number.isFinite(value)) return '—'
  let n = Math.max(0, value)
  const base = rate ? 1000 : 1024
  const units = rate ? ['B', 'KB', 'MB', 'GB', 'TB', 'PB'] : ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB']
  let unit = 0
  while (n >= base && unit < units.length - 1) {
    n /= base
    unit++
  }
  return `${volumeNumber.format(n)} ${units[unit]}${rate ? '/s' : ''}`
}

const clock = new Intl.DateTimeFormat('zh-CN', {
  hourCycle: 'h23',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
})

export function time(epoch?: number | null) {
  return epoch ? clock.format(epoch * 1000) : '—'
}

export function subnetName(cidr: string | null) {
  return cidr || '未知网段'
}
export function seen(epoch: number | null) {
  return epoch
    ? new Date(epoch * 1000).toLocaleString('zh-CN', {
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      })
    : '尚无记录'
}

export function accessName(value: string) {
  return value || '未知接入'
}
