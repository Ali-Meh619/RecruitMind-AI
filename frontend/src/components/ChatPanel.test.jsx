import { act, cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useUiStore } from '../store/uiStore'
import { renderWithProviders } from '../test/testUtils'
import { ChatPanel } from './ChatPanel'

const suggestionsMock = vi.fn()
const listJobsMock = vi.fn()
const listMonitorsMock = vi.fn()
const listResumesMock = vi.fn()
const listConversationsMock = vi.fn()
const getConversationMock = vi.fn()
const createConversationMock = vi.fn()
const deleteConversationMock = vi.fn()
const streamMock = vi.fn()

vi.mock('../api/client', () => ({
  chatApi: {
    suggestions: (...args) => suggestionsMock(...args),
    stream: (...args) => streamMock(...args),
  },
  conversationApi: {
    list: (...args) => listConversationsMock(...args),
    get: (...args) => getConversationMock(...args),
    create: (...args) => createConversationMock(...args),
    delete: (...args) => deleteConversationMock(...args),
  },
  jobApi: {
    list: (...args) => listJobsMock(...args),
    listMonitors: (...args) => listMonitorsMock(...args),
  },
  resumeApi: {
    list: (...args) => listResumesMock(...args),
  },
}))

describe('ChatPanel', () => {
  afterEach(() => {
    cleanup()
  })

  beforeEach(() => {
    vi.restoreAllMocks()
    vi.clearAllMocks()

    Object.defineProperty(window.HTMLElement.prototype, 'scrollIntoView', {
      configurable: true,
      value: vi.fn(),
    })

    let idCounter = 0
    vi.spyOn(globalThis.crypto, 'randomUUID').mockImplementation(() => `uuid-${++idCounter}`)

    useUiStore.setState({
      chatOpen: true,
      chatMode: 'ask',
      selectedJobId: 'job-1',
      selectedResumeId: 'resume-1',
    })

    suggestionsMock.mockResolvedValue({
      suggestions: ['What are the must-have skills for this role?'],
    })
    listJobsMock.mockResolvedValue([
      { id: 'job-1', title: 'Platform Engineer' },
      { id: 'job-2', title: 'Product Engineer' },
    ])
    listMonitorsMock.mockResolvedValue([
      {
        id: 'monitor-1',
        kind: 'daily_digest',
        latest_summary: 'Daily digest for Platform Engineer.',
        recommended_actions_json: [
          {
            label: 'Open review',
            prompt: 'Prepare a monitor summary for flagged candidates.',
            operating_mode: 'monitor',
          },
        ],
      },
    ])
    listResumesMock.mockResolvedValue([
      {
        id: 'resume-1',
        filename: 'avery.pdf',
        parsed_data: { name: 'Avery Quinn' },
      },
      {
        id: 'resume-2',
        filename: 'jamie.pdf',
        parsed_data: { name: 'Jamie Fox' },
      },
    ])
    listConversationsMock.mockResolvedValue([
      {
        id: 'conv-1',
        title: 'Platform workspace',
        status: 'active',
        answer_mode: 'recruiting',
        job_id: 'job-1',
        resume_id: 'resume-1',
        last_message_preview: 'Earlier answer',
      },
      {
        id: 'conv-2',
        title: 'Jamie follow-up',
        status: 'active',
        answer_mode: 'recruiting',
        job_id: 'job-1',
        resume_id: 'resume-2',
        last_message_preview: 'Jamie notes',
      },
    ])
    getConversationMock.mockImplementation(async (conversationId) => {
      if (conversationId === 'conv-2') {
        return {
          id: 'conv-2',
          title: 'Jamie follow-up',
          status: 'active',
          answer_mode: 'recruiting',
          turns: [
            {
              id: 2,
              role: 'assistant',
              content: 'Jamie follow-up thread.',
              answer_mode: 'recruiting',
              citations_json: [],
            },
          ],
        }
      }

      return {
        id: 'conv-1',
        title: 'Platform workspace',
        status: 'active',
        answer_mode: 'recruiting',
        turns: [
          {
            id: 1,
            role: 'assistant',
            content: 'Existing thread message',
            answer_mode: 'recruiting',
            citations_json: [],
          },
        ],
      }
    })
    createConversationMock.mockResolvedValue({
      id: 'conv-new',
      title: 'New conversation',
      status: 'active',
      answer_mode: 'recruiting',
      turns: [],
    })
    deleteConversationMock.mockResolvedValue({ status: 'deleted', id: 'conv-2' })
    streamMock.mockImplementation(async function* (payload) {
      yield { type: 'text_delta', text: 'Draft response.' }
      yield {
        type: 'done',
        conversation_id: payload.conversation_id ?? 'conv-1',
        answer_mode: 'recruiting',
      }
    })
  })

  it('keeps the composer interactive and sends on Enter', async () => {
    const user = userEvent.setup()
    renderWithProviders(<ChatPanel />)

    expect(await screen.findByText('Existing thread message')).toBeInTheDocument()

    const textarea = screen.getByRole('textbox')
    await user.type(textarea, 'First line')
    await user.keyboard('{Shift>}{Enter}{/Shift}')
    await user.type(textarea, 'Second line')

    expect(textarea).toHaveValue('First line\nSecond line')

    await user.keyboard('{Enter}')

    await waitFor(() => {
      expect(streamMock).toHaveBeenCalledWith(
        expect.objectContaining({
          conversation_id: 'conv-1',
          selected_job_id: 'job-1',
          selected_resume_id: 'resume-1',
          message: 'First line\nSecond line',
        }),
      )
    })

    expect(textarea).toHaveValue('')
  })

  it('keeps the active thread when unrelated UI selection changes (copilot is workspace-scoped)', async () => {
    renderWithProviders(<ChatPanel />)

    expect(await screen.findByText('Existing thread message')).toBeInTheDocument()

    await act(async () => {
      useUiStore.setState({ selectedResumeId: 'resume-2' })
    })

    expect(screen.getByText('Existing thread message')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Open thread: Platform workspace$/i })).toHaveClass(
      'thread-card--active',
    )
  })

  it('does not forward a stale candidate selection to suggestions or chat payloads', async () => {
    const user = userEvent.setup()
    useUiStore.setState({ selectedResumeId: 'missing-resume' })

    renderWithProviders(<ChatPanel />)

    await screen.findByText('Existing thread message')

    await waitFor(() => {
      expect(suggestionsMock).toHaveBeenCalledWith(
        expect.objectContaining({
          jobId: undefined,
          resumeId: undefined,
        }),
      )
    })

    await user.type(screen.getByRole('textbox'), 'What changed?')
    await user.keyboard('{Enter}')

    await waitFor(() => {
      expect(streamMock).toHaveBeenCalledWith(
        expect.objectContaining({
          selected_job_id: 'job-1',
          selected_resume_id: null,
          message: 'What changed?',
        }),
      )
    })
  })

  it('replaces the message list when switching to a shorter thread', async () => {
    const user = userEvent.setup()
    getConversationMock.mockImplementation(async (conversationId) => {
      if (conversationId === 'conv-2') {
        return {
          id: 'conv-2',
          title: 'Jamie follow-up',
          status: 'active',
          answer_mode: 'recruiting',
          turns: [
            {
              id: 2,
              role: 'assistant',
              content: 'Shorter thread',
              answer_mode: 'recruiting',
              citations_json: [],
            },
          ],
        }
      }

      return {
        id: 'conv-1',
        title: 'Platform workspace',
        status: 'active',
        answer_mode: 'recruiting',
        turns: [
          {
            id: 1,
            role: 'assistant',
            content: 'Existing thread message',
            answer_mode: 'recruiting',
            citations_json: [],
          },
          {
            id: 3,
            role: 'assistant',
            content: 'Second message in longer thread',
            answer_mode: 'recruiting',
            citations_json: [],
          },
        ],
      }
    })

    renderWithProviders(<ChatPanel />)

    expect(await screen.findByText('Second message in longer thread')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /^Open thread: Jamie follow-up$/i }))

    expect(await screen.findByText('Shorter thread')).toBeInTheDocument()
    expect(screen.queryByText('Second message in longer thread')).not.toBeInTheDocument()
  })

  it('renders approval action cards from assistant tool events', async () => {
    const user = userEvent.setup()
    getConversationMock.mockResolvedValueOnce({
      id: 'conv-1',
      title: 'Platform workspace',
      status: 'active',
      answer_mode: 'recruiting',
      turns: [
        {
          id: 1,
          role: 'assistant',
          content: 'I can approve 2 candidates above 85%.',
          answer_mode: 'recruiting',
          citations_json: [],
          tool_calls_log: [{ tool: 'approval_preview', threshold: 85, eligible: 2 }],
          metadata_json: {},
        },
      ],
    })

    renderWithProviders(<ChatPanel />)

    expect(await screen.findByText('Approval ready')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Confirm approval' }))

    await waitFor(() => {
      expect(streamMock).toHaveBeenCalledWith(
        expect.objectContaining({
          message: 'confirm approve above 85',
          conversation_id: 'conv-1',
        }),
      )
    })
  })

  it('sends monitor digest prompts back into the copilot', async () => {
    const user = userEvent.setup()
    useUiStore.setState({ chatMode: 'monitor' })

    renderWithProviders(<ChatPanel />)

    expect(await screen.findByText('Daily digest for Platform Engineer.')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Open review' }))

    await waitFor(() => {
      expect(streamMock).toHaveBeenCalledWith(
        expect.objectContaining({
          message: 'Prepare a monitor summary for flagged candidates.',
          operating_mode: 'monitor',
        }),
      )
    })
  })

  it('hides disabled monitor digests from the active digest list', async () => {
    useUiStore.setState({ chatMode: 'monitor' })
    listMonitorsMock.mockResolvedValue([
      {
        id: 'monitor-1',
        kind: 'daily_digest',
        status: 'enabled',
        latest_summary: 'Enabled digest summary.',
        recommended_actions_json: [],
      },
      {
        id: 'monitor-2',
        kind: 'stalled_candidates',
        status: 'disabled',
        latest_summary: 'Disabled digest summary.',
        recommended_actions_json: [],
      },
    ])

    renderWithProviders(<ChatPanel />)

    expect(await screen.findByText('Enabled digest summary.')).toBeInTheDocument()
    expect(screen.queryByText('Disabled digest summary.')).not.toBeInTheDocument()
  })

  it('surfaces an inline error when creating a new thread fails', async () => {
    const user = userEvent.setup()
    listConversationsMock.mockResolvedValue([])
    createConversationMock.mockRejectedValueOnce(new Error('Conversation service unavailable'))

    renderWithProviders(<ChatPanel />)

    await user.click(await screen.findByRole('button', { name: 'New thread' }))

    expect(await screen.findByText('Conversation service unavailable')).toBeInTheDocument()
  })

  it('does not seed retry history with failed optimistic turns', async () => {
    const user = userEvent.setup()
    listConversationsMock.mockResolvedValue([])
    createConversationMock.mockResolvedValue({
      id: 'conv-new',
      title: 'New conversation',
      status: 'active',
      answer_mode: 'recruiting',
      turns: [],
    })
    getConversationMock.mockResolvedValue({
      id: 'conv-new',
      title: 'New conversation',
      status: 'active',
      answer_mode: 'recruiting',
      turns: [],
    })
    streamMock
      .mockImplementationOnce(async function* () {
        yield* []
        throw new Error('Stream interrupted')
      })
      .mockImplementationOnce(async function* (payload) {
        yield { type: 'text_delta', text: 'Recovered response.' }
        yield {
          type: 'done',
          conversation_id: payload.conversation_id ?? 'conv-new',
          answer_mode: 'recruiting',
        }
      })

    renderWithProviders(<ChatPanel />)

    await user.type(screen.getByRole('textbox'), 'First attempt')
    await user.keyboard('{Enter}')
    expect(await screen.findByText('Stream interrupted')).toBeInTheDocument()

    await user.clear(screen.getByRole('textbox'))
    await user.type(screen.getByRole('textbox'), 'Second attempt')
    await user.keyboard('{Enter}')

    await waitFor(() => {
      expect(streamMock).toHaveBeenNthCalledWith(
        2,
        expect.objectContaining({
          conversation_id: 'conv-new',
          message: 'Second attempt',
          history: [],
        }),
      )
    })
  })

  it('deletes a thread when the delete control is used', async () => {
    const user = userEvent.setup()
    renderWithProviders(<ChatPanel />)

    expect(await screen.findByText('Existing thread message')).toBeInTheDocument()

    const deleteButtons = screen.getAllByRole('button', { name: /Delete thread:/i })
    await user.click(deleteButtons[1])

    await waitFor(() => {
      expect(deleteConversationMock).toHaveBeenCalledWith('conv-2')
    })
  })
})
