import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'

import { jobApi, resumeApi } from '../api/client'
import { formatJobLabel, resolveJobSelection } from '../lib/jobScope'
import { useUiStore } from '../store/uiStore'
import { ChatPanel } from './ChatPanel'

const navItems = [
  { to: '/roles', label: 'Role Overview', meta: 'Intake, briefs, and run setup' },
  { to: '/candidates', label: 'Candidates', meta: 'Pool orchestration and outreach' },
  { to: '/review', label: 'Review', meta: 'Decisions, evidence, and approvals' },
  { to: '/library', label: 'Resume Library', meta: 'Uploads, parsing, and assignment' },
]

const routeMetaByPath = {
  '/roles': {
    eyebrow: 'Workspace orchestration',
    title: 'Role-centric hiring operations',
    summary: 'Shape the role, calibrate the workflow, and keep the hiring lane legible from intake to review.',
  },
  '/candidates': {
    eyebrow: 'Candidate operations',
    title: 'Pipeline decisions without scope bleed',
    summary: 'Move from shortlist building to outreach with one grounded role view and visible recruiter activity.',
  },
  '/review': {
    eyebrow: 'Evidence review',
    title: 'Decision-ready candidate review',
    summary: 'Keep every approval, rejection, and follow-up attached to the right role context and supporting evidence.',
  },
  '/insights': {
    eyebrow: 'Hiring intelligence',
    title: 'Signals you can act on quickly',
    summary: 'Watch the pipeline through score trends, skill distribution, and workload pressure before issues compound.',
  },
  '/library': {
    eyebrow: 'Resume intake',
    title: 'Library and parsing control',
    summary: 'Bring resumes into the workspace, recover failed parses, and assign qualified candidates directly into the active role.',
  },
}

