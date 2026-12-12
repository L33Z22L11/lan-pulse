import { Tabs as Primitive } from 'radix-ui'
import type { ComponentProps } from 'react'
import { cn, focusRing } from './utils'

export const Tabs = Primitive.Root

export function TabsList({ className, ...props }: ComponentProps<typeof Primitive.List>) {
  return (
    <Primitive.List
      data-slot="tabs-list"
      className={cn(
        'segment-list flex w-fit flex-wrap max-[360px]:[&:has(:nth-child(5))>button]:text-[11px]',
        className,
      )}
      {...props}
    />
  )
}
export function TabsTrigger({ className, ...props }: ComponentProps<typeof Primitive.Trigger>) {
  return (
    <Primitive.Trigger
      data-slot="tabs-trigger"
      className={cn('segment-option flex-auto px-2 max-[375px]:px-[3px] sm:px-2.5', focusRing, className)}
      {...props}
    />
  )
}
export function TabsContent({ className, ...props }: ComponentProps<typeof Primitive.Content>) {
  return (
    <Primitive.Content
      data-slot="tabs-content"
      className={cn('min-w-0 outline-none', className)}
      {...props}
    />
  )
}
