# RecruitMind AI - Frontend

This is the React frontend for the RecruitMind AI platform, a commercial-grade, role-centric hiring workspace. It provides the UI for recruiters to manage roles, analyze candidate pools, inspect evidence, and converse with an agentic Copilot.

## Architecture

The frontend is built for speed, reactivity, and a premium "workspace" feel:

- **Framework:** React 19 + Vite
- **State Management:** Zustand (for global UI state like theme, active role, chat visibility)
- **Data Fetching:** TanStack React Query (for caching, background refetching, and mutations)
- **Routing:** React Router v7
- **Styling:** Custom CSS with a polished, highly-tuned light and dark mode design system (no heavy component libraries)
- **Visuals:** Recharts for analytics and custom SVG components (like `ScoreRing.jsx`)

## Key Features

- **Role-Centric Dashboard:** Manages candidates in isolated pools per job, preventing scope bleed. Features bulk analysis and stage tracking.
- **Review Workspace:** A split-pane interface to inspect an evaluated candidate's evidence, dimension scores, PDF, and comparison against the top pool.
- **Recruiter Copilot:** A persistent, slide-out chat interface powered by Server-Sent Events (SSE). The Copilot is aware of the currently selected role and candidate, dynamically updates its context as you navigate the app, and supports multiple operating modes (`Ask`, `Plan`, `Run`, `Monitor`) and playbooks. Thread management allows deleting old conversations.
- **High-Performance Streaming:** Chat responses are RAF-batched and avoid markdown parsing overhead during active streaming for a smooth, jank-free experience.
- **Live Agent Feed:** Real-time updates via SSE when background analysis runs process resumes.
- **Theme System:** A custom CSS variable-driven light and dark mode system with carefully tuned contrast, shadows, and interactive states.

## Development Setup

The frontend expects the FastAPI backend to be running on `http://127.0.0.1:8000`.

1. Install dependencies:
   ```bash
   npm install
   ```

2. Start the Vite dev server:
   ```bash
   npm run dev
   ```

The dev server will be available at `http://localhost:5173`. Vite is configured to automatically proxy requests made to `/api` and `/health` directly to the backend.

## Project Structure

```text
src/
├── api/
│   └── client.js           # Axios instance, API wrappers, and SSE stream handlers
├── components/             # Reusable UI elements (ResumeCard, JobCard, ChatPanel, etc.)
├── lib/
│   ├── jobScope.js         # Logic for sorting and filtering candidates by role
│   └── resumeFormatting.js # Helpers for formatting experience and dates
├── pages/
│   ├── DashboardPage.jsx   # Role candidate pool and workflow actions
│   ├── UploadPage.jsx      # Resume drag-and-drop and parsing pipeline status
│   ├── JobsPage.jsx        # Role creation and configuration
│   ├── ReviewPage.jsx      # Deep dive evidence inspection and human approval
│   └── AnalyticsPage.jsx   # Pool-wide visualizations and metric aggregation
├── store/
│   └── uiStore.js          # Zustand store for theme, selected role/candidate, and chat state
├── App.jsx                 # Router setup
├── main.jsx                # React entry point and QueryClient provider
└── index.css               # Global design system, layout grid, and component styles
```

## Building for Production

To create a production build:

```bash
npm run build
```

The optimized static assets will be output to the `dist/` directory.