export function Layout() {
  const location = useLocation()
  const pageRef = useRef(null)
  const chatOpen = useUiStore((state) => state.chatOpen)
  const toggleChat = useUiStore((state) => state.toggleChat)
  const theme = useUiStore((state) => state.theme)
  const toggleTheme = useUiStore((state) => state.toggleTheme)
  const selectedJobId = useUiStore((state) => state.selectedJobId)
  const setSelectedJobId = useUiStore((state) => state.setSelectedJobId)
  const selectedResumeId = useUiStore((state) => state.selectedResumeId)
  const setSelectedResumeId = useUiStore((state) => state.setSelectedResumeId)
  const { data: jobs = [] } = useQuery({ queryKey: ['jobs'], queryFn: jobApi.list })
  const { data: resumes = [] } = useQuery({ queryKey: ['resumes'], queryFn: resumeApi.list })
  const resolvedJobId = resolveJobSelection(jobs, selectedJobId)
  const selectedJob = jobs.find((job) => job.id === resolvedJobId) ?? null
  const selectedResume = resumes.find((resume) => resume.id === selectedResumeId) ?? null
  const routeMeta =
    routeMetaByPath[Object.keys(routeMetaByPath).find((path) => location.pathname.startsWith(path))] ??
    routeMetaByPath['/roles']

  useEffect(() => {
    if (!jobs.length) return
    if (selectedJobId && jobs.some((job) => job.id === selectedJobId)) return
    setSelectedJobId(jobs[0].id)
  }, [jobs, selectedJobId, setSelectedJobId])

  useEffect(() => {
    if (!selectedResumeId) return
    if (resumes.some((resume) => resume.id === selectedResumeId)) return
    setSelectedResumeId(null)
  }, [resumes, selectedResumeId, setSelectedResumeId])

  useEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])

  useEffect(() => {
    if (typeof window !== 'undefined' && typeof window.scrollTo === 'function') {
      window.scrollTo({ top: 0, left: 0, behavior: 'auto' })
    }
    pageRef.current?.focus({ preventScroll: true })
  }, [location.pathname])

  return (
    <div className={`shell ${chatOpen ? 'shell--chat-open' : ''}`}>
      <aside className="sidebar">
        <div className="sidebar__brand">
          <div className="brand-mark">RM</div>
          <div>
            <div className="eyebrow">Commercial Hiring Workspace</div>
            <div className="brand-title">RecruitMind AI</div>
          </div>
        </div>

        <nav className="sidebar__nav">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) => `nav-link ${isActive ? 'nav-link--active' : ''}`}
              end={item.to === '/'}
            >
              <span className="nav-link__label">{item.label}</span>
              <span className="nav-link__meta">{item.meta}</span>
            </NavLink>
          ))}
        </nav>

        <div className="sidebar__footer">
          <button
            className={`sidebar__chat-toggle ${chatOpen ? 'sidebar__chat-toggle--active' : ''}`}
            onClick={toggleChat}
            type="button"
          >
            {chatOpen ? 'Hide AI Copilot' : 'Open AI Copilot'}
          </button>
          <p className="sidebar__footer-note">
            Keep the assistant beside the workspace instead of switching context.
          </p>
        </div>
      </aside>

      <div className="content-shell">
        <header className="topbar">
          <div className="topbar__stack">
            <div className="eyebrow">{routeMeta.eyebrow}</div>
            <h1 className="topbar__title">{routeMeta.title}</h1>
            <p className="topbar__summary">{routeMeta.summary}</p>
            <div className="topbar__scope-line" aria-label="Current workspace scope">
              <span className="topbar__scope-item">
                Role: {selectedJob?.title ?? 'No active role selected'}
              </span>
              <span className="topbar__scope-separator" aria-hidden="true" />
              <span className="topbar__scope-item">
                {selectedResume
                  ? `Candidate: ${selectedResume.parsed_data?.name ?? selectedResume.filename}`
                  : 'Candidate focus not set'}
              </span>
            </div>
          </div>
          <div className="topbar__actions">
            <div className="topbar__controls">
              <select
                className="input input--select topbar__role-select"
                value={resolvedJobId ?? ''}
                onChange={(event) => setSelectedJobId(event.target.value)}
                disabled={!jobs.length}
              >
                {jobs.map((job) => (
                  <option key={job.id} value={job.id}>
                    {formatJobLabel(job)}
                  </option>
                ))}
              </select>
              <div className="topbar__utility-actions">
                <button
                  className="ghost-button topbar__utility-button"
                  onClick={toggleTheme}
                  aria-label={theme === 'light' ? 'Dark theme' : 'Light theme'}
                >
                  Theme
                </button>
                <SettingsMenu
                  key={location.pathname}
                  selectedJob={selectedJob}
                  selectedResume={selectedResume}
                  theme={theme}
                />
              </div>
            </div>
          </div>
        </header>

        <main className="page" ref={pageRef} tabIndex={-1}>
          <Outlet />
        </main>
      </div>

      <ChatPanel />
    </div>
  )
}

function SettingsMenu({ selectedJob, selectedResume, theme }) {
  const [settingsOpen, setSettingsOpen] = useState(false)

  return (
    <div className="settings-menu">
      <button
        className="ghost-button topbar__utility-button"
        onClick={() => setSettingsOpen((open) => !open)}
        aria-label={settingsOpen ? 'Close settings' : 'Workspace settings'}
      >
        {settingsOpen ? 'Close' : 'Settings'}
      </button>
      {settingsOpen && (
        <div className="settings-popover">
          <div className="eyebrow">Recruiter profile</div>
          <strong>Commercial workspace defaults</strong>
          <p className="muted">
            Keep the current recruiter context visible without crowding the main workspace.
          </p>
          <div className="settings-row">
            <span>Theme</span>
            <span className="status-pill">{theme}</span>
          </div>
          {selectedJob && (
            <div className="settings-row">
              <span>Current role</span>
              <span className="status-pill">{selectedJob.title}</span>
            </div>
          )}
          {selectedResume && (
            <div className="settings-row">
              <span>Candidate focus</span>
              <span className="status-pill">
                {selectedResume.parsed_data?.name ?? selectedResume.filename}
              </span>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
