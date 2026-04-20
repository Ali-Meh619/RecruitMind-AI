import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { chatApi, conversationApi, jobApi, resumeApi } from '../api/client'
import { refillWordTokenQueue } from '../lib/chatWordStream'
import { formatMarkdown } from '../lib/formatMarkdown'
import { resolveJobSelection, resolveResumeSelection } from '../lib/jobScope'
import { useUiStore } from '../store/uiStore'

const MODE_CONFIG = {
  ask: {
    label: 'Ask',
    headline: 'How can I help?',
    description:
      'Grounded answers across every role and candidate—name someone or a role in your message when you want focus.',
    placeholder:
      'Ask about any role, candidate, comparison, or pipeline—mention a name or job title to narrow in...',
    quickPrompts: ({ backendSuggestions }) =>
      backendSuggestions?.length
        ? backendSuggestions
        : [
            'Which candidates need review attention first across all roles?',
            'Compare the strongest candidates in the pool with evidence.',
            'Show me candidates with Python and 5+ years experience.',
          ],
  },
  plan: {
    label: 'Plan',
    headline: 'Plan the next move',
    description: 'Use planning mode to map the next recruiter action before you execute anything.',
    placeholder: 'Plan the next recruiter action, shortlist review, or outreach sequence...',
    quickPrompts: () => [
      'Plan the best next step across my open roles.',
      'Plan how to review the shortlist with evidence and risk checks.',
      'Plan what evidence to gather before moving candidates forward.',
    ],
  },
  run: {
    label: 'Run',
    headline: 'Guide execution',
    description: 'Use run mode to work through live recruiter actions in the current workspace with visible progress.',
    placeholder: 'Work through a recruiter action—name the role or candidate in your message...',
    quickPrompts: () => [
      'Guide the next workflow step for the highest-priority candidate.',
      'Guide outreach for a strong-fit candidate I name in chat.',
      'Walk me through what should happen next in the pipeline.',
    ],
  },
  monitor: {
    label: 'Monitor',
    headline: 'Track what matters',
    description: 'Use monitor mode to think in digests, follow-ups, and role watchlists instead of one-off answers.',
    placeholder: 'Set up or reason through digests, reminders, and recruiting watchlists...',
    quickPrompts: ({ selectedJob }) => [
      selectedJob ? `What should I monitor daily for ${selectedJob.title}?` : 'What should I monitor across all open roles?',
      'Which candidates are most likely to stall next?',
      'What alerts or reminders would help me stay ahead this week?',
    ],
  },
}

/** Delay between each word token for a typewriter-style copilot stream. */
const COPILOT_WORD_MS = 38

