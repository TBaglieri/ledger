import { useEffect, useRef, type ReactNode } from 'react'
import { api } from '../api/client'
import type { ProvenanceResponse, ValidationIssue } from '../api/types'
import { useAsync } from '../hooks/useAsync'
import { display, rawTextCandidates } from '../lib/format'
import type { SourceTarget } from '../source'
import { SeverityIcon } from './Markers'
import { checkLabel } from './labels'

/** At most this many source lines are fetched for one value (a derived quantity can have many). */
export const MAX_SOURCES = 25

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
  else return null
  for (const c of candidates) {
    // Whole numbers only: "40" must not light up inside "1,404.80".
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

function Method({ method, model }: { method: string; model?: string | null | undefined }) {
  if (method === 'not_extracted') {
    return (
      <div className="method method-llm" data-testid="source-method" data-method="not_extracted">
        <strong>Not extracted.</strong> This section needs the LLM fallback, which isn’t available, so no
        records were read from it
      </div>
    )
  }
  return (
    <div className={`method method-${method}`} data-testid="source-method" data-method={method}>
      {method === 'llm' ? (
        <>
          <strong>LLM</strong> read this line (the rule-based parser couldn’t)
          {model ? <span className="model"> using {model}</span> : null}
        </>
      ) : (
        <>
          <strong>Rule</strong>-based parser read this line
        </>
      )}
    </div>
  )
}

interface ExcerptData {
  ref: string
  source_file: string
  page: number | null
  line_or_row: number | null
  raw_text: string
  method: string
  model?: string | null
}

function fromApi(item: ProvenanceResponse): ExcerptData {
  const p = item.provenance
  return {
    ref: item.ref,
    source_file: p.source_file,
    page: p.page,
    line_or_row: p.line_or_row,
    raw_text: p.raw_text,
    method: p.extraction_method,
    model: p.llm_model,
  }
}

function Excerpt({ item, target }: { item: ExcerptData; target: SourceTarget }) {
  const isCsv = item.source_file.endsWith('.csv')
  return (
    <figure className="excerpt" data-testid="source-item" data-ref={item.ref}>
      <Method method={item.method} model={item.model} />
      <dl className="loc">
        <div>
          <dt>File</dt>
          <dd data-testid="source-file">{item.source_file}</dd>
        </div>
        <div>
          <dt>Page</dt>
          <dd data-testid="source-page" data-page={item.page ?? ''}>
            {item.page ?? (isCsv ? 'No pages (CSV file)' : 'Not recorded')}
          </dd>
        </div>
        <div>
          <dt>{isCsv ? 'Line in file' : 'Line on page'}</dt>
          <dd data-testid="source-line">{item.line_or_row ?? 'Not recorded'}</dd>
        </div>
      </dl>
      <RawText raw={item.raw_text} firstLine={item.line_or_row ?? 1} target={target} />
      <figcaption>
        <span className="ref">{item.ref}</span>
        {isCsv ? 'Exact line from the CSV export. Line 1 is the header.' : 'Exact text pdfplumber extracted from the page.'}
      </figcaption>
    </figure>
  )
}

export function SourcePanel({ target, issues, onClose }: Props) {
  const headingRef = useRef<HTMLHeadingElement>(null)
  const refs = target.refs.slice(0, MAX_SOURCES)
  const key = refs.join(' ')
  const res = useAsync(key, () => (refs.length ? api.provenance(refs) : Promise.resolve([])))
  const fetched = res.loading ? undefined : res.data
  const current: ExcerptData[] | undefined = fetched && [...(target.inline ?? []), ...fetched.map(fromApi)]
  const inlineIds = new Set((target.inline ?? []).map((x) => x.ref))
  const recordIssues = issues.filter(
    (i) => (i.ref !== null && target.refs.includes(i.ref)) || inlineIds.has(`issue:${i.id}`),
  )

  useEffect(() => {
    headingRef.current?.focus()
  }, [key, target.fieldLabel])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  const llm = current?.some((c) => c.method === 'llm') ?? false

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

      <p className="source-field" data-testid="source-field" data-refs={target.refs.join(' ')}>
        {target.fieldLabel ? `${target.fieldLabel} of ${target.subject}` : `The whole ${target.subject}`}
      </p>
      {target.value !== null && (
        <p className="source-value" data-testid="source-value">
          {display(target.value, target.format, target.currency)}
        </p>
      )}
      {target.note && (
        <p className="source-note" data-testid="source-note">
          {target.note}
        </p>
      )}

      {res.error && (
        <p className="panel-error" data-testid="source-error" role="alert">
          Couldn’t load the source: {res.error.message}
        </p>
      )}
      {!current && !res.error && (
        <p className="loading" data-testid="source-loading">
          Loading source…
        </p>
      )}

      {llm && (
        <p className="llm-warning" data-testid="source-llm-warning">
          A language model extracted {current && current.length > 1 ? 'at least one of these lines' : 'this value'}.
          Compare it with the source text before relying on it.
        </p>
      )}
      {current && current.length > 1 && (
        <p className="source-count" data-testid="source-count">
          {target.refs.length} source lines
          {target.refs.length > refs.length ? `, showing the first ${refs.length}` : ''}
        </p>
      )}
      {current?.map((item) => (
        <Excerpt key={item.ref} item={item} target={target} />
      ))}

      {recordIssues.length > 0 && (
        <section className="source-issues" aria-label="Validation issues on these lines">
          <h3>Validation issues on {recordIssues.length === 1 ? 'this line' : 'these lines'}</h3>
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
