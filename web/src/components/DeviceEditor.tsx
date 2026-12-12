import type { Device } from '../api'
import { bytes } from '../device-format'
import { DeviceTrend } from '../views/Traffic'
import { DeviceFacts } from './DeviceFacts'
import { DeviceHeader } from './DeviceHeader'
import { Sheet, SheetContent } from './ui'
import { useDeviceEdits } from './useDeviceEdits'

export default function DeviceEditor({ device, onClose }: { device: Device; onClose: () => void }) {
  const editor = useDeviceEdits(device, onClose)
  const summary = [
    ['今日', device.today_traffic],
    ['近 7 天', device.week_traffic],
    ['近 30 天', device.month_traffic],
  ] as const
  return (
    <Sheet
      open
      onOpenChange={(open) => {
        if (!open) void editor.close()
      }}
    >
      <SheetContent
        className="gap-0 p-0 sm:p-0"
        onEscapeKeyDown={(e) => {
          if (editor.editing) {
            e.preventDefault()
            editor.finish(true)
          }
        }}
        onOpenAutoFocus={(e) => {
          e.preventDefault()
          const el = (e.currentTarget as HTMLElement | null)?.querySelector<HTMLElement>(
            '[data-slot="sheet-title"]',
          )
          el?.focus()
        }}
      >
        <DeviceHeader editor={editor} discard={onClose} />
        <div
          className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4 max-[360px]:px-3"
          data-slot="device-scroll"
        >
          <DeviceFacts device={device} />
          <section className="border-t pt-4">
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-1.5 gap-y-1">
              <h3 className="text-sm font-semibold">累计流量</h3>
              <span
                className="flex gap-2 text-xs text-muted-foreground max-[360px]:text-[11px]"
                data-slot="live-rates"
                title="实时速率"
              >
                <span>↓ {bytes(device.down, true)}</span>
                <span>↑ {bytes(device.up, true)}</span>
              </span>
            </div>
            <div className="grid grid-cols-3 divide-x rounded-lg border bg-card py-3">
              {summary.map(([label, n]) => (
                <div key={label} className="min-w-0 px-3 max-[400px]:px-1.5">
                  <p className="text-xs text-muted-foreground">{label}</p>
                  <p className="mt-1 text-sm font-semibold max-[400px]:text-xs">{bytes(n.total_bytes)}</p>
                  <small className="block text-muted-foreground max-[400px]:text-[11px]">
                    ↓ {bytes(n.download_bytes)}
                    <br />↑ {bytes(n.upload_bytes)}
                  </small>
                </div>
              ))}
            </div>
          </section>
          <section>
            <div className="h-44">
              <DeviceTrend
                period={{ preset: '7d' }}
                id={device.device_id}
                heading={<h3 className="text-sm font-semibold">近 7 天流量趋势</h3>}
              />
            </div>
          </section>
        </div>
      </SheetContent>
    </Sheet>
  )
}
