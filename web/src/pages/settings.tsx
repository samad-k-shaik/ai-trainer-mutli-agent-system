import { ExternalLink } from 'lucide-react'

import { API_BASE } from '@/api/client'
import { useHealth } from '@/api/hooks'
import { PageHeader } from '@/components/page-header'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'

export function SettingsPage() {
  const health = useHealth()

  return (
    <>
      <PageHeader title="Settings" />
      <div className="grid max-w-2xl gap-6">
        <Card>
          <CardHeader>
            <CardTitle>Google account</CardTitle>
            <CardDescription>
              Lets the backend create Gmail drafts and send them after you approve. The token stays
              on the server and never reaches this page.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <Button asChild>
              <a href={`${API_BASE}/auth/google/start`}>
                Connect Google <ExternalLink />
              </a>
            </Button>
            <p className="text-sm text-muted-foreground">
              Needs <code className="text-xs">GOOGLE_OAUTH_CLIENT_ID</code> and{' '}
              <code className="text-xs">GOOGLE_OAUTH_CLIENT_SECRET</code> in{' '}
              <code className="text-xs">backend/.env</code>. While the backend runs with{' '}
              <code className="text-xs">MAIL_BACKEND=fake</code>, approved emails are recorded
              in memory, not sent.
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>API</CardTitle>
            <CardDescription>
              <code className="text-xs">{API_BASE}</code>{' '}
              {health.isSuccess ? 'is reachable.' : health.isError ? 'is not reachable.' : '…'}
            </CardDescription>
          </CardHeader>
        </Card>
      </div>
    </>
  )
}
