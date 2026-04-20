import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useUiStore } from '../store/uiStore'
import { renderWithProviders } from '../test/testUtils'
import { ReviewPage } from './ReviewPage'

const listJobsMock = vi.fn()
const listCandidatesMock = vi.fn()
const listRunsMock = vi.fn()
const createReviewMock = vi.fn()
const auditLogMock = vi.fn()
const compareMock = vi.fn()

vi.mock('../api/client', () => ({
  jobApi: {
    list: (...args) => listJobsMock(...args),
    listCandidates: (...args) => listCandidatesMock(...args),
    listRuns: (...args) => listRunsMock(...args),
  },
  reviewApi: {
    create: (...args) => createReviewMock(...args),
    auditLog: (...args) => auditLogMock(...args),
  },
  compareApi: {
    compare: (...args) => compareMock(...args),
  },
}))

describe('ReviewPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useUiStore.setState({
      selectedJobId: 'job-1',
      selectedResumeId: 'resume-1',
    })
    listJobsMock.mockResolvedValue([{ id: 'job-1', title: 'Platform Engineer', department: 'Platform', version: 1 }])
    listCandidatesMock.mockResolvedValue([
      {
        id: 'candidate-1',
        job_id: 'job-1',
        resume_id: 'resume-1',
        stage: 'screening',
        resume: {
          id: 'resume-1',
          filename: 'avery.pdf',
          parse_status: 'done',
          parsed_data: { name: 'Avery Quinn', location: 'Remote' },
        },
        latest_evaluation: {
          id: 'eval-1',
          resume_id: 'resume-1',
          job_id: 'job-1',
          status: 'complete',
          reviewer_status: 'pending',
          recommendation: 'yes',
          match_score: 87,
          experience_summary: 'Strong backend profile with AWS delivery evidence.',
          anomalies: ['Timeline gap between 2021 and 2022'],
          dimension_scores: {
            must_have_fit: { score: 90, summary: 'Strong must-have coverage.' },
            delivery_impact: { score: 82, summary: 'Good quantified delivery evidence.' },
          },
          evidence_claims: [
            {
              id: 'claim-1',
              title: 'Evidence of Python depth',
              summary: 'Multiple sections mention Python platform ownership.',
              citations: [{ section: 'experience', source_type: 'resume' }],
            },
          ],
          structured_output: {
            strengths: ['Python', 'AWS', 'FastAPI'],
            gaps: ['Kubernetes'],
          },
        },
      },
      {
        id: 'candidate-2',
        job_id: 'job-1',
        resume_id: 'resume-2',
        stage: 'screening',
        resume: {
          id: 'resume-2',
          filename: 'jamie.pdf',
          parse_status: 'done',
          parsed_data: { name: 'Jamie Fox', location: 'Berlin' },
        },
        latest_evaluation: {
          id: 'eval-2',
          resume_id: 'resume-2',
          job_id: 'job-1',
          status: 'complete',
          reviewer_status: 'flagged',
          recommendation: 'maybe',
          match_score: 61,
          experience_summary: 'Mixed profile with partial required-skill coverage.',
          anomalies: [],
          dimension_scores: {},
          evidence_claims: [],
          structured_output: {
            strengths: ['React'],
            gaps: ['Python'],
          },
        },
      },
    ])
    listRunsMock.mockResolvedValue([
      {
        id: 'run-1',
        status: 'completed',
        trigger: 'role_batch',
        created_at: '2026-01-01T00:00:00Z',
        items: [
          {
            id: 1,
            analysis_run_id: 'run-1',
            resume_id: 'resume-1',
            status: 'completed',
            summary: 'Avery completed',
            updated_at: '2026-01-01T00:05:00Z',
          },
        ],
      },
    ])
    auditLogMock.mockResolvedValue([{ id: 1, action: 'completed', entity_type: 'evaluation', entity_id: 'eval-1', metadata_json: {} }])
    createReviewMock.mockResolvedValue({ id: 'review-1' })
    compareMock.mockResolvedValue({ candidates: [] })
  })

  it('renders evidence-backed reviewer details and submits decisions', async () => {
    renderWithProviders(<ReviewPage />)

    expect((await screen.findAllByText('Avery Quinn')).length).toBeGreaterThan(0)
    expect(screen.getByText('Strong backend profile with AWS delivery evidence.')).toBeInTheDocument()
    expect(screen.getByText('Strong must-have coverage.')).toBeInTheDocument()
    expect(screen.getByText('Evidence of Python depth')).toBeInTheDocument()
    expect(screen.getByText('Timeline gap between 2021 and 2022')).toBeInTheDocument()
    expect(screen.getByText('Avery completed')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Approve' }))

    await waitFor(() => {
      expect(createReviewMock).toHaveBeenCalledWith({
        evaluation_id: 'eval-1',
        decision: 'approved',
        reviewer_note: 'Approved in review workspace',
        reviewer_id: 'human_reviewer',
      })
    })
  })
})
