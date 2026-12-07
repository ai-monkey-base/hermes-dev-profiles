import { Button, Textarea, useMutation } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { approveCandidate } from './api'
import type { KanbanTaskDetail } from './types'
import { errText, Section } from './ui'

export function CandidateReview({
  onApproved,
  review,
  taskId
}: {
  onApproved: () => void
  review: NonNullable<KanbanTaskDetail['p0_candidate_review']>
  taskId: string
}) {
  const [evidence, setEvidence] = useState('')
  const approval = useMutation({
    mutationFn: () => approveCandidate(taskId, review.handoff_run_id, review.candidate_id, evidence.trim()),
    onSuccess: onApproved
  })

  return (
    <Section label="Candidate review">
      <form className="flex flex-col gap-2" onSubmit={event => {
        event.preventDefault()
        if (evidence.trim() && !approval.isPending) approval.mutate()
      }}>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          <dt>Checkout</dt><dd className="break-all font-mono">{review.workspace_path}</dd>
          <dt>Handoff run</dt><dd>{review.handoff_run_id}</dd>
          <dt>Candidate</dt><dd className="break-all font-mono">{review.candidate_id}</dd>
        </dl>
        <label htmlFor="p0-review-evidence">Review evidence</label>
        <Textarea id="p0-review-evidence" maxLength={4000} required
          value={evidence} onChange={event => setEvidence(event.target.value)} />
        {approval.isError && <p role="alert" className="text-destructive">{errText(approval.error)}</p>}
        <Button className="self-start" type="submit"
          disabled={!evidence.trim() || approval.isPending}>
          Approve candidate
        </Button>
      </form>
    </Section>
  )
}
