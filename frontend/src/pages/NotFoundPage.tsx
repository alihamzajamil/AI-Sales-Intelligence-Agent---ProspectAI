import { Link } from 'react-router'

import { EmptyState } from '@/components/common/states'
import { PageBody } from '@/components/common/PageHeader'
import { Button } from '@/components/ui/button'

export default function NotFoundPage() {
  return (
    <PageBody>
      <EmptyState
        title="Page not found"
        description="The page you're looking for doesn't exist."
        action={
          <Button asChild variant="outline">
            <Link to="/">Back to dashboard</Link>
          </Button>
        }
      />
    </PageBody>
  )
}
