import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { useToast } from '../components/toastContext'
import { jobApi, resumeApi } from '../api/client'
import { activeRun, formatJobLabel, resolveJobSelection, runItemForResume } from '../lib/jobScope'
import { formatExperienceYears, parseExperienceYears } from '../lib/resumeFormatting'
import { useUiStore } from '../store/uiStore'

const stageOptions = ['sourced', 'screening', 'shortlist', 'interview', 'offer']

function scoreForCandidate(candidate) {
  return candidate.latest_evaluation?.match_score ?? -1
}

function recommendationForCandidate(candidate) {
  return candidate.latest_evaluation?.recommendation ?? 'awaiting analysis'
}

function sortCandidates(candidates, sortKey) {
  const items = [...candidates]
  items.sort((left, right) => {
    if (sortKey === 'name_asc') {
      return (left.resume.parsed_data?.name ?? left.resume.filename).localeCompare(
        right.resume.parsed_data?.name ?? right.resume.filename,
      )
    }
    if (sortKey === 'stage_asc') {
      return stageOptions.indexOf(left.stage) - stageOptions.indexOf(right.stage)
    }
    return scoreForCandidate(right) - scoreForCandidate(left)
  })
  return items
}

function sortResumes(resumes, sortKey) {
  const items = [...resumes]
  items.sort((left, right) => {
    if (sortKey === 'name_asc') {
      return (left.parsed_data?.name ?? left.filename).localeCompare(
        right.parsed_data?.name ?? right.filename,
      )
    }
    if (sortKey === 'years_desc') {
      return parseExperienceYears(right.parsed_data?.years_experience) - parseExperienceYears(left.parsed_data?.years_experience)
    }
    return new Date(right.upload_timestamp ?? 0).valueOf() - new Date(left.upload_timestamp ?? 0).valueOf()
  })
  return items
}

