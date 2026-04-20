import { useRef, useState } from 'react'

function isPdfFile(file) {
  const filename = file?.name?.toLowerCase?.() ?? ''
  const mime = file?.type?.toLowerCase?.() ?? ''
  return mime === 'application/pdf' || filename.endsWith('.pdf')
}

export function DropZone({ onFilesSelected, onFilesRejected, loading }) {
  const inputRef = useRef(null)
  const [dragActive, setDragActive] = useState(false)

  const acceptFiles = (files) => {
    const allFiles = Array.from(files)
    const nextFiles = allFiles.filter(isPdfFile)
    const rejectedFiles = allFiles.filter((file) => !isPdfFile(file))
    if (nextFiles.length > 0) {
      onFilesSelected(nextFiles)
    }
    if (rejectedFiles.length > 0) {
      onFilesRejected?.(rejectedFiles)
    }
  }

  return (
    <div
      className={`drop-zone ${dragActive ? 'drop-zone--active' : ''}`}
      onDragOver={(event) => {
        if (loading) return
        event.preventDefault()
        setDragActive(true)
      }}
      onDragLeave={() => setDragActive(false)}
      onDrop={(event) => {
        if (loading) return
        event.preventDefault()
        setDragActive(false)
        acceptFiles(event.dataTransfer.files)
      }}
    >
      <input
        ref={inputRef}
        type="file"
        accept="application/pdf"
        multiple
        hidden
        disabled={loading}
        onChange={(event) => {
          acceptFiles(event.target.files ?? [])
          event.target.value = ''
        }}
      />
      <div className="drop-zone__pulse" />
      <div className="eyebrow">Bulk upload up to 50 resumes</div>
      <h2>Drop PDF resumes here</h2>
      <p>RecruitMind will parse, section, embed, and queue them for analysis.</p>
      <div className="drop-zone__actions">
        <button className="primary-button" disabled={loading} onClick={() => inputRef.current?.click()}>
          {loading ? 'Uploading...' : 'Select files'}
        </button>
        <span className="helper-text">PDF only. Uppercase extensions and browser files without MIME metadata are accepted.</span>
      </div>
    </div>
  )
}
