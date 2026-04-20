/** Same-origin PDF served by the API (use with <a download> or window.open). */
export function resumePdfUrl(resumeId) {
  return `/api/resumes/${encodeURIComponent(resumeId)}/pdf`
}
