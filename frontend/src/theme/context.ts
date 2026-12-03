import { createContext, use } from 'react'

export type Theme = 'light' | 'dark' | 'system'

export interface ThemeState {
  theme: Theme
  resolvedTheme: 'light' | 'dark'
  setTheme: (theme: Theme) => void
}

export const ThemeContext = createContext<ThemeState | null>(null)

export function useTheme(): ThemeState {
  const state = use(ThemeContext)
  if (!state) throw new Error('useTheme must be used inside <ThemeProvider>')
  return state
}

export const THEME_STORAGE_KEY = 'prospectai-theme'
