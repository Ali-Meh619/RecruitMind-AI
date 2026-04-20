import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useUiStore } from '../store/uiStore'
import { renderWithProviders } from '../test/testUtils'
import { JobsPage } from './JobsPage'

const navigateMock = vi.fn()
const listJobsMock = vi.fn()
const listCandidatesMock = vi.fn()
const listRunsMock = vi.fn()
const createJobMock = vi.fn()
const createRunMock = vi.fn()
const enhanceJobMock = vi.fn()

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
    create: (...args) => createJobMock(...args),
    createRun: (...args) => createRunMock(...args),
    enhance: (...args) => enhanceJobMock(...args),
  },
}))

describe('JobsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useUiStore.setState({
      selectedJobId: 'job-1',
      selectedResumeId: null,
    })
    listJobsMock.mockResolvedValue([
      {
        id: 'job-1',
        title: 'Platform Engineer',
        department: 'Platform',
        seniority_level: 'Senior',
        version: 2,
        description_text: 'Own backend services and cloud infrastructure.',
        required_skills: ['Python', 'AWS'],
      },
      {
        id: 'job-2',
        title: 'Frontend Engineer',
        department: 'Product',
        seniority_level: 'Senior',
        version: 3,
        description_text: 'Lead React and TypeScript delivery.',
        required_skills: ['React', 'TypeScript'],
      },
    ])
    listCandidatesMock.mockResolvedValue([])
    listRunsMock.mockResolvedValue([])
    createJobMock.mockResolvedValue({
      id: 'job-3',
      title: 'Staff Engineer',
    })
    createRunMock.mockResolvedValue({})
    enhanceJobMock.mockResolvedValue({
      improved_description: 'Sharper role brief.',
      missing_requirements: [],
    })
  })

  it('navigates into the candidate workspace when opening a role', async () => {
    const user = userEvent.setup()
    renderWithProviders(<JobsPage />)

    expect(await screen.findByText('Commercial role list')).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: 'Open workspace' })).toHaveLength(2)
    })

    await user.click(screen.getAllByRole('button', { name: 'Open workspace' })[1])

    await waitFor(() => {
      expect(useUiStore.getState().selectedJobId).toBe('job-2')
      expect(navigateMock).toHaveBeenCalledWith('/candidates')
    })
  })
})
