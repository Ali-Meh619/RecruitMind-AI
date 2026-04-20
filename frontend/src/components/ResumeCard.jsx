import { ScoreRing } from './ScoreRing'
import { formatExperienceYears } from '../lib/resumeFormatting'

function statusTone(parseStatus) {
  if (parseStatus === 'done') return 'success'
  if (parseStatus === 'failed' || parseStatus === 'needs_ocr') return 'danger'
  return 'warning'
}

function summaryForResume(resume, evaluation, activeJobTitle) {
  if (resume.parse_status === 'failed' || resume.parse_status === 'needs_ocr') {
    return resume.parse_error ?? 'RecruitMind could not finish parsing this PDF yet.'
  }
  if (evaluation?.experience_summary) {
    return evaluation.experience_summary
  }
  if (resume.parsed_data?.summary) {
    return resume.parsed_data.summary
  }
  if (activeJobTitle) {
    return `Resume parsed and ready for analysis against ${activeJobTitle}.`
  }
  return 'Resume parsed and ready for job-specific analysis.'
}

export function ResumeCard({ resume, evaluation = null, activeJobTitle, onOpen, onAnalyze, onRetry, retryPending = false }) {
  const parsed = resume.parsed_data ?? {}
  const score = evaluation?.match_score ?? 0
  const skills = parsed.skills ?? []
  const readyForAnalysis = resume.parse_status === 'done'
  const failedParsing = resume.parse_status === 'failed' || resume.parse_status === 'needs_ocr'
  const analyzeDisabled = !readyForAnalysis || !onAnalyze

  return (
    <article className="resume-card">
      <div className="resume-card__header">
        <div>
          <div className="eyebrow">Candidate</div>
          <h3>{parsed.name ?? resume.filename}</h3>
          <p className="muted">
            {parsed.location ?? 'Location unknown'} | {formatExperienceYears(parsed.years_experience)} exp
          </p>
        </div>
        <ScoreRing score={score} />
      </div>

      <div className="resume-card__body">
        <div className="status-row">
          <span className={`status-pill status-pill--${statusTone(resume.parse_status)}`}>
            {resume.parse_status}
          </span>
          {activeJobTitle && <span className="status-pill">scope {activeJobTitle}</span>}
          {evaluation?.confidence_score != null && (
            <span className="status-pill">confidence {Math.round(evaluation.confidence_score * 100)}%</span>
          )}
        </div>

        <p className={`summary-text ${failedParsing ? 'summary-text--error' : ''}`}>{summaryForResume(resume, evaluation, activeJobTitle)}</p>

        <div className="chip-row">
          {skills.slice(0, 6).map((skill) => (
            <span key={skill} className="chip">
              {skill}
            </span>
          ))}
        </div>
      </div>

      <div className="resume-card__actions">
        <button className="ghost-button" onClick={() => onOpen?.(resume)}>
          Inspect
        </button>
        {failedParsing ? (
          <button className="primary-button" onClick={() => onRetry?.(resume)} disabled={!onRetry || retryPending}>
            {retryPending ? 'Retrying...' : 'Retry parse'}
          </button>
        ) : (
          <button className="primary-button" disabled={analyzeDisabled} onClick={() => readyForAnalysis && onAnalyze?.(resume)}>
            {resume.parse_status === 'processing' || resume.parse_status === 'pending'
              ? 'Parsing...'
              : onAnalyze
                ? 'Analyze for role'
                : 'Select job'}
          </button>
        )}
      </div>
    </article>
  )
}

