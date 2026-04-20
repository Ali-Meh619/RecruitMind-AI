import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { useToast } from '../components/toastContext'
import { jobApi, resumeApi } from '../api/client'
import { DropZone } from '../components/DropZone'
import { formatJobLabel, resolveJobSelection } from '../lib/jobScope'
import {
  formatWorkEntry,
  latestWorkEntry,
  resumeAssignmentState,
  resumeDisplayName,
  resumeSkillPreview,
} from '../lib/resumeLibrary'
import { formatExperienceYears, parseExperienceYears } from '../lib/resumeFormatting'
import { resumePdfUrl } from '../lib/resumePdf'
import { useUiStore } from '../store/uiStore'

function sortLibrary(resumes, sortKey) {
  const items = [...resumes]
  items.sort((left, right) => {
    if (sortKey === 'name_asc') {
      return resumeDisplayName(left).localeCompare(resumeDisplayName(right))
    }
    if (sortKey === 'years_desc') {
      return (
        parseExperienceYears(right.parsed_data?.years_experience) -
        parseExperienceYears(left.parsed_data?.years_experience)
      )
    }
    return (
      new Date(right.upload_timestamp ?? 0).valueOf() -
      new Date(left.upload_timestamp ?? 0).valueOf()
    )
  })
  return items
}

function filterResumes(resumes, filterKey, currentJobId) {
  return resumes.filter((resume) => {
    const assignment = resumeAssignmentState(resume, currentJobId)
    if (filterKey === 'ready') return resume.parse_status === 'done'
    if (filterKey === 'unassigned') return assignment.isUnassigned
    if (filterKey === 'current_role') return assignment.isInCurrentRole
    if (filterKey === 'attention') {
      return (
        resume.parse_status === 'failed' ||
        resume.parse_status === 'needs_ocr' ||
        resume.parse_status === 'pending' ||
        resume.parse_status === 'processing'
      )
    }
    return true
  })
}

