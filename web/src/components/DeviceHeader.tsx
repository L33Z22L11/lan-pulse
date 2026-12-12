import { Check, CircleAlert, LoaderCircle, Pencil, WandSparkles } from 'lucide-react'
import { Popover } from 'radix-ui'
import { useLayoutEffect, useRef } from 'react'
import { DeviceIcon, iconOptions } from '../icons'
import { DeviceName } from './DeviceIdentity'
import Events from './Events'
import {
  Badge,
  Button,
  cn,
  Input,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from './ui'
import type { EditableText, useDeviceEdits } from './useDeviceEdits'

type EditSession = ReturnType<typeof useDeviceEdits>

function IconPicker({ editor }: { editor: EditSession }) {
  const { draft, save } = editor
  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <button
          type="button"
          aria-label="更换图标"
          title="更换图标"
          data-slot="device-icon"
          data-online={draft.online}
          className={cn(
            'mt-0.5 grid size-9 shrink-0 place-items-center rounded-lg border hover:border-primary focus-visible:outline-ring',
            draft.online ? 'border-primary/15 bg-accent text-primary' : 'bg-muted text-muted-foreground',
          )}
        >
          <DeviceIcon name={draft.icon} size={19} />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="start"
          sideOffset={6}
          collisionPadding={12}
          aria-label="选择设备图标"
          className="z-[60] w-[min(19rem,calc(100vw-2rem))] rounded-xl border bg-popover p-2 shadow-lg"
        >
          <Popover.Close asChild>
            <button
              type="button"
              aria-pressed={Boolean(draft.auto_icon)}
              className="mb-1 flex h-8 w-full items-center gap-2 rounded-md px-2 text-xs hover:bg-muted aria-pressed:bg-accent aria-pressed:text-primary"
              onClick={() => {
                if (!draft.auto_icon) void save({ icon: 'auto' })
              }}
            >
              <WandSparkles className="size-4" /> 自动识别
              {draft.auto_icon && <Check className="ml-auto size-3.5" />}
            </button>
          </Popover.Close>
          <div className="grid grid-cols-6 gap-1">
            {iconOptions.map(({ value, label }) => (
              <Tooltip key={value}>
                <TooltipTrigger asChild>
                  <Popover.Close asChild>
                    <button
                      type="button"
                      aria-label={label}
                      aria-pressed={!draft.auto_icon && draft.icon === value}
                      className="grid aspect-square place-items-center rounded-md text-muted-foreground hover:bg-muted focus-visible:outline-ring aria-pressed:bg-accent aria-pressed:text-primary"
                      onClick={() => {
                        if (draft.auto_icon || draft.icon !== value) void save({ icon: value })
                      }}
                    >
                      <DeviceIcon name={value} size={18} />
                    </button>
                  </Popover.Close>
                </TooltipTrigger>
                <TooltipContent>{label}</TooltipContent>
              </Tooltip>
            ))}
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

function InlineField({ editor, name }: { editor: EditSession; name: EditableText }) {
  const isName = name === 'custom_name'
  const label = isName ? '备注名' : '备注'
  const input = useRef<HTMLInputElement>(null)
  useLayoutEffect(() => {
    input.current?.focus({ preventScroll: true })
    input.current?.select()
  }, [])
  return (
    <form
      className="flex min-w-0 flex-1 items-center gap-1"
      onSubmit={(event) => {
        event.preventDefault()
        editor.finish()
      }}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) editor.finish()
      }}
    >
      <Input
        id={isName ? 'custom-name' : 'device-note'}
        ref={input}
        aria-label={label}
        className="h-8 px-2 text-sm font-normal max-sm:text-base"
        defaultValue={editor.field.current?.initial}
        placeholder={isName ? '留空自动命名' : '添加备注'}
        maxLength={isName ? 64 : 256}
        onChange={(event) => {
          if (editor.field.current) editor.field.current.value = event.target.value
        }}
      />
      <Button type="submit" variant="ghost" size="icon-sm" aria-label={isName ? '保存名称' : '保存备注'}>
        <Check className="size-4 text-primary" />
      </Button>
    </form>
  )
}

export function DeviceHeader({ editor, discard }: { editor: EditSession; discard: () => void }) {
  const { draft, editing, begin, saving, saved, error, save } = editor
  const raw = !draft.custom_name && (draft.name === draft.ip || draft.name === draft.mac)
  const title = draft.custom_name || (raw ? '设备详情' : draft.name)
  return (
    <SheetHeader className="shrink-0 gap-2 border-b bg-card px-5 py-3 max-[360px]:px-3">
      <SheetTitle className="sr-only" tabIndex={-1}>
        {title}
      </SheetTitle>
      <SheetDescription className="sr-only">点击图标、名称或备注编辑。回车保存，Esc 取消。</SheetDescription>
      <div className="flex min-w-0 items-start gap-2.5 pr-[4.5rem] max-[360px]:gap-2">
        <IconPicker editor={editor} />
        <div className="min-w-0 flex-1">
          <div className="flex min-h-5 items-center gap-2">
            {editing === 'custom_name' ? (
              <InlineField editor={editor} name="custom_name" />
            ) : (
              <>
                <button
                  type="button"
                  aria-label="编辑设备名称"
                  title="编辑设备名称"
                  onClick={() => begin('custom_name', raw ? '' : title)}
                  className="min-w-0 rounded-sm text-left hover:bg-muted focus-visible:outline-ring [&:hover_span]:text-primary"
                >
                  <DeviceName device={{ ...draft, name: title }} />
                </button>
                <Badge
                  className="shrink-0 px-1.5 py-0 text-[11px]"
                  variant={draft.online ? 'success' : 'outline'}
                >
                  {draft.online ? '在线' : '离线'}
                </Badge>
              </>
            )}
          </div>
          {editing === 'note' ? (
            <InlineField editor={editor} name="note" />
          ) : (
            <button
              type="button"
              aria-label="编辑备注"
              title={draft.note || '添加备注'}
              onClick={() => begin('note', draft.note)}
              className="group/note mt-0.5 flex max-w-full items-center gap-1 rounded-sm text-left text-xs leading-5 text-muted-foreground hover:text-primary focus-visible:outline-ring"
            >
              <span className="line-clamp-2 wrap-anywhere">{draft.note || '添加备注'}</span>
              <Pencil
                aria-hidden
                className="size-3 shrink-0 opacity-0 group-hover/note:opacity-100 group-focus-visible/note:opacity-100"
              />
            </button>
          )}
        </div>
      </div>
      <div className="absolute top-3 right-12 flex items-center gap-0.5">
        <span role="status" className="text-xs text-muted-foreground">
          {saving ? (
            <>
              <LoaderCircle aria-hidden className="size-3 animate-spin" />
              <span className="sr-only">保存中</span>
            </>
          ) : saved ? (
            <span className="sr-only">已同步</span>
          ) : null}
        </span>
        <Events device={draft.device_id} />
      </div>
      {error && (
        <div role="alert" className="flex items-center gap-2 text-xs text-destructive">
          <CircleAlert className="size-4" />
          {error}
          <Button size="sm" variant="ghost" className="ml-auto" onClick={() => void save()}>
            重试
          </Button>
          <Button size="sm" variant="ghost" onClick={discard}>
            放弃
          </Button>
        </div>
      )}
    </SheetHeader>
  )
}
