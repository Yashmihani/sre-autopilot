const c = (name) => `rgb(var(--${name}) / <alpha-value>)`

export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        bg: c('bg'), 'bg-2': c('bg-2'), card: c('card'), ink: c('ink'), muted: c('muted'),
        line: c('line'), accent: c('accent'), 'accent-2': c('accent-2'), steel: c('steel'),
        ok: c('ok'), warn: c('warn'), crit: c('crit'), info: c('info'),
      },
      fontFamily: {
        sans: ['"Inter Variable"', 'Inter', 'system-ui', 'sans-serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'Consolas', 'monospace'],
      },
      boxShadow: {
        card: '0 1px 2px rgb(0 0 0 / 0.04)',
        pop: '0 8px 30px rgb(0 0 0 / 0.14)',
      },
    },
  },
  plugins: [],
}