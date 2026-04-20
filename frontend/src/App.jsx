import { Navigate, Route, Routes } from 'react-router-dom'

import { Layout } from './components/Layout'
import { AnalyticsPage } from './pages/AnalyticsPage'
import { DashboardPage } from './pages/DashboardPage'
import { JobsPage } from './pages/JobsPage'
import { ReviewPage } from './pages/ReviewPage'
import { UploadPage } from './pages/UploadPage'

function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<Navigate to="/roles" replace />} />
        <Route path="/roles" element={<JobsPage />} />
        <Route path="/candidates" element={<DashboardPage />} />
        <Route path="/review" element={<ReviewPage />} />
        <Route path="/insights" element={<AnalyticsPage />} />
        <Route path="/library" element={<UploadPage />} />
        <Route path="/upload" element={<Navigate to="/library" replace />} />
        <Route path="/jobs" element={<Navigate to="/roles" replace />} />
        <Route path="/analytics" element={<Navigate to="/insights" replace />} />
        <Route path="*" element={<Navigate to="/roles" replace />} />
      </Route>
    </Routes>
  )
}

export default App
