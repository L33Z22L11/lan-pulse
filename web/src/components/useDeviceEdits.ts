import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { ApiError, type Device, request } from '../api'
import { publishDeviceChange } from '../device-sync'

type Changes = Partial<Pick<Device, 'custom_name' | 'icon' | 'note'>>
export type EditableText = 'custom_name' | 'note'

export function useDeviceEdits(device: Device, onClose: () => void) {
  const client = useQueryClient()
  const [edits, setEdits] = useState<Changes>({})
  const [error, setError] = useState('')
  const [editing, setEditing] = useState<EditableText | null>(null)
  const field = useRef<{ key: EditableText; initial: string; value: string } | null>(null)
  const pending = useRef<Changes>({})
  const saving = useRef<Promise<boolean> | null>(null)
  const mutation = useMutation({
    mutationFn: (patch: Changes) =>
      request<Device>(`/api/devices/${encodeURIComponent(device.device_id)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      }),
    onMutate: () => client.cancelQueries({ queryKey: ['devices'] }),
    onSuccess: (stored) => publishDeviceChange(client, stored),
  })

  // A second edit or a close request can arrive before the first PUT completes.
  // Keep the latest value for each field and wait for all changes before closing.
  async function drain() {
    setError('')
    try {
      while (Object.keys(pending.current).length) {
        const sent = pending.current
        await mutation.mutateAsync(sent)
        const rest = Object.fromEntries(
          Object.entries(pending.current).filter(([key, value]) => sent[key as keyof Changes] !== value),
        )
        pending.current = rest
        setEdits(rest)
      }
      return true
    } catch (e) {
      setError(e instanceof ApiError && e.status === 400 ? '内容无效，未保存' : '保存失败，请重试')
      return false
    }
  }

  function save(patch?: Changes) {
    if (patch) {
      pending.current = { ...pending.current, ...patch }
      setEdits(pending.current)
    }
    if (!saving.current) {
      saving.current = drain().finally(() => {
        saving.current = null
      })
    }
    return saving.current
  }

  function begin(key: EditableText, initial: string) {
    field.current = { key, initial, value: initial }
    setEditing(key)
  }
  function finish(cancel = false) {
    const current = field.current
    field.current = null
    setEditing(null)
    if (cancel || !current || current.value.trim() === current.initial) return
    void save({ [current.key]: current.value.trim() })
  }
  async function close() {
    finish()
    if (await save()) onClose()
  }
  const dirty = Boolean(editing || Object.keys(edits).length)
  useEffect(() => {
    if (!dirty) return
    const protectDraft = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', protectDraft)
    return () => window.removeEventListener('beforeunload', protectDraft)
  }, [dirty])
  const draft = {
    ...device,
    ...edits,
    icon: edits.icon === 'auto' ? device.icon : (edits.icon ?? device.icon),
  }
  return {
    draft,
    editing,
    field,
    begin,
    finish,
    save,
    close,
    error,
    saving: mutation.isPending,
    saved: mutation.isSuccess && !dirty,
  }
}
