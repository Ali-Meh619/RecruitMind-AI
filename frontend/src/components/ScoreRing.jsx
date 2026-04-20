export function ScoreRing({ score = 0, size = 84 }) {
  const safeScore = Number.isFinite(score) ? Math.max(0, Math.min(100, score)) : 0
  const radius = size / 2 - 8
  const circumference = 2 * Math.PI * radius
  const offset = circumference - (safeScore / 100) * circumference
  const color =
    safeScore >= 80 ? 'var(--color-approve)' : safeScore >= 60 ? 'var(--accent-primary)' : 'var(--color-warn)'

  return (
    <svg width={size} height={size} className="score-ring" viewBox={`0 0 ${size} ${size}`}>
      <circle cx={size / 2} cy={size / 2} r={radius} className="score-ring__track" />
      <circle
        cx={size / 2}
        cy={size / 2}
        r={radius}
        className="score-ring__fill"
        stroke={color}
        strokeDasharray={circumference}
        strokeDashoffset={offset}
      />
      <text x="50%" y="50%" textAnchor="middle" dy="0.3em" fill={color} className="score-ring__label">
        {Math.round(safeScore)}%
      </text>
    </svg>
  )
}
