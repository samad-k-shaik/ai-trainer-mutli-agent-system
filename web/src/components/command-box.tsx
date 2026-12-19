import { Bot, RotateCcw, Send } from 'lucide-react'
import { type FormEvent, useState } from 'react'
import { Link } from 'react-router'

import { useRunCommand } from '@/api/hooks'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Textarea } from '@/components/ui/textarea'

type Turn = { text: string; reply?: string; actionIds?: string[]; error?: string }

/** Natural-language commands to the agent. It only proposes: drafts land in the queue below. */
export function CommandBox() {
  const run = useRunCommand()
  const [text, setText] = useState('')
  const [sessionId, setSessionId] = useState<string | undefined>()
  const [turns, setTurns] = useState<Turn[]>([])

  function submit(e: FormEvent) {
    e.preventDefault()
    const command = text.trim()
    if (!command) return
    setTurns((t) => [...t, { text: command }])
    setText('')
    run.mutate(
      { text: command, session_id: sessionId ?? null },
      {
        onSuccess: (r) => {
          setSessionId(r.session_id)
          setTurns((t) => [
            ...t.slice(0, -1),
            { text: command, reply: r.reply || 'Done.', actionIds: r.action_ids },
          ])
        },
        onError: (err) =>
          setTurns((t) => [...t.slice(0, -1), { text: command, error: err.message }]),
      },
    )
  }

  function reset() {
    setSessionId(undefined)
    setTurns([])
  }

  return (
    <Card className="mb-6">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Bot className="size-4" /> Ask the assistant
        </CardTitle>
        <CardDescription>
          For example: “Ananda and Arif had a demo on LangChain RAG today, send them docs.” It
          drafts; nothing is sent until you approve.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {turns.length > 0 && (
          <div className="space-y-3 rounded-lg border bg-muted/30 p-3 text-sm">
            {turns.map((t, i) => (
              <div key={i} className="space-y-1">
                <p className="font-medium">You: {t.text}</p>
                {t.reply && <p className="whitespace-pre-wrap">{t.reply}</p>}
                {t.error && <p className="text-destructive">{t.error}</p>}
                {!t.reply && !t.error && <p className="text-muted-foreground">Working…</p>}
                {t.actionIds && t.actionIds.length > 0 && (
                  <p className="flex flex-wrap gap-2">
                    {t.actionIds.map((id, n) => (
                      <Link key={id} to={`/actions/${id}`} className="underline">
                        Review draft {n + 1}
                      </Link>
                    ))}
                  </p>
                )}
              </div>
            ))}
          </div>
        )}
        <form onSubmit={submit} className="space-y-2">
          <Textarea
            aria-label="Command"
            placeholder={sessionId ? 'Answer or add something…' : 'What should I prepare?'}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) submit(e)
            }}
          />
          <div className="flex gap-2">
            <Button type="submit" disabled={run.isPending || !text.trim()}>
              <Send /> {run.isPending ? 'Working…' : 'Send'}
            </Button>
            {sessionId && (
              <Button type="button" variant="outline" onClick={reset}>
                <RotateCcw /> New conversation
              </Button>
            )}
          </div>
        </form>
      </CardContent>
    </Card>
  )
}
