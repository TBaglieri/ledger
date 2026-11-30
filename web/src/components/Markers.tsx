import type { ValidationIssue } from '../api/types'
import { checkLabel } from './labels'

export function LlmBadge() {
  return (
    <span
      className="llm-badge"
      data-testid="llm-badge"
      title="Read by the LLM fallback, not the rule-based parser. Check it against the source."
    >
      LLM
    </span>
  )
}

export function SeverityIcon({ severity }: { severity: string }) {
  // Shape differs as well as colour: a filled diamond for errors, an open triangle for warnings.
  return severity === 'error' ? (
    <svg className="sev-icon sev-error" viewBox="0 0 12 12" aria-hidden="true">
      <path d="M6 0.8 11.2 6 6 11.2 0.8 6Z" fill="currentColor" />
      <path d="M6 3.4v3.2M6 8.2v.4" stroke="var(--sheet)" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  ) : severity === 'info' ? (
    <svg className="sev-icon sev-info" viewBox="0 0 12 12" aria-hidden="true">
      <circle cx="6" cy="6" r="5" fill="none" stroke="currentColor" strokeWidth="1.3" />
      <path d="M6 5.4v3.2M6 3.4v.3" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" />
    </svg>
  ) : (
    <svg className="sev-icon sev-warning" viewBox="0 0 12 12" aria-hidden="true">
      <path d="M6 1.2 11 10.4H1Z" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
      <path d="M6 4.6v2.6M6 8.6v.3" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" />
    </svg>
  )
}

export function DerivedBadge({ title }: { title?: string }) {
  return (
    <span
      className="derived-badge"
      data-testid="derived-badge"
      title={title ?? 'Computed from the transaction rows, not stated in the file'}
    >
      derived
    </span>
  )
}

export function IssueBadge({ issue }: { issue: ValidationIssue }) {
  return (
    <a
      className={`issue-badge sev-${issue.severity}`}
      href={`#issue-${issue.id}`}
      data-testid={`issue-badge-${issue.id}`}
      title={issue.message}
    >
      <SeverityIcon severity={issue.severity} />
      <span>{checkLabel(issue.check)}</span>
    </a>
  )
}

export function IssueBadges({ ids, issues }: { ids: number[]; issues: Map<number, ValidationIssue> }) {
  if (ids.length === 0) return null
  return (
    <span className="issue-badges">
      {ids.map((id) => {
        const issue = issues.get(id)
        return issue ? <IssueBadge key={id} issue={issue} /> : null
      })}
    </span>
  )
}

export function Missing({ testId, reason }: { testId: string; reason: string }) {
  return (
    <span className="missing" data-testid={testId} data-missing="true" title={reason}>
      missing
    </span>
  )
}

export function NotApplicable({ testId, reason }: { testId: string; reason: string }) {
  return (
    <span className="n-a" data-testid={testId} data-empty="not-applicable" title={reason} aria-label={reason}>
      –
    </span>
  )
}
