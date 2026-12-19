import { ArrowLeft, Check, Pencil, Send, X } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { toast } from 'sonner'

import type { Action } from '@/api/client'
import { useAction, useApproveAction, useEditAction, useRejectAction } from '@/api/hooks'
import { ErrorAlert, LoadingRows } from '@/components/query-state'
import { StatusBadge } from '@/components/status-badge'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { splitAddresses, timeAgo } from '@/lib/format'

export function ActionDetailPage() {
  const { id = '' } = useParams()
  const { data: action, isPending, error } = useAction(id)
  const [editing, setEditing] = useState(false)

  return (
    <>
      <Link
        to="/"
        className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="size-4" /> Approval queue
      </Link>
      {isPending ? (
        <LoadingRows rows={4} />
      ) : error ? (
        <ErrorAlert error={error} />
      ) : editing ? (
        <EditForm action={action} onDone={() => setEditing(false)} />
      ) : (
        <Review action={action} onEdit={() => setEditing(true)} />
      )}
    </>
  )
}

const KIND = {
  email: { label: 'Email', approve: 'Approve and send', done: 'Sent to' },
  event: { label: 'Calendar invite', approve: 'Approve and send invite', done: 'Invite sent to' },
  share_deck: { label: 'Share slides', approve: 'Approve and share', done: 'Shared with' },
} as const

