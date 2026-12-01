import type { Account, AccountHoldings, CurrencyTotal, HoldingsResponse } from '../api/types'
import { formatDate, formatMoney } from '../lib/format'
import { DerivedBadge } from './Markers'
import { Num } from './Num'
import { accountLabel, seriesSlot } from './labels'

interface Props {
  data: HoldingsResponse
  accounts: Account[]
}

function totalCell(a: AccountHoldings, t: CurrencyTotal) {
  const subject = `${accountLabel(a)} on ${formatDate(a.date)}`
  const methods = [...new Set(a.positions.flatMap((p) => p.meta.extraction_methods).concat(a.cash.flatMap((c) => c.meta.extraction_methods)))]
  if (t.total !== null) {
    return (
      <Num
        testId={`account-total-${a.account_id}-${t.currency}`}
        refs={t.refs}
        fieldLabel="Account value"
        subject={subject}
        value={t.total}
        format="money"
        currency={t.currency}
        methods={methods}
        derived={a.kind === 'transaction_only'}
        note={
          a.kind === 'transaction_only'
            ? 'Derived: positions are cumulative trade quantities valued at each symbol’s last trade price, plus cash from the running sum of amounts (D-15).'
            : 'Holdings market value plus the stated closing cash balance.'
        }
      />
    )
  }
  return (
    <span className="partial-total">
      <Num
        testId={`account-total-${a.account_id}-${t.currency}`}
        refs={t.refs}
        fieldLabel="Holdings value (excludes cash)"
        subject={subject}
        value={t.securities_value}
        format="money"
        currency={t.currency}
        methods={methods}
      />
      <span className="qual" data-testid={`account-total-${a.account_id}-${t.currency}-excludes-cash`}>
        holdings only, no cash balance stated on this date
      </span>
    </span>
  )
}

function CoverageStrip({ accounts, marker }: { accounts: Account[]; marker: string | null }) {
  const covered = accounts.filter((a) => a.coverage_start && a.coverage_end)
  if (covered.length === 0) return null
  const t = (iso: string) => Date.UTC(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)) - 1, Number(iso.slice(8, 10)))
  const lo = Math.min(...covered.map((a) => t(a.coverage_start!)))
  const hi = Math.max(...covered.map((a) => t(a.coverage_end!)))
  const pct = (iso: string) => ((t(iso) - lo) / Math.max(hi - lo, 1)) * 100
  const months: string[] = []
  const d = new Date(lo)
  d.setUTCDate(1)
  while (d.getTime() <= hi) {
    if (d.getTime() >= lo) months.push(d.toISOString().slice(0, 10))
    d.setUTCMonth(d.getUTCMonth() + 1)
  }
  const ids = accounts.map((a) => a.id)
  return (
    <figure className="coverage" data-testid="coverage-strip" aria-label="Date range each account covers">
      <figcaption>Coverage: the dates each file covers</figcaption>
      <div className="cov-rows">
        {covered.map((a) => (
          <div className="cov-row" key={a.id} data-testid={`coverage-${a.id}`} data-start={a.coverage_start!} data-end={a.coverage_end!}>
            <span className="cov-name" title={`${a.institution} ${a.account_number}`}>{a.institution}</span>
            <span className="cov-track">
              <span
                className={`cov-bar slot-${seriesSlot(a.id, ids)}${a.kind === 'transaction_only' ? ' derived' : ''}`}
                style={{ left: `${pct(a.coverage_start!)}%`, width: `${Math.max(pct(a.coverage_end!) - pct(a.coverage_start!), 0.8)}%` }}
                title={`${formatDate(a.coverage_start!)} to ${formatDate(a.coverage_end!)}`}
              />
            </span>
          </div>
        ))}
        <div className="cov-row cov-axis" aria-hidden="true">
          <span className="cov-name" />
          <span className="cov-track">
            {months.map((m) => (
              <span key={m} className="cov-tick" style={{ left: `${pct(m)}%` }}>
                {formatDate(m).slice(0, 3)}
              </span>
            ))}
            {marker && t(marker) >= lo && t(marker) <= hi && (
              <span
                className="cov-marker"
                style={{ left: `${pct(marker)}%`, height: `${covered.length * 16 + 6}px` }}
                data-testid="coverage-marker"
              />
            )}
          </span>
        </div>
      </div>
    </figure>
  )
}

export function LatestValues({ data, accounts }: Props) {
  const ok = data.accounts.filter((a) => a.status === 'ok')
  const currencies = [...new Set(ok.flatMap((a) => a.totals.map((t) => t.currency)))].sort()
  const latestDates = new Set(ok.map((a) => a.date))

  return (
    <div className="latest">
      <div className="latest-main">
        {data.mode === 'latest' ? (
          <p className="as-of" data-testid="portfolio-mode">
            {latestDates.size > 1
              ? 'Each account’s latest value, on its own last statement or trade date. There is no combined total because the dates differ.'
              : `Each account’s latest value${ok[0] ? `, all on ${formatDate(ok[0].date)}` : ''}.`}
          </p>
        ) : (
          <>
            <p className="as-of" data-testid="portfolio-mode">
              Values on <span data-testid="portfolio-as-of">{formatDate(data.date!)}</span>
            </p>
            <p className="coverage-note" data-testid="asof-coverage-note">
              {data.accounts_with_data} of {data.account_count} accounts have data on {formatDate(data.date!)}.
            </p>
            {data.totals.length > 0 && (
              <ul className="asof-totals">
                {data.totals.map((t) => (
                  <li key={t.currency} data-testid={`asof-total-${t.currency}`} data-value={t.total} data-complete={String(t.complete)}>
                    <span className="total">{formatMoney(t.total, t.currency)}</span>
                    <span className="qual">
                      {t.currency} across {t.account_ids.length} account{t.account_ids.length === 1 ? '' : 's'}
                      {t.complete ? '' : `, incomplete: ${t.incomplete_account_ids.length} with an unpriced position or no stated cash`}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}

        {currencies.map((cur) => (
          <table className="latest-table" key={cur} data-testid={`latest-${cur}`}>
            <caption>{cur}</caption>
            <tbody>
              {ok.flatMap((a) =>
                a.totals
                  .filter((t) => t.currency === cur)
                  .map((t) => (
                    <tr key={`${a.account_id}-${cur}`} data-testid={`latest-row-${a.account_id}-${cur}`} data-complete={String(a.complete)}>
                      <th scope="row">
                        <span className={`swatch slot-${seriesSlot(a.account_id, accounts.map((x) => x.id))}`} aria-hidden="true" />
                        <span className="acct-name">{a.institution}</span>
                        <span className="acct-no">{a.account_number}</span>
                        {a.kind === 'transaction_only' && <DerivedBadge />}
                      </th>
                      <td className="n">{totalCell(a, t)}</td>
                      <td className="date" data-testid={`account-date-${a.account_id}-${t.currency}`}>
                        {formatDate(a.date)}
                      </td>
                      <td className="flags">
                        {a.unpriced.length > 0 && (
                          <span className="unpriced-note" data-testid={`account-unpriced-${a.account_id}`}>
                            {a.unpriced.join(', ')} unpriced, not counted
                          </span>
                        )}
                      </td>
                    </tr>
                  )),
              )}
            </tbody>
          </table>
        ))}
        {ok.length === 0 && (
          <p className="empty" data-testid="latest-empty">
            No account has data on this date. Pick a date inside the coverage shown on the right.
          </p>
        )}
      </div>
      <CoverageStrip accounts={accounts} marker={data.mode === 'as_of' ? data.date : null} />
    </div>
  )
}
