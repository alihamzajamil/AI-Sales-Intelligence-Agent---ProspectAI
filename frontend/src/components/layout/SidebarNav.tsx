import {
  Bot,
  Building2,
  CheckSquare,
  ClipboardCheck,
  Columns3,
  FlaskConical,
  LayoutDashboard,
  LogOut,
  Mail,
  Monitor,
  Moon,
  Settings,
  Sun,
  Users,
  type LucideIcon,
} from 'lucide-react'
import { useTheme, type Theme } from '@/theme/context'
import { NavLink } from 'react-router'

import { useApprovals } from '@/api/approvals'
import { useAuth } from '@/auth/context'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { ROLES, labelFor } from '@/lib/labels'
import { cn } from '@/lib/utils'

interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  end?: boolean
}

const SECTIONS: { title?: string; items: NavItem[] }[] = [
  { items: [{ to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true }] },
  {
    title: 'CRM',
    items: [
      { to: '/leads', label: 'Leads', icon: Users },
      { to: '/companies', label: 'Companies', icon: Building2 },
      { to: '/pipeline', label: 'Pipeline', icon: Columns3 },
      { to: '/follow-ups', label: 'Follow-ups', icon: CheckSquare },
    ],
  },
  {
    title: 'AI',
    items: [
      { to: '/agent', label: 'Sales agent', icon: Bot },
      { to: '/outreach', label: 'Outreach', icon: Mail },
      { to: '/approvals', label: 'Approval center', icon: ClipboardCheck },
      { to: '/evaluation', label: 'Evaluation', icon: FlaskConical },
    ],
  },
]

function PendingCount() {
  const { data } = useApprovals({ status: 'pending_approval', page_size: 1 }, { refetchInterval: 30_000 })
  if (!data?.total) return null
  return (
    <span className="ml-auto rounded-md bg-amber-500/15 px-1.5 text-xs font-medium text-amber-800 tabular-nums dark:text-amber-300">
      {data.total}
      <span className="sr-only"> pending</span>
    </span>
  )
}

function NavEntry({ item }: { item: NavItem }) {
  return (
    <NavLink
      to={item.to}
      end={item.end}
      className={({ isActive }) =>
        cn(
          'flex h-8 items-center gap-2.5 rounded-md px-2.5 text-sm text-sidebar-foreground/80 transition-colors hover:bg-sidebar-accent hover:text-sidebar-foreground',
          isActive && 'bg-sidebar-accent font-medium text-sidebar-foreground',
        )
      }
    >
      <item.icon className="size-4 shrink-0" aria-hidden />
      {item.label}
      {item.to === '/approvals' && <PendingCount />}
    </NavLink>
  )
}

export function SidebarNav() {
  const { user, logout } = useAuth()
  const { theme, setTheme } = useTheme()

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-14 items-center gap-2 px-4">
        <div className="flex size-7 items-center justify-center rounded-md bg-primary text-xs font-bold text-primary-foreground">
          P
        </div>
        <span className="font-semibold tracking-tight">ProspectAI</span>
      </div>
      <nav className="flex flex-1 flex-col gap-5 overflow-y-auto px-3 py-2" aria-label="Main">
        {SECTIONS.map((section, index) => (
          <div key={section.title ?? index} className="flex flex-col gap-0.5">
            {section.title && (
              <p className="px-2.5 pb-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">
                {section.title}
              </p>
            )}
            {section.items.map((item) => (
              <NavEntry key={item.to} item={item} />
            ))}
          </div>
        ))}
      </nav>
      <div className="flex flex-col gap-0.5 border-t px-3 py-3">
        <NavEntry item={{ to: '/settings', label: 'Settings', icon: Settings }} />
        <DropdownMenu>
          <DropdownMenuTrigger className="flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-left hover:bg-sidebar-accent">
            <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-medium">
              {user?.full_name.slice(0, 1).toUpperCase()}
            </span>
            <span className="min-w-0">
              <span className="block truncate text-sm font-medium">{user?.full_name}</span>
              <span className="block truncate text-xs text-muted-foreground">{labelFor(ROLES, user?.role)}</span>
            </span>
          </DropdownMenuTrigger>
          <DropdownMenuContent side="top" align="start" className="w-56">
            <DropdownMenuLabel className="truncate font-normal text-muted-foreground">{user?.email}</DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuLabel>Theme</DropdownMenuLabel>
            <DropdownMenuRadioGroup value={theme} onValueChange={(value) => setTheme(value as Theme)}>
              <DropdownMenuRadioItem value="light">
                <Sun /> Light
              </DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="dark">
                <Moon /> Dark
              </DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="system">
                <Monitor /> System
              </DropdownMenuRadioItem>
            </DropdownMenuRadioGroup>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => void logout()}>
              <LogOut /> Sign out
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </div>
  )
}
