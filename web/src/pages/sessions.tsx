import { NotebookPen } from 'lucide-react'
import { type FormEvent, useState } from 'react'
import { toast } from 'sonner'

import type { Session, Student } from '@/api/client'
import { useRecordSession, useSessions, useStudents } from '@/api/hooks'
import { PageHeader } from '@/components/page-header'
import { ErrorAlert, LoadingRows } from '@/components/query-state'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { dateTime, splitTopics } from '@/lib/format'

const selectClass =
  'h-8 w-full rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 dark:bg-input/30'

/** Value for <input type="datetime-local">: local time, minutes precision. */
function localNow(): string {
  const d = new Date()
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset(), 0, 0)
  return d.toISOString().slice(0, 16)
}

export function SessionsPage() {
  const [batchFilter, setBatchFilter] = useState('')
  const students = useStudents()
  const sessions = useSessions(batchFilter || undefined)
  const batches = [...new Set((students.data ?? []).map((s) => s.batch_id).filter(Boolean))] as string[]

  return (
    <>
      <PageHeader
        title="Sessions"
        description="What each class covered. The agent uses this to know what a batch has already learned."
      />
      {students.isPending ? (
        <LoadingRows rows={2} />
      ) : students.error ? (
        <ErrorAlert error={students.error} />
      ) : (
        <SessionForm students={students.data} batches={batches} />
      )}
      <div className="mb-4 flex items-center gap-3">
        <Label htmlFor="batch-filter" className="text-sm">Batch</Label>
        <select
          id="batch-filter"
          className={`${selectClass} max-w-56`}
          value={batchFilter}
          onChange={(e) => setBatchFilter(e.target.value)}
        >
          <option value="">All batches</option>
          {batches.map((b) => (
            <option key={b} value={b}>{b}</option>
          ))}
        </select>
      </div>
      {sessions.isPending ? (
        <LoadingRows />
      ) : sessions.error ? (
        <ErrorAlert error={sessions.error} />
      ) : sessions.data.length === 0 ? (
        <p className="rounded-lg border py-8 text-center text-sm text-muted-foreground">
          No sessions recorded yet.
        </p>
      ) : (
        <div className="space-y-3">
          {sessions.data.map((s) => (
            <SessionCard key={s.id} session={s} students={students.data ?? []} />
          ))}
        </div>
      )}
    </>
  )
}

function SessionCard({ session: s, students }: { session: Session; students: Student[] }) {
  const nameOf = (id: string) => students.find((st) => st.id === id)?.name ?? 'Unknown student'
  const notes = Object.entries(s.student_notes)
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          {s.title || 'Session'}
          <Badge variant="outline">{s.batch_id}</Badge>
        </CardTitle>
        <CardDescription>{dateTime(s.starts_at)}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {s.topics_covered.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {s.topics_covered.map((t) => (
              <Badge key={t} variant="secondary">{t}</Badge>
            ))}
          </div>
        )}
        {s.notes && <p className="whitespace-pre-wrap text-muted-foreground">{s.notes}</p>}
        {notes.length > 0 && (
          <ul className="space-y-1">
            {notes.map(([id, note]) => (
              <li key={id}>
                <span className="font-medium">{nameOf(id)}:</span> {note}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}

function SessionForm({ students, batches }: { students: Student[]; batches: string[] }) {
  const record = useRecordSession()
  const [batch, setBatch] = useState(batches[0] ?? '')
  const [startsAt, setStartsAt] = useState(localNow)
  const [title, setTitle] = useState('')
  const [topics, setTopics] = useState('')
  const [notes, setNotes] = useState('')
  const [studentNotes, setStudentNotes] = useState<Record<string, string>>({})

  const inBatch = students.filter((s) => s.batch_id === batch)

  function submit(e: FormEvent) {
    e.preventDefault()
    record.mutate(
      {
        batch_id: batch,
        starts_at: new Date(startsAt).toISOString(), // local time → UTC with zone
        title,
        topics_covered: splitTopics(topics),
        notes,
        student_notes: Object.fromEntries(
          Object.entries(studentNotes).filter(
            ([id, n]) => n.trim() && inBatch.some((s) => s.id === id),
          ),
        ),
      },
      {
        onSuccess: () => {
          toast.success('Session saved')
          setTitle('')
          setTopics('')
          setNotes('')
          setStudentNotes({})
        },
        onError: (err) => toast.error(err.message),
      },
    )
  }

  return (
    <Card className="mb-6">
      <CardHeader>
        <CardTitle>Record a session</CardTitle>
        <CardDescription>After class: what you covered and anything to remember per student.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="grid gap-4">
          <div className="grid gap-3 md:grid-cols-3">
            <div className="grid gap-1.5">
              <Label htmlFor="session-batch">Batch</Label>
              <Input
                id="session-batch"
                list="known-batches"
                placeholder="e.g. weekend"
                value={batch}
                onChange={(e) => setBatch(e.target.value)}
                required
              />
              <datalist id="known-batches">
                {batches.map((b) => (
                  <option key={b} value={b} />
                ))}
              </datalist>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="session-when">Date and time</Label>
              <Input
                id="session-when"
                type="datetime-local"
                value={startsAt}
                onChange={(e) => setStartsAt(e.target.value)}
                required
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="session-title">Title</Label>
              <Input
                id="session-title"
                placeholder="e.g. Session 5: RAG"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            <div className="grid gap-1.5">
              <Label htmlFor="session-topics">Topics covered</Label>
              <Textarea
                id="session-topics"
                placeholder={'One per line or comma-separated\nChunking\nEmbeddings'}
                value={topics}
                onChange={(e) => setTopics(e.target.value)}
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="session-notes">Notes</Label>
              <Textarea
                id="session-notes"
                placeholder="Pace, what to repeat, homework"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
            </div>
          </div>
          {inBatch.length > 0 && (
            <div className="grid gap-2">
              <Label>Notes per student</Label>
              {inBatch.map((s) => (
                <div key={s.id} className="grid items-center gap-2 md:grid-cols-[10rem_1fr]">
                  <span className="text-sm">{s.name}</span>
                  <Input
                    aria-label={`Note for ${s.name}`}
                    placeholder="e.g. struggled with vectors"
                    value={studentNotes[s.id] ?? ''}
                    onChange={(e) => setStudentNotes((p) => ({ ...p, [s.id]: e.target.value }))}
                  />
                </div>
              ))}
            </div>
          )}
          <div>
            <Button type="submit" disabled={record.isPending || !batch.trim()}>
              <NotebookPen /> Save session
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  )
}
