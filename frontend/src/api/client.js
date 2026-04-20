import axios from 'axios'

export const api = axios.create({
  baseURL: '/',
  headers: {
    'Content-Type': 'application/json',
  },
})

export const resumeApi = {
  list: async () => (await api.get('/api/resumes/')).data,
  get: async (id) => (await api.get(`/api/resumes/${id}`)).data,
  getChunks: async (id) => (await api.get(`/api/resumes/${id}/chunks`)).data,
  upload: async (files) => {
    const form = new FormData()
    files.forEach((file) => form.append('files', file))
    const response = await api.post('/api/resumes/upload', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return response.data
  },
  retry: async (resumeId) => (await api.post(`/api/resumes/${resumeId}/retry`)).data,
  analyze: async (resumeId, jobId, additionalPrompt) =>
    (
      await api.post(`/api/analyze/resume/${resumeId}`, {
        job_id: jobId,
        additional_prompt: additionalPrompt ?? null,
      })
    ).data,
}

export const jobApi = {
  list: async () => (await api.get('/api/jobs/')).data,
  create: async (payload) => (await api.post('/api/jobs/', payload)).data,
  update: async (id, payload) => (await api.put(`/api/jobs/${id}`, payload)).data,
  enhance: async (id) => (await api.post(`/api/jobs/${id}/enhance`)).data,
  analyze: async (jobId, payload) => (await api.post(`/api/analyze/job/${jobId}`, payload)).data,
  listCandidates: async (jobId) => (await api.get(`/api/jobs/${jobId}/candidates/`)).data,
  addCandidates: async (jobId, payload) => (await api.post(`/api/jobs/${jobId}/candidates/`, payload)).data,
  updateCandidate: async (jobId, candidateId, payload) =>
    (await api.put(`/api/jobs/${jobId}/candidates/${candidateId}`, payload)).data,
  removeCandidate: async (jobId, candidateId) => (await api.delete(`/api/jobs/${jobId}/candidates/${candidateId}`)).data,
  draftOutreach: async (jobId, candidateId) =>
    (await api.post(`/api/jobs/${jobId}/candidates/${candidateId}/outreach-draft`)).data,
  listRuns: async (jobId) => (await api.get(`/api/jobs/${jobId}/analysis-runs/`)).data,
  createRun: async (jobId, payload) => (await api.post(`/api/jobs/${jobId}/analysis-runs/`, payload)).data,
  getRun: async (runId) => (await api.get(`/api/analysis-runs/${runId}`)).data,
  listMonitors: async (jobId) => (await api.get(`/api/jobs/${jobId}/monitors/`)).data,
  createMonitor: async (jobId, payload) => (await api.post(`/api/jobs/${jobId}/monitors/`, payload)).data,
  updateMonitor: async (jobId, monitorId, payload) =>
    (await api.put(`/api/jobs/${jobId}/monitors/${monitorId}`, payload)).data,
  evaluateMonitor: async (jobId, monitorId) =>
    (await api.post(`/api/jobs/${jobId}/monitors/${monitorId}/evaluate`)).data,
}

export const reviewApi = {
  list: async () => (await api.get('/api/reviews/')).data,
  create: async (payload) => (await api.post('/api/reviews/', payload)).data,
  auditLog: async () => (await api.get('/api/reviews/audit-log')).data,
}

export const analyticsApi = {
  overview: async (jobId) => (await api.get('/api/analytics/overview', { params: jobId ? { job_id: jobId } : {} })).data,
  skills: async (jobId) => (await api.get('/api/analytics/skills', { params: jobId ? { job_id: jobId } : {} })).data,
  scores: async (jobId) => (await api.get(`/api/analytics/scores/${jobId}`)).data,
}

export const chatApi = {
  suggestions: async ({ operatingMode, jobId, resumeId } = {}) =>
    (
      await api.get('/api/chat/suggestions', {
        params: {
          ...(operatingMode ? { operating_mode: operatingMode } : {}),
          ...(jobId ? { job_id: jobId } : {}),
          ...(resumeId ? { resume_id: resumeId } : {}),
        },
      })
    ).data,
  async *stream(payload) {
    const { signal, ...requestBody } = payload
    const response = await fetch('/api/chat/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(requestBody),
      signal,
    })
    if (!response.ok || !response.body) {
      const errorText = await response.text().catch(() => '')
      if (errorText) {
        let detailMessage = null
        try {
          const parsed = JSON.parse(errorText)
          const detail =
            parsed?.detail?.message ??
            parsed?.detail ??
            parsed?.message
          detailMessage = typeof detail === 'string' ? detail : null
        } catch {
          detailMessage = null
        }
        throw new Error(detailMessage ?? errorText)
      }
      throw new Error('Unable to stream chat response')
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    while (true) {
      const { done, value } = await reader.read()
      if (done) {
        break
      }
      buffer += decoder.decode(value, { stream: true })
      const parts = buffer.split('\n\n')
      buffer = parts.pop() ?? ''

      for (const part of parts) {
        const clean = part
          .split('\n')
          .filter((line) => line.startsWith('data:'))
          .map((line) => line.replace(/^data:\s*/, '').trim())
          .join('')
        if (!clean) continue
        yield JSON.parse(clean)
      }
    }

    const trailing = buffer
      .split('\n')
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.replace(/^data:\s*/, '').trim())
      .join('')
    if (trailing) {
      yield JSON.parse(trailing)
    }
  },
}

export const conversationApi = {
  list: async ({ jobId, resumeId } = {}) =>
    (
      await api.get('/api/conversations/', {
        params: {
          ...(jobId ? { job_id: jobId } : {}),
          ...(resumeId ? { resume_id: resumeId } : {}),
        },
      })
    ).data,
  create: async (payload) => (await api.post('/api/conversations/', payload)).data,
  get: async (conversationId) => (await api.get(`/api/conversations/${conversationId}`)).data,
  delete: async (conversationId) => (await api.delete(`/api/conversations/${conversationId}`)).data,
}

export const compareApi = {
  compare: async (payload) => (await api.post('/api/analyze/compare', payload)).data,
}

export const systemApi = {
  health: async () => (await api.get('/health')).data,
}

export const events = {
  analysisUrl: (jobId) => `/api/analyze/status/${jobId}`,
}
