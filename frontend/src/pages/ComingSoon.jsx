import { Hammer } from 'lucide-react'
import { Card, PageHeader } from '../components/common/Card'
import { EmptyState } from '../components/common/States'

export default function ComingSoon({ title, step, children }) {
  return (
    <div>
      <PageHeader title={title} />
      <Card>
        <EmptyState icon={Hammer} title={`Built in frontend step ${step}`}>
          {children}
        </EmptyState>
      </Card>
    </div>
  )
}