import type { Account, ValidationIssue } from '../api/types'
import { SeverityIcon } from './Markers'
import { checkLabel } from './labels'

interface Props {
  issues: ValidationIssue[]
  accounts: Account[]
  onJump: (issue: ValidationIssue) => void
}

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

export function IssuesPanel({ issues, accounts, onJump }: Props) {
  const names = new Map(accounts.map((a) => [a.id, a.name]))
  const errors = issues.filter((i) => i.severity === 'error')
  const warnings = issues.filter((i) => i.severity === 'warning')
  const ordered = [...errors, ...warnings]

  if (issues.length === 0) {
    return (
      <p className="empty" data-testid="issues-empty">
        No validation issues. Every check passed on the loaded statements.
      </p>
    )
  }

  return (
    <div className="issues">
      <p className="issues-summary" data-testid="issues-summary">
        {plural(errors.length, 'error')} and {plural(warnings.length, 'warning')}. Nothing has been corrected
        automatically; each issue stays on its row until the source is fixed.
      </p>
      <ol className="issue-list">
        {ordered.map((i) => (
          <li
            key={i.id}
            id={`issue-${i.id}`}
            className={`issue sev-${i.severity}`}
            data-testid={`issue-row-${i.id}`}
            data-severity={i.severity}
            data-check={i.check}
          >
            <span className="issue-sev">
              <SeverityIcon severity={i.severity} />
              {i.severity === 'error' ? 'Error' : 'Warning'}
            </span>
            <div className="issue-body">
              <p className="issue-title">{checkLabel(i.check)}</p>
              <p className="issue-msg">{i.message}</p>
            </div>
            <button
              type="button"
              className="issue-link"
              data-testid={`issue-link-${i.id}`}
              onClick={() => onJump(i)}
            >
              {i.record_kind === 'transaction' ? 'Transaction' : 'Holding'} #{i.record_id}
              {i.account_id !== null && <span className="issue-acct">{names.get(i.account_id)}</span>}
            </button>
          </li>
        ))}
      </ol>
    </div>
  )
}
