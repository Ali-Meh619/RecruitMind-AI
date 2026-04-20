import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useUiStore } from '../store/uiStore'
import { renderWithProviders } from '../test/testUtils'
import { DashboardPage } from './DashboardPage'

const navigateMock = vi.fn()
const listJobsMock = vi.fn()
const listCandidatesMock = vi.fn()
const listRunsMock = vi.fn()
const addCandidatesMock = vi.fn()
const updateCandidateMock = vi.fn()
const removeCandidateMock = vi.fn()
const createRunMock = vi.fn()
const draftOutreachMock = vi.fn()
const listResumesMock = vi.fn()

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom')
  return {
    ...actual,
    useNavigate: () => navigateMock,
  }
})

vi.mock('../api/client', () => ({
  jobApi: {
    list: (...args) => listJobsMock(...args),
    listCandidates: (...args) => listCandidatesMock(...args),
    listRuns: (...args) => listRunsMock(...args),
    addCandidates: (...args) => addCandidatesMock(...args),
    updateCandidate: (...args) => updateCandidateMock(...args),
    removeCandidate: (...args) => removeCandidateMock(...args),
    createRun: (...args) => createRunMock(...args),
    draftOutreach: (...args) => draftOutreachMock(...args),
  },
  resumeApi: {
    list: (...args) => listResumesMock(...args),
  },
}))

