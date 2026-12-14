import { forwardRef } from 'react'
import { Loader2 } from 'lucide-react'

const VARIANTS = {
  primary: 'bg-accent text-white hover:bg-accent/90 dark:text-bg',
  secondary: 'border border-line bg-card text-ink hover:bg-bg-2',
  ghost: 'text-muted hover:bg-bg-2 hover:text-ink',
  danger: 'bg-crit text-white hover:bg-crit/90 dark:text-bg',
}
const SIZES = { sm: 'h-8 px-3 text-[13px]', md: 'h-9 px-4 text-sm' }

const Button = forwardRef(function Button(
  { variant = 'primary', size = 'md', loading = false, disabled = false, className = '', children, ...props }, ref,
) {
  return (
    <button
      ref={ref}
      type="button"
      disabled={disabled || loading}
      className={`inline-flex items-center justify-center gap-2 rounded-lg font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40 disabled:cursor-not-allowed disabled:opacity-50 ${VARIANTS[variant]} ${SIZES[size]} ${className}`}
      {...props}
    >
      {loading && <Loader2 className="h-4 w-4 animate-spin" />}
      {children}
    </button>
  )
})

export default Button