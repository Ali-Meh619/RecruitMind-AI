import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useUiStore } from '../store/uiStore'
import { renderWithProviders } from '../test/testUtils'
import { Layout } from './Layout'

const listJobsMock = vi.fn()
const listResumesMock = vi.fn()
const healthMock = vi.fn()

vi.mock('../api/client', () => ({
  jobApi: {
    list: (...args) => listJobsMock(...args),
  },
  resumeApi: {
    list: (...args) => listResumesMock(...args),
  },
  systemApi: {
    health: (...args) => healthMock(...args),
  },
}))

vi.mock('./ChatPanel', () => ({
  ChatPanel: () => <div data-testid="chat-panel" />,
}))

describe('Layout', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useUiStore.setState({
      chatOpen: false,
      chatMode: 'ask',
      theme: 'dark',
      selectedJobId: 'job-1',
      selectedResumeId: null,
    })
    document.documentElement.dataset.theme = ''
    listJobsMock.mockResolvedValue([{ id: 'job-1', title: 'Platform Engineer' }])
    listResumesMock.mockResolvedValue([])
    healthMock.mockResolvedValue({
      llm_provider: 'OpenAIProvider',
      embedding_provider: 'OpenAIEmbeddingProvider',
      openai_configured: true,
    })
  })

  it('toggles theme and opens the workspace settings popover', async () => {
    const user = userEvent.setup()
    renderWithProviders(<Layout />)

    expect(await screen.findByText('Role-centric hiring operations')).toBeInTheDocument()
    expect(document.documentElement.dataset.theme).toBe('dark')

    await user.click(screen.getByRole('button', { name: 'Light theme' }))
    expect(document.documentElement.dataset.theme).toBe('light')

    await user.click(screen.getByRole('button', { name: 'Workspace settings' }))
    expect(screen.getByText('Commercial workspace defaults')).toBeInTheDocument()
    expect(screen.getByText('Current role')).toBeInTheDocument()
  })
})
