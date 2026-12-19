import { Link } from 'react-router'

import { useTemplates } from '@/api/hooks'
import { PageHeader } from '@/components/page-header'
import { ErrorAlert, LoadingRows } from '@/components/query-state'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { humanize } from '@/lib/format'

export function TemplatesPage() {
  const { data, isPending, error } = useTemplates()

  return (
    <>
      <PageHeader
        title="Templates"
        description={
          <>
            Every email is rendered from one of these. They live in{' '}
            <code className="text-xs">backend/templates/*.md.j2</code>.
          </>
        }
      />
      {isPending ? (
        <LoadingRows />
      ) : error ? (
        <ErrorAlert error={error} />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {data.map((t) => (
            <Card key={t.id}>
              <CardHeader>
                <CardTitle>{humanize(t.id)}</CardTitle>
                <CardDescription className="font-mono text-xs">{t.subject}</CardDescription>
                <CardAction>
                  <Badge variant="outline">{t.kind}</Badge>
                </CardAction>
              </CardHeader>
              <CardContent className="flex flex-wrap items-end justify-between gap-3">
                <div className="flex flex-wrap gap-1.5">
                  {t.required.map((k) => (
                    <Badge key={k} variant="secondary" className="font-mono">
                      {k}
                      {t.lists.includes(k) && '[]'}
                    </Badge>
                  ))}
                </div>
                <Button asChild size="sm" variant="outline">
                  <Link to={`/compose?template=${t.id}`}>Use template</Link>
                </Button>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </>
  )
}
