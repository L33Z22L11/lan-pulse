import { useRef } from 'react'
import { fitColumn, maxColumnWidth } from './column-widths'

type Props = {
  label: string
  minWidth: number
  width: number
  preview: (width: number | null) => void
  commit: (width: number | null) => void
}

export default function ColumnResize({ label, width, minWidth, preview, commit }: Props) {
  const drag = useRef<{ id: number; x: number; width: number } | null>(null)
  const clamp = (n: number) => Math.round(Math.min(maxColumnWidth, Math.max(minWidth, n)))
  function fit(handle: HTMLElement) {
    const value = fitColumn(handle)
    if (value !== null) commit(clamp(value))
  }
  return (
    <button
      type="button"
      className="column-grip"
      aria-label={`调整${label}列宽`}
      title={`${label}列宽 ${width} px。拖动或用方向键调整，双击适应内容，Home 恢复自动列宽。`}
      aria-keyshortcuts="ArrowLeft ArrowRight Enter Home"
      onPointerDown={(e) => {
        if (drag.current || !e.isPrimary || e.button !== 0) return
        e.currentTarget.setPointerCapture(e.pointerId)
        drag.current = { id: e.pointerId, x: e.clientX, width }
      }}
      onPointerMove={(e) => {
        const start = drag.current
        if (start?.id === e.pointerId) preview(clamp(start.width + e.clientX - start.x))
      }}
      onPointerUp={(e) => {
        const start = drag.current
        if (start?.id !== e.pointerId) return
        drag.current = null
        if (Math.abs(e.clientX - start.x) > 1) commit(clamp(start.width + e.clientX - start.x))
        preview(null)
      }}
      onLostPointerCapture={() => {
        if (drag.current) {
          drag.current = null
          preview(null)
        }
      }}
      onDoubleClick={(e) => fit(e.currentTarget)}
      onClick={(e) => {
        if (e.detail === 0) fit(e.currentTarget)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Home') {
          e.preventDefault()
          commit(null)
          return
        }
        if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
        e.preventDefault()
        commit(clamp(width + (e.key === 'ArrowRight' ? 1 : -1) * (e.shiftKey ? 32 : 8)))
      }}
    />
  )
}
