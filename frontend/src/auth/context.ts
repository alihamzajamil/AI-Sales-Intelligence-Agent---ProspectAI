import { createContext, use } from 'react'

import type { CurrentUser } from '@/lib/api/client'

export interface AuthState {
  status: 'loading' | 'authenticated' | 'anonymous'
  user: CurrentUser | null
  /** Admins and managers: may reassign, delete and decide any approval (see backend access rules). */
  isManager: boolean
  isAdmin: boolean
  login: (email: string, password: string) => Promise<void>
  logout: () => Promise<void>
}

export const AuthContext = createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const auth = use(AuthContext)
  if (!auth) throw new Error('useAuth must be used inside <AuthProvider>')
  return auth
}

/** The signed-in user; only call this below `RequireAuth`. */
export function useCurrentUser(): CurrentUser {
  const { user } = useAuth()
  if (!user) throw new Error('useCurrentUser called without a signed-in user')
  return user
}