export function UploadPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { notify } = useToast()
  const selectedJobId = useUiStore((state) => state.selectedJobId)
  const setSelectedJobId = useUiStore((state) => state.setSelectedJobId)
  const setSelectedResumeId = useUiStore((state) => state.setSelectedResumeId)
  const [uploadingNames, setUploadingNames] = useState([])
  const [uploadError, setUploadError] = useState(null)
  const [rejectedNames, setRejectedNames] = useState([])
  const [selectedResumeIds, setSelectedResumeIds] = useState([])
  const [sortKey, setSortKey] = useState('recent_desc')
  const [filterKey, setFilterKey] = useState('all')

  const { data: resumes = [] } = useQuery({
    queryKey: ['resumes'],
    queryFn: resumeApi.list,
    refetchInterval: 4000,
  })
  const { data: jobs = [] } = useQuery({
    queryKey: ['jobs'],
    queryFn: jobApi.list,
    refetchInterval: 10000,
  })
  const resolvedJobId = resolveJobSelection(jobs, selectedJobId)
  const selectedJob = jobs.find((job) => job.id === resolvedJobId) ?? null

  const pipelineResumes = useMemo(
    () => resumes.filter((resume) => resume.parse_status !== 'done' || resume.parse_error),
    [resumes],
  )
  const sortedResumes = useMemo(() => sortLibrary(resumes, sortKey), [resumes, sortKey])
  const filteredResumes = useMemo(
    () => filterResumes(sortedResumes, filterKey, resolvedJobId),
    [filterKey, resolvedJobId, sortedResumes],
  )

  const selectableResumeIds = useMemo(
    () =>
      sortedResumes
        .filter((resume) => {
          const assignment = resumeAssignmentState(resume, resolvedJobId)
          return Boolean(resolvedJobId) && resume.parse_status === 'done' && !assignment.isInCurrentRole
        })
        .map((resume) => resume.id),
    [resolvedJobId, sortedResumes],
  )
  const validSelectedResumeIds = selectedResumeIds.filter((resumeId) =>
    selectableResumeIds.includes(resumeId),
  )
  const visibleSelectableResumeIds = filteredResumes
    .filter((resume) => selectableResumeIds.includes(resume.id))
    .map((resume) => resume.id)
  const allVisibleSelected =
    visibleSelectableResumeIds.length > 0 &&
    visibleSelectableResumeIds.every((resumeId) => validSelectedResumeIds.includes(resumeId))

  const libraryStats = useMemo(() => {
    let ready = 0
    let unassigned = 0
    let inCurrentRole = 0
    for (const resume of resumes) {
      const assignment = resumeAssignmentState(resume, resolvedJobId)
      if (resume.parse_status === 'done') ready += 1
      if (assignment.isUnassigned) unassigned += 1
      if (assignment.isInCurrentRole) inCurrentRole += 1
    }
    return {
      total: resumes.length,
      ready,
      unassigned,
      inCurrentRole,
      attention: pipelineResumes.length,
    }
  }, [pipelineResumes.length, resolvedJobId, resumes])

  const filterCounts = useMemo(
    () => ({
      all: resumes.length,
      ready: resumes.filter((resume) => resume.parse_status === 'done').length,
      unassigned: resumes.filter((resume) => resumeAssignmentState(resume, resolvedJobId).isUnassigned)
        .length,
      current_role: resumes.filter((resume) => resumeAssignmentState(resume, resolvedJobId).isInCurrentRole)
        .length,
      attention: resumes.filter(
        (resume) =>
          resume.parse_status === 'failed' ||
          resume.parse_status === 'needs_ocr' ||
          resume.parse_status === 'pending' ||
          resume.parse_status === 'processing',
      ).length,
    }),
    [resumes, resolvedJobId],
  )

  const uploadMutation = useMutation({
    mutationFn: async (files) => {
      setUploadError(null)
      setRejectedNames([])
      setUploadingNames(files.map((file) => file.name))
      return resumeApi.upload(files)
    },
    onSuccess: (_, files) => {
      notify({
        title: 'Upload started',
        description: `${files.length} PDF${files.length === 1 ? '' : 's'} entered the parsing pipeline.`,
        variant: 'success',
      })
      queryClient.invalidateQueries({ queryKey: ['resumes'] })
      queryClient.invalidateQueries({ queryKey: ['overview'] })
      queryClient.invalidateQueries({ queryKey: ['skills'] })
    },
    onError: (error) => {
      const message = error?.response?.data?.detail ?? error?.message ?? 'Upload failed.'
      setUploadError(message)
      notify({
        title: 'Upload failed',
        description: message,
        variant: 'danger',
      })
    },
    onSettled: () => {
      setUploadingNames([])
    },
  })

  const retryMutation = useMutation({
    mutationFn: (resumeId) => resumeApi.retry(resumeId),
    onSuccess: (_, resumeId) => {
      setUploadError(null)
      notify({
        title: 'Retry queued',
        description: `Parsing was retried for ${
          resumes.find((resume) => resume.id === resumeId)?.filename ?? 'the resume'
        }.`,
        variant: 'success',
      })
      queryClient.invalidateQueries({ queryKey: ['resumes'] })
    },
    onError: (error) => {
      const message = error?.response?.data?.detail ?? error?.message ?? 'Retry failed.'
      setUploadError(message)
      notify({
        title: 'Retry failed',
        description: message,
        variant: 'danger',
      })
    },
  })

  const addToRoleMutation = useMutation({
    mutationFn: (resumeIds) =>
      jobApi.addCandidates(resolvedJobId, { resume_ids: resumeIds, source: 'library' }),
    onSuccess: (_, resumeIds) => {
      setSelectedResumeIds((current) => current.filter((resumeId) => !resumeIds.includes(resumeId)))
      notify({
        title: 'Resumes added',
        description: `${resumeIds.length} resume${
          resumeIds.length === 1 ? '' : 's'
        } added to ${selectedJob?.title ?? 'the role'}.`,
        variant: 'success',
      })
      queryClient.invalidateQueries({ queryKey: ['job-candidates', resolvedJobId] })
      queryClient.invalidateQueries({ queryKey: ['resumes'] })
      queryClient.invalidateQueries({ queryKey: ['overview', resolvedJobId] })
      queryClient.invalidateQueries({ queryKey: ['scores', resolvedJobId] })
      queryClient.invalidateQueries({ queryKey: ['skills', resolvedJobId] })
      queryClient.invalidateQueries({ queryKey: ['job-monitors', resolvedJobId] })
    },
    onError: (error) => {
      const message =
        error?.response?.data?.detail ??
        error?.message ??
        'Could not add resume to the selected role.'
      setUploadError(message)
      notify({
        title: 'Add to role failed',
        description: message,
        variant: 'danger',
      })
    },
  })

  const filterOptions = [
    { id: 'all', label: 'All', count: filterCounts.all },
    { id: 'unassigned', label: 'Unassigned', count: filterCounts.unassigned },
    { id: 'ready', label: 'Ready', count: filterCounts.ready },
    { id: 'current_role', label: 'In current role', count: filterCounts.current_role },
    { id: 'attention', label: 'Needs attention', count: filterCounts.attention },
  ]

  return (
    <div className="page page--library-redesigned">
      <header className="library-header">
        <div className="library-header__content">
          <div className="eyebrow">Resume Library</div>
          <h1 className="library-header__title">Candidate Pool</h1>
          <p className="library-header__lede">
            Intake and role pools share the same library. Upload resumes here, let Copilot parse them, and assign them to active roles when you're ready.
          </p>
        </div>
        <div className="library-stats-strip">
          <LibraryStat title="Total" value={libraryStats.total} />
          <LibraryStat title="Ready" value={libraryStats.ready} />
          <LibraryStat title="Unassigned" value={libraryStats.unassigned} />
          <LibraryStat title="Attention" value={libraryStats.attention} />
        </div>
      </header>

      <div className="library-intake-section">
        <div className="library-intake-section__dropzone">
          <DropZone
            loading={uploadMutation.isPending}
            onFilesSelected={(files) => uploadMutation.mutate(files)}
            onFilesRejected={(files) => {
              setRejectedNames(files.map((file) => file.name))
            }}
          />
        </div>

        <div className="library-intake-section__pipeline panel">
          <div className="panel__header">
            <div>
              <div className="eyebrow">Intake Pipeline</div>
              <h3>Parsing Status</h3>
            </div>
          </div>

          <div className="pipeline-content">
            {uploadError && <div className="inline-alert inline-alert--danger">{uploadError}</div>}
            {rejectedNames.length > 0 && (
              <div className="inline-alert inline-alert--warning">
                Ignored non-PDF files: {rejectedNames.join(', ')}
              </div>
            )}

            {uploadingNames.length > 0 ? (
              <div className="progress-list">
                {uploadingNames.map((name) => (
                  <div className="progress-row" key={name}>
                    <span className="progress-row__name">{name}</span>
                    <div className="progress-bar">
                      <div className="progress-bar__fill" />
                    </div>
                  </div>
                ))}
              </div>
            ) : pipelineResumes.length > 0 ? (
              <div className="progress-list">
                {pipelineResumes.map((resume) => (
                  <div className="progress-row" key={resume.id}>
                    <div className="status-row">
                      <span className="progress-row__name">{resume.filename}</span>
                      <span
                        className={`status-pill status-pill--${
                          resume.parse_status === 'failed' || resume.parse_status === 'needs_ocr'
                            ? 'danger'
                            : 'warning'
                        }`}
                      >
                        {resume.parse_status}
                      </span>
                    </div>
                    {resume.parse_error && <span className="muted text-sm">{resume.parse_error}</span>}
                  </div>
                ))}
              </div>
            ) : (
              <div className="empty-state empty-state--compact">
                <p className="muted">All uploaded files have been parsed. Drop new PDFs to start intake.</p>
              </div>
            )}
          </div>
        </div>
      </div>

      <section className="library-workspace">
        <header className="library-workspace__toolbar panel">
          <div className="library-workspace__toolbar-main">
            <div className="library-workspace__filters" role="tablist" aria-label="Library filters">
              {filterOptions.map((option) => (
                <button
                  key={option.id}
                  type="button"
                  role="tab"
                  aria-selected={filterKey === option.id}
                  className={`library-filter-tab ${filterKey === option.id ? 'library-filter-tab--active' : ''}`}
                  onClick={() => setFilterKey(option.id)}
                >
                  <span className="library-filter-tab__label">{option.label}</span>
                  <span className="library-filter-tab__count">{option.count}</span>
                </button>
              ))}
            </div>

            <div className="library-workspace__actions">
              <select
                className="input input--select library-workspace__sort"
                aria-label="Sort resumes"
                value={sortKey}
                onChange={(event) => setSortKey(event.target.value)}
              >
                <option value="recent_desc">Recent first</option>
                <option value="name_asc">Name A–Z</option>
                <option value="years_desc">Experience</option>
              </select>
            </div>
          </div>

          <div className="library-workspace__bulk-bar">
            <label className="library-bulk-select">
              <input
                type="checkbox"
                aria-label="Select all visible resumes"
                disabled={visibleSelectableResumeIds.length === 0}
                checked={allVisibleSelected}
                onChange={(event) =>
                  setSelectedResumeIds((current) =>
                    event.target.checked
                      ? Array.from(new Set([...current, ...visibleSelectableResumeIds]))
                      : current.filter((resumeId) => !visibleSelectableResumeIds.includes(resumeId)),
                  )
                }
              />
              <span>Select Visible</span>
            </label>

            <div className="library-bulk-actions">
              <label className="library-bulk-role">
                <span className="eyebrow">Target Role:</span>
                <select
                  className="input input--select input--sm"
                  aria-label="Select role for bulk add"
                  value={resolvedJobId ?? ''}
                  onChange={(event) => setSelectedJobId(event.target.value || null)}
                  disabled={!jobs.length}
                >
                  {jobs.length === 0 ? (
                    <option value="">No roles created yet</option>
                  ) : (
                    jobs.map((job) => (
                      <option key={job.id} value={job.id}>
                        {formatJobLabel(job)}
                      </option>
                    ))
                  )}
                </select>
              </label>

              <button
                type="button"
                className="primary-button primary-button--sm"
                aria-label="Add selected resumes to current role"
                disabled={
                  !resolvedJobId ||
                  validSelectedResumeIds.length === 0 ||
                  addToRoleMutation.isPending
                }
                onClick={() => addToRoleMutation.mutate(validSelectedResumeIds)}
              >
                {addToRoleMutation.isPending ? 'Adding...' : `Add ${validSelectedResumeIds.length || ''} to Role`}
              </button>
            </div>
          </div>
        </header>

        {validSelectedResumeIds.length > 0 && (
            <div className="inline-alert inline-alert--split inline-alert--success">
              <div className="inline-alert__body">
                <strong>{validSelectedResumeIds.length} resume{validSelectedResumeIds.length === 1 ? '' : 's'} selected</strong>
                <p className="inline-alert__detail">
                  {selectedJob
                    ? `Ready to add to ${selectedJob.title}.`
                    : 'Choose a role to turn the current selection into a candidate pool.'}
                </p>
              </div>
            </div>
          )}

          {filteredResumes.length > 0 ? (
            <div className="library-grid">
              {filteredResumes.map((resume) => {
                const assignment = resumeAssignmentState(resume, resolvedJobId)
                const canAddToRole =
                  Boolean(resolvedJobId) &&
                  resume.parse_status === 'done' &&
                  !assignment.isInCurrentRole
                const isAdding =
                  addToRoleMutation.isPending &&
                  (addToRoleMutation.variables ?? []).includes(resume.id)
                const isRetrying =
                  retryMutation.isPending && retryMutation.variables === resume.id
                return (
                  <LibraryResumeCard
                    key={resume.id}
                    resume={resume}
                    selectedJob={selectedJob}
                    currentJobId={resolvedJobId}
                    selected={validSelectedResumeIds.includes(resume.id)}
                    canSelect={canAddToRole}
                    isAdding={isAdding}
                    isRetrying={isRetrying}
                    onToggleSelect={(checked) =>
                      setSelectedResumeIds((current) =>
                        checked
                          ? Array.from(new Set([...current, resume.id]))
                          : current.filter((id) => id !== resume.id),
                      )
                    }
                    onInspect={() => {
                      setSelectedResumeId(resume.id)
                      navigate('/review')
                    }}
                    onRetry={() => retryMutation.mutate(resume.id)}
                    onAddToRole={() => addToRoleMutation.mutate([resume.id])}
                  />
                )
              })}
            </div>
          ) : (
            <div className="empty-state">
              <div className="eyebrow">Resume library</div>
              <h4>No resumes match the current view</h4>
              <p className="muted">
                Adjust the filter or upload more PDFs to expand the library.
              </p>
            </div>
          )}
        </section>
    </div>
  )
}

