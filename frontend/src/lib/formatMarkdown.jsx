import React from 'react'

export function formatMarkdown(text) {
  if (!text) return null

  const blocks = []
  let currentString = text
  let keyIdx = 0

  // Protect against infinite loops with a max iteration counter
  let iterations = 0

  const maxIterations = 5000

  while (currentString.length > 0 && iterations++ < maxIterations) {
    const codeMatch = currentString.match(/```(\w*)\n([\s\S]*?)```/)
    const inlineMatch = currentString.match(/`([^`]+)`/)
    const boldMatch = currentString.match(/\*\*([^*]+)\*\*/)
    const italicMatch = currentString.match(/\*([^*]+)\*/)

    const matches = [
      { m: codeMatch, type: 'code' },
      { m: inlineMatch, type: 'inline-code' },
      { m: boldMatch, type: 'bold' },
      { m: italicMatch, type: 'italic' }
    ].filter((item) => item.m !== null).sort((a, b) => a.m.index - b.m.index)

    let match = null
    let type = null
    if (matches.length > 0) {
      match = matches[0].m
      type = matches[0].type
    }

    if (!match) {
      blocks.push(<span key={`text-${keyIdx++}`}>{currentString}</span>)
      currentString = ''
      break
    }

    const before = currentString.slice(0, match.index)
    if (before) {
      blocks.push(<span key={`text-${keyIdx++}`}>{before}</span>)
    }

    if (type === 'code') {
      blocks.push(
        <div key={`code-${keyIdx++}`} className="markdown-code-block">
          <pre className="markdown-code-block__pre"><code>{match[2]}</code></pre>
        </div>
      )
    } else if (type === 'inline-code') {
      blocks.push(
        <code key={`inline-${keyIdx++}`} className="markdown-inline-code">
          {match[1]}
        </code>,
      )
    } else if (type === 'bold') {
      blocks.push(<strong key={`bold-${keyIdx++}`}>{match[1]}</strong>)
    } else if (type === 'italic') {
      blocks.push(<em key={`italic-${keyIdx++}`}>{match[1]}</em>)
    }

    // Safely advance the string
    const matchLength = Math.max(1, match[0].length)
    currentString = currentString.slice(match.index + matchLength)
  }

  if (currentString.length > 0) {
    blocks.push(<span key={`text-tail-${keyIdx++}`}>{currentString}</span>)
  }

  return <>{blocks}</>
}
