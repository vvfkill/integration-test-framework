// Вариант Button из shadcn/ui (new-york), адаптированный к локальной теме.
import type { ComponentProps } from 'react'
import { Slot } from '@radix-ui/react-slot'
import { cva, type VariantProps } from 'class-variance-authority'
import { cn } from '@/lib/utils'
const buttonVariants = cva(
  'inline-flex shrink-0 items-center justify-center gap-2 rounded-lg text-sm font-medium whitespace-nowrap transition-colors disabled:opacity-50 disabled:cursor-not-allowed [&_svg]:shrink-0 [&_svg]:size-4',
  {
    variants: {
      variant: {
        default: 'bg-primary text-white hover:bg-indigo-700 shadow-xs',
        outline: 'border bg-white text-slate-700 hover:bg-slate-50 shadow-xs',
        ghost: 'text-slate-600 hover:bg-slate-100',
        destructive: 'text-red-700 border border-red-200 bg-white hover:bg-red-50',
        link: 'text-primary hover:underline',
      },
      size: { default: 'h-10 px-4', sm: 'h-9 px-3', icon: 'size-9' },
    },
    defaultVariants: { variant: 'default', size: 'default' },
  },
)
export function Button({
  className,
  variant,
  size,
  asChild = false,
  ...props
}: ComponentProps<'button'> & VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot : 'button'
  return (
    <Comp data-slot="button" className={cn(buttonVariants({ variant, size, className }))} {...props} />
  )
}
