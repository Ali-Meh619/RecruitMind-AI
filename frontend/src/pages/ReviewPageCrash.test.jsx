import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useUiStore } from '../store/uiStore'
import { renderWithProviders } from '../test/testUtils'
import { ReviewPage } from './ReviewPage'

const listJobsMock = vi.fn()
const listCandidatesMock = vi.fn()
const analyzeMock = vi.fn()

vi.mock('../api/client', () => ({
  jobApi: {
    list: (...args) => listJobsMock(...args),
    listCandidates: (...args) => listCandidatesMock(...args),
    listRuns: vi.fn().mockResolvedValue([]),
  },
  resumeApi: {
    analyze: (...args) => analyzeMock(...args),
  },
  reviewApi: {
    create: vi.fn(),
  },
  compareApi: {
    compare: vi.fn(),
  },
  events: {
    analysisUrl: vi.fn().mockReturnValue('/api/analyze/status/mock-job-id'),
  }
}))

describe('ReviewPage crash test', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useUiStore.setState({
      selectedJobId: 'job-1',
      selectedResumeId: null,
    })
    
    listJobsMock.mockResolvedValue([{ id: 'job-1', title: 'Platform Engineer' }])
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
          parsed_data: { name: 'Avery Quinn' },
        },
        latest_evaluation: null // No evaluation -> empty state with "Run Analysis" button
      },
    ])
    analyzeMock.mockResolvedValue({})
    
    // Mock EventSource
    window.EventSource = class {
      constructor() {
        this.onmessage = null;
        this.close = vi.fn();
      }
    }
  })

  afterEach(() => {
    cleanup()
  })

  it('does not crash when clicking run analysis', async () => {
    const user = userEvent.setup()
    renderWithProviders(<ReviewPage />)

    expect((await screen.findAllByText('Avery Quinn')).length).toBeGreaterThan(0)
    const btn = screen.getByRole('button', { name: 'Run Analysis' })
    await user.click(btn)

    await waitFor(() => {
      expect(analyzeMock).toHaveBeenCalled()
    })
  })
})