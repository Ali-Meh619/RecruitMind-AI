import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { ToastContext } from './toastContext'

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([])
  const timeoutIdsRef = useRef(new Map())

  const dismiss = useCallback((toastId) => {
    const timeoutId = timeoutIdsRef.current.get(toastId)
    if (timeoutId) {
      window.clearTimeout(timeoutId)
      timeoutIdsRef.current.delete(toastId)
    }
    setToasts((current) => current.filter((toast) => toast.id !== toastId))
  }, [])

  const notify = useCallback(({ title, description, variant = 'info', action = null, durationMs = 3200 }) => {
    const id = crypto.randomUUID()
    // Extend duration if an action is present so the user has time to click it
    const timeoutDuration = action ? Math.max(durationMs, 8000) : durationMs
    setToasts((current) => [...current, { id, title, description, variant, action }])
    const timeoutId = window.setTimeout(() => dismiss(id), timeoutDuration)
    timeoutIdsRef.current.set(id, timeoutId)
  }, [dismiss])

  useEffect(() => () => {
    timeoutIdsRef.current.forEach((timeoutId) => window.clearTimeout(timeoutId))
    timeoutIdsRef.current.clear()
  }, [])

  const value = useMemo(() => ({ notify, dismiss }), [notify, dismiss])

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="toast-viewport" aria-live="polite" aria-label="Notifications">
        {toasts.map((toast) => (
          <div
            className={`toast toast--${toast.variant}`}
            key={toast.id}
            role="status"
          >
            <div>
              <strong>{toast.title}</strong>
              {toast.description && <p>{toast.description}</p>}
            </div>
            <div className="toast__actions">
              {toast.action && (
                <button
                  type="button"
                  className="primary-button toast__action-button"
                  onClick={() => {
                    toast.action.onClick()
                    dismiss(toast.id)
                  }}
                >
                  {toast.action.label}
                </button>
              )}
              <button
                type="button"
                className="ghost-button toast__action-button"
                onClick={() => dismiss(toast.id)}
              >
                Dismiss
              </button>
            </div>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}
