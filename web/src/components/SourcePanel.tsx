import { useEffect, useRef, type ReactNode } from 'react'
import { api } from '../api/client'
import type { ValidationIssue } from '../api/types'
import { useAsync } from '../hooks/useAsync'
import { display, rawTextCandidates } from '../lib/format'
import type { SourceTarget } from '../source'
import { SeverityIcon } from './Markers'
import { checkLabel } from './labels'

interface Props {
  target: SourceTarget
  issues: ValidationIssue[]
  onClose: () => void
}

function dateCandidates(iso: string): string[] {
  const [y = '', m = '', d = ''] = iso.split('-')
  return [iso, `${m}/${d}/${y}`, `${m}/${d}/${y.slice(2)}`, `${Number(m)}/${Number(d)}/${y}`]
}

/** Find where the clicked value appears in the raw text, so it can be highlighted. */
function locate(raw: string, target: SourceTarget): [number, number] | null {
  if (target.value === null) return null
  let candidates: string[]
  if (target.format === 'date') candidates = dateCandidates(target.value)
  else if (target.format === 'money' || target.format === 'quantity')
    candidates = rawTextCandidates(target.value.replace(/^[-+]/, ''))
  else candidates = [target.value]
  for (const c of candidates) {
    // Match whole numbers only: "40" must not light up inside "1,404.80".
    const re = new RegExp(`(?<![\\d.,])${c.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\d])`)
    const m = re.exec(raw)
    if (m) return [m.index, m.index + c.length]
  }
  return null
}

function RawText({ raw, firstLine, target }: { raw: string; firstLine: number; target: SourceTarget }) {
  const hit = locate(raw, target)
  const lines = raw.split('\n')
  const starts = lines.map((_, i) => lines.slice(0, i).reduce((n, l) => n + l.length + 1, 0))
  // Line numbers are drawn with CSS (::before) so the element's textContent is exactly raw_text.
  return (
    <div className="raw" data-testid="source-raw-text">
      {lines.map((line, i) => {
        const start = starts[i]!
        const nl = i < lines.length - 1 ? <span hidden>{'\n'}</span> : null
        let content: ReactNode = line
        if (hit && hit[0] >= start && hit[1] <= start + line.length) {
          const a = hit[0] - start
          const b = hit[1] - start
          content = (
            <>
              {line.slice(0, a)}
              <mark data-testid="source-highlight">{line.slice(a, b)}</mark>
              {line.slice(b)}
            </>
          )
        }
        return (
          <code className="raw-line" key={i} data-line={firstLine + i}>
            <span>
              {content}
              {nl}
            </span>
          </code>
        )
      })}
    </div>
  )
}

export function SourcePanel({ target, issues, onClose }: Props) {
  const headingRef = useRef<HTMLHeadingElement>(null)
  const key = `${target.kind}/${target.id}`
  const prov = useAsync(key, () => api.provenance(target.kind, target.id))
  const recordIssues = issues.filter((i) => i.record_kind === target.kind && i.record_id === target.id)

  useEffect(() => {
    headingRef.current?.focus()
  }, [key, target.field])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  const recordName = `${target.kind} #${target.id}`
  const p = prov.data?.kind === target.kind && prov.data.id === target.id ? prov.data.provenance : undefined
  const isCsv = p ? p.page === null : false

  return (
    <aside className="source-panel" data-testid="source-panel" aria-labelledby="source-heading">
      <header className="source-head">
        <h2 id="source-heading" ref={headingRef} tabIndex={-1}>
          Where this comes from
        </h2>
        <button type="button" className="close" data-testid="source-close" onClick={onClose}>
          Close
        </button>
      </header>

      <p className="source-field" data-testid="source-field" data-kind={target.kind} data-id={target.id}>
        {target.fieldLabel ? `${target.fieldLabel} on ${recordName}` : `The whole ${recordName}`}
      </p>
      {target.value !== null && (
        <p className="source-value" data-testid="source-value">
          {display(target.value, target.format, target.currency)}
        </p>
      )}

      {prov.error && (
        <p className="panel-error" data-testid="source-error" role="alert">
          Couldn’t load the source: {prov.error.message}
        </p>
      )}
      {!p && !prov.error && (
        <p className="loading" data-testid="source-loading">
          Loading source…
        </p>
      )}

      {p && (
        <>
          <div className={`method method-${p.extraction_method}`} data-testid="source-method" data-method={p.extraction_method}>
            {p.extraction_method === 'llm' ? (
              <>
                <strong>LLM</strong> read this line (the rule-based parser couldn’t)
              </>
            ) : (
              <>
                <strong>Rule</strong>-based parser read this line
              </>
            )}
          </div>
          {p.extraction_method === 'llm' && (
            <p className="llm-warning" data-testid="source-llm-warning">
              A language model extracted this value. Compare it with the source text below before relying on it.
            </p>
          )}

          <figure className="excerpt">
            <dl className="loc">
              <div>
                <dt>File</dt>
                <dd data-testid="source-file">{p.source_file}</dd>
              </div>
              <div>
                <dt>Page</dt>
                <dd data-testid="source-page" data-page={p.page ?? ''}>
                  {p.page ?? 'No pages (CSV file)'}
                </dd>
              </div>
              <div>
                <dt>{isCsv ? 'Line in file' : 'Line on page'}</dt>
                <dd data-testid="source-line">{p.line_or_row}</dd>
              </div>
            </dl>
            <RawText raw={p.raw_text} firstLine={p.line_or_row} target={target} />
            <figcaption>
              {isCsv
                ? 'Exact line from the CSV export. Line 1 is the header.'
                : 'Exact text pdfplumber extracted from this line of the page.'}
            </figcaption>
          </figure>
        </>
      )}

      {recordIssues.length > 0 && (
        <section className="source-issues" aria-label="Validation issues on this record">
          <h3>Validation issues on this {target.kind}</h3>
          <ul>
            {recordIssues.map((i) => (
              <li key={i.id} className={`sev-${i.severity}`} data-testid={`issue-badge-${i.id}`}>
                <SeverityIcon severity={i.severity} />
                <span>
                  <strong>{checkLabel(i.check)}.</strong> {i.message}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </aside>
  )
}
