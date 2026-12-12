import { Check, Copy } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { cn } from './ui'

async function writeText(value: string, trigger: HTMLButtonElement) {
  try {
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(value)
      return true
    }
  } catch {
    // A LAN origin can lack Clipboard API permission.
  }
  const field = document.createElement('textarea')
  field.value = value
  field.readOnly = true
  field.className = 'fixed top-0 left-0 size-px opacity-0'
  // Stay inside the dialog's focus trap on plain HTTP.
  const container = trigger.closest('[data-slot=sheet-content]') ?? document.body
  container.append(field)
  try {
    field.focus({ preventScroll: true })
    field.select()
    return document.execCommand('copy')
  } catch {
    return false
  } finally {
    field.remove()
    trigger.focus({ preventScroll: true })
  }
}

export function CopyValue({ value, mono = false }: { value: string; mono?: boolean }) {
  const [state, setState] = useState<'idle' | 'copied' | 'manual'>('idle')
  const text = useRef<HTMLSpanElement>(null)
  const reset = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(reset.current), [])
  async function copy(trigger: HTMLButtonElement) {
    const copied = await writeText(value, trigger)
    if (!trigger.isConnected) return
    if (!copied && text.current) window.getSelection()?.selectAllChildren(text.current)
    setState(copied ? 'copied' : 'manual')
    window.clearTimeout(reset.current)
    reset.current = window.setTimeout(() => setState('idle'), 1750)
  }
  return (
    <button
      type="button"
      data-slot="copy-value"
      aria-label={`复制 ${value}`}
      onClick={(event) => void copy(event.currentTarget)}
      className="group/copy inline-flex max-w-full items-center gap-1.5 rounded-sm text-left align-top leading-5 hover:text-primary focus-visible:outline-ring"
    >
      <span
        ref={text}
        className={cn('min-w-0 wrap-anywhere select-text', mono && 'break-all font-mono text-xs leading-5')}
      >
        {value}
      </span>
      {state === 'copied' ? (
        <Check aria-hidden className="size-3 shrink-0 text-primary" />
      ) : (
        <Copy
          aria-hidden
          className="size-3 shrink-0 text-muted-foreground opacity-0 group-hover/copy:opacity-100 group-focus-visible/copy:opacity-100 [@media(hover:none)]:opacity-60"
        />
      )}
      <span role="status" className={state === 'manual' ? 'text-xs text-muted-foreground' : 'sr-only'}>
        {state === 'copied' ? '已复制' : state === 'manual' ? '请手动复制' : ''}
      </span>
    </button>
  )
}
