import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { analyticsApi, jobApi } from '../api/client'
import { useToast } from '../components/toastContext'
import { formatJobLabel, resolveJobSelection } from '../lib/jobScope'
import { normalizeSkillKey } from '../lib/resumeFormatting'
import { useUiStore } from '../store/uiStore'

const stageOrder = ['sourced', 'screening', 'shortlist', 'interview', 'offer']
const EMPTY_LIST = []
const monitorTemplates = [
  {
    kind: 'strong_new_applicants',
    label: 'Strong new applicants',
    description: 'Flag candidates above a score threshold who still need review attention.',
  },
  {
    kind: 'stalled_candidates',
    label: 'Stalled candidates',
    description: 'Highlight candidates who have not moved for too long in active stages.',
  },
  {
    kind: 'daily_digest',
    label: 'Daily role digest',
    description: 'Summarize run health, stage flow, flagged candidates, and skill gaps.',
  },
]

function defaultMonitorConfig(kind) {
  if (kind === 'strong_new_applicants') {
    return { min_score: 85 }
  }
  if (kind === 'stalled_candidates') {
    return { stale_after_hours: 24 }
  }
  return {}
}

export function AnalyticsPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { notify } = useToast()
  const selectedJobId = useUiStore((state) => state.selectedJobId)
  const setSelectedJobId = useUiStore((state) => state.setSelectedJobId)

  const { data: jobsData } = useQuery({ queryKey: ['jobs'], queryFn: jobApi.list })
  const jobs = jobsData ?? EMPTY_LIST
  const resolvedJobId = resolveJobSelection(jobs, selectedJobId)
  const selectedJob = jobs.find((job) => job.id === resolvedJobId) ?? null
  const overviewQuery = useQuery({
    queryKey: ['overview', resolvedJobId],
    queryFn: () => analyticsApi.overview(resolvedJobId),
    enabled: Boolean(resolvedJobId),
  })
  const skillsQuery = useQuery({
    queryKey: ['skills', resolvedJobId],
    queryFn: () => analyticsApi.skills(resolvedJobId),
    enabled: Boolean(resolvedJobId),
  })
  const scoreBucketsQuery = useQuery({
    queryKey: ['scores', resolvedJobId],
    queryFn: () => analyticsApi.scores(resolvedJobId),
    enabled: Boolean(resolvedJobId),
  })
  const runsQuery = useQuery({
    queryKey: ['analysis-runs', resolvedJobId],
    queryFn: () => jobApi.listRuns(resolvedJobId),
    enabled: Boolean(resolvedJobId),
  })
  const candidatesQuery = useQuery({
    queryKey: ['job-candidates', resolvedJobId],
    queryFn: () => jobApi.listCandidates(resolvedJobId),
    enabled: Boolean(resolvedJobId),
  })
  const monitorsQuery = useQuery({
    queryKey: ['job-monitors', resolvedJobId],
    queryFn: () => jobApi.listMonitors(resolvedJobId),
    enabled: Boolean(resolvedJobId),
  })
  const overview = overviewQuery.data
  const skills = skillsQuery.data ?? EMPTY_LIST
  const scoreBuckets = scoreBucketsQuery.data ?? EMPTY_LIST
  const runs = runsQuery.data ?? EMPTY_LIST
  const candidates = candidatesQuery.data ?? EMPTY_LIST
  const monitors = monitorsQuery.data ?? EMPTY_LIST
  const activeMonitors = useMemo(
    () => monitors.filter((monitor) => monitor.status !== 'disabled'),
    [monitors],
  )
  const loadError =
    overviewQuery.error ??
    skillsQuery.error ??
    scoreBucketsQuery.error ??
    runsQuery.error ??
    candidatesQuery.error ??
    monitorsQuery.error

  const createMonitorMutation = useMutation({
    mutationFn: (payload) => jobApi.createMonitor(resolvedJobId, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['job-monitors', resolvedJobId] })
    },
    onError: (error) => {
      notify({
        title: 'Monitor update failed',
        description: error?.response?.data?.detail ?? error?.message ?? 'The monitor could not be updated.',
        variant: 'danger',
      })
    },
  })

  const evaluateMonitorMutation = useMutation({
    mutationFn: (monitorId) => jobApi.evaluateMonitor(resolvedJobId, monitorId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['job-monitors', resolvedJobId] })
    },
    onError: (error) => {
      notify({
        title: 'Digest refresh failed',
        description: error?.response?.data?.detail ?? error?.message ?? 'The digest could not be refreshed.',
        variant: 'danger',
      })
    },
  })

  const stageSummary = useMemo(
    () =>
      stageOrder.map((stage) => ({
        stage,
        count: candidates.filter((candidate) => candidate.stage === stage).length,
      })),
    [candidates],
  )

  const skillFrequency = useMemo(
    () => new Map(skills.map((item) => [normalizeSkillKey(item.skill), item.frequency])),
    [skills],
  )

  const requiredSkillCoverage = useMemo(
    () =>
      (selectedJob?.required_skills ?? []).map((skill) => {
        const frequency = skillFrequency.get(normalizeSkillKey(skill)) ?? 0
        return {
          skill,
          frequency,
          state: frequency > 0 ? 'covered' : 'gap',
        }
      }),
    [selectedJob, skillFrequency],
  )

  const latestRun = runs[0] ?? null
  const flaggedCandidates = candidates.filter(
    (candidate) => candidate.latest_evaluation?.reviewer_status === 'flagged',
  )
  const screeningCandidates = stageSummary.find((item) => item.stage === 'screening')?.count ?? 0

  const recommendedActions = useMemo(() => {
    const actions = []

    if (screeningCandidates > 0) {
      actions.push({
        title: 'Review screening candidates',
        detail: `${screeningCandidates} candidates are still in screening and need the next decision.`,
        cta: 'Open candidates',
        onClick: () => navigate('/candidates'),
      })
    }

    if (flaggedCandidates.length > 0) {
      actions.push({
        title: 'Resolve flagged risk signals',
        detail: `${flaggedCandidates.length} candidates are flagged and should be inspected in the review workspace.`,
        cta: 'Open review',
        onClick: () => navigate('/review'),
      })
    }

    if (latestRun && latestRun.status !== 'completed') {
      actions.push({
        title: 'Track analysis progress',
        detail: `The latest run is ${latestRun.status} with ${latestRun.completed_candidates}/${latestRun.total_candidates} complete.`,
        cta: 'View candidates',
        onClick: () => navigate('/candidates'),
      })
    }

    if (requiredSkillCoverage.some((item) => item.state === 'gap')) {
      actions.push({
        title: 'Close required-skill gaps',
        detail: 'Some required skills are not represented in the current role pool yet.',
        cta: 'Open library',
        onClick: () => navigate('/library'),
      })
    }

    if (actions.length === 0) {
      actions.push({
        title: 'Role is in a healthy state',
        detail: 'No urgent gaps or bottlenecks are visible right now. Keep monitoring the latest run and shortlist depth.',
        cta: 'Open review',
        onClick: () => navigate('/review'),
      })
    }

    return actions
  }, [flaggedCandidates.length, latestRun, navigate, requiredSkillCoverage, screeningCandidates])

  const monitorKinds = new Set(activeMonitors.map((monitor) => monitor.kind))

  if (!selectedJob) {
    return (
      <div className="master-detail-layout analytics-page analytics-page--single-column">
        <section className="panel panel--full">
          <div className="empty-state">
            <div className="eyebrow">Insights</div>
            <h4>Select a role to unlock the operator dashboard</h4>
            <p className="muted">
              Insights becomes meaningful once a role is selected, because score distribution, stage movement, and skill coverage all stay role-scoped.
            </p>
          </div>
        </section>
      </div>
    )
  }

  return (
    <div className="master-detail-layout analytics-page analytics-page--single-column">
      <section className="panel panel--full hero-panel">
        <div className="eyebrow">Role operations</div>
        <h2>{selectedJob.title} operator dashboard</h2>
        <p className="muted">
          Track stage flow, role-fit quality, skill coverage, and run health in one place so the next recruiter action is always obvious.
        </p>
        <div className="stats-grid">
          <Metric title="Pool size" value={overview?.total_resumes ?? 0} />
          <Metric title="Completed evals" value={overview?.completed_evaluations ?? 0} />
          <Metric title="Approval rate" value={`${Math.round((overview?.approval_rate ?? 0) * 100)}%`} />
          <Metric title="Anomaly flags" value={overview?.anomaly_flag_count ?? 0} />
          <Metric title="Avg match" value={`${Math.round(overview?.average_match_score ?? 0)}%`} />
        </div>
      </section>

      {loadError && (
        <section className="panel panel--full">
          <div className="inline-alert inline-alert--danger">
            Analytics data is temporarily unavailable. {loadError?.message ?? 'Please retry once the backend is healthy.'}
          </div>
        </section>
      )}

      <section className="panel">
        <div className="panel__header">
          <div>
            <div className="eyebrow">Pipeline snapshot</div>
            <h3>Stage movement by role</h3>
          </div>
          <select
            className="input input--select"
            value={resolvedJobId ?? ''}
            onChange={(event) => setSelectedJobId(event.target.value)}
            disabled={!jobs.length}
          >
            {jobs.map((job) => (
              <option key={job.id} value={job.id}>
                {formatJobLabel(job)}
              </option>
            ))}
          </select>
        </div>
        <div className="skill-grid">
          {stageSummary.map((item) => (
            <div className="skill-tile" key={item.stage}>
              <span>{item.stage}</span>
              <strong>{item.count}</strong>
            </div>
          ))}
        </div>
      </section>

      <section className="panel">
        <div className="panel__header">
          <div>
            <div className="eyebrow">Score distribution</div>
            <h3>Role fit spread</h3>
          </div>
        </div>
        <div className="chart-shell">
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={scoreBuckets}>
              <CartesianGrid stroke="var(--chart-grid)" />
              <XAxis dataKey="bucket" stroke="var(--chart-axis)" />
              <YAxis stroke="var(--chart-axis)" />
              <Tooltip />
              <Bar dataKey="count" fill="var(--chart-bar)" radius={[8, 8, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      <section className="panel panel--full">
        <div className="panel__header">
          <div>
            <div className="eyebrow">Required skill coverage</div>
            <h3>Where the pool is strong and where it is thin</h3>
          </div>
        </div>
        <div className="skill-grid">
          {requiredSkillCoverage.map((item) => (
            <div className="skill-tile" key={item.skill}>
              <span>{item.skill}</span>
              <strong>{item.frequency}</strong>
              <span className={`status-pill ${item.state === 'covered' ? 'status-pill--success' : 'status-pill--warning'}`}>
                {item.state === 'covered' ? 'covered' : 'gap'}
              </span>
            </div>
          ))}
          {requiredSkillCoverage.length === 0 && (
            <div className="empty-state">
              <div className="eyebrow">Coverage</div>
              <h4>No required skills are defined yet</h4>
              <p className="muted">
                Add required skills to the role so Insights can highlight coverage and gaps across the candidate pool.
              </p>
            </div>
          )}
        </div>
      </section>

      <section className="panel">
        <div className="panel__header">
          <div>
            <div className="eyebrow">Run health</div>
            <h3>Recent analysis runs</h3>
          </div>
        </div>
        <div className="run-list">
          {runs.map((run) => (
            <div className="run-card" key={run.id}>
              <strong>{run.trigger.replace('_', ' ')}</strong>
              <span className="muted">
                {run.completed_candidates}/{run.total_candidates} complete, {run.failed_candidates} failed
              </span>
              <span className={`status-pill ${run.status === 'completed' ? 'status-pill--success' : 'status-pill--warning'}`}>
                {run.status}
              </span>
            </div>
          ))}
          {runs.length === 0 && <p className="muted">No runs have been recorded for this role yet.</p>}
        </div>
      </section>

      <section className="panel">
        <div className="panel__header">
          <div>
            <div className="eyebrow">Recommended actions</div>
            <h3>What should happen next</h3>
          </div>
        </div>
        <div className="card-grid">
          {recommendedActions.map((action) => (
            <div className="review-card" key={action.title}>
              <div className="eyebrow">Next step</div>
              <h4>{action.title}</h4>
              <p className="muted">{action.detail}</p>
              <div className="detail-actions">
                <button className="primary-button" onClick={action.onClick}>
                  {action.cta}
                </button>
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className="panel panel--full">
        <div className="panel__header">
          <div>
            <div className="eyebrow">Monitor digests</div>
            <h3>Opt-in alerts and bounded follow-up summaries</h3>
          </div>
        </div>
        <div className="card-grid">
          {monitorTemplates.map((template) => {
            const storedMonitor = monitors.find((item) => item.kind === template.kind) ?? null
            const monitor = activeMonitors.find((item) => item.kind === template.kind) ?? null
            const paused = storedMonitor?.status === 'disabled'
            return (
              <div className="review-card" key={template.kind}>
                <div className="eyebrow">{template.label}</div>
                <h4>{monitor ? 'Enabled' : paused ? 'Paused' : 'Not enabled yet'}</h4>
                <p className="muted">
                  {paused
                    ? 'This digest is paused. Re-enable it to resume fresh evaluations and follow-up prompts.'
                    : monitor?.latest_summary ?? template.description}
                </p>
                {monitor?.recommended_actions_json?.length > 0 && (
                  <div className="chip-row">
                    {monitor.recommended_actions_json.map((action) => (
                      <button
                        key={`${monitor.id}-${action.label}`}
                        className="chip chip--button"
                        onClick={() => navigate(action.route)}
                      >
                        {action.label}
                      </button>
                    ))}
                  </div>
                )}
                <div className="detail-actions">
                  {monitor ? (
                    <>
                      <span className="status-pill status-pill--success">
                        {monitor.frequency}
                      </span>
                      <button
                        className="ghost-button"
                        disabled={evaluateMonitorMutation.isPending}
                        onClick={() => evaluateMonitorMutation.mutate(monitor.id)}
                      >
                        Refresh digest
                      </button>
                    </>
                  ) : (
                    <button
                      className="primary-button"
                      disabled={createMonitorMutation.isPending || (monitorKinds.has(template.kind) && !paused)}
                      onClick={() =>
                        createMonitorMutation.mutate({
                          kind: template.kind,
                          status: 'enabled',
                          frequency: storedMonitor?.frequency ?? (template.kind === 'daily_digest' ? 'daily' : 'manual'),
                          config_json: storedMonitor?.config_json ?? defaultMonitorConfig(template.kind),
                        })
                      }
                    >
                      {paused ? 'Re-enable monitor' : 'Enable monitor'}
                    </button>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      </section>

      <section className="panel panel--full">
        <div className="panel__header">
          <div>
            <div className="eyebrow">Skill heat</div>
            <h3>Most frequent skills in this role pool</h3>
          </div>
        </div>
        <div className="skill-grid">
          {skills.map((item) => (
            <div className="skill-tile" key={item.skill}>
              <span>{item.skill}</span>
              <strong>{item.frequency}</strong>
            </div>
          ))}
        </div>
      </section>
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
