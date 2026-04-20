import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'

import { useToast } from '../components/toastContext'
import { compareApi, events, jobApi, resumeApi, reviewApi } from '../api/client'
import { formatJobLabel, latestEvaluationFromCandidate, resolveJobSelection, sortCandidatesForReview } from '../lib/jobScope'
import { useUiStore } from '../store/uiStore'

export function ReviewPage() {
  const queryClient = useQueryClient()
  const { notify } = useToast()
  const setSelectedResumeId = useUiStore((state) => state.setSelectedResumeId)
  const selectedResumeId = useUiStore((state) => state.selectedResumeId)
  const selectedJobId = useUiStore((state) => state.selectedJobId)
  const setSelectedJobId = useUiStore((state) => state.setSelectedJobId)
  const [compareOutput, setCompareOutput] = useState(null)
  const [selectedCandidateId, setSelectedCandidateId] = useState(null)
  const [activeTab, setActiveTab] = useState('all')
  const [analysisEvents, setAnalysisEvents] = useState({})
  const eventSourceRef = useRef(null)
  const runsRef = useRef([])
  const selectedResumeIdRef = useRef(null)

  const { data: jobs = [] } = useQuery({ queryKey: ['jobs'], queryFn: jobApi.list })
  const resolvedJobId = resolveJobSelection(jobs, selectedJobId)
  
  useEffect(() => {
    if (!resolvedJobId || typeof window === 'undefined' || !window.EventSource) return

    if (eventSourceRef.current) {
      eventSourceRef.current.close()
    }

    const es = new EventSource(events.analysisUrl(resolvedJobId))
    es.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        let targetResumeId = data.resume_id
        if (!targetResumeId && data.run_id) {
          const run = runsRef.current.find((r) => r.id === data.run_id)
          const sel = selectedResumeIdRef.current
          if (run?.items?.some((item) => item.resume_id === sel)) {
            targetResumeId = sel
          }
        }
        if (!targetResumeId) return

        setAnalysisEvents((prev) => {
          const current = prev[targetResumeId] || []
          const last = current[current.length - 1]
          if (
            last &&
            last.message === data.message &&
            last.type === data.type &&
            last.timestamp === data.timestamp
          ) {
            return prev
          }
          return {
            ...prev,
            [targetResumeId]: [...current, data],
          }
        })
      } catch (err) {
        console.error('Failed to parse SSE', err)
      }
    }
    eventSourceRef.current = es

    return () => {
      es.close()
    }
  }, [resolvedJobId])
  const selectedJob = jobs.find((job) => job.id === resolvedJobId) ?? null
  const jobRunsKey = ['analysis-runs', resolvedJobId]

  const anyActiveRun = (runList) =>
    (runList ?? []).some((r) => r.status === 'queued' || r.status === 'running')

  const { data: candidates = [] } = useQuery({
    queryKey: ['job-candidates', resolvedJobId],
    queryFn: () => jobApi.listCandidates(resolvedJobId),
    enabled: Boolean(resolvedJobId),
    refetchInterval: () => {
      const runList = queryClient.getQueryData(jobRunsKey) ?? []
      return anyActiveRun(runList) ? 2000 : 5000
    },
  })
  const { data: runs = [] } = useQuery({
    queryKey: jobRunsKey,
    queryFn: () => jobApi.listRuns(resolvedJobId),
    enabled: Boolean(resolvedJobId),
    refetchInterval: (query) => {
      const runList = query.state.data ?? []
      return anyActiveRun(runList) ? 2000 : 5000
    },
  })
  useEffect(() => {
    if (resolvedJobId && resolvedJobId !== selectedJobId) {
      setSelectedJobId(resolvedJobId)
    }
  }, [resolvedJobId, selectedJobId, setSelectedJobId])

  const sortedCandidates = useMemo(() => sortCandidatesForReview(candidates), [candidates])
  const filteredCandidates = useMemo(() => {
    if (activeTab === 'all') return sortedCandidates
    return sortedCandidates.filter((candidate) => {
      const evaluation = latestEvaluationFromCandidate(candidate)
      const status = evaluation?.reviewer_status ?? 'pending'
      if (activeTab === 'pending' && (!evaluation || status === 'pending')) return true
      return status === activeTab
    })
  }, [sortedCandidates, activeTab])

  const preferredCandidate =
    filteredCandidates.find((candidate) => candidate.resume_id === selectedResumeId) ?? filteredCandidates[0] ?? null
  const effectiveSelectedCandidateId =
    selectedCandidateId && filteredCandidates.some((candidate) => candidate.id === selectedCandidateId)
      ? selectedCandidateId
      : preferredCandidate?.id ?? null
  const selectedCandidate = filteredCandidates.find((candidate) => candidate.id === effectiveSelectedCandidateId) ?? null
  const selectedEvaluation = latestEvaluationFromCandidate(selectedCandidate)
  const selectedCandidateResumeId = selectedCandidate?.resume_id ?? null
  const selectedRunItems = !selectedCandidateResumeId
    ? []
    : runs
        .flatMap((run) =>
          (run.items ?? [])
            .filter((item) => item.resume_id === selectedCandidateResumeId)
            .map((item) => ({ ...item, run_status: run.status, run_trigger: run.trigger })),
        )
        .sort((left, right) => new Date(right.updated_at ?? 0).valueOf() - new Date(left.updated_at ?? 0).valueOf())

  const latestRunItem = selectedRunItems[0]
  const isBackendRunning =
    latestRunItem?.status === 'queued' ||
    latestRunItem?.status === 'running' ||
    latestRunItem?.run_status === 'running' ||
    latestRunItem?.run_status === 'queued'

  useEffect(() => {
    runsRef.current = runs
  }, [runs])

  useEffect(() => {
    selectedResumeIdRef.current = selectedCandidateResumeId
  }, [selectedCandidateResumeId])

  useEffect(() => {
    if (selectedCandidate?.resume_id) {
      setSelectedResumeId(selectedCandidate.resume_id)
    }
  }, [selectedCandidate, setSelectedResumeId])

  const refreshRoleInsights = () => {
    queryClient.invalidateQueries({ queryKey: ['overview', resolvedJobId] })
    queryClient.invalidateQueries({ queryKey: ['scores', resolvedJobId] })
    queryClient.invalidateQueries({ queryKey: ['skills', resolvedJobId] })
    queryClient.invalidateQueries({ queryKey: ['job-monitors', resolvedJobId] })
  }

  const reviewMutation = useMutation({
    mutationFn: (payload) => reviewApi.create(payload),
    onSuccess: (_, payload) => {
      notify({
        title: 'Review saved',
        description:
          payload.decision === 'needs_more'
            ? 'The candidate was marked for follow-up analysis.'
            : `The candidate was ${payload.decision}.`,
        variant: 'success',
      })
      queryClient.invalidateQueries({ queryKey: ['job-candidates', resolvedJobId] })
      queryClient.invalidateQueries({ queryKey: ['analysis-runs', resolvedJobId] })
      refreshRoleInsights()
    },
    onError: (error) => {
      notify({
        title: 'Review failed',
        description: error?.response?.data?.detail ?? error?.message ?? 'The review could not be saved.',
        variant: 'danger',
      })
    },
  })

  const compareMutation = useMutation({
    mutationFn: (resumeIds) =>
      compareApi.compare({
        job_id: selectedJob?.id,
        resume_ids: resumeIds,
      }),
    onSuccess: (result) => {
      setCompareOutput({
        jobId: selectedJob?.id,
        evaluationId: selectedEvaluation?.id ?? null,
        data: result,
      })
      notify({
        title: 'Comparison ready',
        description: 'The top-ranked candidates were compared for this role.',
        variant: 'success',
      })
    },
    onError: (error) => {
      notify({
        title: 'Comparison failed',
        description: error?.response?.data?.detail ?? error?.message ?? 'Candidate comparison could not be generated.',
        variant: 'danger',
      })
    },
  })

  const analyzeMutation = useMutation({
    mutationFn: ({ resumeId, jobId }) => resumeApi.analyze(resumeId, jobId),
    onMutate: ({ resumeId }) => {
      setAnalysisEvents((prev) => ({ ...prev, [resumeId]: [] }))
    },
    onSuccess: () => {
      notify({
        title: 'Analysis started',
        description: 'Candidate analysis has been queued.',
        variant: 'success',
      })
      queryClient.invalidateQueries({ queryKey: ['job-candidates', resolvedJobId] })
      queryClient.invalidateQueries({ queryKey: ['analysis-runs', resolvedJobId] })
    },
    onError: (error) => {
      notify({
        title: 'Analysis failed',
        description: error?.response?.data?.detail ?? error?.message ?? 'Could not start analysis.',
        variant: 'danger',
      })
    },
  })

  const topRankedResumeIds = sortedCandidates
    .map((candidate) => latestEvaluationFromCandidate(candidate))
    .filter(Boolean)
    .sort((left, right) => (right.match_score ?? 0) - (left.match_score ?? 0))
    .slice(0, 3)
    .map((evaluation) => evaluation.resume_id)

  return (
    <div className="page page--review">
      <section className="panel review-toolbar">
        <div>
          <div className="eyebrow">Review scope</div>
          <h3>{selectedJob?.title ?? 'Select a role to review candidates'}</h3>
          <p className="muted">
            Review stays scoped to one role at a time so evidence, scores, and reviewer actions do not bleed across jobs.
          </p>
        </div>
        <div className="review-toolbar__controls">
          <select className="input input--select" value={resolvedJobId ?? ''} onChange={(event) => setSelectedJobId(event.target.value)} disabled={!jobs.length}>
            {jobs.map((job) => (
              <option key={job.id} value={job.id}>
                {formatJobLabel(job)}
              </option>
            ))}
          </select>
          <span className="status-pill">{sortedCandidates.length} pooled candidates</span>
          <button
            className="primary-button"
            disabled={topRankedResumeIds.length === 0 || compareMutation.isPending}
            onClick={() => {
              if (topRankedResumeIds.length === 0) {
                notify({
                  title: 'No candidates',
                  description: 'Analyze at least one candidate to enable comparison.',
                  variant: 'warning',
                })
                return
              }
              compareMutation.mutate(topRankedResumeIds)
            }}
          >
            {compareMutation.isPending ? 'Comparing...' : `Compare top ${Math.min(3, Math.max(1, topRankedResumeIds.length))}`}
          </button>
        </div>
      </section>

      {compareOutput?.jobId === resolvedJobId && (
        <section className="panel">
          <div className="panel__header">
            <div>
              <div className="eyebrow">Role Comparison</div>
              <h3>Top Candidates Snapshot</h3>
            </div>
            <button className="ghost-button" onClick={() => setCompareOutput(null)}>
              Dismiss
            </button>
          </div>
          <div className="table-shell table-shell--spacious">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Candidate</th>
                  <th>Match Score</th>
                  <th>Strengths</th>
                  <th>Gaps</th>
                </tr>
              </thead>
              <tbody>
                {(compareOutput.data.candidates ?? []).map((c, i) => (
                  <tr key={i}>
                    <td><strong>{c.candidate_name}</strong></td>
                    <td>
                      <span className="status-pill status-pill--success">
                        {Math.round(c.score ?? 0)}%
                      </span>
                    </td>
                    <td className="data-table__wide">
                      <p className="muted compare-table-text">
                        {(c.strengths ?? []).join(', ') || 'None identified'}
                      </p>
                    </td>
                    <td className="data-table__wide">
                      <p className="muted compare-table-text">
                        {(c.gaps ?? []).join(', ') || 'None identified'}
                      </p>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <div className="master-detail-layout">
        <section className="panel review-queue">
          <div className="panel__header panel__header--stack">
            <div className="panel__header-copy">
              <div className="eyebrow">Review queue</div>
              <h3>Priority candidates</h3>
            </div>
            <div className="tabs review-queue__tabs">
              <button
                className={`tab-button ${activeTab === 'all' ? 'tab-button--active' : ''}`}
                onClick={() => setActiveTab('all')}
              >
                All ({sortedCandidates.length})
              </button>
              <button
                className={`tab-button ${activeTab === 'pending' ? 'tab-button--active' : ''}`}
                onClick={() => setActiveTab('pending')}
              >
                Pending ({sortedCandidates.filter(c => (latestEvaluationFromCandidate(c)?.reviewer_status ?? 'pending') === 'pending').length})
              </button>
              <button
                className={`tab-button ${activeTab === 'approved' ? 'tab-button--active' : ''}`}
                onClick={() => setActiveTab('approved')}
              >
                Approved ({sortedCandidates.filter(c => (latestEvaluationFromCandidate(c)?.reviewer_status) === 'approved').length})
              </button>
              <button
                className={`tab-button ${activeTab === 'rejected' ? 'tab-button--active' : ''}`}
                onClick={() => setActiveTab('rejected')}
              >
                Rejected ({sortedCandidates.filter(c => (latestEvaluationFromCandidate(c)?.reviewer_status) === 'rejected').length})
              </button>
            </div>
          </div>
          <div className="review-queue__list">
            {filteredCandidates.map((candidate) => {
              const evaluation = latestEvaluationFromCandidate(candidate)
              const reviewerStatus = evaluation?.reviewer_status ?? 'pending'
              let statusClass = ''
              if (reviewerStatus === 'approved') statusClass = 'review-row--approved'
              else if (reviewerStatus === 'rejected') statusClass = 'review-row--rejected'
              else if (reviewerStatus === 'needs_more') statusClass = 'review-row--needs-more'

              return (
                <button
                  className={`review-row ${candidate.id === effectiveSelectedCandidateId ? 'review-row--active' : ''} ${statusClass}`}
                  key={candidate.id}
                  onClick={() => setSelectedCandidateId(candidate.id)}
                >
                  <div>
                    <strong>{candidate.resume.parsed_data?.name ?? candidate.resume.filename}</strong>
                    <div className="muted">
                      {candidate.stage} | {evaluation?.recommendation ?? 'awaiting analysis'}
                    </div>
                  </div>
                  <div className="status-row">
                    <span className="status-pill">{Math.round(evaluation?.match_score ?? 0)}%</span>
                    {evaluation?.reviewer_status && <span className={`status-pill status-pill--${reviewerStatus.replace('_', '-')}`}>{evaluation.reviewer_status}</span>}
                  </div>
                </button>
              )
            })}
            {filteredCandidates.length === 0 && sortedCandidates.length > 0 && (
              <p className="muted">No candidates found for the {activeTab} status.</p>
            )}
            {sortedCandidates.length === 0 && <p className="muted">Add candidates to this role and run analysis to populate the review queue.</p>}
          </div>
        </section>

        <aside className={`panel review-detail ${selectedEvaluation && selectedEvaluation.reviewer_status !== 'pending' ? `review-detail--${selectedEvaluation.reviewer_status.replace('_', '-')}` : ''}`}>
          <div className="panel__header">
            <div>
              <div className="eyebrow">Reviewer workspace</div>
              <h3 className="title-with-badge review-detail__title">
                {selectedCandidate?.resume.parsed_data?.name ?? selectedCandidate?.resume.filename ?? 'No candidate selected'}
                {selectedEvaluation && selectedEvaluation.reviewer_status !== 'pending' && (
                  <span className={`status-pill review-detail__status status-pill--${selectedEvaluation.reviewer_status.replace('_', '-')}`}>
                    {selectedEvaluation.reviewer_status.toUpperCase()}
                  </span>
                )}
              </h3>
              <p className="muted">{selectedJob?.title ?? 'Job scope not selected'}</p>
            </div>
            {selectedEvaluation &&
              selectedEvaluation.status === 'complete' &&
              !isBackendRunning &&
              !analyzeMutation.isPending && (
                <span className="status-pill status-pill--success status-pill--lg review-score-pill">{Math.round(selectedEvaluation.match_score ?? 0)}%</span>
              )}
          </div>

          {selectedEvaluation &&
          selectedEvaluation.status === 'complete' &&
          !isBackendRunning &&
          !analyzeMutation.isPending ? (
            <div className="evaluation-stagger" key={selectedEvaluation.id}>
              <p className="summary-text evaluation-stagger__block">{selectedEvaluation.experience_summary}</p>
              <div className="dimension-grid evaluation-stagger__block">
                {Object.entries(selectedEvaluation.dimension_scores ?? {}).map(([key, value]) => (
                  <div className="dimension-card" key={key}>
                    <div className="eyebrow">{key.replaceAll('_', ' ')}</div>
                    <strong>{Math.round(value.score ?? 0)}%</strong>
                    <p className="muted">{value.summary}</p>
                  </div>
                ))}
              </div>
              <div className="chip-row evaluation-stagger__block">
                {(selectedEvaluation.structured_output?.strengths ?? []).map((item) => (
                  <span className="chip" key={item}>
                    {item}
                  </span>
                ))}
              </div>

              <div className="callout evaluation-stagger__block">
                <strong>Gaps</strong>
                <p>{(selectedEvaluation.structured_output?.gaps ?? []).join(', ') || 'No major gaps noted.'}</p>
              </div>

              {(selectedEvaluation.anomalies ?? []).length > 0 && (
                <div className="callout callout--warning evaluation-stagger__block">
                  <strong>Risk flags</strong>
                  <p>{selectedEvaluation.anomalies.join(', ')}</p>
                </div>
              )}

              <div className="evidence-list evaluation-stagger__block">
                {(selectedEvaluation.evidence_claims ?? []).slice(0, 6).map((claim) => (
                  <div className="evidence-card" key={claim.id}>
                    <strong>{claim.title}</strong>
                    <p>{claim.summary}</p>
                    {(claim.citations ?? []).length > 0 && (
                      <div className="chip-row">
                        {claim.citations.slice(0, 2).map((citation, index) => (
                          <span className="chip" key={`${claim.id}-${index}`}>
                            {citation.section ?? citation.source_type}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>

              <div className="detail-actions evaluation-stagger__block">
                <button
                  className="ghost-button"
                  disabled={reviewMutation.isPending}
                  onClick={() =>
                    reviewMutation.mutate({
                      evaluation_id: selectedEvaluation.id,
                      decision: 'needs_more',
                      reviewer_note: 'Deepen risk review',
                      additional_analysis_prompt: 'Focus on leadership scope, measurable impact, and any timeline ambiguity.',
                      reviewer_id: 'human_reviewer',
                    })
                  }
                >
                  Request more analysis
                </button>
                <button
                  className="approve-button"
                  disabled={reviewMutation.isPending}
                  onClick={() =>
                    reviewMutation.mutate({
                      evaluation_id: selectedEvaluation.id,
                      decision: 'approved',
                      reviewer_note: 'Approved in review workspace',
                      reviewer_id: 'human_reviewer',
                    })
                  }
                >
                  Approve
                </button>
                <button
                  className="reject-button"
                  disabled={reviewMutation.isPending}
                  onClick={() =>
                    reviewMutation.mutate({
                      evaluation_id: selectedEvaluation.id,
                      decision: 'rejected',
                      reviewer_note: 'Rejected in review workspace',
                      reviewer_id: 'human_reviewer',
                    })
                  }
                >
                  Reject
                </button>
              </div>
            </div>
          ) : selectedCandidate ? (
            <AnalysisPendingView 
              candidate={selectedCandidate} 
              events={analysisEvents[selectedCandidate.resume_id] ?? []}
              jobId={resolvedJobId}
              analyzeMutation={analyzeMutation}
              isBackendRunning={isBackendRunning}
            />
          ) : (
            <div className="empty-state empty-state--spaced">
              <p className="muted">Select a candidate to view their evaluation.</p>
            </div>
          )}

          {selectedCandidate && (
            <>
              <section className="run-list">
                <div className="eyebrow">Candidate analysis history</div>
                {selectedRunItems.map((item) => (
                  <div className="run-card" key={`${item.analysis_run_id}-${item.id}`}>
                    <strong>{item.run_trigger.replace('_', ' ')}</strong>
                    <span className="muted">{item.summary ?? 'No summary captured.'}</span>
                    <span className={`status-pill ${item.status === 'completed' ? 'status-pill--success' : 'status-pill--warning'}`}>
                      {item.status}
                    </span>
                  </div>
                ))}
                {selectedRunItems.length === 0 && <p className="muted">No historical runs recorded for this candidate yet.</p>}
              </section>

              <section className="panel document-preview-card">
                <div className="eyebrow">Original Document</div>
                <p className="muted document-preview-card__copy">
                  View the source PDF to check formatting, links, and complete history.
                </p>
                <a
                  href={`/api/resumes/${selectedCandidate.resume_id}/pdf`}
                  target="_blank"
                  rel="noreferrer"
                  className="secondary-button document-preview-card__link"
                >
                  Open Resume PDF
                </a>
              </section>
            </>
          )}
        </aside>
      </div>
    </div>
  )
}

function stepBadgeForType(type) {
  if (type === 'tool_call') return { label: 'Tool', className: 'agent-step__badge' }
  if (type === 'thinking') return { label: 'Thought', className: 'agent-step__badge agent-step__badge--thought' }
  if (type === 'observation') return { label: 'Result', className: 'agent-step__badge agent-step__badge--observe' }
  if (type === 'warning') return { label: 'Flag', className: 'agent-step__badge agent-step__badge--warn' }
  if (type === 'complete') return { label: 'Done', className: 'agent-step__badge agent-step__badge--done' }
  return null
}

function AgentStepLine({ event, isLast, isComplete }) {
  const badge = stepBadgeForType(event.type)
  // Icons mapping based on event type
  const getIcon = () => {
    if (isComplete) {
      return (
        <svg className="agent-step__icon agent-step__icon--success" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
        </svg>
      )
    }
    if (isLast) {
      return (
        <svg className="agent-step__icon agent-step__icon--spin" fill="none" viewBox="0 0 24 24">
          <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
          <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
        </svg>
      )
    }
    return (
      <div className="agent-step__icon-dot" />
    )
  }

  return (
    <div className={`agent-step ${isLast && !isComplete ? 'agent-step--active' : ''} ${isComplete ? 'agent-step--completed' : ''}`}>
      <div className="agent-step__indicator">
        {getIcon()}
      </div>
      <div className="agent-step__content">
        <span className="agent-step__message">{event.message}</span>
        {badge && <span className={badge.className}>{badge.label}</span>}
      </div>
    </div>
  )
}

function AnalysisPendingView({ candidate, events, jobId, analyzeMutation, isBackendRunning }) {
  const isRunning = events.length > 0 || analyzeMutation.isPending || isBackendRunning
  const listRef = useRef(null)

  useEffect(() => {
    if (listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight
    }
  }, [events, analyzeMutation.isPending])

  if (!isRunning) {
    return (
      <div className="empty-state empty-state--spaced">
        <p className="muted">
          Run an analysis for the selected role to unlock evidence, dimension scores, and comparison output.
        </p>
        <button
          className="primary-button"
          style={{ marginTop: 16 }}
          disabled={analyzeMutation.isPending}
          onClick={() => analyzeMutation.mutate({ resumeId: candidate.resume_id, jobId })}
        >
          Run Analysis
        </button>
      </div>
    )
  }

  const isComplete = !analyzeMutation.isPending && events.length > 0 && events[events.length - 1]?.type === 'complete'

  return (
    <div className="analysis-stream">
      <div className="analysis-stream__header">
        <div className="eyebrow">Agent Analysis</div>
        <h3>Evaluating Candidate</h3>
        <p className="muted">
          Steps stream in as the agent loads the profile, scores fit, then writes the assessment. Long gaps usually mean the
          language model is drafting the final write-up.
        </p>
      </div>
      <div
        className="agent-steps-container"
        ref={listRef}
        role="status"
        aria-live="polite"
        aria-relevant="additions"
        aria-busy={!isComplete}
      >
        {events.length === 0 ? (
          <div className="agent-step agent-step--active">
            <div className="agent-step__indicator">
              <svg className="agent-step__icon agent-step__icon--spin" fill="none" viewBox="0 0 24 24">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
              </svg>
            </div>
            <div className="agent-step__content">
              <span className="agent-step__message">Waking up analysis agent...</span>
            </div>
          </div>
        ) : (
          events.map((evt, idx) => (
            <AgentStepLine
              key={`${evt.timestamp ?? 'step'}-${idx}-${evt.type}-${evt.message?.slice?.(0, 24) ?? ''}`}
              event={evt}
              isLast={idx === events.length - 1}
              isComplete={isComplete || idx < events.length - 1}
            />
          ))
        )}
      </div>
    </div>
  )
}