export function ChatPanel() {
  const queryClient = useQueryClient()
  const messagesEndRef = useRef(null)
  const textareaRef = useRef(null)
  const activeStreamAbortRef = useRef(null)
  /** Throttles scroll-to-bottom while tokens arrive (many setState ticks per frame). */
  const scrollRafRef = useRef(null)
  /** Raw SSE text not yet split into word tokens. */
  const assistantIncomingRef = useRef('')
  /** Pending word tokens (word + following whitespace). */
  const assistantWordQueueRef = useRef([])
  /** RAF id for word-by-word typing pace. */
  const assistantWordTimerRef = useRef(null)
  /** Timestamp of the last word pumped out. */
  const assistantLastPumpTimeRef = useRef(0)
  /** Set to true when the network stream completes, so the pump knows when to shut down. */
  const assistantStreamEndedRef = useRef(false)
  /** When true, skip word queue (reduced motion: append chunks immediately). */
  const assistantTypingFastRef = useRef(false)
  const assistantPumpTickRef = useRef(() => {})
  const onTypewriterFinishRef = useRef(() => {})
  const streamingAssistantIdRef = useRef(null)
  const [streamingAssistantId, setStreamingAssistantId] = useState(null)
  /** After streaming, ignore server→local message sync briefly so stale cache cannot wipe the final answer. */
  const [blockHistorySync, setBlockHistorySync] = useState(false)

  const scrollChatToBottom = useCallback((opts = {}) => {
    const { force = false } = opts
    const anchor = messagesEndRef.current
    const container = anchor?.parentElement
    if (!anchor || !container) return
    if (!force) {
      const nearBottom =
        container.scrollHeight - container.scrollTop - container.clientHeight < 120
      if (!nearBottom) return
    }
    container.scrollTop = container.scrollHeight
  }, [])

  const scheduleScrollToBottom = useCallback(
    (force) => {
      if (scrollRafRef.current != null) return
      scrollRafRef.current = requestAnimationFrame(() => {
        scrollRafRef.current = null
        scrollChatToBottom({ force })
      })
    },
    [scrollChatToBottom],
  )

  const appendAssistantText = useCallback(
    (assistantId, text) => {
      if (!assistantId || !text) return
      setMessages((prev) => {
        const idx = prev.findIndex((m) => m.id === assistantId)
        if (idx === -1) return prev
        const next = prev.slice()
        const row = next[idx]
        next[idx] = { ...row, content: (row.content ?? '') + text }
        return next
      })
      scheduleScrollToBottom(true)
    },
    [scheduleScrollToBottom],
  )

  const stopWordPump = useCallback(() => {
    if (assistantWordTimerRef.current != null) {
      window.cancelAnimationFrame(assistantWordTimerRef.current)
      assistantWordTimerRef.current = null
    }
  }, [])

  assistantPumpTickRef.current = (timestamp) => {
    if (assistantWordTimerRef.current != null) {
      assistantWordTimerRef.current = requestAnimationFrame(assistantPumpTickRef.current)
    }

    const id = streamingAssistantIdRef.current
    if (!id || assistantTypingFastRef.current) return

    if (assistantWordQueueRef.current.length === 0) {
      assistantIncomingRef.current = refillWordTokenQueue(
        assistantIncomingRef.current,
        assistantWordQueueRef.current,
        assistantStreamEndedRef.current, // force flush trailing word if stream ended
      )
    }

    if (assistantWordQueueRef.current.length === 0) {
      if (assistantIncomingRef.current.length === 0) {
        stopWordPump()
        if (assistantStreamEndedRef.current) {
          onTypewriterFinishRef.current()
        }
      }
      return
    }

    // Gentle pace based on queue depth to catch up without jumping.
    const qLen = assistantWordQueueRef.current.length
    let currentDelayMs = COPILOT_WORD_MS
    if (qLen > 40) currentDelayMs = 16
    else if (qLen > 20) currentDelayMs = 26

    const delta = timestamp - assistantLastPumpTimeRef.current
    if (delta < currentDelayMs) {
      return
    }

    assistantLastPumpTimeRef.current = timestamp

    // If we are extremely far behind (browser backgrounded or heavy lag),
    // calculate how many words we should have popped and pop them all.
    let popCount = Math.min(Math.floor(delta / currentDelayMs), qLen)
    if (popCount < 1) popCount = 1
    if (popCount > 3) popCount = 3 // Cap at 3 words per frame for a smooth catch-up instead of instant dump

    let piece = ''
    for (let i = 0; i < popCount; i++) {
      const token = assistantWordQueueRef.current.shift()
      if (!token) break
      piece += token
    }

    if (piece) appendAssistantText(id, piece)
  }

  const startWordPump = useCallback(() => {
    if (assistantWordTimerRef.current != null || assistantTypingFastRef.current) return
    assistantLastPumpTimeRef.current = window.performance.now()
    assistantWordTimerRef.current = window.requestAnimationFrame(assistantPumpTickRef.current)
  }, [])

  const queueAssistantDelta = useCallback(
    (delta) => {
      const id = streamingAssistantIdRef.current
      if (!id || !delta) return
      if (assistantTypingFastRef.current) {
        appendAssistantText(id, delta)
        return
      }
      assistantIncomingRef.current += delta
      assistantIncomingRef.current = refillWordTokenQueue(
        assistantIncomingRef.current,
        assistantWordQueueRef.current,
        false,
      )
      startWordPump()
    },
    [appendAssistantText, startWordPump],
  )
  const chatOpen = useUiStore((state) => state.chatOpen)
  const chatMode = useUiStore((state) => state.chatMode)
  const setChatMode = useUiStore((state) => state.setChatMode)
  const toggleChat = useUiStore((state) => state.toggleChat)
  const selectedJobId = useUiStore((state) => state.selectedJobId)
  const selectedResumeId = useUiStore((state) => state.selectedResumeId)
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [streamError, setStreamError] = useState(null)
  const [activeConversationId, setActiveConversationId] = useState(null)
  const [answerMode, setAnswerMode] = useState('recruiting')
  const messagesConversationIdRef = useRef(null)

  const { data: jobs = [] } = useQuery({
    queryKey: ['jobs'],
    queryFn: jobApi.list,
    staleTime: 30_000,
  })
  const { data: resumes = [] } = useQuery({
    queryKey: ['resumes'],
    queryFn: resumeApi.list,
    staleTime: 30_000,
  })
  const resolvedJobId = resolveJobSelection(jobs, selectedJobId)
  const resolvedResumeId = resolveResumeSelection(resumes, selectedResumeId)
  const selectedJob = jobs.find((job) => job.id === resolvedJobId) ?? null
  const { data: suggestionData } = useQuery({
    queryKey: ['chat-suggestions', chatMode],
    queryFn: () =>
      chatApi.suggestions({
        operatingMode: chatMode,
        jobId: undefined,
        resumeId: undefined,
      }),
    staleTime: 60_000,
  })
  const { data: monitorDigests = [] } = useQuery({
    queryKey: ['job-monitors', resolvedJobId],
    queryFn: () => jobApi.listMonitors(resolvedJobId),
    enabled: Boolean(resolvedJobId) && chatMode === 'monitor',
    staleTime: 45_000,
  })
  const activeMonitorDigests = useMemo(
    () => monitorDigests.filter((monitor) => monitor.status !== 'disabled'),
    [monitorDigests],
  )

  const { data: conversations = [] } = useQuery({
    queryKey: ['conversations'],
    queryFn: () => conversationApi.list(),
    staleTime: 20_000,
  })
  const { data: activeConversation } = useQuery({
    queryKey: ['conversation', activeConversationId],
    queryFn: () => conversationApi.get(activeConversationId),
    enabled: Boolean(activeConversationId),
    staleTime: 15_000,
  })

  const workspaceConversations = useMemo(() => conversations, [conversations])

  const createConversationMutation = useMutation({
    mutationFn: (payload) => conversationApi.create(payload),
    onSuccess: (conversation) => {
      setActiveConversationId(conversation.id)
      queryClient.invalidateQueries({ queryKey: ['conversations'] })
      queryClient.setQueryData(['conversation', conversation.id], conversation)
    },
  })

  const deleteConversationMutation = useMutation({
    mutationFn: (conversationId) => conversationApi.delete(conversationId),
    onSuccess: (_, deletedId) => {
      queryClient.setQueryData(['conversations'], (old = []) => old.filter((c) => c.id !== deletedId))
      queryClient.removeQueries({ queryKey: ['conversation', deletedId] })
      setActiveConversationId((current) => {
        if (current !== deletedId) return current
        const list = queryClient.getQueryData(['conversations']) ?? []
        const nextId = list[0]?.id ?? null
        messagesConversationIdRef.current = null
        setMessages([])
        return nextId
      })
      queryClient.invalidateQueries({ queryKey: ['conversations'] })
    },
    onError: (error) => {
      setStreamError(error?.response?.data?.detail ?? error?.message ?? 'Could not delete this thread.')
    },
  })

  const history = useMemo(
    () =>
      messages
        .filter((message) => message.role === 'user' || message.role === 'assistant')
        .map(({ role, content }) => ({ role, content })),
    [messages],
  )

  const modeConfig = MODE_CONFIG[chatMode]
  const quickPrompts = useMemo(
    () =>
      modeConfig.quickPrompts({
        backendSuggestions: suggestionData?.suggestions ?? [],
        selectedJob,
      }),
    [modeConfig, suggestionData, selectedJob],
  )
  const playbooks = suggestionData?.playbooks ?? []

  useEffect(() => {
    const defaultConversationId = workspaceConversations[0]?.id ?? null
    setActiveConversationId((current) => {
      if (current && conversations.some((conversation) => conversation.id === current)) {
        return current
      }
      return defaultConversationId
    })
  }, [conversations, workspaceConversations])

  useEffect(() => {
    if (!activeConversation || streaming || blockHistorySync) return
    const nextMessages = (activeConversation.turns ?? []).map((turn) => ({
      id: turn.id,
      role: turn.role,
      content: turn.content,
      answer_mode: turn.answer_mode,
      citations_json: turn.citations_json ?? [],
      tool_calls_log: turn.tool_calls_log ?? [],
      metadata_json: turn.metadata_json ?? {},
    }))
    const currentConversationId = messagesConversationIdRef.current
    setMessages((current) =>
      currentConversationId === activeConversation.id && current.length > nextMessages.length
        ? current
        : nextMessages,
    )
    messagesConversationIdRef.current = activeConversation.id
    setAnswerMode(activeConversation.answer_mode ?? 'recruiting')
    const lastOperatingMode = [...(activeConversation.turns ?? [])]
      .reverse()
      .find((turn) => turn.metadata_json?.operating_mode)?.metadata_json?.operating_mode
    if (lastOperatingMode && MODE_CONFIG[lastOperatingMode]) {
      setChatMode(lastOperatingMode)
    }
  }, [activeConversation, activeConversationId, setChatMode, streaming, blockHistorySync])

  useEffect(() => {
    if (activeConversationId || streaming) return
    messagesConversationIdRef.current = null
    setMessages([])
    setAnswerMode('recruiting')
  }, [activeConversationId, streaming])

  useEffect(() => {
    const anchor = messagesEndRef.current
    const container = anchor?.parentElement
    if (container) container.scrollTop = container.scrollHeight
  }, [messages.length])

  useEffect(() => {
    if (!chatOpen || streaming) return
    textareaRef.current?.focus()
  }, [chatOpen, activeConversationId, streaming])

  useEffect(
    () => () => {
      activeStreamAbortRef.current?.abort()
    },
    [],
  )

  const createConversation = async ({ resetMessages = true } = {}) => {
    try {
      const conversation = await createConversationMutation.mutateAsync({
        job_id: null,
        resume_id: null,
        title: 'Recruiter workspace',
      })

      if (resetMessages) {
        messagesConversationIdRef.current = conversation.id
        setMessages([])
        setAnswerMode('recruiting')
        setStreamError(null)
      }

      return conversation.id
    } catch (error) {
      setStreamError(error?.response?.data?.detail ?? error?.message ?? 'Could not create a new conversation.')
      throw error
    }
  }

  const sendMessage = async (text, options = {}) => {
    if (!text.trim() || streaming) return
    const playbookId = options.playbookId ?? null
    const operatingMode =
      options.operatingMode && MODE_CONFIG[options.operatingMode]
        ? options.operatingMode
        : chatMode
    if (operatingMode !== chatMode) {
      setChatMode(operatingMode)
    }
    const hadExistingConversation = Boolean(activeConversationId)
    let conversationId = activeConversationId
    let assistantId = null

    try {
      conversationId = conversationId ?? (await createConversation({ resetMessages: false }))
      const nextUserMessage = { id: crypto.randomUUID(), role: 'user', content: text }
      assistantId = crypto.randomUUID()
      const abortController =
        typeof AbortController === 'function' ? new AbortController() : null
      activeStreamAbortRef.current?.abort()
      activeStreamAbortRef.current = abortController

      messagesConversationIdRef.current = conversationId

      const newMessages = [
        ...messages,
        nextUserMessage,
        {
          id: assistantId,
          role: 'assistant',
          content: '',
          answer_mode: answerMode,
          citations_json: [],
          tool_calls_log: [],
        },
      ]
      setMessages(newMessages)
      setInput('')
      setStreaming(true)
      setStreamError(null)
      streamingAssistantIdRef.current = assistantId
      setStreamingAssistantId(assistantId)
      stopWordPump()
      assistantIncomingRef.current = ''
      assistantWordQueueRef.current = []
      assistantStreamEndedRef.current = false
      onTypewriterFinishRef.current = () => {}
      assistantTypingFastRef.current =
        typeof window !== 'undefined' &&
        typeof window.matchMedia === 'function' &&
        window.matchMedia('(prefers-reduced-motion: reduce)').matches

      queueMicrotask(() => {
        scrollChatToBottom({ force: true })
      })

      for await (const chunk of chatApi.stream({
        message: text,
        history,
        conversation_id: conversationId,
        selected_job_id: resolvedJobId ?? null,
        selected_resume_id: resolvedResumeId,
        operating_mode: operatingMode,
        playbook_id: playbookId,
        signal: abortController?.signal,
      })) {
        if (chunk.type === 'tool_use') {
          setMessages((prev) =>
            prev.map((message) =>
              message.id === assistantId
                ? {
                    ...message,
                    tool_calls_log: [...(message.tool_calls_log ?? []), chunk.tool],
                  }
                : message,
            ),
          )
        }

        if (chunk.type === 'text_delta' && chunk.text) {
          queueAssistantDelta(chunk.text)
        }

        if (chunk.type === 'done') {
          if (chunk.conversation_id) {
            setActiveConversationId(chunk.conversation_id)
          }
          if (chunk.answer_mode) {
            setAnswerMode(chunk.answer_mode)
          }
          if (chunk.operating_mode && MODE_CONFIG[chunk.operating_mode]) {
            setChatMode(chunk.operating_mode)
          }
        }
      }

      await new Promise((resolve) => {
        assistantStreamEndedRef.current = true
        if (
          assistantTypingFastRef.current ||
          (assistantWordQueueRef.current.length === 0 && assistantIncomingRef.current.length === 0)
        ) {
          resolve()
        } else {
          onTypewriterFinishRef.current = resolve
          startWordPump()
        }
      })

      queryClient.invalidateQueries({ queryKey: ['conversations'] })
      if (conversationId) {
        queryClient.invalidateQueries({ queryKey: ['conversation', conversationId] })
      }
    } catch (error) {
      if (error?.name === 'AbortError') {
        return
      }
      const friendlyMessage = error?.response?.data?.detail ?? error?.message ?? 'Chat failed to respond.'
      setStreamError(friendlyMessage)
      if (assistantId) {
        setMessages((prev) =>
          prev.map((message) =>
            message.id === assistantId
              ? { ...message, content: `I could not complete that request. ${friendlyMessage}` }
              : message,
          ),
        )
      }
      queryClient.invalidateQueries({ queryKey: ['conversations'] })
      if (conversationId) {
        queryClient.invalidateQueries({ queryKey: ['conversation', conversationId] })
        try {
          const persistedConversation = await queryClient.fetchQuery({
            queryKey: ['conversation', conversationId],
            queryFn: () => conversationApi.get(conversationId),
          })
          const persistedMessages = (persistedConversation.turns ?? []).map((turn) => ({
            id: turn.id,
            role: turn.role,
            content: turn.content,
            answer_mode: turn.answer_mode,
            citations_json: turn.citations_json ?? [],
            tool_calls_log: turn.tool_calls_log ?? [],
            metadata_json: turn.metadata_json ?? {},
          }))
          if (persistedMessages.length > 0 || hadExistingConversation) {
            messagesConversationIdRef.current = conversationId
            setMessages(persistedMessages)
          } else {
            messagesConversationIdRef.current = conversationId
            setMessages([])
          }
        } catch {
          // Keep the inline error if the thread could not be reloaded.
        }
      }
    } finally {
      stopWordPump()
      const sid = streamingAssistantIdRef.current
      if (sid && !assistantTypingFastRef.current) {
        assistantIncomingRef.current = refillWordTokenQueue(
          assistantIncomingRef.current,
          assistantWordQueueRef.current,
          true,
        )
        let tail = ''
        while (assistantWordQueueRef.current.length > 0) {
          tail += assistantWordQueueRef.current.shift()
        }
        tail += assistantIncomingRef.current
        assistantIncomingRef.current = ''
        assistantWordQueueRef.current = []
        if (tail) {
          setMessages((prev) => {
            const idx = prev.findIndex((m) => m.id === sid)
            if (idx === -1) return prev
            const next = prev.slice()
            const row = next[idx]
            next[idx] = { ...row, content: (row.content ?? '') + tail }
            return next
          })
        }
      }
      streamingAssistantIdRef.current = null
      setStreamingAssistantId(null)
      if (scrollRafRef.current != null) {
        cancelAnimationFrame(scrollRafRef.current)
        scrollRafRef.current = null
      }
      activeStreamAbortRef.current = null
      setStreaming(false)
      setBlockHistorySync(true)
      window.setTimeout(() => setBlockHistorySync(false), 750)
      queueMicrotask(() => scrollChatToBottom({ force: true }))
    }
  }

  const handleSubmit = (event) => {
    event.preventDefault()
    void sendMessage(input)
  }

  const handleComposerKeyDown = (event) => {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
    event.preventDefault()
    void sendMessage(input)
  }

  const monitorDigestSection =
    chatMode === 'monitor' && activeMonitorDigests.length > 0 ? (
      <div className="chat-playbooks">
        <div className="eyebrow">Active digests</div>
        <div className="chat-playbook-grid">
          {activeMonitorDigests.map((monitor) => (
            <div className="thread-card" key={monitor.id}>
              <strong>{monitor.kind.replaceAll('_', ' ')}</strong>
              <span className="muted">{monitor.latest_summary}</span>
              <div className="thread-card__meta">
                {(monitor.recommended_actions_json ?? []).slice(0, 2).map((action) => (
                  <button
                    key={`${monitor.id}-${action.label}`}
                    type="button"
                    className="chip chip--button"
                    disabled={streaming}
                    onClick={() =>
                      void sendMessage(action.prompt ?? monitor.latest_summary, {
                        operatingMode: action.operating_mode ?? 'monitor',
                      })
                    }
                  >
                    {action.label}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    ) : null

  const threadSection =
    workspaceConversations.length >= 1 ? (
      <div className="chat-panel__threads">
        <div className="chat-panel__section-header">
          <span className="eyebrow">Threads</span>
          <span className="chat-panel__section-meta">{workspaceConversations.length}</span>
        </div>
        <div className="thread-list thread-list--rail">
          {workspaceConversations.map((conversation) => (
            <div className="chat-thread-row" key={conversation.id}>
              <button
                type="button"
                className={`thread-card chat-thread-pill ${conversation.id === activeConversationId ? 'thread-card--active' : ''}`}
                disabled={streaming}
                title={conversation.title ?? 'Recruiter copilot'}
                aria-label={`Open thread: ${conversation.title ?? 'Recruiter copilot'}`}
                onClick={() => {
                  setActiveConversationId(conversation.id)
                  setStreamError(null)
                }}
              >
                <strong>{conversation.title ?? 'Recruiter copilot'}</strong>
              </button>
              <button
                type="button"
                className="chat-thread-delete"
                disabled={streaming || deleteConversationMutation.isPending}
                title="Delete thread"
                aria-label={`Delete thread: ${conversation.title ?? 'Untitled'}`}
                onClick={(event) => {
                  event.stopPropagation()
                  if (streaming) return
                  void deleteConversationMutation.mutateAsync(conversation.id)
                }}
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true">
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"
                  />
                </svg>
              </button>
            </div>
          ))}
        </div>
      </div>
    ) : null

  return (
    <aside className={`chat-panel ${chatOpen ? 'chat-panel--open' : ''}`}>
      <div className="chat-panel__header">
        <div className="chat-panel__header-top">
          <div className="chat-panel__heading">
            <div className="eyebrow">AI copilot</div>
            <h2 className="chat-panel__title">{modeConfig.headline}</h2>
          </div>
          <div className="chat-panel__header-actions">
            <button
              className="ghost-button chat-panel__new-thread"
              onClick={() => {
                void createConversation().catch(() => {})
              }}
              disabled={createConversationMutation.isPending || streaming}
            >
              New thread
            </button>
            <button
              className="ghost-button chat-panel__collapse"
              type="button"
              aria-label="Collapse copilot"
              onClick={toggleChat}
            >
              Hide
            </button>
          </div>
        </div>

        <div className="chat-panel__mode-row">
          <div className="chat-mode-switch chat-panel__mode-switch" role="group" aria-label="Copilot mode">
            {Object.entries(MODE_CONFIG).map(([id, mode]) => (
              <button
                key={id}
                type="button"
                className={`chat-mode-button ${chatMode === id ? 'chat-mode-button--active' : ''}`}
                aria-pressed={chatMode === id}
                disabled={streaming}
                onClick={() => setChatMode(id)}
              >
                <span>{mode.label}</span>
              </button>
            ))}
          </div>
        </div>

        {threadSection}
      </div>

      {monitorDigestSection}

      <div className="chat-messages" role="log" aria-live="polite">
        {messages.length === 0 ? (
          <div className="chat-empty">
            <div className="eyebrow">{modeConfig.label} mode</div>
            <div className="chip-row">
              {quickPrompts.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  className="chip chip--button"
                  disabled={streaming}
                  onClick={() => void sendMessage(prompt)}
                >
                  {prompt}
                </button>
              ))}
            </div>
            {playbooks.length > 0 && (
              <div className="chat-playbooks">
                <div className="eyebrow">Playbooks</div>
                <div className="chat-playbook-grid">
                  {playbooks.map((playbook) => (
                    <button
                      key={playbook.id}
                      type="button"
                      className="thread-card"
                      disabled={streaming}
                      onClick={() =>
                        void sendMessage(playbook.prompt, {
                          playbookId: playbook.id,
                          operatingMode: playbook.operating_mode,
                        })
                      }
                    >
                      <strong>{playbook.label}</strong>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        ) : (
          messages.map((message) => (
            <div
              className={`chat-message chat-message--${message.role}${
                message.role === 'assistant' && streamingAssistantId === message.id ? ' chat-message--streaming' : ''
              }`}
              key={message.id}
            >
              <div className="chat-message__role">
                {message.role === 'user' ? 'You' : 'Copilot'}
              </div>
              <div className="chat-message__content">
                {message.role === 'assistant' ? (
                  <>
                    {message.content ? (
                      streamingAssistantId === message.id ? (
                        <span className="chat-stream-plain">{message.content}</span>
                      ) : (
                        formatMarkdown(message.content)
                      )
                    ) : null}
                    {streamingAssistantId === message.id && (
                      <span className="chat-stream-cursor" aria-hidden="true" />
                    )}
                  </>
                ) : (
                  message.content || '...'
                )}
              </div>
              {message.role === 'assistant' && (
                <>
                  {(message.tool_calls_log ?? []).some(
                    (tool) => tool.tool === 'approval_preview',
                  ) && (
                    <div className="chat-action-card chat-action-card--warning">
                      <strong>Approval ready</strong>
                      <p>
                        {(message.tool_calls_log ?? [])
                          .filter((tool) => tool.tool === 'approval_preview')
                          .map((tool) => (
                            `${tool.eligible ?? 0} candidates are ready above ${Math.round(
                              tool.threshold ?? 0,
                            )}%.`
                          ))
                          .join(' ')}
                      </p>
                      <div className="chat-action-card__footer">
                        {(message.tool_calls_log ?? [])
                          .filter((tool) => tool.tool === 'approval_preview')
                          .map((tool) => (
                            <button
                              key={`${message.id}-${tool.threshold}`}
                              type="button"
                              className="primary-button"
                              disabled={streaming || (tool.eligible ?? 0) === 0}
                              onClick={() =>
                                void sendMessage(
                                  `confirm approve above ${Math.round(tool.threshold ?? 0)}`,
                                )
                              }
                            >
                              Confirm approval
                            </button>
                          ))}
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          ))
        )}
        <div ref={messagesEndRef} className="chat-scroll-anchor" />
      </div>

      {streamError && <div className="inline-alert inline-alert--danger">{streamError}</div>}

      <form className="chat-input" onSubmit={handleSubmit}>
        <textarea
          ref={textareaRef}
          value={input}
          rows={3}
          placeholder={modeConfig.placeholder}
          onChange={(event) => setInput(event.target.value)}
          onKeyDown={handleComposerKeyDown}
        />
        <div className="chat-input__footer">
          <span className="helper-text">Press Enter to send. Shift+Enter for a new line.</span>
          <button className="primary-button" disabled={streaming}>
            {streaming ? 'Responding…' : 'Send'}
          </button>
        </div>
      </form>
    </aside>
  )
}
