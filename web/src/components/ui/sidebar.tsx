import type { ComponentProps, ReactNode } from 'react'
import { Sheet, SheetContent, SheetDescription, SheetTitle } from './sheet'
import { cn } from './utils'

export function Sidebar({
  collapsed = false,
  className,
  ...props
}: ComponentProps<'aside'> & { collapsed?: boolean }) {
  return (
    <aside
      data-slot="sidebar"
      data-collapsed={collapsed}
      aria-label="侧栏"
      className={cn(
        'fixed inset-y-0 left-0 z-30 hidden flex-col border-r border-border bg-card text-card-foreground transition-[width] duration-150 lg:flex motion-reduce:transition-none',
        collapsed ? 'w-16' : 'w-56',
        className,
      )}
      {...props}
    />
  )
}
export function MobileSidebar({
  open,
  onOpenChange,
  children,
  className,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  children: ReactNode
  className?: string
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="left" className={cn('w-[min(19rem,85vw)] gap-0 p-0 sm:p-0', className)}>
        <SheetTitle className="sr-only">导航菜单</SheetTitle>
        <SheetDescription className="sr-only">选择要查看的控制台页面</SheetDescription>
        {children}
      </SheetContent>
    </Sheet>
  )
}
