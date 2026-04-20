export function resolveJobSelection(jobs, selectedJobId) {
  if (!jobs.length) return null
  return jobs.some((job) => job.id === selectedJobId) ? selectedJobId : jobs[0].id
}

/** Returns selected resume id only if it exists in the library; otherwise null (stale UI selection). */
export function resolveResumeSelection(resumes, selectedResumeId) {
  if (!selectedResumeId || !resumes?.length) return null
  return resumes.some((r) => r.id === selectedResumeId) ? selectedResumeId : null
}

export function formatJobLabel(job) {
  const parts = [job.title]
  if (job.department) parts.push(job.department)
  if (job.version != null) parts.push(`v${job.version}`)
  if (job.id) parts.push(job.id.slice(0, 6))
  return parts.join(' | ')
}

export function getEvaluationForJob(resume, jobId) {
  if (!jobId) return null
  const evaluations = (resume.evaluations ?? []).filter((evaluation) => evaluation.job_id === jobId)
  evaluations.sort((left, right) => {
    const scoreDelta = (right.match_score ?? 0) - (left.match_score ?? 0)
    if (scoreDelta !== 0) return scoreDelta
    return (right.confidence_score ?? 0) - (left.confidence_score ?? 0)
  })
  return evaluations[0] ?? null
}

export function sortResumesForJob(resumes, jobId) {
  return [...resumes].sort((left, right) => {
    const leftEvaluation = getEvaluationForJob(left, jobId)
    const rightEvaluation = getEvaluationForJob(right, jobId)
    const scoreDelta = (rightEvaluation?.match_score ?? -1) - (leftEvaluation?.match_score ?? -1)
    if (scoreDelta !== 0) return scoreDelta
    const confidenceDelta = (rightEvaluation?.confidence_score ?? -1) - (leftEvaluation?.confidence_score ?? -1)
    if (confidenceDelta !== 0) return confidenceDelta
    return new Date(right.upload_timestamp ?? 0).valueOf() - new Date(left.upload_timestamp ?? 0).valueOf()
  })
}

export function flattenEvaluationsForJob(resumes, jobs, jobId) {
  const jobMap = new Map(jobs.map((job) => [job.id, job]))
  return resumes
    .flatMap((resume) =>
      (resume.evaluations ?? [])
        .filter((evaluation) => !jobId || evaluation.job_id === jobId)
        .map((evaluation) => ({
          ...evaluation,
          candidate_name: resume.parsed_data?.name ?? resume.filename,
          job_title: jobMap.get(evaluation.job_id)?.title ?? 'Job',
          resume_id: resume.id,
          parse_status: resume.parse_status,
          parse_error: resume.parse_error,
        })),
    )
    .sort((left, right) => {
      const statusWeight = (value) => {
        if (value === 'flagged') return 3
        if (value === 'pending') return 2
        if (value === 'approved') return 1
        return 0
      }
      const statusDelta = statusWeight(right.reviewer_status) - statusWeight(left.reviewer_status)
      if (statusDelta !== 0) return statusDelta
      return (right.match_score ?? 0) - (left.match_score ?? 0)
    })
}

export function latestEvaluationFromCandidate(candidate) {
  return candidate?.latest_evaluation ?? null
}

export function isResumeInCandidatePool(candidates, resumeId) {
  return candidates.some((candidate) => candidate.resume_id === resumeId && candidate.is_active !== false)
}

export function sortCandidatesForReview(candidates) {
  return [...candidates].sort((left, right) => {
    const leftEvaluation = latestEvaluationFromCandidate(left)
    const rightEvaluation = latestEvaluationFromCandidate(right)
    const reviewWeight = (value) => {
      if (value === 'flagged') return 4
      if (value === 'pending') return 3
      if (value === 'approved') return 2
      if (value === 'rejected') return 1
      return 0
    }
    const reviewDelta =
      reviewWeight(rightEvaluation?.reviewer_status) - reviewWeight(leftEvaluation?.reviewer_status)
    if (reviewDelta !== 0) return reviewDelta
    const scoreDelta = (rightEvaluation?.match_score ?? -1) - (leftEvaluation?.match_score ?? -1)
    if (scoreDelta !== 0) return scoreDelta
    return new Date(right.updated_at ?? 0).valueOf() - new Date(left.updated_at ?? 0).valueOf()
  })
}

export function latestRun(runs) {
  if (!runs?.length) return null
  return [...runs].sort((left, right) => {
    return new Date(right.created_at ?? 0).valueOf() - new Date(left.created_at ?? 0).valueOf()
  })[0]
}

export function activeRun(runs) {
  return runs.find((run) => run.status === 'running' || run.status === 'queued') ?? latestRun(runs)
}

export function runItemForResume(runs, resumeId) {
  const run = activeRun(runs)
  return run?.items?.find((item) => item.resume_id === resumeId) ?? null
}
