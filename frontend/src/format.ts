const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** Formats ISO-like strings (e.g. 2026-11-20T07:50:00+00:00) in literal airport local time without browser TZ shift. */
export function formatLocalDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const match = value.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/)
  if (!match) return value
  const [, , monthStr, day, hour, minute] = match
  const month = MONTHS[Number(monthStr) - 1] ?? monthStr
  return `${month} ${Number(day)} ${hour}:${minute}`
}

export function formatShortTime(value: string | null | undefined): string {
  if (!value) return '—'
  const match = value.match(/T(\d{2}):(\d{2})/)
  return match ? `${match[1]}:${match[2]}` : value
}

export function formatUsd(amount: number | null | undefined): string {
  if (amount === null || amount === undefined) return 'See Sec 4'
  return `$${amount.toFixed(2)}`
}

export function formatElapsed(seconds: number): string {
  const mins = Math.floor(seconds / 60)
  const secs = seconds % 60
  return `${mins}:${String(secs).padStart(2, '0')}`
}

export function formatConfirmedAt(value: string): string {
  const dt = new Date(value)
  if (Number.isNaN(dt.getTime())) return value
  return dt.toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  })
}