describe('DashboardPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    Object.defineProperty(window.navigator, 'clipboard', {
      configurable: true,
      value: {
        writeText: vi.fn().mockResolvedValue(undefined),
      },
    })
    useUiStore.setState({
      selectedJobId: 'job-1',
      selectedResumeId: null,
    })
    listJobsMock.mockResolvedValue([{ id: 'job-1', title: 'Platform Engineer', required_skills: ['Python', 'AWS'] }])
    listCandidatesMock.mockResolvedValue([
      {
        id: 'candidate-1',
        resume_id: 'resume-1',
        stage: 'screening',
        resume: {
          id: 'resume-1',
          filename: 'avery.pdf',
          parsed_data: { name: 'Avery Quinn', location: 'Remote', summary: 'Strong backend engineer.' },
        },
        latest_evaluation: {
          id: 'eval-1',
          status: 'complete',
          reviewer_status: 'pending',
          match_score: 87,
          recommendation: 'yes',
          experience_summary: 'Strong backend engineer.',
          structured_output: { strengths: ['Python', 'AWS'] },
        },
      },
    ])
    listRunsMock.mockResolvedValue([
      { id: 'run-1', status: 'completed', completed_candidates: 1, total_candidates: 1, created_at: '2026-01-01T00:00:00Z', items: [] },
    ])
    listResumesMock.mockResolvedValue([
      {
        id: 'resume-1',
        filename: 'avery.pdf',
        parse_status: 'done',
        parsed_data: { name: 'Avery Quinn', location: 'Remote', summary: 'Strong backend engineer.', skills: ['Python', 'AWS'] },
      },
      {
        id: 'resume-2',
        filename: 'jamie.pdf',
        parse_status: 'done',
        parsed_data: { name: 'Jamie Fox', location: 'Berlin', summary: 'Additional candidate.', skills: ['Docker', 'Terraform'] },
      },
    ])
    addCandidatesMock.mockResolvedValue([])
    updateCandidateMock.mockResolvedValue({})
    removeCandidateMock.mockResolvedValue({})
    createRunMock.mockResolvedValue({ id: 'run-2', status: 'queued', total_candidates: 1 })
    draftOutreachMock.mockResolvedValue({
      job_id: 'job-1',
      candidate_id: 'candidate-1',
      resume_id: 'resume-1',
      candidate_name: 'Avery Quinn',
      subject: 'Platform Engineer opportunity for Avery Quinn',
      body: 'Hello Avery',
    })
  })

  afterEach(() => {
    cleanup()
  })

  it('shows role candidates and supports pool actions', async () => {
    renderWithProviders(<DashboardPage />)

    expect(await screen.findByRole('button', { name: 'Analyze candidate' })).toBeInTheDocument()
    expect(screen.getByText('Avery Quinn')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Overview & Activity' }))
    expect(await screen.findByText('Platform Engineer candidate pool')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /Available Library Resumes/ }))
    expect(await screen.findByText('Jamie Fox')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Add to role' })).toHaveLength(1)

    await userEvent.click(screen.getByRole('button', { name: /Candidate Pool/ }))
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Stage for Avery Quinn' }), 'shortlist')

    await waitFor(() => {
      expect(updateCandidateMock).toHaveBeenCalledWith('job-1', 'candidate-1', { stage: 'shortlist' })
    })
    expect((await screen.findAllByText('Stage updated')).length).toBeGreaterThan(0)

    await userEvent.click(screen.getByRole('button', { name: 'Overview & Activity' }))
    await userEvent.click(screen.getByRole('button', { name: 'Analyze role pool' }))
    await waitFor(() => {
      expect(createRunMock).toHaveBeenCalledWith('job-1', {
        resume_ids: ['resume-1'],
        trigger: 'single_candidate',
      })
    })
    expect(await screen.findByText('Analysis run created')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /Candidate Pool/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Draft outreach' }))
    await waitFor(() => {
      expect(draftOutreachMock).toHaveBeenCalledWith('job-1', 'candidate-1')
    })
    expect(await screen.findByDisplayValue('Platform Engineer opportunity for Avery Quinn')).toBeInTheDocument()
  })

  it('shows a failure toast when clipboard copy is blocked', async () => {
    window.navigator.clipboard.writeText.mockRejectedValueOnce(new Error('blocked'))

    renderWithProviders(<DashboardPage />)

    await screen.findByRole('button', { name: 'Analyze candidate' })
    await userEvent.click(screen.getByRole('button', { name: /Candidate Pool/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Draft outreach' }))
    await waitFor(() => {
      expect(draftOutreachMock).toHaveBeenCalledWith('job-1', 'candidate-1')
    })

    await userEvent.click(await screen.findByRole('button', { name: 'Copy outreach' }))

    expect(await screen.findByText('Clipboard unavailable')).toBeInTheDocument()
    expect(screen.getByText(/blocked copying the outreach draft/i)).toBeInTheDocument()
  })

  it('counts needs_more candidates as still needing review and parses experience strings', async () => {
    listCandidatesMock.mockResolvedValue([
      {
        id: 'candidate-1',
        resume_id: 'resume-1',
        stage: 'screening',
        resume: {
          id: 'resume-1',
          filename: 'avery.pdf',
          parsed_data: { name: 'Avery Quinn', location: 'Remote', summary: 'Strong backend engineer.' },
        },
        latest_evaluation: {
          id: 'eval-1',
          status: 'complete',
          reviewer_status: 'pending',
          match_score: 87,
          recommendation: 'yes',
          experience_summary: 'Strong backend engineer.',
          structured_output: { strengths: ['Python', 'AWS'] },
        },
      },
      {
        id: 'candidate-2',
        resume_id: 'resume-2',
        stage: 'interview',
        resume: {
          id: 'resume-2',
          filename: 'jamie.pdf',
          parsed_data: { name: 'Jamie Fox', location: 'Berlin', summary: 'Additional candidate.' },
        },
        latest_evaluation: {
          id: 'eval-2',
          status: 'complete',
          reviewer_status: 'needs_more',
          match_score: 72,
          recommendation: 'follow-up',
          experience_summary: 'Needs more evidence.',
          structured_output: { strengths: ['Terraform'] },
        },
      },
    ])
    listResumesMock.mockResolvedValue([
      {
        id: 'resume-1',
        filename: 'avery.pdf',
        parse_status: 'done',
        parsed_data: { name: 'Avery Quinn', location: 'Remote', summary: 'Strong backend engineer.', skills: ['Python', 'AWS'] },
      },
      {
        id: 'resume-2',
        filename: 'jamie.pdf',
        parse_status: 'done',
        parsed_data: { name: 'Jamie Fox', location: 'Berlin', summary: 'Additional candidate.', skills: ['Docker', 'Terraform'] },
      },
      {
        id: 'resume-3',
        filename: 'taylor.pdf',
        parse_status: 'done',
        parsed_data: { name: 'Taylor Ray', location: 'Remote', years_experience: '10+ years', skills: ['Go'] },
      },
    ])

    renderWithProviders(<DashboardPage />)

    await userEvent.click(await screen.findByRole('button', { name: 'Overview & Activity' }))
    expect(await screen.findByText('Platform Engineer candidate pool')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: /Available Library Resumes/ }))
    expect(await screen.findByText('10 yrs')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Overview & Activity' }))
    await waitFor(() => {
      expect(screen.getByText('Needs review').closest('.metric-card')).toHaveTextContent('2')
    })
  })

  it('paginates the candidate pool', async () => {
    listCandidatesMock.mockResolvedValue(
      Array.from({ length: 9 }, (_, index) => ({
        id: `candidate-${index + 1}`,
        resume_id: `resume-${index + 1}`,
        stage: 'screening',
        resume: {
          id: `resume-${index + 1}`,
          filename: `candidate-${index + 1}.pdf`,
          parsed_data: {
            name: `Candidate ${index + 1}`,
            location: 'Remote',
            summary: `Candidate ${index + 1} summary.`,
          },
        },
        latest_evaluation: {
          id: `eval-${index + 1}`,
          status: 'complete',
          reviewer_status: 'pending',
          match_score: 90 - index,
          recommendation: 'yes',
          experience_summary: `Candidate ${index + 1} summary.`,
          structured_output: { strengths: ['Python'] },
        },
      })),
    )

    renderWithProviders(<DashboardPage />)

    expect(await screen.findByText('Candidate 1')).toBeInTheDocument()
    expect(screen.queryByText('Candidate 9')).not.toBeInTheDocument()
    expect(screen.getByText('Showing 1-8 of 9 candidates')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Next' }))

    expect(await screen.findByText('Candidate 9')).toBeInTheDocument()
    expect(screen.getByText('Page 2 / 2')).toBeInTheDocument()
  })
})