export function DashboardPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { notify } = useToast()
  const setSelectedResumeId = useUiStore((state) => state.setSelectedResumeId)
  const selectedJobId = useUiStore((state) => state.selectedJobId)
  const [workflowEvents, setWorkflowEvents] = useState([])
  const [activeTab, setActiveTab] = useState('pool')
  const [outreachDraft, setOutreachDraft] = useState(null)
  const [candidateSort, setCandidateSort] = useState('match_desc')
  const [librarySort, setLibrarySort] = useState('recent_desc')
  const [selectedCandidateIds, setSelectedCandidateIds] = useState([])
  const [selectedLibraryResumeIds, setSelectedLibraryResumeIds] = useState([])
  const [candidatePagination, setCandidatePagination] = useState({
    key: 'initial',
    page: 1,
  })

  const { data: jobs = [] } = useQuery({ queryKey: ['jobs'], queryFn: jobApi.list, refetchInterval: 10000 })
  const resolvedJobId = resolveJobSelection(jobs, selectedJobId)
  const selectedJob = jobs.find((job) => job.id === resolvedJobId) ?? null
  const { data: candidates = [] } = useQuery({
    queryKey: ['job-candidates', resolvedJobId],
    queryFn: () => jobApi.listCandidates(resolvedJobId),
    enabled: Boolean(resolvedJobId),
    refetchInterval: 4000,
  })
  const { data: runs = [] } = useQuery({
    queryKey: ['analysis-runs', resolvedJobId],
    queryFn: () => jobApi.listRuns(resolvedJobId),
    enabled: Boolean(resolvedJobId),
    refetchInterval: 4000,
  })
  const { data: resumes = [] } = useQuery({ queryKey: ['resumes'], queryFn: resumeApi.list, refetchInterval: 5000 })

  const refreshRoleInsights = () => {
    queryClient.invalidateQueries({ queryKey: ['overview', resolvedJobId] })
    queryClient.invalidateQueries({ queryKey: ['skills', resolvedJobId] })
    queryClient.invalidateQueries({ queryKey: ['scores', resolvedJobId] })
    queryClient.invalidateQueries({ queryKey: ['job-monitors', resolvedJobId] })
  }

  const appendWorkflowEvent = ({ title, detail, status }) => {
    setWorkflowEvents((previous) => [
      {
        id: crypto.randomUUID(),
        title,
        detail,
        status,
      },
      ...previous,
    ].slice(0, 8))
  }

  const resumeName = (resumeId) => {
    const resume = resumes.find((item) => item.id === resumeId)
    return resume?.parsed_data?.name ?? resume?.filename ?? 'Candidate'
  }

  const candidateName = (candidateId) => {
    const candidate = candidates.find((item) => item.id === candidateId)
    return candidate?.resume.parsed_data?.name ?? candidate?.resume.filename ?? 'Candidate'
  }

  const addMutation = useMutation({
    mutationFn: (resumeIds) =>
      jobApi.addCandidates(resolvedJobId, { resume_ids: resumeIds, source: 'library' }),
    onMutate: (resumeIds) => {
      appendWorkflowEvent({
        title: 'Candidate add queued',
        detail: `Adding ${resumeIds.length} resume${resumeIds.length === 1 ? '' : 's'} to ${selectedJob?.title ?? 'the current role'}.`,
        status: 'warning',
      })
    },
    onSuccess: (_, resumeIds) => {
      appendWorkflowEvent({
        title: 'Candidate added',
        detail: `${resumeIds.length} candidate${resumeIds.length === 1 ? '' : 's'} joined the role pool.`,
        status: 'success',
      })
      notify({
        title: 'Candidates added',
        description: `${resumeIds.length} resume${resumeIds.length === 1 ? '' : 's'} added to ${selectedJob?.title ?? 'the role'}.`,
        variant: 'success',
      })
      setSelectedLibraryResumeIds([])
      queryClient.invalidateQueries({ queryKey: ['job-candidates', resolvedJobId] })
      queryClient.invalidateQueries({ queryKey: ['resumes'] })
      refreshRoleInsights()
    },
    onError: (error, resumeIds) => {
      appendWorkflowEvent({
        title: 'Candidate add failed',
        detail: error?.message ?? `I could not add ${resumeIds.length} resumes to the role pool.`,
        status: 'error',
      })
      notify({
        title: 'Candidate add failed',
        description: error?.message ?? 'The selected resumes could not be added to the role pool.',
        variant: 'danger',
      })
    },
  })

  const updateCandidateMutation = useMutation({
    mutationFn: ({ candidateId, payload }) => jobApi.updateCandidate(resolvedJobId, candidateId, payload),
    onMutate: ({ candidateId, payload }) => {
      appendWorkflowEvent({
        title: 'Stage update queued',
        detail: `Moving ${candidateName(candidateId)} to ${payload.stage}.`,
        status: 'warning',
      })
    },
    onSuccess: (_, variables) => {
      appendWorkflowEvent({
        title: 'Stage updated',
        detail: `${candidateName(variables.candidateId)} is now in ${variables.payload.stage}.`,
        status: 'success',
      })
      notify({
        title: 'Stage updated',
        description: `${candidateName(variables.candidateId)} moved to ${variables.payload.stage}.`,
        variant: 'success',
      })
      queryClient.invalidateQueries({ queryKey: ['job-candidates', resolvedJobId] })
      refreshRoleInsights()
    },
    onError: (error, variables) => {
      appendWorkflowEvent({
        title: 'Stage update failed',
        detail: error?.message ?? `I could not update ${candidateName(variables.candidateId)}.`,
        status: 'error',
      })
      notify({
        title: 'Stage update failed',
        description: error?.message ?? `I could not update ${candidateName(variables.candidateId)}.`,
        variant: 'danger',
      })
    },
  })

  const removeCandidateMutation = useMutation({
    mutationFn: (candidateId) => jobApi.removeCandidate(resolvedJobId, candidateId),
    onMutate: (candidateId) => {
      appendWorkflowEvent({
        title: 'Candidate removal queued',
        detail: `Removing ${candidateName(candidateId)} from ${selectedJob?.title ?? 'the role'}.`,
        status: 'warning',
      })
    },
    onSuccess: (_, candidateId) => {
      appendWorkflowEvent({
        title: 'Candidate removed',
        detail: `${candidateName(candidateId)} was removed from the active role pool.`,
        status: 'success',
      })
      notify({
        title: 'Candidate removed',
        description: `${candidateName(candidateId)} was removed from ${selectedJob?.title ?? 'the role'}.`,
        variant: 'success',
      })
      setSelectedCandidateIds((current) => current.filter((id) => id !== candidateId))
      queryClient.invalidateQueries({ queryKey: ['job-candidates', resolvedJobId] })
      queryClient.invalidateQueries({ queryKey: ['resumes'] })
      refreshRoleInsights()
    },
    onError: (error, candidateId) => {
      appendWorkflowEvent({
        title: 'Candidate removal failed',
        detail: error?.message ?? `I could not remove ${candidateName(candidateId)}.`,
        status: 'error',
      })
      notify({
        title: 'Candidate removal failed',
        description: error?.message ?? `I could not remove ${candidateName(candidateId)}.`,
        variant: 'danger',
      })
    },
  })

  const analyzeMutation = useMutation({
    mutationFn: (resumeIds) =>
      jobApi.createRun(resolvedJobId, {
        resume_ids: resumeIds,
        trigger: resumeIds.length > 1 ? 'role_batch' : 'single_candidate',
      }),
    onMutate: (resumeIds) => {
      appendWorkflowEvent({
        title: 'Analysis queued',
        detail:
          resumeIds.length > 1
            ? `Queueing ${resumeIds.length} candidates for ${selectedJob?.title ?? 'the current role'}.`
            : `Queueing analysis for ${resumeName(resumeIds[0])}.`,
        status: 'warning',
      })
    },
    onSuccess: (run, resumeIds) => {
      appendWorkflowEvent({
        title: 'Analysis run created',
        detail:
          resumeIds.length > 1
            ? `Run ${run?.id?.slice?.(0, 6) ?? 'queued'} is tracking ${run?.total_candidates ?? resumeIds.length} candidates.`
            : `${resumeName(resumeIds[0])} is now queued for role-specific analysis.`,
        status: 'success',
      })
      notify({
        title: 'Analysis queued',
        description:
          resumeIds.length > 1
            ? `${resumeIds.length} candidates were queued for analysis.`
            : `${resumeName(resumeIds[0])} was queued for role-specific analysis.`,
        variant: 'success',
        action: {
          label: 'Open Review Workspace',
          onClick: () => {
            if (resumeIds.length === 1) {
              setSelectedResumeId(resumeIds[0])
            }
            navigate('/review')
          },
        },
      })
      setSelectedCandidateIds([])
      queryClient.invalidateQueries({ queryKey: ['analysis-runs', resolvedJobId] })
      queryClient.invalidateQueries({ queryKey: ['job-candidates', resolvedJobId] })
      queryClient.invalidateQueries({ queryKey: ['resumes'] })
      refreshRoleInsights()
    },
    onError: (error, resumeIds) => {
      appendWorkflowEvent({
        title: 'Analysis failed to queue',
        detail:
          error?.message ??
          (resumeIds.length > 1
            ? 'I could not queue the role analysis run.'
            : `I could not queue analysis for ${resumeName(resumeIds[0])}.`),
        status: 'error',
      })
      notify({
        title: 'Analysis failed',
        description: error?.message ?? 'The analysis run could not be queued.',
        variant: 'danger',
      })
    },
  })

  const outreachMutation = useMutation({
    mutationFn: (candidateId) => jobApi.draftOutreach(resolvedJobId, candidateId),
    onSuccess: (draft) => {
      setOutreachDraft(draft)
      notify({
        title: 'Outreach draft ready',
        description: `Prepared a recruiter-ready draft for ${draft.candidate_name}.`,
        variant: 'success',
      })
    },
    onError: (error) => {
      notify({
        title: 'Outreach draft failed',
        description: error?.message ?? 'The outreach draft could not be prepared.',
        variant: 'danger',
      })
    },
  })

  const availableResumes = useMemo(() => {
    const candidateResumeIds = new Set(candidates.map((candidate) => candidate.resume_id))
    return resumes.filter((resume) => resume.parse_status === 'done' && !candidateResumeIds.has(resume.id))
  }, [candidates, resumes])

  const sortedCandidates = useMemo(
    () => sortCandidates(candidates, candidateSort),
    [candidateSort, candidates],
  )
  const candidatePageSize = 8
  const candidatePageCount = Math.max(1, Math.ceil(sortedCandidates.length / candidatePageSize))
  const candidatePaginationKey = `${resolvedJobId ?? 'none'}:${candidateSort}`
  const requestedCandidatePage =
    candidatePagination.key === candidatePaginationKey ? candidatePagination.page : 1
  const currentCandidatePage = Math.min(requestedCandidatePage, candidatePageCount)
  const paginatedCandidates = useMemo(() => {
    const start = (currentCandidatePage - 1) * candidatePageSize
    return sortedCandidates.slice(start, start + candidatePageSize)
  }, [candidatePageSize, currentCandidatePage, sortedCandidates])
  const sortedAvailableResumes = useMemo(
    () => sortResumes(availableResumes, librarySort),
    [availableResumes, librarySort],
  )

  const activeRoleRun = activeRun(runs)
  const pendingStageCandidateId = updateCandidateMutation.isPending ? updateCandidateMutation.variables?.candidateId : null
  const pendingRunResumeIds = new Set(analyzeMutation.isPending ? analyzeMutation.variables ?? [] : [])
  const pendingAddResumeIds = new Set(addMutation.isPending ? addMutation.variables ?? [] : [])
  const pendingRemoveCandidateId = removeCandidateMutation.isPending ? removeCandidateMutation.variables : null
  const validSelectedCandidateIds = selectedCandidateIds.filter((candidateId) =>
    sortedCandidates.some((candidate) => candidate.id === candidateId),
  )
  const validSelectedLibraryResumeIds = selectedLibraryResumeIds.filter((resumeId) =>
    sortedAvailableResumes.some((resume) => resume.id === resumeId),
  )
  const visibleCandidateIds = paginatedCandidates.map((candidate) => candidate.id)
  const allLibraryResumeIds = sortedAvailableResumes.map((resume) => resume.id)
  const allCandidatesSelected =
    visibleCandidateIds.length > 0 &&
    visibleCandidateIds.every((id) => validSelectedCandidateIds.includes(id))
  const allLibrarySelected = allLibraryResumeIds.length > 0 && allLibraryResumeIds.every((id) => validSelectedLibraryResumeIds.includes(id))

  const copyOutreachDraft = async () => {
    if (!outreachDraft) return
    if (typeof navigator === 'undefined' || typeof navigator.clipboard?.writeText !== 'function') {
      notify({
        title: 'Clipboard unavailable',
        description: 'The browser does not allow copying here. Copy the outreach draft manually from the modal.',
        variant: 'danger',
      })
      return
    }

    try {
      await navigator.clipboard.writeText(`${outreachDraft.subject}\n\n${outreachDraft.body}`)
      notify({
        title: 'Outreach copied',
        description: `Copied the outreach draft for ${outreachDraft.candidate_name}.`,
        variant: 'success',
      })
    } catch {
      notify({
        title: 'Clipboard unavailable',
        description: 'The browser blocked copying the outreach draft. Copy it manually from the modal.',
        variant: 'danger',
      })
    }
  }

  return (
    <div className="page dashboard-page">
      <div className="tabs dashboard-tabs">
        <button
          className={`tab-button dashboard-tab-button ${activeTab === 'overview' ? 'tab-button--active' : ''}`}
          onClick={() => setActiveTab('overview')}
        >
          Overview & Activity
        </button>
        <button
          className={`tab-button dashboard-tab-button ${activeTab === 'pool' ? 'tab-button--active' : ''}`}
          onClick={() => setActiveTab('pool')}
        >
          Candidate Pool ({candidates.length})
        </button>
        <button
          className={`tab-button dashboard-tab-button ${activeTab === 'library' ? 'tab-button--active' : ''}`}
          onClick={() => setActiveTab('library')}
        >
          Available Library Resumes ({availableResumes.length})
        </button>
      </div>

      {activeTab === 'overview' && (
        <div className="dashboard-tab-panel">
          <section className="panel hero-panel">
            <div className="eyebrow">Candidate workflow</div>
              <h2>{selectedJob ? `${selectedJob.title} candidate pool` : 'Select a role to manage candidates'}</h2>
              <p className="muted">
                Manage the role in a recruiter-scale table, run analysis in bulk, and move from review to outreach without leaving the workspace.
              </p>
              <div className="stats-grid">
                <Metric title="In pool" value={candidates.length} />
                <Metric
                  title="Analyzed"
                  value={candidates.filter((candidate) => candidate.latest_evaluation?.status === 'complete').length}
                />
                <Metric
                  title="Needs review"
                  value={
                    candidates.filter((candidate) =>
                      ['pending', 'flagged', 'needs_more'].includes(candidate.latest_evaluation?.reviewer_status),
                    ).length
                  }
                />
                <Metric title="Run status" value={analyzeMutation.isPending ? 'queueing' : activeRoleRun?.status ?? 'idle'} />
              </div>
            </section>

            <section className="panel">
              <div className="panel__header">
                <div>
                  <div className="eyebrow">Role context</div>
                  <h3>{selectedJob?.title ?? 'Create a role to begin'}</h3>
                </div>
                {selectedJob && (
                  <button
                    className="primary-button"
                    onClick={() => analyzeMutation.mutate(candidates.map((candidate) => candidate.resume_id))}
                    disabled={analyzeMutation.isPending || candidates.length === 0}
                  >
                    {analyzeMutation.isPending ? 'Queueing analysis...' : 'Analyze role pool'}
                  </button>
                )}
              </div>
              <p className="summary-text">{selectedJob?.description_text ?? 'No active job descriptions yet.'}</p>
              {selectedJob && (
                <div className="chip-row">
                  {(selectedJob.required_skills ?? []).map((skill) => (
                    <span className="chip" key={skill}>
                      {skill}
                    </span>
                  ))}
                </div>
              )}
              {selectedJob && (
                <p className="helper-text">
                  Current role label: <strong>{formatJobLabel(selectedJob)}</strong>
                </p>
              )}
              {activeRoleRun && (
                <div
                  className={`inline-alert inline-alert--split ${
                    activeRoleRun.status === 'completed' ? 'inline-alert--success' : 'inline-alert--warning'
                  }`}
                >
                  <div className="inline-alert__body">
                    <strong>{activeRoleRun.status === 'completed' ? 'Analysis Complete' : 'Analysis In Progress'}</strong>
                    <p className="inline-alert__detail">
                      Latest run: {activeRoleRun.status} with {activeRoleRun.completed_candidates}/{activeRoleRun.total_candidates} candidates processed.
                    </p>
                  </div>
                  <button
                    className={activeRoleRun.status === 'completed' ? 'primary-button' : 'secondary-button'}
                    onClick={() => navigate('/review')}
                  >
                    Open Review Workspace
                  </button>
                </div>
              )}
            </section>

            <section className="panel">
              <div className="panel__header">
                <div>
                  <div className="eyebrow">Workflow activity</div>
                  <h3>Visible recruiter actions</h3>
                </div>
                <span className="status-pill">{workflowEvents.length > 0 ? `${workflowEvents.length} recent updates` : 'idle'}</span>
              </div>
              <div className="run-list">
                {workflowEvents.map((event) => (
                  <div
                    className={`run-card ${
                      event.status === 'success'
                        ? 'run-card--success'
                        : event.status === 'error'
                          ? 'run-card--danger'
                          : 'run-card--warning'
                    }`}
                    key={event.id}
                  >
                    <strong>{event.title}</strong>
                    <span className="muted">{event.detail}</span>
                    <span
                      className={`status-pill ${
                        event.status === 'success'
                          ? 'status-pill--success'
                          : event.status === 'error'
                            ? 'status-pill--danger'
                            : 'status-pill--warning'
                      }`}
                    >
                      {event.status}
                    </span>
                  </div>
                ))}
                {workflowEvents.length === 0 && (
                  <p className="muted">
                    Every stage change, analysis request, and role assignment will appear here so the workflow never feels silent.
                  </p>
                )}
              </div>
            </section>
          </div>
        )}

      {activeTab === 'pool' && (
        <section className="panel panel--full">
        <div className="panel__header">
          <div>
            <div className="eyebrow">Role candidate pool</div>
            <h3>Candidates intentionally assigned to this role</h3>
          </div>
          <div className="table-toolbar">
            <select
              className="input input--select"
              aria-label="Sort candidates"
              value={candidateSort}
              onChange={(event) => {
                const nextSort = event.target.value
                setCandidateSort(nextSort)
                setCandidatePagination({
                  key: `${resolvedJobId ?? 'none'}:${nextSort}`,
                  page: 1,
                })
              }}
            >
              <option value="match_desc">Sort by match</option>
              <option value="name_asc">Sort by name</option>
              <option value="stage_asc">Sort by stage</option>
            </select>
            <button
              className="ghost-button"
              disabled={validSelectedCandidateIds.length === 0 || analyzeMutation.isPending}
              onClick={() =>
                analyzeMutation.mutate(
                  sortedCandidates
                    .filter((candidate) => validSelectedCandidateIds.includes(candidate.id))
                    .map((candidate) => candidate.resume_id),
                )
              }
            >
              Analyze selected
            </button>
          </div>
        </div>
        {sortedCandidates.length > 0 ? (
          <>
            <div className="table-shell">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>
                      <input
                        type="checkbox"
                        aria-label="Select visible candidates"
                        checked={allCandidatesSelected}
                        onChange={(event) =>
                          setSelectedCandidateIds((current) =>
                            event.target.checked
                              ? Array.from(new Set([...current, ...visibleCandidateIds]))
                              : current.filter((id) => !visibleCandidateIds.includes(id)),
                          )
                        }
                      />
                    </th>
                    <th>Candidate</th>
                    <th>Stage</th>
                    <th>Match</th>
                    <th>Recommendation</th>
                    <th>Run</th>
                    <th>Evidence</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {paginatedCandidates.map((candidate) => {
                    const runItem = runItemForResume(runs, candidate.resume_id)
                    const isStageUpdating = pendingStageCandidateId === candidate.id
                    const isRunPending = pendingRunResumeIds.has(candidate.resume_id)
                    const isRemoving = pendingRemoveCandidateId === candidate.id
                    return (
                      <tr key={candidate.id}>
                        <td>
                          <input
                            type="checkbox"
                            aria-label={`Select ${
                              candidate.resume.parsed_data?.name ?? candidate.resume.filename
                            }`}
                            checked={validSelectedCandidateIds.includes(candidate.id)}
                            onChange={(event) =>
                              setSelectedCandidateIds((current) =>
                                event.target.checked
                                  ? Array.from(new Set([...current, candidate.id]))
                                  : current.filter((id) => id !== candidate.id),
                              )
                            }
                          />
                        </td>
                        <td>
                          <strong>{candidate.resume.parsed_data?.name ?? candidate.resume.filename}</strong>
                          <div className="muted">
                            {candidate.resume.parsed_data?.location ?? 'Location unknown'}
                          </div>
                        </td>
                        <td>
                          <select
                            className="input input--select"
                            aria-label={`Stage for ${
                              candidate.resume.parsed_data?.name ?? candidate.resume.filename
                            }`}
                            value={candidate.stage}
                            disabled={isStageUpdating || isRemoving}
                            onChange={(event) =>
                              updateCandidateMutation.mutate({
                                candidateId: candidate.id,
                                payload: { stage: event.target.value },
                              })
                            }
                          >
                            {stageOptions.map((stage) => (
                              <option key={stage} value={stage}>
                                {stage}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td>
                          <span className="status-pill">
                            {Math.round(
                              scoreForCandidate(candidate) < 0 ? 0 : scoreForCandidate(candidate),
                            )}
                            %
                          </span>
                          {isStageUpdating && <div className="helper-text">Updating stage...</div>}
                        </td>
                        <td>
                          <span className="status-pill">{recommendationForCandidate(candidate)}</span>
                        </td>
                        <td>
                          {isRunPending ? (
                            <span className="status-pill status-pill--warning">queueing run</span>
                          ) : runItem ? (
                            <span
                              className={`status-pill ${
                                runItem.status === 'completed'
                                  ? 'status-pill--success'
                                  : 'status-pill--warning'
                              }`}
                            >
                              {runItem.status}
                            </span>
                          ) : (
                            <span className="muted">idle</span>
                          )}
                        </td>
                        <td className="data-table__wide">
                          <div className="muted">
                            {candidate.latest_evaluation?.experience_summary ??
                              candidate.resume.parsed_data?.summary ??
                              'Ready to analyze for this role.'}
                          </div>
                        </td>
                        <td>
                          <div className="table-actions">
                            <button
                              className="ghost-button"
                              disabled={isRunPending || isRemoving}
                              onClick={() => analyzeMutation.mutate([candidate.resume_id])}
                            >
                              Analyze candidate
                            </button>
                            <button
                              className="ghost-button"
                              disabled={outreachMutation.isPending}
                              onClick={() => outreachMutation.mutate(candidate.id)}
                            >
                              Draft outreach
                            </button>
                            <button
                              className="ghost-button"
                              disabled={isRemoving}
                              onClick={() => {
                                setSelectedResumeId(candidate.resume_id)
                                navigate('/review')
                              }}
                            >
                              Open review
                            </button>
                            <button
                              className="ghost-button"
                              disabled={isRemoving}
                              onClick={() => removeCandidateMutation.mutate(candidate.id)}
                            >
                              {isRemoving ? 'Removing...' : 'Remove'}
                            </button>
                          </div>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            {candidatePageCount > 1 && (
              <div className="pagination-bar">
                <span className="muted">
                  Showing {(currentCandidatePage - 1) * candidatePageSize + 1}-
                  {Math.min(currentCandidatePage * candidatePageSize, sortedCandidates.length)} of{' '}
                  {sortedCandidates.length} candidates
                </span>
                <div className="pagination-controls">
                  <button
                    className="ghost-button"
                    disabled={currentCandidatePage === 1}
                    onClick={() =>
                      setCandidatePagination({
                        key: candidatePaginationKey,
                        page: Math.max(1, currentCandidatePage - 1),
                      })
                    }
                  >
                    Previous
                  </button>
                  <span className="status-pill">
                    Page {currentCandidatePage} / {candidatePageCount}
                  </span>
                  <button
                    className="ghost-button"
                    disabled={currentCandidatePage === candidatePageCount}
                    onClick={() =>
                      setCandidatePagination({
                        key: candidatePaginationKey,
                        page: Math.min(candidatePageCount, currentCandidatePage + 1),
                      })
                    }
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </>
        ) : (
          <div className="empty-state">
            <div className="eyebrow">Start here</div>
            <h4>Build the first role candidate pool</h4>
            <p className="muted">
              Add parsed resumes from the library to create a role-specific pool that can be analyzed, reviewed, and tracked without scope bleed.
            </p>
            <div className="empty-state__actions">
              <button className="primary-button" onClick={() => setActiveTab('library')}>
                Browse library to add candidates
              </button>
            </div>
          </div>
        )}
      </section>
      )}

      {activeTab === 'library' && (
        <section className="panel panel--full">
          <div className="panel__header">
            <div>
              <div className="eyebrow">Available resumes</div>
              <h3>Assign more candidates from the library</h3>
            </div>
            <div className="table-toolbar">
              <select
                className="input input--select"
                aria-label="Sort available resumes"
                value={librarySort}
                onChange={(event) => setLibrarySort(event.target.value)}
              >
              <option value="recent_desc">Sort by recent</option>
              <option value="name_asc">Sort by name</option>
              <option value="years_desc">Sort by experience</option>
            </select>
            <button
              className="primary-button"
              disabled={!resolvedJobId || validSelectedLibraryResumeIds.length === 0 || addMutation.isPending}
              onClick={() => addMutation.mutate(validSelectedLibraryResumeIds)}
            >
              Add selected to role
            </button>
          </div>
        </div>
        {sortedAvailableResumes.length > 0 ? (
          <div className="table-shell">
            <table className="data-table">
              <thead>
                <tr>
                  <th>
                    <input
                      type="checkbox"
                      aria-label="Select all available resumes"
                      checked={allLibrarySelected}
                      onChange={(event) =>
                        setSelectedLibraryResumeIds(event.target.checked ? allLibraryResumeIds : [])
                      }
                    />
                  </th>
                  <th>Resume</th>
                  <th>Experience</th>
                  <th>Status</th>
                  <th>Skills</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {sortedAvailableResumes.map((resume) => {
                  const isAdding = pendingAddResumeIds.has(resume.id)
                  return (
                    <tr key={resume.id}>
                      <td>
                        <input
                          type="checkbox"
                          aria-label={`Select ${resume.parsed_data?.name ?? resume.filename}`}
                          checked={validSelectedLibraryResumeIds.includes(resume.id)}
                          onChange={(event) =>
                            setSelectedLibraryResumeIds((current) =>
                              event.target.checked
                                ? Array.from(new Set([...current, resume.id]))
                                : current.filter((id) => id !== resume.id),
                            )
                          }
                        />
                      </td>
                      <td>
                        <strong>{resume.parsed_data?.name ?? resume.filename}</strong>
                        <div className="muted">{resume.parsed_data?.location ?? 'Location unknown'}</div>
                      </td>
                      <td>{formatExperienceYears(resume.parsed_data?.years_experience)}</td>
                      <td>
                        <span className="status-pill status-pill--success">{resume.parse_status}</span>
                      </td>
                      <td className="data-table__wide">
                        <div className="chip-row">
                          {(resume.parsed_data?.skills ?? []).slice(0, 5).map((skill) => (
                            <span className="chip" key={skill}>
                              {skill}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td>
                        <div className="table-actions">
                          <button
                            className="ghost-button"
                            onClick={() => {
                              setSelectedResumeId(resume.id)
                              navigate('/review')
                            }}
                          >
                            Inspect
                          </button>
                          <button
                            className="primary-button"
                            disabled={!resolvedJobId || isAdding}
                            onClick={() => addMutation.mutate([resume.id])}
                          >
                            {isAdding ? 'Adding...' : 'Add to role'}
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state">
            <div className="eyebrow">Library synced</div>
            <h4>No additional resumes are waiting</h4>
            <p className="muted">
              Every parsed resume is already assigned or there are no ready files yet. Upload more resumes to expand this role pool.
            </p>
            <div className="empty-state__actions">
              <button className="ghost-button" onClick={() => navigate('/library')}>
                Go to uploads
              </button>
            </div>
          </div>
        )}
      </section>
      )}

      {outreachDraft && (
        <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Outreach draft">
          <div className="modal-card">
            <div className="panel__header">
              <div>
                <div className="eyebrow">Outreach draft</div>
                <h3>{outreachDraft.candidate_name}</h3>
              </div>
              <button className="ghost-button" onClick={() => setOutreachDraft(null)}>
                Close
              </button>
            </div>
            <div className="form-grid">
              <label>
                <div className="eyebrow">Subject</div>
                <input className="input" value={outreachDraft.subject} readOnly />
              </label>
              <label>
                <div className="eyebrow">Body</div>
                <textarea className="input modal-textarea" value={outreachDraft.body} readOnly rows={12} />
              </label>
            </div>
            <div className="detail-actions">
              <button className="primary-button" onClick={() => void copyOutreachDraft()}>
                Copy outreach
              </button>
              <button className="ghost-button" onClick={() => setOutreachDraft(null)}>
                Done
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function Metric({ title, value }) {
  return (
    <div className="metric-card">
      <div className="eyebrow">{title}</div>
      <strong>{value}</strong>
    </div>
  )
}
