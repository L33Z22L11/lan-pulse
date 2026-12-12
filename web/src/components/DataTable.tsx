import {
  type Cell,
  type ColumnDef,
  flexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getSortedRowModel,
  type SortingState,
  useReactTable,
} from '@tanstack/react-table'
import { ArrowDown, ArrowUp, ArrowUpDown, Search, SearchX } from 'lucide-react'
import { type KeyboardEvent, type MouseEvent, type ReactNode, useLayoutEffect, useRef, useState } from 'react'
import ColumnResize from './ColumnResize'
import { ColumnSettings, useTableLayout } from './ColumnSettings'
import { columnWidths, minColumnWidth } from './column-widths'
import {
  Button,
  cn,
  focusRing,
  Input,
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from './ui'

export type DataTableProps<T> = {
  narrowColumns?: Record<string, number>
  toolbar?: ReactNode
  pageSize?: number
  layoutKey: string
  defaultHidden?: string[]
  data: T[]
  columns: ColumnDef<T>[]
  search?: string
  onSearchChange?: (value: string) => void
  searchPlaceholder?: string
  searchable?: boolean
  initialSorting?: SortingState
  onRowClick?: (item: T) => void
  getRowLabel?: (item: T) => string
  getRowId?: (item: T) => string
  emptyMessage?: string
  caption?: string
  className?: string
}

function SecondaryCell<T>({ cell }: { cell: Cell<T, unknown> }) {
  const { column } = cell
  const label = String(column.columnDef.header)
  const direction = column.getIsSorted()
  return (
    <div data-field={column.id} className="flex min-w-0 max-w-full items-baseline gap-1.5">
      {column.getCanSort() ? (
        <button
          type="button"
          onClick={column.getToggleSortingHandler()}
          aria-label={`按${label}排序`}
          className={cn('shrink-0 rounded-sm text-muted-foreground hover:text-primary', focusRing)}
        >
          {label}
          {direction ? (direction === 'asc' ? ' ↑' : ' ↓') : ''}
        </button>
      ) : (
        <span className="shrink-0 text-muted-foreground">{label}</span>
      )}
      <div className="min-w-0 wrap-anywhere">{flexRender(column.columnDef.cell, cell.getContext())}</div>
    </div>
  )
}

function isInteractiveChild(event: KeyboardEvent | MouseEvent) {
  return (
    event.target !== event.currentTarget &&
    event.target instanceof Element &&
    Boolean(event.target.closest('button,a,input,select,textarea,[role="button"]'))
  )
}

export function TableToolbar({ children }: { children: ReactNode }) {
  return (
    <fieldset
      aria-label="表格工具"
      className="flex min-w-0 flex-wrap items-center gap-2 py-3 max-[375px]:gap-x-1 [&_[data-slot=button]]:h-9 max-[375px]:[&_[data-slot=button]]:w-8"
    >
      {children}
    </fieldset>
  )
}

export function DataTable<T>({
  narrowColumns,
  toolbar,
  layoutKey,
  pageSize,
  defaultHidden = [],
  data,
  columns,
  search,
  onSearchChange,
  searchPlaceholder = '搜索',
  searchable = false,
  initialSorting = [],
  onRowClick,
  getRowLabel,
  getRowId,
  emptyMessage = '没有符合条件的记录',
  caption,
  className,
}: DataTableProps<T>) {
  const [sorting, setSorting] = useState<SortingState>(initialSorting)
  const [limit, setLimit] = useState(pageSize ?? Infinity)
  const [localSearch, setLocalSearch] = useState('')
  const globalFilter = search ?? localSearch
  const { layout, save } = useTableLayout(layoutKey, defaultHidden)
  const table = useReactTable({
    data,
    columns,
    defaultColumn: { size: 112, minSize: minColumnWidth },
    getRowId,
    state: {
      sorting,
      globalFilter,
      columnVisibility: Object.fromEntries(layout.hidden.map((k) => [k, false])),
      columnOrder: layout.order,
    },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getSortedRowModel: getSortedRowModel(),
    globalFilterFn: 'includesString',
    getColumnCanGlobalFilter: (column) => Boolean(column.accessorFn),
  })
  const container = useRef<HTMLDivElement>(null)
  const [available, setAvailable] = useState(0)
  const [draft, setDraft] = useState<{ id: string; width: number } | null>(null)
  useLayoutEffect(() => {
    const element = container.current?.querySelector<HTMLElement>('[data-slot=table-container]')
    if (!element) return
    const measure = () => setAvailable(element.clientWidth)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  const visible = table.getVisibleLeafColumns()
  const minimum = Object.fromEntries(visible.map((c) => [c.id, c.columnDef.minSize ?? minColumnWidth]))
  const required = Object.values(minimum).reduce((a, b) => a + b, 0)
  const narrow =
    narrowColumns &&
    available > 0 &&
    available < required &&
    visible.some((c) => Object.hasOwn(narrowColumns, c.id))
  const minima = narrow ? narrowColumns : minimum
  const columnsShown = visible.filter((c) => Object.hasOwn(minima, c.id))
  const storageId = (id: string) => (narrow ? `narrow:${id}` : id)
  const locked = Object.fromEntries(
    columnsShown.map(({ id }) => [id, draft?.id === id ? draft.width : layout.widths[storageId(id)]]),
  )
  const widths = columnWidths(columnsShown, locked, available, minima)
  const rowStyle = narrow
    ? { gridTemplateColumns: columnsShown.map(({ id }) => `${widths[id]}px`).join(' ') }
    : undefined
  function commit(id: string, value: number | null) {
    const next = { ...layout.widths }
    if (value === null) delete next[storageId(id)]
    else next[storageId(id)] = value
    save({ ...layout, widths: next })
  }
  const rows = table.getRowModel().rows
  return (
    <div ref={container} className={cn('min-w-0', className)}>
      <TableToolbar>
        {searchable && (
          <div className="relative min-w-32 basis-full sm:max-w-60 sm:flex-1">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
            />
            <Input
              aria-label={searchPlaceholder}
              type="search"
              className="pl-9"
              placeholder={searchPlaceholder}
              value={globalFilter}
              onChange={(event) => {
                setLocalSearch(event.target.value)
                onSearchChange?.(event.target.value)
              }}
            />
          </div>
        )}
        {toolbar}
        <div className="ml-auto">
          <ColumnSettings table={table} layout={layout} save={save} />
        </div>
      </TableToolbar>
      <Table
        style={{ width: `var(--fit-width, ${Object.values(widths).reduce((a, b) => a + b, 0)}px)` }}
        className={cn('table-fixed', layout.compact && 'compact-table', narrow && 'stacked-table')}
      >
        {caption && <TableCaption>{caption}</TableCaption>}
        <colgroup>
          {columnsShown.map((c) => (
            <col key={c.id} style={{ width: widths[c.id] }} />
          ))}
        </colgroup>
        <TableHeader>
          {table.getHeaderGroups().map((group) => (
            <TableRow key={group.id} style={rowStyle}>
              {group.headers.map((header) => {
                if (!Object.hasOwn(widths, header.column.id)) return null
                const direction = header.column.getIsSorted()
                const sortable = header.column.getCanSort()
                const SortIcon =
                  direction === 'asc' ? ArrowUp : direction === 'desc' ? ArrowDown : ArrowUpDown
                const content = flexRender(header.column.columnDef.header, header.getContext())
                return (
                  <TableHead
                    key={header.id}
                    className="relative"
                    colSpan={header.colSpan}
                    aria-sort={direction ? (direction === 'asc' ? 'ascending' : 'descending') : undefined}
                  >
                    {header.isPlaceholder ? null : sortable ? (
                      <button
                        type="button"
                        className={cn(
                          'inline-flex min-h-8 cursor-pointer items-center gap-1 rounded-sm hover:text-foreground',
                          direction && 'text-foreground',
                          focusRing,
                        )}
                        onClick={header.column.getToggleSortingHandler()}
                      >
                        {content}
                        <SortIcon aria-hidden="true" className={cn('size-3', !direction && 'opacity-55')} />
                      </button>
                    ) : (
                      content
                    )}
                    <ColumnResize
                      label={String(header.column.columnDef.header)}
                      minWidth={minima[header.column.id]}
                      width={Math.round(widths[header.column.id])}
                      preview={(width) => setDraft(width === null ? null : { id: header.column.id, width })}
                      commit={(width) => commit(header.column.id, width)}
                    />
                  </TableHead>
                )
              })}
            </TableRow>
          ))}
        </TableHeader>
        <TableBody>
          {rows.slice(0, limit).map((row) => (
            <TableRow
              key={row.id}
              style={rowStyle}
              className={cn(
                onRowClick &&
                  'cursor-pointer focus-visible:bg-muted/50 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring',
              )}
              tabIndex={onRowClick ? 0 : undefined}
              aria-label={getRowLabel?.(row.original)}
              onClick={
                onRowClick &&
                ((event) => {
                  if (!isInteractiveChild(event)) onRowClick(row.original)
                })
              }
              onKeyDown={
                onRowClick &&
                ((event) => {
                  if (!isInteractiveChild(event) && (event.key === 'Enter' || event.key === ' ')) {
                    event.preventDefault()
                    onRowClick(row.original)
                  }
                })
              }
            >
              {row
                .getVisibleCells()
                .filter((c) => Object.hasOwn(widths, c.column.id))
                .map((cell) => (
                  <TableCell key={cell.id} data-col={cell.column.id}>
                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                  </TableCell>
                ))}
              {narrow && visible.length > columnsShown.length && (
                <TableCell
                  data-secondary=""
                  colSpan={columnsShown.length}
                  className="col-span-full whitespace-normal"
                >
                  <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1.5 text-xs">
                    {row
                      .getVisibleCells()
                      .filter((c) => !Object.hasOwn(widths, c.column.id))
                      .map((cell) => (
                        <SecondaryCell key={cell.id} cell={cell} />
                      ))}
                  </div>
                </TableCell>
              )}
            </TableRow>
          ))}
          {rows.length === 0 && (
            <TableRow>
              <TableCell colSpan={columnsShown.length} className="col-span-full h-28 text-center">
                <span
                  role="status"
                  className="inline-flex items-center gap-2 whitespace-normal text-sm text-muted-foreground"
                >
                  <SearchX aria-hidden="true" className="size-4" />
                  {emptyMessage}
                </span>
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
      {rows.length > limit && pageSize && (
        <Button size="sm" variant="outline" className="mt-2" onClick={() => setLimit((n) => n + pageSize)}>
          显示更多（共 {rows.length} 项）
        </Button>
      )}
    </div>
  )
}