function Review({ action: a, onEdit }: { action: Action; onEdit: () => void }) {
  const kind = KIND[a.payload.kind ?? 'email']
  const deckUrl = 'deck_url' in a.payload ? a.payload.deck_url : undefined
  const approve = useApproveAction(a.id)
  const reject = useRejectAction(a.id)
  const pending = a.status === 'pending_approval'
  const busy = approve.isPending || reject.isPending

  function onApprove() {
    approve.mutate(a.version, {
      onSuccess: (done) =>
        done.status === 'sent'
          ? toast.success(`${kind.done} ${done.payload.to.join(', ')}`)
          : toast.error(`Approved, but sending ${done.status}: ${done.error ?? 'unknown error'}`),
      onError: (e) => toast.error(e.message),
    })
  }

  function onReject() {
    reject.mutate(undefined, {
      onSuccess: () => toast('Draft rejected and deleted'),
      onError: (e) => toast.error(e.message),
    })
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 space-y-2">
          <div className="flex items-center gap-2">
            <StatusBadge status={a.status} />
            <span className="text-sm text-muted-foreground">
              v{a.version} · created {timeAgo(a.created_at)}
            </span>
          </div>
          <h1 className="text-xl font-semibold tracking-tight break-words">{a.payload.subject}</h1>
        </div>
        {pending && (
          <div className="flex gap-2">
            {(a.payload.kind ?? 'email') === 'email' && (
              <Button variant="outline" onClick={onEdit} disabled={busy}>
                <Pencil /> Edit
              </Button>
            )}
            <Button variant="destructive" onClick={onReject} disabled={busy}>
              <X /> Reject
            </Button>
            <Button onClick={onApprove} disabled={busy}>
              <Send /> {approve.isPending ? 'Working…' : kind.approve}
            </Button>
          </div>
        )}
      </div>

      {a.status === 'failed' && a.error && (
        <Alert variant="destructive">
          <AlertTitle>Sending failed after {a.attempts} attempt(s)</AlertTitle>
          <AlertDescription>{a.error}</AlertDescription>
        </Alert>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_16rem]">
        <Card className="overflow-hidden py-0">
          <EmailPreview html={a.payload.html} />
        </Card>
        <Card size="sm">
          <CardHeader>
            <CardTitle>Details</CardTitle>
          </CardHeader>
          <CardContent>
            <dl className="space-y-3 text-sm">
              <Field label="To">{a.payload.to.join(', ')}</Field>
              <Field label="Type">{kind.label}</Field>
              {kind.label === 'Email' && <Field label="Template">{a.payload.template_id}</Field>}
              {deckUrl && (
                <Field label="Slides">
                  <ExternalLink href={deckUrl}>Open deck</ExternalLink>
                </Field>
              )}
              {a.provider_refs.meet_link && (
                <Field label="Meet">
                  <ExternalLink href={a.provider_refs.meet_link}>Join link</ExternalLink>
                </Field>
              )}
              {a.provider_refs.event_link && (
                <Field label="Calendar">
                  <ExternalLink href={a.provider_refs.event_link}>Open event</ExternalLink>
                </Field>
              )}
              <Field label="Version">
                {pending ? `Approving sends exactly v${a.version}` : `v${a.version}`}
              </Field>
              {a.approved_by && <Field label="Approved by">{a.approved_by}</Field>}
              {a.provider_refs.draft_id && <Field label="Draft">{a.provider_refs.draft_id}</Field>}
              {a.provider_refs.message_id && (
                <Field label="Message">{a.provider_refs.message_id}</Field>
              )}
              <Field label="Updated">{timeAgo(a.updated_at)}</Field>
            </dl>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

function ExternalLink({ href, children }: { href: string; children: React.ReactNode }) {
  // Only http(s) links from our own API; anything else is shown as text.
  if (!/^https:\/\//.test(href)) return <span>{href}</span>
  return (
    <a href={href} target="_blank" rel="noreferrer noopener" className="underline">
      {children}
    </a>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="break-words">{children}</dd>
    </div>
  )
}

/**
 * Rendered email in a sandboxed frame: no scripts, links open in a new tab.
 * allow-same-origin (without allow-scripts) only lets us size the frame to its content.
 */
function EmailPreview({ html }: { html: string }) {
  const [height, setHeight] = useState(240)
  const doc = `<!doctype html><html><head><base target="_blank"><style>
    body{font:15px/1.6 system-ui,sans-serif;color:#1f2937;margin:24px;max-width:640px}
    a{color:#2563eb}</style></head><body>${html}</body></html>`
  return (
    <iframe
      title="Email preview"
      sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox"
      srcDoc={doc}
      className="w-full bg-white"
      style={{ height }}
      onLoad={(e) => {
        const body = e.currentTarget.contentDocument?.body
        if (body) setHeight(Math.max(240, body.scrollHeight + 48))
      }}
    />
  )
}

function EditForm({ action: a, onDone }: { action: Action; onDone: () => void }) {
  const edit = useEditAction(a.id)
  const [to, setTo] = useState(a.payload.to.join(', '))
  const [subject, setSubject] = useState(a.payload.subject)
  const [html, setHtml] = useState(a.payload.html)

  function onSave(e: React.FormEvent) {
    e.preventDefault()
    edit.mutate(
      { to: splitAddresses(to), subject, html },
      {
        onSuccess: (saved) => {
          toast.success(`Saved as v${saved.version}. Review it, then approve.`)
          onDone()
        },
        onError: (err) => toast.error(err.message),
      },
    )
  }

  return (
    <form onSubmit={onSave} className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-xl font-semibold tracking-tight">Edit draft v{a.version}</h1>
        <div className="flex gap-2">
          <Button type="button" variant="outline" onClick={onDone} disabled={edit.isPending}>
            Cancel
          </Button>
          <Button type="submit" disabled={edit.isPending}>
            <Check /> {edit.isPending ? 'Saving…' : 'Save changes'}
          </Button>
        </div>
      </div>
      <p className="text-sm text-muted-foreground">
        Saving updates the Gmail draft and makes a new version. You'll review it again before
        approving.
      </p>
      <div className="grid gap-2">
        <Label htmlFor="to">To</Label>
        <Input id="to" value={to} onChange={(e) => setTo(e.target.value)} />
      </div>
      <div className="grid gap-2">
        <Label htmlFor="subject">Subject</Label>
        <Input id="subject" value={subject} onChange={(e) => setSubject(e.target.value)} />
      </div>
      <div className="grid gap-2">
        <Label htmlFor="html">Body (HTML)</Label>
        <Textarea
          id="html"
          value={html}
          onChange={(e) => setHtml(e.target.value)}
          className="min-h-72 font-mono text-xs"
        />
      </div>
    </form>
  )
}
