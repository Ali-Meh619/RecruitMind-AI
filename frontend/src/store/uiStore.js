import { create } from 'zustand'

const THEME_STORAGE_KEY = 'recruitmind-theme'
const WORKSPACE_STORAGE_KEY = 'recruitmind-workspace'

function defaultWorkspaceState() {
  return {
    chatOpen: false,
    chatMode: 'ask',
    selectedJobId: null,
    selectedResumeId: null,
  }
}

function readStoredTheme() {
  if (typeof window === 'undefined') return 'dark'
  const storedTheme = window.localStorage.getItem(THEME_STORAGE_KEY)
  return storedTheme === 'light' ? 'light' : 'dark'
}

function persistTheme(theme) {
  if (typeof window === 'undefined') return
  window.localStorage.setItem(THEME_STORAGE_KEY, theme)
}

function readWorkspaceState() {
  if (typeof window === 'undefined') return defaultWorkspaceState()
  const storedValue = window.localStorage.getItem(WORKSPACE_STORAGE_KEY)
  if (!storedValue) return defaultWorkspaceState()

  try {
    const parsed = JSON.parse(storedValue)
    return {
      chatOpen: Boolean(parsed?.chatOpen),
      chatMode: typeof parsed?.chatMode === 'string' ? parsed.chatMode : 'ask',
      selectedJobId: typeof parsed?.selectedJobId === 'string' ? parsed.selectedJobId : null,
      selectedResumeId: typeof parsed?.selectedResumeId === 'string' ? parsed.selectedResumeId : null,
    }
  } catch {
    return defaultWorkspaceState()
  }
}

function persistWorkspace(partialState) {
  if (typeof window === 'undefined') return
  const nextState = {
    ...readWorkspaceState(),
    ...partialState,
  }
  window.localStorage.setItem(WORKSPACE_STORAGE_KEY, JSON.stringify(nextState))
}

const initialWorkspaceState = readWorkspaceState()

export const useUiStore = create((set) => ({
  chatOpen: initialWorkspaceState.chatOpen,
  chatMode: initialWorkspaceState.chatMode,
  theme: readStoredTheme(),
  selectedJobId: initialWorkspaceState.selectedJobId,
  selectedResumeId: initialWorkspaceState.selectedResumeId,
  setChatOpen: (chatOpen) => {
    persistWorkspace({ chatOpen })
    set({ chatOpen })
  },
  toggleChat: () =>
    set((state) => {
      const chatOpen = !state.chatOpen
      persistWorkspace({ chatOpen })
      return { chatOpen }
    }),
  setChatMode: (chatMode) => {
    persistWorkspace({ chatMode })
    set({ chatMode })
  },
  setTheme: (theme) => {
    persistTheme(theme)
    set({ theme })
  },
  toggleTheme: () =>
    set((state) => {
      const nextTheme = state.theme === 'light' ? 'dark' : 'light'
      persistTheme(nextTheme)
      return { theme: nextTheme }
    }),
  setSelectedJobId: (selectedJobId) =>
    set((state) => {
      const selectedResumeId =
        state.selectedJobId === selectedJobId ? state.selectedResumeId : null
      persistWorkspace({ selectedJobId, selectedResumeId })
      return { selectedJobId, selectedResumeId }
    }),
  setSelectedResumeId: (selectedResumeId) => {
    persistWorkspace({ selectedResumeId })
    set({ selectedResumeId })
  },
}))

export function getStoredTheme() {
  return readStoredTheme()
}
