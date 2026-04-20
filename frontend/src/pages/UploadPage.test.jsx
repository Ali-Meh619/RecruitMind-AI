import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useUiStore } from '../store/uiStore'
import { renderWithProviders } from '../test/testUtils'
import { UploadPage } from './UploadPage'

const listJobsMock = vi.fn()
const listCandidatesMock = vi.fn()
const addCandidatesMock = vi.fn()
const listResumesMock = vi.fn()
const retryMock = vi.fn()
const uploadMock = vi.fn()

vi.mock('../components/DropZone', () => ({
  DropZone: () => <div data-testid="drop-zone" />,
}))

vi.mock('../api/client', () => ({
  jobApi: {
    list: (...args) => listJobsMock(...args),
    listCandidates: (...args) => listCandidatesMock(...args),
    addCandidates: (...args) => addCandidatesMock(...args),
  },
  resumeApi: {
    list: (...args) => listResumesMock(...args),
    retry: (...args) => retryMock(...args),
    upload: (...args) => uploadMock(...args),
  },
}))

describe('UploadPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useUiStore.setState({
      selectedJobId: 'job-1',
      selectedResumeId: null,
    })
    listJobsMock.mockResolvedValue([{ id: 'job-1', title: 'Platform Engineer' }])
    listCandidatesMock.mockResolvedValue([{ id: 'candidate-1', resume_id: 'resume-1', is_active: true }])
    listResumesMock.mockResolvedValue([
      {
        id: 'resume-1',
        filename: 'avery.pdf',
        parse_status: 'done',
        upload_timestamp: '2026-01-01T00:00:00Z',
        active_role_count: 1,
        active_roles: [{ job_id: 'job-1', job_title: 'Platform Engineer', stage: 'sourced' }],
        parsed_data: { name: 'Avery Quinn', location: 'Remote', years_experience: 8, skills: ['Python'] },
      },
      {
        id: 'resume-2',
        filename: 'jamie.pdf',
        parse_status: 'done',
        upload_timestamp: '2026-01-02T00:00:00Z',
        active_role_count: 0,
        active_roles: [],
        parsed_data: { name: 'Jamie Fox', location: 'Berlin', years_experience: 5, skills: ['Docker', 'Terraform'] },
      },
    ])
    addCandidatesMock.mockResolvedValue([])
    retryMock.mockResolvedValue({})
    uploadMock.mockResolvedValue([])
  })

  afterEach(() => {
    cleanup()
  })

  it('supports bulk selecting resumes and adding them to the role table', async () => {
    const user = userEvent.setup()
    renderWithProviders(<UploadPage />)

    expect(await screen.findByText('Candidate Pool')).toBeInTheDocument()
    expect(await screen.findByText('Jamie Fox')).toBeInTheDocument()

    await user.click(screen.getByRole('checkbox', { name: 'Select Jamie Fox for role pool' }))
    await user.click(screen.getByRole('button', { name: 'Add selected resumes to current role' }))

    await waitFor(() => {
      expect(addCandidatesMock).toHaveBeenCalledWith('job-1', {
        resume_ids: ['resume-2'],
        source: 'library',
      })
    })
  })
})
