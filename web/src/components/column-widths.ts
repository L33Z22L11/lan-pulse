import type { Column } from '@tanstack/react-table'

export const minColumnWidth = 72
export const maxColumnWidth = 960

export function columnWidths<T>(
  columns: Column<T>[],
  locked: Record<string, number>,
  available: number,
  minima: Record<string, number>,
) {
  const sizes = columns.map((c) => {
    const min = minima[c.id]
    const fixed = locked[c.id] !== undefined
    const ideal = Math.max(min, Math.round(locked[c.id] ?? c.getSize()))
    return { id: c.id, min, ideal, fixed }
  })
  const spare = available - sizes.reduce((total, c) => total + c.ideal, 0)
  const weights = sizes.map((c) => (c.fixed ? 0 : spare < 0 ? c.ideal - c.min : 1))
  const capacity = weights.reduce((sum, n) => sum + n, 0)
  const shift = Math.max(-capacity, spare)
  // Round shared boundaries, not individual widths. Even a subpixel excess
  // can trigger a scrollbar. Manual widths are never redistributed.
  let cumulative = 0
  let used = 0
  return Object.fromEntries(
    sizes.map((c, index) => {
      cumulative += weights[index]
      const edge = capacity ? Math.round((shift * cumulative) / capacity) : 0
      const width = c.ideal + edge - used
      used = edge
      return [c.id, width]
    }),
  )
}

export function fitColumn(handle: HTMLElement) {
  const table = handle.closest('table')
  const cell = handle.closest('th')
  if (!table || !cell) return null
  // Ask the browser for the intrinsic width of the current rows, including
  // sorting glyphs, badges, cell padding and the actual font in use.
  table.setAttribute('data-measuring', '')
  try {
    return Math.ceil(cell.getBoundingClientRect().width) + 2
  } finally {
    table.removeAttribute('data-measuring')
  }
}
