import type {
  ConfirmationRecord,
  RebookingSuggestion,
  WaitingListResponse,
} from './types'

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api'

async function parseError(res: Response): Promise<string> {
  try {
    const body = await res.json()
    return body.detail ?? `Request failed (${res.status})`
  } catch {
    return `Request failed (${res.status})`
  }
}

export async function fetchWaitingBookings(): Promise<WaitingListResponse> {
  const res = await fetch(`${API_BASE}/rebookings/waiting`)
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function fetchConfirmedBookings(): Promise<ConfirmationRecord[]> {
  const res = await fetch(`${API_BASE}/rebookings/confirmed`)
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function generateSuggestion(
  bookingId: string,
  useLlm = true,
): Promise<RebookingSuggestion> {
  const res = await fetch(`${API_BASE}/rebookings/${encodeURIComponent(bookingId)}/suggest`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ use_llm: useLlm }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function confirmBooking(
  bookingId: string,
  confirmedBy: string,
  suggestionId?: string | null,
): Promise<ConfirmationRecord> {
  const res = await fetch(`${API_BASE}/rebookings/${encodeURIComponent(bookingId)}/confirm`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      confirmed_by: confirmedBy,
      suggestion_id: suggestionId ?? null,
    }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}

export async function routeBookingToRM(
  bookingId: string,
  routedBy: string,
): Promise<ConfirmationRecord> {
  const res = await fetch(`${API_BASE}/rebookings/${encodeURIComponent(bookingId)}/route-rm`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      routed_by: routedBy,
    }),
  })
  if (!res.ok) throw new Error(await parseError(res))
  return res.json()
}
