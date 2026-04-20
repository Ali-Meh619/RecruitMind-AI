const columns = [
  { key: 'pending', label: 'Pending' },
  { key: 'approved', label: 'Approved' },
  { key: 'rejected', label: 'Rejected' },
  { key: 'flagged', label: 'Flagged' },
]

export function KanbanBoard({ evaluations, selectedEvaluationId, pending, onSelect, onDecision }) {
  const grouped = Object.fromEntries(columns.map((column) => [column.key, []]))
  evaluations.forEach((evaluation) => {
    const status = grouped[evaluation.reviewer_status] ? evaluation.reviewer_status : 'pending'
    grouped[status].push(evaluation)
  })

  return (
    <div className="kanban-grid">
      {columns.map((column) => (
        <section className="kanban-column panel" key={column.key}>
          <div className="panel__header">
            <div>
              <div className="eyebrow">Review state</div>
              <h3>{column.label}</h3>
            </div>
            <span className="status-pill">{grouped[column.key].length}</span>
          </div>

          <div className="kanban-stack">
            {grouped[column.key].length === 0 ? (
              <div className="kanban-empty muted">No candidates in this state yet.</div>
            ) : (
              grouped[column.key].map((evaluation) => (
                <article className={`review-card ${selectedEvaluationId === evaluation.id ? 'review-card--active' : ''}`} key={evaluation.id}>
                  <div>
                    <h4>{evaluation.candidate_name}</h4>
                    <p className="muted">
                      {evaluation.job_title} | {Math.round(evaluation.match_score ?? 0)}%
                    </p>
                  </div>

                  <p className="summary-text">{evaluation.experience_summary}</p>

                  <div className="chip-row">
                    {(evaluation.structured_output?.strengths ?? []).slice(0, 4).map((item) => (
                      <span className="chip" key={item}>
                        {item}
                      </span>
                    ))}
                  </div>

                  <div className="review-card__actions">
                    <button className="ghost-button" onClick={() => onSelect(evaluation)}>
                      Open
                    </button>
                    <button className="approve-button" disabled={pending} onClick={() => onDecision(evaluation, 'approved')}>
                      Approve
                    </button>
                    <button className="reject-button" disabled={pending} onClick={() => onDecision(evaluation, 'rejected')}>
                      Reject
                    </button>
                    <button className="ghost-button" disabled={pending} onClick={() => onDecision(evaluation, 'flagged')}>
                      Flag
                    </button>
                  </div>
                </article>
              ))
            )}
          </div>
        </section>
      ))}
    </div>
  )
}

