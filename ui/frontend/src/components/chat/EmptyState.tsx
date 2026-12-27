import { MessageSquare } from 'lucide-react'
import { Button } from '@/components/ui/button'

const EXAMPLE_QUERIES = [
  'What decisions have we made about Graphiti model selection?',
  'What bugs have we hit with Neo4j serialization?',
  'What conventions do we follow for Cypher queries?',
  'What workarounds do we have for flaky tests?',
  'Summarize the data lifecycle for facts in this KB.',
  'What ADRs are recorded for the harvest pipeline?',
]

export function EmptyState({ onPick }: { onPick: (question: string) => void }) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-6 px-6 text-center">
      <div className="flex size-12 items-center justify-center rounded-full bg-muted">
        <MessageSquare className="size-6 text-muted-foreground" />
      </div>
      <div>
        <h2 className="text-lg font-semibold">Ask your knowledge graph</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Query facts, decisions, and lessons captured across your sessions.
        </p>
      </div>
      <div className="flex max-w-2xl flex-wrap justify-center gap-2">
        {EXAMPLE_QUERIES.map((q) => (
          <Button
            key={q}
            variant="outline"
            size="sm"
            className="h-auto whitespace-normal py-2 text-left"
            onClick={() => onPick(q)}
          >
            {q}
          </Button>
        ))}
      </div>
    </div>
  )
}
