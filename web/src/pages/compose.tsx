import { Send } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { toast } from 'sonner'

import type { Student, Template } from '@/api/client'
import { useProposeEmail, useStudents, useTemplates } from '@/api/hooks'
import { PageHeader } from '@/components/page-header'
import { ErrorAlert, LoadingRows } from '@/components/query-state'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { humanize, splitAddresses } from '@/lib/format'

const selectClass =
  'h-8 w-full rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 dark:bg-input/30'

export function ComposePage() {
  const templates = useTemplates()
  const students = useStudents()

  return (
    <>
      <PageHeader
        title="Compose"
        description="Fill a template to create a draft. It goes to the approval queue; nothing is sent yet."
      />
      {templates.isPending || students.isPending ? (
        <LoadingRows rows={4} />
      ) : templates.error || students.error ? (
        <ErrorAlert error={templates.error ?? students.error} />
      ) : (
        // Templates with link lists are filled by the agent, which checks every link.
        <ComposeForm
          templates={templates.data.filter((t) => !t.links?.length)}
          students={students.data}
        />
      )}
    </>
  )
}

function ComposeForm({ templates, students }: { templates: Template[]; students: Student[] }) {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const propose = useProposeEmail()

  const [templateId, setTemplateId] = useState(params.get('template') ?? templates[0]?.id ?? '')
  const [selected, setSelected] = useState<Set<string>>(() => {
    const to = params.get('to')
    return new Set(students.filter((s) => s.email === to).map((s) => s.email))
  })
  const [extra, setExtra] = useState('')
  const [values, setValues] = useState<Record<string, string>>({})
  const [nameTyped, setNameTyped] = useState(false)

  const template = templates.find((t) => t.id === templateId)
  const recipients = [...selected, ...splitAddresses(extra)]

  // Greeting follows the recipient until the user types their own.
  const chosen = students.filter((s) => selected.has(s.email))
  const autoName = chosen.length === 1 ? chosen[0].name.split(' ')[0] : ''
  const valueOf = (k: string) =>
    k === 'student_name' && !nameTyped ? autoName : (values[k] ?? '')

  const missing = template?.required.filter((k) => !valueOf(k).trim()) ?? []
  const canSubmit = !!template && recipients.length > 0 && missing.length === 0

  const subjectPreview =
    template?.subject.replace(/{{\s*(\w+)\s*}}/g, (_, k: string) => valueOf(k) || `{${k}}`) ?? ''

  function toggle(email: string, on: boolean) {
    setSelected((prev) => {
      const next = new Set(prev)
      if (on) next.add(email)
      else next.delete(email)
      return next
    })
  }

  function setValue(k: string, v: string) {
    if (k === 'student_name') setNameTyped(true)
    setValues((prev) => ({ ...prev, [k]: v }))
  }

  function onSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!template) return
    const variables = Object.fromEntries(
      template.required.map((k) => {
        const v = valueOf(k).trim()
        return [k, template.lists.includes(k) ? splitLines(v) : v]
      }),
    )
    propose.mutate(
      { template_id: template.id, to: recipients, variables },
      {
        onSuccess: (action) => {
          toast.success('Draft created. Review it, then approve.')
          navigate(`/actions/${action.id}`)
        },
      },
    )
  }

  return (
    <form onSubmit={onSubmit} className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>Recipients</CardTitle>
          <CardDescription>
            Known students, plus any address you type here yourself.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <ul className="space-y-1">
            {students.map((s) => (
              <li key={s.id}>
                <label className="flex cursor-pointer items-center gap-3 rounded-md px-2 py-1.5 hover:bg-muted/50">
                  <Checkbox
                    checked={selected.has(s.email)}
                    onCheckedChange={(on) => toggle(s.email, on === true)}
                  />
                  <span className="flex-1 text-sm">
                    {s.name}
                    <span className="ml-2 text-muted-foreground">{s.email}</span>
                  </span>
                  {s.batch_id && <span className="text-xs text-muted-foreground">{s.batch_id}</span>}
                </label>
              </li>
            ))}
          </ul>
          <div className="grid gap-2">
            <Label htmlFor="extra">Other addresses</Label>
            <Input
              id="extra"
              placeholder="name@example.com, another@example.com"
              value={extra}
              onChange={(e) => setExtra(e.target.value)}
            />
          </div>
          {recipients.length > 1 && (
            <p className="text-xs text-muted-foreground">
              One email goes to all {recipients.length} recipients with the same greeting. For a
              personal greeting, make one draft per student.
            </p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Template</CardTitle>
          <CardDescription>
            The email is rendered from the template, so only the fields below are yours to fill.{' '}
            <Link to="/templates" className="underline underline-offset-2">
              Browse templates
            </Link>
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-2">
            <Label htmlFor="template">Template</Label>
            <select
              id="template"
              className={selectClass}
              value={templateId}
              onChange={(e) => setTemplateId(e.target.value)}
            >
              {templates.map((t) => (
                <option key={t.id} value={t.id}>
                  {humanize(t.id)} ({t.kind})
                </option>
              ))}
            </select>
          </div>
          {template?.required.map((k) => (
            <div key={k} className="grid gap-2">
              <Label htmlFor={`v-${k}`}>
                {humanize(k)}
                {template.lists.includes(k) && (
                  <span className="font-normal text-muted-foreground">one per line</span>
                )}
              </Label>
              {template.lists.includes(k) ? (
                <Textarea
                  id={`v-${k}`}
                  value={valueOf(k)}
                  onChange={(e) => setValue(k, e.target.value)}
                />
              ) : (
                <Input id={`v-${k}`} value={valueOf(k)} onChange={(e) => setValue(k, e.target.value)} />
              )}
            </div>
          ))}
          <div className="rounded-md bg-muted/50 px-3 py-2 text-sm">
            <span className="text-muted-foreground">Subject: </span>
            {subjectPreview}
          </div>
        </CardContent>
      </Card>

      <div className="flex flex-wrap items-center justify-end gap-4 lg:col-span-2">
        {propose.error && (
          <Alert variant="destructive" className="flex-1">
            <AlertDescription>{propose.error.message}</AlertDescription>
          </Alert>
        )}
        {!canSubmit && (
          <span className="text-sm text-muted-foreground">
            {recipients.length === 0
              ? 'Pick at least one recipient.'
              : `Fill in: ${missing.map(humanize).join(', ')}`}
          </span>
        )}
        <Button type="submit" disabled={!canSubmit || propose.isPending}>
          <Send /> {propose.isPending ? 'Creating…' : 'Create draft for approval'}
        </Button>
      </div>
    </form>
  )
}

function splitLines(text: string): string[] {
  return text
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean)
}
