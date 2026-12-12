import type { Table } from '@tanstack/react-table'
import { ArrowDown, ArrowUp, Columns3 } from 'lucide-react'
import { Popover } from 'radix-ui'
import { useSyncExternalStore } from 'react'
import { maxColumnWidth, minColumnWidth } from './column-widths'
import { Button } from './ui'

type Layout = { hidden: string[]; order: string[]; compact: boolean; widths: Record<string, number> }
function listen(change: () => void) {
  window.addEventListener('storage', change)
  window.addEventListener('lanpulse-columns', change)
  return () => {
    window.removeEventListener('storage', change)
    window.removeEventListener('lanpulse-columns', change)
  }
}
export function useTableLayout(key: string, defaults: string[]) {
  const storageKey = `lanpulse-columns-${key}`
  const raw = useSyncExternalStore(listen, () => localStorage.getItem(storageKey))
  const initial: Layout = { hidden: defaults, order: [], compact: false, widths: {} }
  let layout = initial
  try {
    const item = JSON.parse(raw ?? 'null')
    if (
      item &&
      [item.hidden, item.order].every((a) => Array.isArray(a) && a.every((s) => typeof s === 'string'))
    )
      layout = {
        ...item,
        compact: item.compact === true,
        widths: Object.fromEntries(
          Object.entries(item.widths ?? {}).filter(
            ([key, v]) =>
              typeof v === 'number' &&
              Number.isFinite(v) &&
              v >= (key.startsWith('narrow:') ? 48 : minColumnWidth) &&
              v <= maxColumnWidth,
          ),
        ) as Record<string, number>,
      }
  } catch {
    /* Fall back to this table's defaults. */
  }
  function save(next: Layout | null) {
    if (next) localStorage.setItem(storageKey, JSON.stringify(next))
    else localStorage.removeItem(storageKey)
    window.dispatchEvent(new Event('lanpulse-columns'))
  }
  return { layout, save }
}
export function ColumnSettings<T>({
  table,
  layout,
  save,
}: {
  table: Table<T>
  layout: Layout
  save: (v: Layout | null) => void
}) {
  const columns = table.getAllLeafColumns()
  const reorder = (i: number, step: number) => {
    const order = columns.map((c) => c.id)
    order.splice(i + step, 0, ...order.splice(i, 1))
    save({ ...layout, order })
  }
  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <Button variant="outline" size="sm" aria-label="自定义列">
          <Columns3 />
          <span className="hidden sm:inline">列设置</span>
        </Button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          aria-label="自定义表格列"
          align="end"
          sideOffset={5}
          collisionPadding={10}
          className="z-50 max-h-[min(80dvh,var(--radix-popover-content-available-height))] w-60 overflow-y-auto overscroll-contain rounded-xl border bg-popover p-3 shadow-xl"
        >
          <div className="mb-2 flex items-center justify-between">
            <strong className="text-sm">显示列与顺序</strong>
            <Button size="sm" variant="ghost" onClick={() => save(null)}>
              恢复默认
            </Button>
          </div>
          <p className="mb-2 text-xs leading-5 text-muted-foreground">
            拖动表头右边缘调整列宽，双击适应内容，Home 恢复自动列宽。
          </p>
          {columns.map((c, i) => {
            const title = String(c.columnDef.header)
            return (
              <div key={c.id} className="flex items-center gap-1 py-0.5 text-xs">
                <label className="flex min-h-7 flex-1 items-center gap-2">
                  <input
                    type="checkbox"
                    checked={c.getIsVisible()}
                    disabled={!c.getCanHide()}
                    onChange={() =>
                      save({
                        ...layout,
                        hidden: c.getIsVisible()
                          ? [...layout.hidden, c.id]
                          : layout.hidden.filter((id) => id !== c.id),
                      })
                    }
                  />
                  {title}
                </label>
                <button
                  type="button"
                  aria-label={`前移${title}`}
                  disabled={!i}
                  onClick={() => reorder(i, -1)}
                  className="rounded p-1 disabled:opacity-20"
                >
                  <ArrowUp size={14} />
                </button>
                <button
                  type="button"
                  aria-label={`后移${title}`}
                  disabled={i === columns.length - 1}
                  onClick={() => reorder(i, 1)}
                  className="rounded p-1 disabled:opacity-20"
                >
                  <ArrowDown size={14} />
                </button>
              </div>
            )
          })}
          <label className="mt-2 flex items-center gap-2 border-t pt-2 text-xs">
            <input
              type="checkbox"
              checked={layout.compact}
              onChange={() => save({ ...layout, compact: !layout.compact })}
            />
            紧凑行距
          </label>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}
