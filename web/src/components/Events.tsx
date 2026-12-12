import { useQuery } from '@tanstack/react-query'
import type { ColumnDef } from '@tanstack/react-table'
import { History } from 'lucide-react'
import { useState } from 'react'
import { request } from '../api'
import { seen } from '../device-format'
import { useRefresh } from '../preferences'
import { DataTable } from './DataTable'
import { DeviceLink } from './DeviceIdentity'
import {
  Button,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from './ui'

const types: Record<string, string> = {
  first_seen: '首次发现',
  online: '上线',
  offline: '离线',
  ip_changed: 'IP 变更',
}
type EventRow = {
  id: number
  device_id: string
  kind: string
  name: string
  at: number
  old_ip: string | null
  new_ip: string | null
}
const columns: ColumnDef<EventRow>[] = [
  {
    accessorKey: 'name',
    header: '设备',
    size: 178,
    minSize: 126,
    cell: ({ row }) => (
      <DeviceLink compact id={row.original.device_id} fallback={row.original.name} detail="" />
    ),
  },
  {
    accessorKey: 'kind',
    header: '事件',
    size: 88,
    minSize: 80,
    cell: ({ row }) => types[row.original.kind] ?? row.original.kind,
  },
  {
    accessorKey: 'at',
    header: '时间',
    size: 120,
    cell: ({ row }) => (
      <time className="whitespace-normal text-xs text-muted-foreground">{seen(row.original.at)}</time>
    ),
  },
  {
    id: 'ip',
    header: '地址变化',
    size: 208,
    minSize: 104,
    accessorFn: (e) => [e.old_ip, e.new_ip].filter(Boolean).join(' → '),
    cell: ({ getValue }) => (
      <code className="wrap-anywhere whitespace-normal text-xs">{String(getValue() || '—')}</code>
    ),
  },
]
const scopedColumns = columns.filter((c) => !('accessorKey' in c && c.accessorKey === 'name'))
function EventTable({ device }: { device?: string }) {
  const [kind, setKind] = useState('all')
  const refresh = useRefresh()
  const params = new URLSearchParams()
  if (device) params.set('device_id', device)
  if (kind !== 'all') params.set('kind', kind)
  const query = useQuery({
    queryKey: ['events', device ?? '', kind],
    queryFn: () => request<{ events: EventRow[] }>(`/api/events?${params}`),
    refetchInterval: refresh ? refresh * 1000 : false,
  })
  return (
    <DataTable
      layoutKey={device ? 'device-events' : 'events'}
      narrowColumns={{ name: 122, kind: 76, at: 80 }}
      columns={device ? scopedColumns : columns}
      data={query.data?.events ?? []}
      getRowId={(row) => String(row.id)}
      emptyMessage={query.isError ? '读取失败' : query.isPending ? '读取中…' : '暂无动态'}
      toolbar={
        <Select value={kind} onValueChange={setKind}>
          <SelectTrigger aria-label="筛选事件" className="w-32 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部事件</SelectItem>
            {Object.entries(types).map(([k, v]) => (
              <SelectItem key={k} value={k}>
                {v}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      }
    />
  )
}
export default function Events({ device }: { device?: string }) {
  return (
    <Sheet>
      <SheetTrigger asChild>
        <Button
          variant={device ? 'ghost' : 'outline'}
          size={device ? 'icon' : 'sm'}
          aria-label="最近动态"
          title="最近动态"
        >
          <History />
          {!device && '最近动态'}
        </Button>
      </SheetTrigger>
      <SheetContent className="w-full sm:w-[min(90vw,46rem)]" aria-describedby={undefined}>
        <SheetHeader>
          <SheetTitle className="text-sm">{device ? '设备动态' : '最近动态'}</SheetTitle>
        </SheetHeader>
        <EventTable device={device} />
      </SheetContent>
    </Sheet>
  )
}
