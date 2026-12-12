import { Progress as Primitive } from 'radix-ui'
import type { ComponentProps } from 'react'
import { cn } from './utils'

export function Progress({ className, value, ...props }: ComponentProps<typeof Primitive.Root>) {
  const percent = Math.max(0, Math.min(100, value ?? 0))
  return (
    <Primitive.Root
      data-slot="progress"
      value={percent}
      className={cn('relative h-1.5 w-full overflow-hidden rounded-full bg-muted', className)}
      {...props}
    >
      <Primitive.Indicator
        className="size-full rounded-full bg-primary transition-transform motion-reduce:transition-none"
        style={{ transform: `translateX(-${100 - percent}%)` }}
      />
    </Primitive.Root>
  )
}
