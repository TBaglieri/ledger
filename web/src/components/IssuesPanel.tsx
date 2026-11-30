import type { ValidationIssue } from '../api/types'
import { parseRef } from '../api/client'
import { SeverityIcon } from './Markers'
import { checkLabel } from './labels'

interface Props {
  issues: ValidationIssue[]
  onJump: (issue: ValidationIssue) => void
}

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

function refLabel(ref: string): string {
  const { kind, id } = parseRef(ref)
  if (kind === 'transaction') return `Transaction #${id}`
  if (kind === 'holding') return `Holding #${id}`
  return 'Statement line'
}

function location(i: ValidationIssue): string | null {
  if (!i.source_file) return null
  const file = i.source_file.split('/').at(-1)
  const where = i.page !== null ? `page ${i.page}${i.line_or_row !== null ? `, line ${i.line_or_row}` : ''}` : i.line_or_row !== null ? `line ${i.line_or_row}` : ''
  return where ? `${file}, ${where}` : (file ?? null)
}

export function IssuesPanel({ issues, onJump }: Props) {
  const count = (s: string) => issues.filter((i) => i.severity === s).length

  if (issues.length === 0) {
    return (
      <p className="empty" data-testid="issues-empty">
        No validation issues. Every check passed on the loaded files.
      </p>
    )
  }

  const info = count('info')
  return (
    <div className="issues">
      <p className="issues-summary" data-testid="issues-summary">
        {plural(count('error'), 'error')} and {plural(count('warning'), 'warning')}
        {info ? ` (plus ${info} informational)` : ''}. Nothing is corrected automatically: each issue stays on its row until
        the source is fixed.
      </p>
      <ol className="issue-list">
        {issues.map((i) => {
          const loc = location(i)
          return (
            <li
              key={i.id}
              id={`issue-${i.id}`}
              className={`issue sev-${i.severity}`}
              data-testid={`issue-row-${i.id}`}
              data-severity={i.severity}
              data-check={i.check}
              data-ref={i.ref ?? ''}
            >
              <span className="issue-sev">
                <SeverityIcon severity={i.severity} />
                {i.severity === 'error' ? 'Error' : i.severity === 'warning' ? 'Warning' : 'Info'}
              </span>
              <div className="issue-body">
                <p className="issue-title">{checkLabel(i.check)}</p>
                <p className="issue-msg">{i.message}</p>
                {loc && (
                  <p className="issue-loc" data-testid={`issue-location-${i.id}`}>
                    {loc}
                    {i.institution ? `, ${i.institution} ${i.account_number ?? ''}` : ''}
                  </p>
                )}
              </div>
              {i.ref ? (
                <button type="button" className="issue-link" data-testid={`issue-link-${i.id}`} onClick={() => onJump(i)}>
                  {refLabel(i.ref)}
                  <span className="issue-acct">Show source</span>
                </button>
              ) : typeof i.details.raw_text === 'string' && i.source_file ? (
                <button type="button" className="issue-link" data-testid={`issue-link-${i.id}`} onClick={() => onJump(i)}>
                  Whole section
                  <span className="issue-acct">Show text</span>
                </button>
              ) : (
                <span className="issue-link static" data-testid={`issue-nolink-${i.id}`} title="No location was recorded for this issue">
                  No location
                </span>
              )}
            </li>
          )
        })}
      </ol>
    </div>
  )
}
