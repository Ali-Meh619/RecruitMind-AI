const SKILL_ALIASES = {
  js: 'javascript',
  ts: 'typescript',
  k8s: 'kubernetes',
  postgres: 'postgresql',
  postgresql: 'postgresql',
  'amazon web services': 'aws',
  'machine learning': 'ml',
  'large language models': 'llm',
  node: 'node.js',
  nodejs: 'node.js',
  'ci/cd': 'ci/cd',
}

export function parseExperienceYears(value) {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value
  }
  if (typeof value !== 'string') {
    return 0
  }

  const match = value.match(/(\d+(?:\.\d+)?)/)
  if (!match) {
    return 0
  }

  const parsed = Number(match[1])
  return Number.isFinite(parsed) ? parsed : 0
}

export function formatExperienceYears(value) {
  const years = parseExperienceYears(value)
  const rounded = Number.isInteger(years) ? years : Number(years.toFixed(1))
  return `${rounded} yrs`
}

export function normalizeSkillKey(skill) {
  const normalized = String(skill ?? '')
    .toLowerCase()
    .replace(/[^a-z0-9+/#.\- ]+/g, '')
    .trim()

  return SKILL_ALIASES[normalized] ?? normalized
}