function LibraryStat({ title, value }) {
  return (
    <div className="metric-card">
      <div className="eyebrow">{title}</div>
      <strong>{value}</strong>
    </div>
  )
}

function LibraryResumeCard({
  resume,
  selectedJob,
  currentJobId,
  selected,
  canSelect,
  isAdding,
  isRetrying,
  onToggleSelect,
  onInspect,
  onRetry,
  onAddToRole,
}) {
  const assignment = resumeAssignmentState(resume, currentJobId)
  const parsed = resume.parsed_data ?? {}
  const latestRole = formatWorkEntry(latestWorkEntry(resume))
  const skills = resumeSkillPreview(resume, 6)
  const failedParsing = resume.parse_status === 'failed' || resume.parse_status === 'needs_ocr'

  return (
    <article className={`library-card ${selected ? 'library-card--selected' : ''}`}>
      <div className="library-card__top">
        <div className="library-card__identity">
          <h3 className="library-card__name">{resumeDisplayName(resume)}</h3>
          <div className="library-card__meta-line">
            <span>{parsed.location ?? 'Unknown location'}</span>
            <span aria-hidden>·</span>
            <span>{formatExperienceYears(parsed.years_experience)} exp</span>
            <span aria-hidden>·</span>
            <a
              className="text-link"
              href={resumePdfUrl(resume.id)}
              download={resume.filename ?? 'resume.pdf'}
              target="_blank"
              rel="noopener noreferrer"
              onClick={(e) => e.stopPropagation()}
            >
              PDF
            </a>
          </div>
        </div>
        <div className="library-card__checkbox">
          <input
            type="checkbox"
            className="input--checkbox"
            aria-label={`Select ${resumeDisplayName(resume)} for role pool`}
            disabled={!canSelect}
            checked={selected}
            onChange={(event) => onToggleSelect(event.target.checked)}
          />
        </div>
      </div>

      <div className="library-card__content">
        <p className="library-card__summary">
          {resume.parse_error ?? parsed.summary ?? 'Ready for deeper review.'}
        </p>

        {latestRole && (
          <div className="text-sm">
            <strong className="muted">Latest:</strong> {latestRole}
          </div>
        )}

        <div className="library-card__tags">
          <span className={`library-card__tag ${failedParsing ? 'library-card__tag--danger' : ''}`}>
            {resume.parse_status}
          </span>
          {assignment.isUnassigned ? (
            <span className="library-card__tag">Unassigned</span>
          ) : assignment.isInCurrentRole ? (
            <span className="library-card__tag library-card__tag--highlight">In current role</span>
          ) : (
            <span className="library-card__tag">{assignment.activeRoleCount} active role{assignment.activeRoleCount === 1 ? '' : 's'}</span>
          )}
          {skills.slice(0, 3).map((skill) => (
            <span className="library-card__tag" key={skill}>{skill}</span>
          ))}
        </div>
      </div>

      <div className="library-card__foot">
        <button type="button" className="ghost-button ghost-button--sm" onClick={onInspect}>
          Open Review
        </button>
        {failedParsing ? (
          <button type="button" className="primary-button primary-button--sm" onClick={onRetry} disabled={isRetrying}>
            {isRetrying ? 'Retrying...' : 'Retry Parse'}
          </button>
        ) : assignment.isInCurrentRole ? (
          <span className="muted text-sm font-semibold">
            Added to {selectedJob?.title ?? 'role'}
          </span>
        ) : (
          <button type="button" className="primary-button primary-button--sm" disabled={!canSelect || isAdding} onClick={onAddToRole}>
            {isAdding ? 'Adding…' : selectedJob ? 'Add to Role' : 'Pick a Role'}
          </button>
        )}
      </div>
    </article>
  )
}
