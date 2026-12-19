import { Mail, Pencil, Plus, Search } from 'lucide-react'
import { type FormEvent, useDeferredValue, useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'

import type { Student } from '@/api/client'
import { useAddStudent, useStudents, useUpdateStudent } from '@/api/hooks'
import { PageHeader } from '@/components/page-header'
import { ErrorAlert, LoadingRows } from '@/components/query-state'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'

export function StudentsPage() {
  const [q, setQ] = useState('')
  const [showInactive, setShowInactive] = useState(false)
  const [editing, setEditing] = useState<Student | null>(null)
  const query = useDeferredValue(q)
  const { data, isPending, error } = useStudents(query, showInactive)
  const update = useUpdateStudent()

  function setActive(s: Student, active: boolean) {
    update.mutate(
      { id: s.id, active },
      {
        onSuccess: () => toast.success(`${s.name} is now ${active ? 'active' : 'inactive'}`),
        onError: (e) => toast.error(e.message),
      },
    )
  }

  return (
    <>
      <PageHeader
        title="Students"
        description="The agent can only email active students here, or addresses you type yourself."
      />
      <StudentForm key={editing?.id ?? 'new'} editing={editing} onDone={() => setEditing(null)} />
      <div className="mb-4 flex flex-wrap items-center gap-4">
        <div className="relative w-full max-w-sm">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            placeholder="Search by name or email"
            className="pl-8"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>
        <Label className="flex items-center gap-2 text-sm font-normal">
          <Checkbox checked={showInactive} onCheckedChange={(v) => setShowInactive(v === true)} />
          Show inactive
        </Label>
      </div>
      {isPending ? (
        <LoadingRows />
      ) : error ? (
        <ErrorAlert error={error} />
      ) : (
        <div className="rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Email</TableHead>
                <TableHead>Batch</TableHead>
                <TableHead>Status</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.length === 0 && (
                <TableRow>
                  <TableCell colSpan={5} className="py-8 text-center text-muted-foreground">
                    {query ? `No students match “${query}”.` : 'No students yet. Add one above.'}
                  </TableCell>
                </TableRow>
              )}
              {data.map((s) => (
                <TableRow key={s.id} className={s.active ? undefined : 'opacity-60'}>
                  <TableCell className="font-medium">{s.name}</TableCell>
                  <TableCell className="text-muted-foreground">{s.email}</TableCell>
                  <TableCell>{s.batch_id ?? '—'}</TableCell>
                  <TableCell>
                    <Badge variant={s.active ? 'secondary' : 'outline'}>
                      {s.active ? 'Active' : 'Inactive'}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-right whitespace-nowrap">
                    <Button size="sm" variant="ghost" onClick={() => setEditing(s)}>
                      <Pencil /> Edit
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={update.isPending}
                      onClick={() => setActive(s, !s.active)}
                    >
                      {s.active ? 'Deactivate' : 'Activate'}
                    </Button>
                    {s.active && (
                      <Button asChild size="sm" variant="ghost">
                        <Link to={`/compose?to=${encodeURIComponent(s.email)}`}>
                          <Mail /> Draft email
                        </Link>
                      </Button>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </>
  )
}

function StudentForm({ editing, onDone }: { editing: Student | null; onDone: () => void }) {
  const add = useAddStudent()
  const update = useUpdateStudent()
  const [name, setName] = useState(editing?.name ?? '')
  const [email, setEmail] = useState(editing?.email ?? '')
  const [batch, setBatch] = useState(editing?.batch_id ?? '')
  const busy = add.isPending || update.isPending

  function submit(e: FormEvent) {
    e.preventDefault()
    const body = { name, email, batch_id: batch }
    const done = {
      onSuccess: (s: Student) => {
        toast.success(editing ? `Saved ${s.name}` : `Added ${s.name}`)
        setName('')
        setEmail('')
        setBatch('')
        onDone()
      },
      onError: (err: Error) => toast.error(err.message),
    }
    if (editing) update.mutate({ id: editing.id, ...body }, done)
    else add.mutate(body, done)
  }

  return (
    <Card className="mb-6">
      <CardHeader>
        <CardTitle>{editing ? `Edit ${editing.name}` : 'Add a student'}</CardTitle>
        <CardDescription>
          {editing
            ? 'Changes apply to future drafts.'
            : 'Use their real email. Sample students with @example.com can be deactivated.'}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="grid gap-3 md:grid-cols-[1fr_1fr_12rem_auto] md:items-end">
          <div className="grid gap-1.5">
            <Label htmlFor="student-name">Name</Label>
            <Input id="student-name" value={name} onChange={(e) => setName(e.target.value)} required />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="student-email">Email</Label>
            <Input
              id="student-email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="student-batch">Batch</Label>
            <Input
              id="student-batch"
              placeholder="e.g. weekend"
              value={batch}
              onChange={(e) => setBatch(e.target.value)}
            />
          </div>
          <div className="flex gap-2">
            <Button type="submit" disabled={busy}>
              {editing ? 'Save' : (
                <>
                  <Plus /> Add
                </>
              )}
            </Button>
            {editing && (
              <Button type="button" variant="outline" onClick={onDone}>
                Cancel
              </Button>
            )}
          </div>
        </form>
      </CardContent>
    </Card>
  )
}
