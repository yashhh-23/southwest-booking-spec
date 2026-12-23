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

export const SPLIT_GAP_WARNING_HOURS = 6

export interface SplitLegGap {
  key: string
  text: string
  isWarning: boolean
  absMinutes: number
}

function parseLocalMinutes(value: string): number | null {
  const match = value.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/)
  if (!match) return null
  const [, year, month, day, hour, minute] = match
  return Math.floor(
    Date.UTC(Number(year), Number(month) - 1, Number(day), Number(hour), Number(minute)) / 60000,
  )
}

function formatOrdinal(n: number): string {
  const mod100 = n % 100
  if (mod100 >= 11 && mod100 <= 13) return `${n}th`
  switch (n % 10) {
    case 1:
      return `${n}st`
    case 2:
      return `${n}nd`
    case 3:
      return `${n}rd`
    default:
      return `${n}th`
  }
}

export function formatGapDuration(absMinutes: number): string {
  const days = Math.floor(absMinutes / 1440)
  const rem = absMinutes % 1440
  const hours = Math.floor(rem / 60)
  const mins = rem % 60
  const parts: string[] = []
  if (days > 0) parts.push(days === 1 ? '1 day' : `${days} days`)
  if (hours > 0) parts.push(hours === 1 ? '1 hr' : `${hours} hrs`)
  if (days === 0 && (mins > 0 || parts.length === 0)) {
    parts.push(mins === 1 ? '1 min' : `${mins} mins`)
  }
  return parts.join(' ')
}

export function getSplitLegGaps(
  legs: Array<{
    flight_no: string
    departure_datetime: string
    passengers_assigned: number
    includes_lead_passenger: boolean
  }>,
  partySize: number,
): SplitLegGap[] {
  if (legs.length < 2) return []
  const leadLeg = legs.find((l) => l.includes_lead_passenger)
  if (!leadLeg) return []
  const leadMins = parseLocalMinutes(leadLeg.departure_datetime)
  if (leadMins === null) return []

  const secondaryLegs = legs.filter((l) => l.flight_no !== leadLeg.flight_no)
  return secondaryLegs.flatMap((leg) => {
    const legMins = parseLocalMinutes(leg.departure_datetime)
    if (legMins === null) return []
    const diff = legMins - leadMins
    const absMinutes = Math.abs(diff)
    const subject =
      leg.passengers_assigned === 1
        ? secondaryLegs.length === 1
          ? `${formatOrdinal(partySize)} passenger`
          : 'Split passenger'
        : `Other ${leg.passengers_assigned} passengers`

    const text =
      diff === 0
        ? `${subject} departs at the same time as ${leadLeg.flight_no} (${leg.flight_no})`
        : `${subject} leaves ${formatGapDuration(absMinutes)} ${diff < 0 ? 'earlier' : 'later'} (${leg.flight_no} vs ${leadLeg.flight_no})`

    return [
      {
        key: `${leadLeg.flight_no}-${leg.flight_no}`,
        text,
        isWarning: absMinutes > SPLIT_GAP_WARNING_HOURS * 60,
        absMinutes,
      },
    ]
  })
}
