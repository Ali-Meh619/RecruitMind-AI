import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'

import App from './App.jsx'
import { ToastProvider } from './components/ToastProvider.jsx'
import { getStoredTheme } from './store/uiStore.js'
import './index.css'

const queryClient = new QueryClient()

if (typeof document !== 'undefined') {
  document.documentElement.dataset.theme = getStoredTheme()
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter>
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <App />
        </ToastProvider>
      </QueryClientProvider>
    </BrowserRouter>
  </StrictMode>,
)
