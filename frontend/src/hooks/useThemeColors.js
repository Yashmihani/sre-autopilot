import { useTheme } from '../context/ThemeContext'
import { PALETTE } from '../lib/palette'

export default function useThemeColors() {
  const { dark } = useTheme()
  return dark ? PALETTE.dark : PALETTE.light
}