import { cleanup, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useUiStore } from '../store/uiStore'
import { renderWithProviders } from '../test/testUtils'
import { AnalyticsPage } from './AnalyticsPage'

const navigateMock = vi.fn()
const listJobsMock = vi.fn()
const listRunsMock = vi.fn()
const listCandidatesMock = vi.fn()
const listMonitorsMock = vi.fn()
const createMonitorMock = vi.fn()
const evaluateMonitorMock = vi.fn()
const overviewMock = vi.fn()
const skillsMock = vi.fn()
const scoresMock = vi.fn()

vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }) => <div>{children}</div>,
  BarChart: ({ children }) => <div>{children}</div>,
  CartesianGrid: () => null,
  Tooltip: () => null,
  XAxis: () => null,
  YAxis: () => null,
  Bar: () => null,
}))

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
    listRuns: (...args) => listRunsMock(...args),
    listCandidates: (...args) => listCandidatesMock(...args),
    listMonitors: (...args) => listMonitorsMock(...args),
    createMonitor: (...args) => createMonitorMock(...args),
    evaluateMonitor: (...args) => evaluateMonitorMock(...args),
  },
  analyticsApi: {
    overview: (...args) => overviewMock(...args),
    skills: (...args) => skillsMock(...args),
    scores: (...args) => scoresMock(...args),
  },
}))

describe('AnalyticsPage', () => {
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
        required_skills: ['Python', 'AWS', 'FastAPI'],
      },
    ])
    listCandidatesMock.mockResolvedValue([
      {
        id: 'candidate-1',
        stage: 'screening',
        latest_evaluation: { reviewer_status: 'flagged' },
      },
      {
        id: 'candidate-2',
        stage: 'shortlist',
        latest_evaluation: { reviewer_status: 'pending' },
      },
    ])
    listRunsMock.mockResolvedValue([
      {
        id: 'run-1',
        trigger: 'role_batch',
        status: 'queued',
        completed_candidates: 1,
        total_candidates: 2,
        failed_candidates: 0,
      },
    ])
    overviewMock.mockResolvedValue({
      total_resumes: 2,
      completed_evaluations: 2,
      approval_rate: 0.5,
      anomaly_flag_count: 1,
      average_match_score: 78,
    })
    skillsMock.mockResolvedValue([
      { skill: 'python', frequency: 2 },
      { skill: 'aws', frequency: 1 },
    ])
    scoresMock.mockResolvedValue([
      { bucket: '70-79', count: 1 },
      { bucket: '80-89', count: 1 },
    ])
    listMonitorsMock.mockResolvedValue([
      {
        id: 'monitor-1',
        kind: 'daily_digest',
        frequency: 'daily',
        latest_summary: 'Daily digest for Platform Engineer: 2 candidates in pool.',
        recommended_actions_json: [{ label: 'Open review', route: '/review' }],
      },
    ])
    createMonitorMock.mockResolvedValue({})
    evaluateMonitorMock.mockResolvedValue({})
  })

  afterEach(() => {
    cleanup()
  })

  it('renders operator insights and next actions', async () => {
    const user = userEvent.setup()
    renderWithProviders(<AnalyticsPage />)

    expect(await screen.findByText('Platform Engineer operator dashboard')).toBeInTheDocument()
    expect(await screen.findByText('Resolve flagged risk signals')).toBeInTheDocument()
    expect(screen.getByText('Stage movement by role')).toBeInTheDocument()
    expect(screen.getByText('screening')).toBeInTheDocument()
    expect(screen.getByText('Where the pool is strong and where it is thin')).toBeInTheDocument()
    expect(screen.getByText('Track analysis progress')).toBeInTheDocument()
    expect(screen.getByText('Resolve flagged risk signals')).toBeInTheDocument()
    expect(screen.getByText('Opt-in alerts and bounded follow-up summaries')).toBeInTheDocument()
    expect(screen.getByText('Daily digest for Platform Engineer: 2 candidates in pool.')).toBeInTheDocument()

    await user.click(screen.getAllByRole('button', { name: 'Open review' })[0])
    expect(navigateMock).toHaveBeenCalledWith('/review')
  })

  it('matches required skills using the same normalization aliases as the backend', async () => {
    listJobsMock.mockResolvedValue([
      {
        id: 'job-1',
        title: 'Platform Engineer',
        required_skills: ['TypeScript'],
      },
    ])
    skillsMock.mockResolvedValue([{ skill: 'ts', frequency: 3 }])

    renderWithProviders(<AnalyticsPage />)

    expect(await screen.findByText('Where the pool is strong and where it is thin')).toBeInTheDocument()
    expect(await screen.findByText('covered')).toBeInTheDocument()
    expect(screen.getByText('TypeScript').closest('.skill-tile')).toHaveTextContent('3')
  })

  it('renders disabled monitors as paused and allows re-enabling them', async () => {
    const user = userEvent.setup()
    listMonitorsMock.mockResolvedValue([
      {
        id: 'monitor-1',
        kind: 'daily_digest',
        status: 'disabled',
        frequency: 'daily',
        config_json: {},
        latest_summary: 'Old digest summary.',
        recommended_actions_json: [{ label: 'Open review', route: '/review' }],
      },
    ])

    renderWithProviders(<AnalyticsPage />)

    expect(await screen.findByText('Paused')).toBeInTheDocument()
    expect(screen.getByText('Re-enable monitor')).toBeInTheDocument()
    expect(screen.queryByText('Old digest summary.')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Re-enable monitor' }))

    expect(createMonitorMock).toHaveBeenCalledWith(
      'job-1',
      expect.objectContaining({
        kind: 'daily_digest',
        status: 'enabled',
        frequency: 'daily',
      }),
    )
  })

  it('surfaces analytics query failures instead of silently showing empty metrics', async () => {
    overviewMock.mockRejectedValueOnce(new Error('Backend offline'))

    renderWithProviders(<AnalyticsPage />)

    expect(await screen.findByText(/Analytics data is temporarily unavailable/i)).toBeInTheDocument()
    expect(screen.getByText(/Backend offline/i)).toBeInTheDocument()
  })
})
