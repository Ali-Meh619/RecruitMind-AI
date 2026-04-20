import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { jobApi } from '../api/client'
import { activeRun, latestRun, resolveJobSelection } from '../lib/jobScope'
import { useUiStore } from '../store/uiStore'

const initialForm = {
  title: '',
  department: '',
  seniority_level: 'Senior',
  description_text: '',
  required_skills: '',
  preferred_skills: '',
}

export function JobsPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const selectedJobId = useUiStore((state) => state.selectedJobId)
  const setSelectedJobId = useUiStore((state) => state.setSelectedJobId)
  const [form, setForm] = useState(initialForm)
  const [isCreating, setIsCreating] = useState(false)

  const { data: jobs = [] } = useQuery({ queryKey: ['jobs'], queryFn: jobApi.list })
  const resolvedJobId = resolveJobSelection(jobs, selectedJobId)
  const selectedJob = !isCreating ? (jobs.find((job) => job.id === resolvedJobId) ?? null) : null
  const { data: candidates = [] } = useQuery({
    queryKey: ['job-candidates', selectedJob?.id],
    queryFn: () => jobApi.listCandidates(selectedJob?.id),
    enabled: Boolean(selectedJob?.id),
  })
  const { data: runs = [] } = useQuery({
    queryKey: ['analysis-runs', selectedJob?.id],
    queryFn: () => jobApi.listRuns(selectedJob?.id),
    enabled: Boolean(selectedJob?.id),
    refetchInterval: 5000,
  })

  const createMutation = useMutation({
    mutationFn: (payload) => jobApi.create(payload),
    onSuccess: (job) => {
      setSelectedJobId(job.id)
      setForm(initialForm)
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
      queryClient.invalidateQueries({ queryKey: ['overview'] })
      navigate('/candidates')
    },
  })

  const analyzeMutation = useMutation({
    mutationFn: ({ jobId }) => jobApi.createRun(jobId, {}),
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: ['analysis-runs', variables.jobId] })
      queryClient.invalidateQueries({ queryKey: ['job-candidates', variables.jobId] })
      queryClient.invalidateQueries({ queryKey: ['resumes'] })
    },
  })

  const selectedRoleMetrics = useMemo(() => {
    const reviewed = candidates.filter((candidate) => candidate.latest_evaluation?.status === 'complete')
    const pendingReview = candidates.filter(
      (candidate) =>
        candidate.latest_evaluation?.status === 'complete' &&
        ['pending', 'flagged'].includes(candidate.latest_evaluation?.reviewer_status),
    )
    const latestCompletedRun = latestRun(runs)
    return {
      poolSize: candidates.length,
      analyzed: reviewed.length,
      pendingReview: pendingReview.length,
      activeRunStatus: activeRun(runs)?.status ?? 'idle',
      latestRun: latestCompletedRun,
    }
  }, [candidates, runs])

  return (
    <div className="master-detail-layout">
      <section className="panel review-queue jobs-sidebar">
        <div className="panel__header panel__header--stack">
          <div className="panel__header-copy control-cluster control-cluster--spread control-cluster--start">
            <div>
              <div className="eyebrow">All workspaces</div>
              <h3>Commercial role list</h3>
            </div>
            <button
              className="primary-button"
              onClick={() => {
                setIsCreating(true)
                setSelectedJobId(null)
              }}
            >
              New Role
            </button>
          </div>
        </div>
        <div className="review-queue__list">
          {jobs.map((job) => (
            <button
              type="button"
              className={`review-row jobs-row ${!isCreating && selectedJob?.id === job.id ? 'review-row--active' : ''}`}
              key={job.id}
              onClick={() => {
                setIsCreating(false)
                setSelectedJobId(job.id)
              }}
              aria-label={`Select workspace for ${job.title}`}
            >
              <div className="jobs-row__title">{job.title}</div>
              <div className="jobs-row__details">
                <span className="jobs-row__meta muted">{job.department || 'General'}</span>
                <span className="jobs-row__separator">&bull;</span>
                <span className="jobs-row__meta muted">{job.seniority_level || 'Unspecified'}</span>
                <span className="status-pill">{job.required_skills?.length ?? 0} skills</span>
              </div>
            </button>
          ))}
          {jobs.length === 0 && <p className="muted">No roles created yet. Click "New Role" to begin.</p>}
        </div>
      </section>

      <div className="page-stack">
      <section className="panel">
        {isCreating ? (
          <>
            <div className="panel__header">
              <div>
                <div className="eyebrow">Role setup</div>
                <h3>Create a new role workspace</h3>
              </div>
              <button className="ghost-button" onClick={() => setIsCreating(false)}>
                Cancel
              </button>
            </div>

            <form
              className="form-grid"
              onSubmit={(event) => {
                event.preventDefault()
                createMutation.mutate({
                  ...form,
                  required_skills: splitSkills(form.required_skills),
                  preferred_skills: splitSkills(form.preferred_skills),
                })
              }}
            >
              <input
                className="input"
                placeholder="Title"
                value={form.title}
                onChange={(event) => setForm((current) => ({ ...current, title: event.target.value }))}
              />
              <input
                className="input"
                placeholder="Department"
                value={form.department}
                onChange={(event) => setForm((current) => ({ ...current, department: event.target.value }))}
              />
              <select
                className="input input--select"
                value={form.seniority_level}
                onChange={(event) => setForm((current) => ({ ...current, seniority_level: event.target.value }))}
              >
                <option>Junior</option>
                <option>Mid</option>
                <option>Senior</option>
                <option>Lead</option>
                <option>Principal</option>
              </select>
              <textarea
                className="input"
                rows={8}
                placeholder="Paste the job description..."
                value={form.description_text}
                onChange={(event) => setForm((current) => ({ ...current, description_text: event.target.value }))}
              />
              <input
                className="input"
                placeholder="Required skills, comma separated"
                value={form.required_skills}
                onChange={(event) => setForm((current) => ({ ...current, required_skills: event.target.value }))}
              />
              <input
                className="input"
                placeholder="Preferred skills, comma separated"
                value={form.preferred_skills}
                onChange={(event) => setForm((current) => ({ ...current, preferred_skills: event.target.value }))}
              />
              <button className="primary-button" disabled={createMutation.isPending}>
                {createMutation.isPending ? 'Creating...' : 'Create role'}
              </button>
            </form>
          </>
        ) : (
          <>
            <div className="panel__header">
              <div>
                <div className="eyebrow">Selected role</div>
                <h3>{selectedJob?.title ?? 'Select a role'}</h3>
              </div>
              {selectedJob && (
                <div className="control-cluster control-cluster--end">
                  <button
                    className="ghost-button"
                    onClick={() => {
                      setSelectedJobId(selectedJob.id)
                      navigate('/candidates')
                    }}
                  >
                    Open candidate pool
                  </button>
                  <button
                    className="primary-button"
                    onClick={() => analyzeMutation.mutate({ jobId: selectedJob.id })}
                    disabled={analyzeMutation.isPending}
                  >
                    {analyzeMutation.isPending ? 'Queueing...' : 'Analyze current pool'}
                  </button>
                </div>
              )}
            </div>
            {selectedJob ? (
              <>
                <p className="summary-text">{selectedJob.description_text}</p>
                <div className="stats-grid">
                  <Metric title="Pool size" value={selectedRoleMetrics.poolSize} />
                  <Metric title="Analyzed" value={selectedRoleMetrics.analyzed} />
                  <Metric title="Needs review" value={selectedRoleMetrics.pendingReview} />
                  <Metric title="Run status" value={selectedRoleMetrics.activeRunStatus} />
                </div>
                <div className="section-spacer-sm jobs-skill-blocks">
                  <div className="jobs-skill-block">
                    <div className="eyebrow">Required skills</div>
                    <div className="chip-row">
                      {(selectedJob.required_skills ?? []).map((skill) => (
                        <span className="chip" key={skill}>
                          {skill}
                        </span>
                      ))}
                    </div>
                  </div>
                  {(selectedJob.preferred_skills ?? []).length > 0 && (
                    <div className="jobs-skill-block">
                      <div className="eyebrow">Preferred skills</div>
                      <div className="chip-row">
                        {(selectedJob.preferred_skills ?? []).map((skill) => (
                          <span className="chip chip--button" key={skill}>
                            {skill}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
                <div className="detail-actions section-spacer">
                  <span className="status-pill status-pill--success">
                    {selectedRoleMetrics.latestRun
                      ? `Latest run ${selectedRoleMetrics.latestRun.status}`
                      : 'No analysis runs yet'}
                  </span>
                </div>
                {runs.length > 0 && (
                  <div className="run-list section-spacer">
                    <div className="eyebrow">Analysis Runs</div>
                    {(runs ?? []).slice(0, 4).map((run) => (
                      <div className="run-card" key={run.id}>
                        <strong>{run.trigger.replace('_', ' ')}</strong>
                        <span className="muted">
                          {run.completed_candidates}/{run.total_candidates} complete
                        </span>
                        <span className={`status-pill ${run.status === 'completed' ? 'status-pill--success' : 'status-pill--warning'}`}>
                          {run.status}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </>
            ) : (
              <p className="muted">Select a role to see pool status, latest runs, and candidate readiness.</p>
            )}
          </>
        )}
      </section>
      </div>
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

function splitSkills(value) {
  return value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
}
