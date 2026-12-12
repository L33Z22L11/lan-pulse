import { Children, createContext, useContext } from 'react'
import type { Device } from '../api'
import { DeviceIcon, platformMark } from '../icons'

export const DeviceContext = createContext<{ devices: Map<string, Device>; edit: (d: Device) => void }>({
  devices: new Map(),
  edit: () => {},
})
export function useDeviceDirectory() {
  return useContext(DeviceContext)
}

export function DeviceName({ device, compact = false }: { device: Device; compact?: boolean }) {
  const mark = platformMark(device, compact)
  // Reserve room for the mark while keeping its inline position at the end of the final line.
  return (
    <span
      className={
        compact
          ? 'flex min-w-0 items-center gap-1.5 text-xs'
          : 'relative block wrap-anywhere whitespace-normal text-sm leading-5 max-[360px]:text-[13px]'
      }
      style={mark && !compact ? { paddingInlineEnd: mark.size + 6 } : undefined}
    >
      <span
        className={`font-medium text-foreground ${compact ? 'min-w-0 truncate' : ''}`}
        title={device.name}
      >
        {device.name}
      </span>
      {mark && (
        <span
          data-slot="platform"
          title={mark.label}
          className={`inline-flex h-4 items-center text-muted-foreground ${compact ? 'shrink-0' : 'absolute mt-0.5 ml-1.5'}`}
        >
          <mark.Icon role="img" aria-label={mark.label} size={mark.size} />
        </span>
      )}
    </span>
  )
}

export function DeviceIdentity({
  device,
  online = device.online,
  detail,
  children,
  compact = false,
}: {
  device: Device
  online?: boolean
  detail?: string
  children?: React.ReactNode
  compact?: boolean
}) {
  return (
    <span
      className={`flex min-w-0 items-center text-left ${compact ? 'gap-1.5' : 'gap-2.5 max-[360px]:gap-1.5'}`}
    >
      <span
        data-slot="device-icon"
        data-online={online}
        className={
          'grid shrink-0 place-items-center ' +
          (compact ? 'size-5 rounded' : 'size-8 rounded-lg border max-[360px]:size-7') +
          ' ' +
          (online ? 'border-primary/15 bg-accent text-primary' : 'bg-muted text-muted-foreground')
        }
      >
        <DeviceIcon name={device.icon} size={compact ? 13 : 17} />
      </span>
      <span className="min-w-0">
        <DeviceName device={device} compact={compact} />
        {Children.count(children) > 0 && (
          <span className="mt-1 flex flex-wrap items-center gap-1">{children}</span>
        )}
        {detail && detail !== device.name && (
          <span
            className="mt-0.5 block wrap-anywhere whitespace-normal text-xs text-muted-foreground"
            title={detail}
          >
            {detail}
          </span>
        )}
      </span>
    </span>
  )
}
export function DeviceLink({
  id,
  fallback,
  online,
  detail,
  compact = false,
}: {
  id?: string
  fallback: string
  online?: boolean
  detail?: string
  compact?: boolean
}) {
  const { devices, edit } = useDeviceDirectory()
  const d = id ? devices.get(id) : undefined
  if (!d) return <span className="break-all">{fallback}</span>
  return (
    <button
      type="button"
      aria-label={`编辑设备 ${d.name}`}
      onClick={() => edit(d)}
      className="min-w-0 max-w-full rounded-md text-left hover:bg-muted/60 focus-visible:outline-ring"
    >
      <DeviceIdentity
        device={d}
        online={online}
        compact={compact}
        detail={detail ?? d.ip ?? d.mac ?? undefined}
      />
    </button>
  )
}
