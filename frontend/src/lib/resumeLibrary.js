export function resumeDisplayName(resume) {
  return resume?.parsed_data?.name ?? resume?.filename ?? 'Unknown candidate'
}

export function resumeActiveRoles(resume) {
  return Array.isArray(resume?.active_roles) ? resume.active_roles : []
}

export function resumeAssignmentState(resume, currentJobId) {
  const activeRoles = resumeActiveRoles(resume)
  const currentRole = currentJobId
    ? activeRoles.find((role) => role.job_id === currentJobId) ?? null
    : null
  const otherRoles = currentJobId
    ? activeRoles.filter((role) => role.job_id !== currentJobId)
    : activeRoles

  return {
    activeRoles,
    activeRoleCount: Number(resume?.active_role_count ?? activeRoles.length ?? 0),
    currentRole,
    otherRoles,
    isUnassigned: activeRoles.length === 0,
    isInCurrentRole: Boolean(currentRole),
  }
}

export function latestWorkEntry(resume) {
  const workHistory = Array.isArray(resume?.parsed_data?.work_history)
    ? resume.parsed_data.work_history
    : []
  return workHistory.find((entry) => entry && typeof entry === 'object') ?? null
}

export function formatWorkEntry(entry) {
  if (!entry || typeof entry !== 'object') return null
  const title = entry.role_title ?? entry.title ?? null
  const employer = entry.employer ?? entry.company ?? null
  const dateRange = entry.date_range ?? entry.years ?? entry.dates ?? null
  const headline = [title, employer].filter(Boolean).join(' at ')
  return [headline, dateRange].filter(Boolean).join(' • ') || null
}

export function primaryEducationLine(resume) {
  const education = Array.isArray(resume?.parsed_data?.education) ? resume.parsed_data.education : []
  const first = education[0]
  if (!first) return null
  if (typeof first === 'string') return first
  const degree = first.degree ?? null
  const institution = first.institution ?? first.school ?? null
  const years = first.date_range ?? first.years ?? first.years_attended ?? first.dates ?? null
  return [degree, institution, years].filter(Boolean).join(' • ') || null
}

export function resumeHighlights(resume, limit = 3) {
  const parsed = resume?.parsed_data ?? {}
  const profileHighlights = Array.isArray(parsed.profile_highlights) ? parsed.profile_highlights : []
  if (profileHighlights.length > 0) {
    return profileHighlights.slice(0, limit)
  }

  const workHistory = Array.isArray(parsed.work_history) ? parsed.work_history : []
  const roleHighlights = workHistory.flatMap((entry) =>
    Array.isArray(entry?.highlights) ? entry.highlights : [],
  )
  if (roleHighlights.length > 0) {
    return roleHighlights.slice(0, limit)
  }

  const projects = Array.isArray(parsed.projects) ? parsed.projects : []
  return projects
    .map((project) => project?.details ?? project?.name ?? null)
    .filter(Boolean)
    .slice(0, limit)
}

export function resumeSkillPreview(resume, limit = 6) {
  const skills = Array.isArray(resume?.parsed_data?.skills) ? resume.parsed_data.skills : []
  return skills.slice(0, limit)
}

export function resumeExpertisePreview(resume, limit = 4) {
  const expertise = Array.isArray(resume?.parsed_data?.domain_expertise)
    ? resume.parsed_data.domain_expertise
    : []
  return expertise.slice(0, limit)
}
