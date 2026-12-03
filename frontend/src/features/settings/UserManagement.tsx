import { Loader2, Plus } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'

import { useCreateUser, useUpdateUser, useUsers } from '@/api/users'
import { useAuth } from '@/auth/context'
import { Field } from '@/components/common/Field'
import { OptionSelect } from '@/components/common/OptionSelect'
import { StatusBadge } from '@/components/common/StatusBadge'
import { ErrorState, LoadingRows } from '@/components/common/states'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { errorMessage } from '@/lib/api/client'
import type { User, UserRole } from '@/lib/api/types'
import { formatDate } from '@/lib/format'
import { ROLES } from '@/lib/labels'

function CreateUserDialog() {
  const create = useCreateUser()
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState({ full_name: '', email: '', password: '', role: 'sales_rep' as UserRole })

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    try {
      await create.mutateAsync(form)
      toast.success(`${form.full_name} can now sign in`)
      setOpen(false)
    } catch {
      // Rendered inline.
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (next) {
          setForm({ full_name: '', email: '', password: '', role: 'sales_rep' })
          create.reset()
        }
        setOpen(next)
      }}
    >
      <DialogTrigger asChild>
        <Button size="sm">
          <Plus /> Add user
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Add user</DialogTitle>
          <DialogDescription>They sign in with this email and password.</DialogDescription>
        </DialogHeader>
        <form id="user-form" onSubmit={submit} className="flex flex-col gap-4">
          {create.isError && (
            <Alert variant="destructive">
              <AlertDescription>{errorMessage(create.error)}</AlertDescription>
            </Alert>
          )}
          <Field label="Full name" htmlFor="u-name">
            <Input id="u-name" required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
          </Field>
          <Field label="Email" htmlFor="u-email">
            <Input id="u-email" type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          </Field>
          <Field label="Initial password" htmlFor="u-password" hint="At least 12 characters.">
            <Input
              id="u-password"
              type="password"
              autoComplete="new-password"
              required
              value={form.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })}
            />
          </Field>
          <Field label="Role" htmlFor="u-role">
            <OptionSelect id="u-role" value={form.role} onChange={(role) => setForm({ ...form, role: role ?? 'sales_rep' })} options={ROLES} />
          </Field>
        </form>
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button type="submit" form="user-form" disabled={create.isPending}>
            {create.isPending && <Loader2 className="animate-spin" />} Add user
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function UserRow({ user, isSelf }: { user: User; isSelf: boolean }) {
  const update = useUpdateUser()
  function change(body: { role?: UserRole; is_active?: boolean }) {
    update.mutate(
      { id: user.id, ...body },
      { onSuccess: () => toast.success('User updated'), onError: (error) => toast.error(errorMessage(error)) },
    )
  }
  return (
    <TableRow>
      <TableCell>
        <p className="font-medium">{user.full_name}</p>
        <p className="text-xs text-muted-foreground">{user.email}</p>
      </TableCell>
      <TableCell className="w-44">
        <OptionSelect
          aria-label={`Role for ${user.full_name}`}
          value={user.role}
          onChange={(role) => role && role !== user.role && change({ role })}
          options={ROLES}
          disabled={isSelf || update.isPending}
        />
      </TableCell>
      <TableCell>
        <div className="flex items-center gap-2">
          <Switch
            aria-label={`${user.full_name} can sign in`}
            checked={user.is_active}
            disabled={isSelf || update.isPending}
            onCheckedChange={(checked) => change({ is_active: checked })}
          />
          {!user.is_active && <StatusBadge tone="neutral">Deactivated</StatusBadge>}
        </div>
      </TableCell>
      <TableCell className="hidden text-muted-foreground sm:table-cell">{formatDate(user.created_at)}</TableCell>
    </TableRow>
  )
}

/** Admin-only: add users, change roles, deactivate accounts. */
export function UserManagement() {
  const { user: me } = useAuth()
  const users = useUsers(true)
  return (
    <Card>
      <CardHeader>
        <CardTitle>Users</CardTitle>
        <CardDescription>Deactivated users can't sign in; their records and history are kept.</CardDescription>
        <CardAction>
          <CreateUserDialog />
        </CardAction>
      </CardHeader>
      <CardContent>
        {users.isError ? (
          <ErrorState error={users.error} />
        ) : users.isPending ? (
          <LoadingRows rows={4} />
        ) : (
          <div className="overflow-hidden rounded-md border">
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/40 hover:bg-muted/40">
                  <TableHead>User</TableHead>
                  <TableHead>Role</TableHead>
                  <TableHead>Active</TableHead>
                  <TableHead className="hidden sm:table-cell">Added</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {users.data.map((user) => (
                  <UserRow key={user.id} user={user} isSelf={user.id === me?.id} />
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
