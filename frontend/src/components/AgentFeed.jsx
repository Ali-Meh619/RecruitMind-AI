import { useEffect, useState } from 'react'

import { events } from '../api/client'

const icons = {
  thinking: '○',
  tool_call: '◇',
  observation: '◌',
  warning: '△',
  error: '✕',
  complete: '✓',
}

export function AgentFeed({ jobId }) {
  const [items, setItems] = useState([])

  useEffect(() => {
    if (!jobId) return undefined
    const source = new EventSource(events.analysisUrl(jobId))
    source.onmessage = (event) => {
      const payload = JSON.parse(event.data)
      setItems((prev) => [payload, ...prev].slice(0, 60))
    }
    return () => source.close()
  }, [jobId])

  return (
    <section className="panel">
      <div className="panel__header">
        <div>
          <div className="eyebrow">Live orchestration</div>
          <h3>Agent activity feed</h3>
        </div>
        <span className={`status-pill ${jobId ? 'status-pill--success' : ''}`}>{jobId ? 'connected' : 'idle'}</span>
      </div>

      <div className="feed-list">
        {items.length === 0 ? (
          <p className="muted">Start a job analysis to watch the reasoning and tool activity stream.</p>
        ) : (
          items.map((item, index) => (
            <div className={`feed-item feed-item--${item.type}`} key={`${item.timestamp}-${index}`}>
              <span className="feed-icon">{icons[item.type] ?? '•'}</span>
              <div>
                <div className="feed-headline">
                  <strong>{item.candidate_name ?? 'Agent'}</strong>
                  <span className="muted">{item.type}</span>
                </div>
                <p>{item.message}</p>
              </div>
            </div>
          ))
        )}
      </div>
    </section>
  )
}
