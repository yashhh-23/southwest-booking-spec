import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  confirmBooking,
  fetchConfirmedBookings,
  fetchWaitingBookings,
  generateSuggestion,
  routeBookingToRM,
} from './api'
import {
  formatConfirmedAt,
  formatElapsed,
  formatLocalDateTime,
  formatUsd,
  getSplitLegGaps,
  SPLIT_GAP_WARNING_HOURS,
} from './format'
import type {
  ConfirmationRecord,
  SuggestionStatus,
  WaitingBookingItem,
} from './types'

type StatusFilter = 'all' | SuggestionStatus
type TabView = 'waiting' | 'confirmed'

const AGENT_STORAGE_KEY = 'sw_rebooking_agent_name'

function renderSuggestionCell(item: WaitingBookingItem) {
  const s = item.suggestion
  if (s.suggestion_status === 'no_option_found' || s.legs.length === 0) {
    return (
      <div className="suggestion-summary">
        <span style={{ color: 'var(--red-ink)', fontWeight: 600 }}>No flight met rules</span>
      </div>
    )
  }
  if (s.suggestion_status === 'split_party_confirm' || s.legs.length > 1) {
    return (
      <div className="suggestion-summary mono">
        {s.legs.map((leg, i) => (
          <span key={leg.flight_no}>
            {i > 0 && ' + '}
            <strong>{leg.flight_no}</strong>
            <span className="muted">({leg.passengers_assigned})</span>
          </span>
        ))}
        <div className="cell-sub">{formatLocalDateTime(s.legs[0].departure_datetime)}</div>
      </div>
    )
  }
  const leg = s.legs[0]
  return (
    <div className="suggestion-summary mono">
      <strong>{leg.flight_no}</strong>
      {leg.delayed_flag && (
        <span className="mini-tag warn" style={{ marginLeft: 5 }}>
          DELAYED
        </span>
      )}
      <div className="cell-sub">{formatLocalDateTime(leg.departure_datetime)}</div>
    </div>
  )
}

export default function App() {
  const [tab, setTab] = useState<TabView>('waiting')
  const [items, setItems] = useState<WaitingBookingItem[]>([])
  const [confirmed, setConfirmed] = useState<ConfirmationRecord[]>([])
  const [totalConfirmed, setTotalConfirmed] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [partyFourOnly, setPartyFourOnly] = useState(false)

  const [confirmingId, setConfirmingId] = useState<string | null>(null)
  const [regeneratingId, setRegeneratingId] = useState<string | null>(null)
  const [toast, setToast] = useState<{ text: string; isError?: boolean } | null>(null)
  const [agentName, setAgentName] = useState<string>(() => {
    try {
      return window.localStorage.getItem(AGENT_STORAGE_KEY) ?? ''
    } catch {
      return ''
    }
  })

  useEffect(() => {
    try {
      window.localStorage.setItem(AGENT_STORAGE_KEY, agentName)
    } catch {
      // ignore storage errors in restricted contexts
    }
  }, [agentName])

  // Live open-to-confirm timer (matches Rosalind's acceptance run clock)
  const [elapsedSeconds, setElapsedSeconds] = useState(0)

  const showToast = useCallback((text: string, isError = false) => {
    setToast({ text, isError })
    window.setTimeout(() => {
      setToast((curr) => (curr?.text === text ? null : curr))
    }, 4000)
  }, [])

  const loadData = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [waitingRes, confirmedRes] = await Promise.all([
        fetchWaitingBookings(),
        fetchConfirmedBookings(),
      ])
      setItems(waitingRes.items)
      setTotalConfirmed(waitingRes.total_confirmed)
      setConfirmed(confirmedRes)
      setSelectedId((prev) => {
        if (prev && waitingRes.items.some((i) => i.booking.booking_id === prev)) return prev
        return waitingRes.items[0]?.booking.booking_id ?? null
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to reach rebooking service.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadData()
  }, [loadData])

  useEffect(() => {
    setElapsedSeconds(0)
    if (!selectedId || tab !== 'waiting') return
    const timer = window.setInterval(() => {
      setElapsedSeconds((s) => s + 1)
    }, 1000)
    return () => window.clearInterval(timer)
  }, [selectedId, tab])

  const counts = useMemo(() => {
    let ready = 0
    let split = 0
    let none = 0
    for (const item of items) {
      const st = item.suggestion?.suggestion_status
      if (st === 'ready_to_confirm') ready += 1
      else if (st === 'split_party_confirm') split += 1
      else if (st === 'no_option_found') none += 1
    }
    return { ready, split, none }
  }, [items])

  const filteredItems = useMemo(() => {
    const q = search.trim().toLowerCase()
    return items.filter(({ booking, suggestion }) => {
      if (statusFilter !== 'all' && suggestion?.suggestion_status !== statusFilter) return false
      if (partyFourOnly && booking.party_size !== 4) return false
      if (!q) return true
      const flightNos = suggestion?.legs.map((l) => l.flight_no).join(' ') ?? ''
      return (
        booking.booking_id.toLowerCase().includes(q) ||
        booking.lead_passenger_name.toLowerCase().includes(q) ||
        booking.origin_airport.toLowerCase().includes(q) ||
        booking.destination_airport.toLowerCase().includes(q) ||
        flightNos.toLowerCase().includes(q)
      )
    })
  }, [items, search, statusFilter, partyFourOnly])

  const selectedItem = useMemo(
    () => items.find((i) => i.booking.booking_id === selectedId) ?? null,
    [items, selectedId],
  )

  const selectedSplitGaps = useMemo(() => {
    if (!selectedItem || selectedItem.suggestion.suggestion_status !== 'split_party_confirm') {
      return []
    }
    return getSplitLegGaps(selectedItem.suggestion.legs, selectedItem.booking.party_size)
  }, [selectedItem])

  const handleConfirm = async (
    item: WaitingBookingItem,
    e?: React.MouseEvent<HTMLButtonElement>,
  ) => {
    e?.stopPropagation()
    const trimmedAgent = agentName.trim()
    if (!trimmedAgent) {
      showToast('Enter your agent name in the top bar before confirming.', true)
      return
    }
    const bid = item.booking.booking_id
    setConfirmingId(bid)
    try {
      if (item.suggestion.suggestion_status === 'no_option_found') {
        await routeBookingToRM(bid, trimmedAgent)
        setItems((prev) =>
          prev.map((row) =>
            row.booking.booking_id === bid
              ? { ...row, routed_to_rm: true, routed_by: trimmedAgent }
              : row,
          ),
        )
        showToast(`Routed ${bid} to Revenue Management (kept visible in waiting queue).`)
        return
      }

      const elapsedSnapshot = selectedId === bid ? formatElapsed(elapsedSeconds) : null
      const record = await confirmBooking(bid, trimmedAgent, item.suggestion.suggestion_id)
      const currentIdx = items.findIndex((row) => row.booking.booking_id === bid)
      const nextItems = items.filter((row) => row.booking.booking_id !== bid)
      setItems(nextItems)
      if (selectedId === bid) {
        const fallback = nextItems[Math.min(Math.max(currentIdx, 0), nextItems.length - 1)]
        setSelectedId(fallback?.booking.booking_id ?? null)
      }
      setConfirmed((prev) => [record, ...prev])
      setTotalConfirmed((c) => c + 1)
      const timeNote = elapsedSnapshot ? ` (${elapsedSnapshot})` : ''
      showToast(`Confirmed ${bid} [${record.suggestion_status}]${timeNote} — removed from waiting list.`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : `Failed to update ${bid}`, true)
    } finally {
      setConfirmingId(null)
    }
  }

  const handleRegenerate = async (bookingId: string) => {
    setRegeneratingId(bookingId)
    try {
      const updated = await generateSuggestion(bookingId, true)
      setItems((prev) =>
        prev.map((row) =>
          row.booking.booking_id === bookingId ? { ...row, suggestion: updated } : row,
        ),
      )
      showToast(`Suggestion refreshed for ${bookingId} (${updated.model_name ?? 'service'}).`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Failed to refresh suggestion', true)
    } finally {
      setRegeneratingId(null)
    }
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <div className="station-mark">
            <span className="station-badge">DEN</span>
            <span>Storm Waiver Rebooking Desk</span>
          </div>
          <div className="topbar-divider" />
          <nav className="nav-tabs" aria-label="Workspace views">
            <button
              type="button"
              className={`nav-tab ${tab === 'waiting' ? 'active' : ''}`}
              onClick={() => setTab('waiting')}
            >
              Waiting Queue <span className="nav-count">{items.length}</span>
            </button>
            <button
              type="button"
              className={`nav-tab ${tab === 'confirmed' ? 'active' : ''}`}
              onClick={() => setTab('confirmed')}
            >
              Confirmed Log <span className="nav-count">{totalConfirmed}</span>
            </button>
          </nav>
        </div>

        <div className="topbar-right">
          <span className="metric-chip">
            Ready <strong>{counts.ready}</strong>
          </span>
          <span className="metric-chip">
            Split <strong>{counts.split}</strong>
          </span>
          <span className="metric-chip">
            No Option <strong>{counts.none}</strong>
          </span>
          <input
            id="agent-name-input"
            name="agentName"
            type="text"
            className="agent-tag"
            aria-label="Signed-in agent name"
            placeholder="Agent name (required)"
            value={agentName}
            onChange={(e) => setAgentName(e.target.value)}
            style={{ width: 155 }}
          />
        </div>
      </header>

      {tab === 'waiting' && (
        <>
          <div className="toolbar">
            <div className="toolbar-group">
              <input
                id="queue-search-input"
                name="queueSearch"
                type="search"
                className="search-input"
                placeholder="Search booking, name, airport, flight..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
              <button
                type="button"
                className={`filter-btn ${statusFilter === 'all' ? 'active' : ''}`}
                onClick={() => setStatusFilter('all')}
              >
                All <span className="mono">{items.length}</span>
              </button>
              <button
                type="button"
                className={`filter-btn ${statusFilter === 'ready_to_confirm' ? 'active' : ''}`}
                onClick={() => setStatusFilter('ready_to_confirm')}
              >
                ready_to_confirm <span className="mono">{counts.ready}</span>
              </button>
              <button
                type="button"
                className={`filter-btn ${statusFilter === 'split_party_confirm' ? 'active' : ''}`}
                onClick={() => setStatusFilter('split_party_confirm')}
              >
                split_party_confirm <span className="mono">{counts.split}</span>
              </button>
              <button
                type="button"
                className={`filter-btn ${statusFilter === 'no_option_found' ? 'active' : ''}`}
                onClick={() => setStatusFilter('no_option_found')}
              >
                no_option_found <span className="mono">{counts.none}</span>
              </button>
              <button
                type="button"
                className={`filter-btn ${partyFourOnly ? 'active' : ''}`}
                onClick={() => setPartyFourOnly((v) => !v)}
              >
                Party of 4
              </button>
            </div>
            <div className="toolbar-group">
              <span className="sort-note">Sorted: newest cancellation_time first</span>
              <button
                type="button"
                className="btn-secondary"
                onClick={loadData}
                disabled={loading}
              >
                Refresh
              </button>
            </div>
          </div>

          {error ? (
            <div className="error-banner">
              <strong>Could not load waiting queue:</strong> {error}
            </div>
          ) : loading ? (
            <div className="loading-banner">Loading cancelled bookings from Supabase…</div>
          ) : (
            <main className="workbench">
              <section className="queue-pane" aria-label="Waiting bookings list">
                <table className="queue-table">
                  <thead>
                    <tr>
                      <th>Booking</th>
                      <th>Passenger</th>
                      <th>Pax</th>
                      <th>Route</th>
                      <th>Earliest Dep</th>
                      <th>Suggested Rebooking</th>
                      <th>Status</th>
                      <th style={{ textAlign: 'right' }}>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredItems.map((item) => {
                      const { booking, suggestion } = item
                      const st = suggestion?.suggestion_status
                      const isSelected = booking.booking_id === selectedId
                      const isBusy = confirmingId === booking.booking_id
                      return (
                        <tr
                          key={booking.booking_id}
                          className={isSelected ? 'selected' : ''}
                          onClick={() => setSelectedId(booking.booking_id)}
                        >
                          <td>
                            <div className="cell-primary mono">{booking.booking_id}</div>
                            <div className="cell-sub mono">
                              {formatLocalDateTime(booking.cancellation_time)}
                            </div>
                          </td>
                          <td>
                            <div className="cell-primary">{booking.lead_passenger_name}</div>
                            <div className="inline-tags">
                              {!booking.waiver_eligible && (
                                <span className="mini-tag warn">NO WAIVER</span>
                              )}
                              {booking.needs_wheelchair_assist && (
                                <span className="mini-tag info">WCHR</span>
                              )}
                              {booking.travels_with_infant && (
                                <span className="mini-tag info">INF</span>
                              )}
                            </div>
                          </td>
                          <td className="mono cell-primary">{booking.party_size}</td>
                          <td className="mono">
                            <strong>{booking.origin_airport}</strong> →{' '}
                            <strong>{booking.destination_airport}</strong>
                          </td>
                          <td className="mono cell-sub" style={{ fontSize: 12, color: 'var(--ink-secondary)' }}>
                            {formatLocalDateTime(booking.earliest_acceptable_departure)}
                          </td>
                          <td>{renderSuggestionCell(item)}</td>
                          <td>
                            <span className={`status-badge ${st}`}>
                              {st}
                            </span>
                            {item.routed_to_rm && (
                              <div className="inline-tags">
                                <span className="mini-tag warn">ROUTED TO RM</span>
                              </div>
                            )}
                          </td>
                          <td style={{ textAlign: 'right' }}>
                            <button
                              type="button"
                              className={`btn-confirm-sm ${
                                st === 'split_party_confirm'
                                  ? 'split'
                                  : st === 'no_option_found'
                                    ? 'secondary'
                                    : ''
                              }`}
                              disabled={isBusy || item.routed_to_rm}
                              onClick={(e) => handleConfirm(item, e)}
                            >
                              {isBusy
                                ? 'Saving…'
                                : st === 'no_option_found'
                                  ? item.routed_to_rm
                                    ? 'Routed'
                                    : 'Route to RM'
                                  : 'Confirm'}
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                    {filteredItems.length === 0 && (
                      <tr>
                        <td
                          colSpan={8}
                          style={{
                            textAlign: 'center',
                            padding: 36,
                            color: 'var(--ink-muted)',
                          }}
                        >
                          No waiting bookings match the current filter.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </section>

              <aside className="detail-pane" aria-label="Selected booking details">
                {!selectedItem ? (
                  <div className="detail-empty">
                    Select a waiting booking on the left to inspect seats, departure, waiver
                    status, and model reasoning before confirming.
                  </div>
                ) : (
                  <>
                    <div className="detail-scroll">
                      {/* Booking summary */}
                      <div className="panel-card">
                        <div className="panel-body">
                          <div className="detail-hero">
                            <div>
                              <div className="detail-booking-id">
                                {selectedItem.booking.booking_id}{' '}
                                <span
                                  className={`status-badge ${
                                    selectedItem.suggestion?.suggestion_status ?? 'pending'
                                  }`}
                                  style={{ marginLeft: 6, verticalAlign: 'middle' }}
                                >
                                  {selectedItem.suggestion?.suggestion_status ?? 'pending'}
                                </span>
                              </div>
                              <div className="detail-pax">
                                <strong>{selectedItem.booking.lead_passenger_name}</strong> ·{' '}
                                Party of{' '}
                                <strong className="mono">
                                  {selectedItem.booking.party_size}
                                </strong>{' '}
                                ·{' '}
                                <span className="mono">
                                  {selectedItem.booking.origin_airport} →{' '}
                                  {selectedItem.booking.destination_airport}
                                </span>
                              </div>
                            </div>
                            <span className="clock-pill" title="Open-to-confirm timer">
                              Timer {formatElapsed(elapsedSeconds)}
                            </span>
                          </div>

                          <div className="kv-grid">
                            <div>
                              <div className="kv-label">waiver_eligible</div>
                              <div
                                className={`kv-value mono ${
                                  selectedItem.booking.waiver_eligible ? 'true' : 'false'
                                }`}
                              >
                                {selectedItem.booking.waiver_eligible ? 'true' : 'false'}
                              </div>
                            </div>
                            <div>
                              <div className="kv-label">Cancelled Flight</div>
                              <div className="kv-value mono">
                                {selectedItem.booking.cancelled_flight_no}
                              </div>
                            </div>
                            <div>
                              <div className="kv-label">Earliest Dep</div>
                              <div className="kv-value mono">
                                {formatLocalDateTime(
                                  selectedItem.booking.earliest_acceptable_departure,
                                )}
                              </div>
                            </div>
                            <div>
                              <div className="kv-label">Original Fare</div>
                              <div className="kv-value">
                                {selectedItem.booking.fare_class}
                              </div>
                            </div>
                            <div>
                              <div className="kv-label">fare_paid_usd</div>
                              <div className="kv-value mono">
                                {formatUsd(selectedItem.booking.fare_paid_usd)}
                              </div>
                            </div>
                            <div>
                              <div className="kv-label">Cancelled At</div>
                              <div className="kv-value mono">
                                {formatLocalDateTime(selectedItem.booking.cancellation_time)}
                              </div>
                            </div>
                          </div>

                          {selectedItem.booking.agent_note && (
                            <div className="notice blue" style={{ marginTop: 10 }}>
                              <strong>Agent note:</strong> {selectedItem.booking.agent_note}
                            </div>
                          )}

                          {selectedItem.booking.travels_with_infant && (
                            <div className="notice amber" style={{ marginTop: 8 }}>
                              <strong>Infant on booking (policy open):</strong> Confirm whether the
                              infant travels as a lap infant or occupies a ticketed seat before
                              confirming
                              {selectedItem.suggestion.is_split
                                ? ' — do not place an unaccompanied infant on a split leg.'
                                : '.'}
                            </div>
                          )}

                          {selectedItem.booking.onward_connection_flight_no && (
                            <div className="notice amber" style={{ marginTop: 8 }}>
                              <strong>
                                Onward connection ({selectedItem.booking.onward_connection_flight_no}):
                              </strong>{' '}
                              {selectedItem.suggestion.flags.some((f) =>
                                f.startsWith('ONWARD_CONNECTION_MISSED'),
                              )
                                ? 'Connection buffer is under 45 minutes — do not confirm without resolving the onward leg.'
                                : 'Flight not present in seat availability feed — verify arrival time leaves sufficient connection buffer before confirming.'}
                            </div>
                          )}
                        </div>
                      </div>

                      {/* Suggestion Legs / No-option state */}
                      <div className="panel-card">
                        <div className="panel-header">
                          <span className="panel-title">
                            {selectedItem.suggestion?.suggestion_status === 'split_party_confirm'
                              ? `Split-Party Suggestion (${selectedItem.suggestion.legs.length} Flights)`
                              : 'Suggested Rebooking'}
                          </span>
                          <button
                            type="button"
                            className="btn-secondary"
                            style={{ height: 24, fontSize: 11 }}
                            disabled={regeneratingId === selectedItem.booking.booking_id}
                            onClick={() => handleRegenerate(selectedItem.booking.booking_id)}
                          >
                            {regeneratingId === selectedItem.booking.booking_id
                              ? 'Calling model…'
                              : 'Re-run OpenRouter'}
                          </button>
                        </div>
                        <div className="panel-body">
                          {!selectedItem.suggestion ||
                          selectedItem.suggestion.suggestion_status === 'no_option_found' ||
                          selectedItem.suggestion.legs.length === 0 ? (
                            <div className="notice red">
                              <strong>No flight met the rules.</strong>
                              <p style={{ margin: '6px 0 0' }}>
                                {selectedItem.suggestion?.rationale ??
                                  'No candidate flight satisfied the waiver window (18–23 Nov 2026), exact route, non-cancelled status, earliest acceptable departure, and seat availability.'}
                              </p>
                              {selectedItem.suggestion?.route_to_revenue_management && (
                                <p style={{ margin: '6px 0 0', fontWeight: 700 }}>
                                  Action: Route this request to Revenue Management (R7).
                                </p>
                              )}
                            </div>
                          ) : (
                            <>
                              {selectedItem.suggestion.suggestion_status ===
                                'split_party_confirm' && (
                                <div className="notice amber" style={{ marginBottom: 10 }}>
                                  <strong>Split required — do not auto-confirm.</strong> No single
                                  flight has {selectedItem.booking.party_size} adjacent seats.
                                  Confirm the customer accepts each leg below. Never promise seat
                                  moves.
                                </div>
                              )}

                              {selectedItem.suggestion.legs.map((leg) => {
                                const isLead = leg.includes_lead_passenger
                                return (
                                  <div
                                    key={leg.flight_no}
                                    className={`leg-card ${isLead ? 'lead-leg' : 'secondary-leg'}`}
                                  >
                                    <div className="leg-top">
                                      <div>
                                        <span className="leg-flight">{leg.flight_no}</span>{' '}
                                        <span className="mono" style={{ color: 'var(--ink-secondary)' }}>
                                          {leg.origin_airport} → {leg.destination_airport}
                                        </span>
                                      </div>
                                      <span className={`leg-role ${isLead ? '' : 'secondary'}`}>
                                        {leg.passengers_assigned} pax
                                        {leg.includes_lead_passenger
                                          ? ` · incl. ${selectedItem.booking.lead_passenger_name}`
                                          : ' · split passenger'}
                                      </span>
                                    </div>

                                    <div className="leg-metrics">
                                      <div className="leg-metric">
                                        <span>departure_datetime: </span>
                                        <strong className="mono">
                                          {formatLocalDateTime(leg.departure_datetime)}
                                        </strong>
                                      </div>
                                      <div className="leg-metric">
                                        <span>Status: </span>
                                        <strong
                                          className="mono"
                                          style={{
                                            color: leg.delayed_flag
                                              ? 'var(--amber-ink)'
                                              : 'var(--green-ink)',
                                          }}
                                        >
                                          {leg.flight_status.toUpperCase()}
                                          {leg.weather_risk_flag ? ' · WEATHER' : ''}
                                        </strong>
                                      </div>
                                      <div className="leg-metric">
                                        <span>open_seats_total: </span>
                                        <strong className="mono">{leg.open_seats_total}</strong>
                                      </div>
                                      <div className="leg-metric">
                                        <span>open_seats_adjacent_max: </span>
                                        <strong className="mono">
                                          {leg.open_seats_adjacent_max}
                                        </strong>
                                      </div>
                                      <div className="leg-metric">
                                        <span>Fare class open: </span>
                                        <strong>{leg.fare_class_open}</strong>
                                      </div>
                                      <div className="leg-metric">
                                        <span>Seated together: </span>
                                        <strong>{leg.seated_together ? 'Yes' : 'No'}</strong>
                                      </div>
                                    </div>

                                    <div className="leg-note">{leg.seating_note}</div>

                                    {leg.documentation_line ? (
                                      <div className="doc-line">
                                        Doc line (R12): {leg.documentation_line}
                                      </div>
                                    ) : (
                                      <div className="doc-line none">
                                        Doc line: None — non-covered booking (R13)
                                      </div>
                                    )}
                                  </div>
                                )
                              })}

                              {selectedSplitGaps.length > 0 && (
                                <div className="split-gap-list" aria-label="Split flight time gap">
                                  {selectedSplitGaps.map((gap) => (
                                    <div
                                      key={gap.key}
                                      className={`split-gap-line ${gap.isWarning ? 'warning' : ''}`}
                                    >
                                      {gap.isWarning ? `Gap warning (> ${SPLIT_GAP_WARNING_HOURS} hrs): ` : 'Time gap: '}
                                      {gap.text}
                                    </div>
                                  ))}
                                </div>
                              )}
                            </>
                          )}
                        </div>
                      </div>

                      {/* Model rationale & pricing */}
                      {selectedItem.suggestion && (
                        <div className="panel-card">
                          <div className="panel-header">
                            <span className="panel-title">Model Reason & Fare Rules</span>
                            <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)' }}>
                              {selectedItem.suggestion.model_name ?? 'unknown'}
                            </span>
                          </div>
                          <div className="panel-body">
                            <p style={{ margin: 0, fontSize: 12.5, color: 'var(--ink)' }}>
                              {selectedItem.suggestion.rationale}
                            </p>
                            <div
                              className="kv-grid"
                              style={{ gridTemplateColumns: 'repeat(3, 1fr)' }}
                            >
                              <div>
                                <div className="kv-label">Fare Difference</div>
                                <div className="kv-value mono">
                                  {formatUsd(selectedItem.suggestion.pricing.fare_difference_usd)}
                                </div>
                              </div>
                              <div>
                                <div className="kv-label">Change Fee</div>
                                <div className="kv-value mono">
                                  {formatUsd(selectedItem.suggestion.pricing.change_fee_usd)}
                                </div>
                              </div>
                              <div>
                                <div className="kv-label">Rules Cited</div>
                                <div className="kv-value mono" style={{ fontSize: 11 }}>
                                  {selectedItem.suggestion.rules_cited.join(', ')}
                                </div>
                              </div>
                            </div>
                            <div className="cell-sub" style={{ marginTop: 8 }}>
                              {selectedItem.suggestion.pricing.rule_basis}
                            </div>
                          </div>
                        </div>
                      )}

                      {/* Flags & checklist */}
                      {selectedItem.suggestion && (
                        <div className="panel-card">
                          <div className="panel-header">
                            <span className="panel-title">Flags & Agent Confirmation Checklist</span>
                          </div>
                          <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                            {selectedItem.suggestion.flags.length > 0 && (
                              <ul className="flag-list">
                                {selectedItem.suggestion.flags.map((flag, i) => (
                                  <li key={i}>{flag}</li>
                                ))}
                              </ul>
                            )}
                            <ul className="checklist">
                              {selectedItem.suggestion.agent_checklist.map((c, i) => (
                                <li key={i}>{c}</li>
                              ))}
                            </ul>
                          </div>
                        </div>
                      )}
                    </div>

                    <div className="detail-footer">
                      {selectedSplitGaps.length > 0 && (
                        <div className="footer-gap-wrap">
                          {selectedSplitGaps.map((gap) => (
                            <div
                              key={`footer-${gap.key}`}
                              className={`split-gap-line ${gap.isWarning ? 'warning' : ''}`}
                            >
                              {gap.isWarning ? `Warning (> ${SPLIT_GAP_WARNING_HOURS} hrs): ` : 'Split gap: '}
                              {gap.text}
                            </div>
                          ))}
                        </div>
                      )}
                      <div className="footer-actions">
                        <button
                          type="button"
                          className={`btn-confirm-lg ${
                            selectedItem.suggestion?.suggestion_status === 'split_party_confirm'
                              ? 'split'
                              : ''
                          }`}
                          disabled={
                            confirmingId === selectedItem.booking.booking_id ||
                            selectedItem.routed_to_rm
                          }
                          onClick={() => handleConfirm(selectedItem)}
                        >
                          {confirmingId === selectedItem.booking.booking_id
                            ? 'Recording decision…'
                            : selectedItem.suggestion.suggestion_status === 'split_party_confirm'
                              ? `Confirm Split Rebooking (${selectedItem.booking.booking_id})`
                              : selectedItem.suggestion.suggestion_status === 'no_option_found'
                                ? selectedItem.routed_to_rm
                                  ? `Routed to Revenue Management (${selectedItem.routed_by ?? 'agent'})`
                                  : `Route to Revenue Management (${selectedItem.booking.booking_id})`
                                : `Confirm Rebooking (${selectedItem.booking.booking_id})`}
                        </button>
                      </div>
                      <div className="footer-disclaimer">
                        {selectedItem.suggestion.suggestion_status === 'no_option_found'
                          ? 'Routing to Revenue Management keeps this booking visible in the waiting queue until resolved.'
                          : 'Records agent decision in Supabase and removes booking from the waiting list. Ticket rebooking is completed in Southwest\'s own systems.'}
                      </div>
                    </div>
                  </>
                )}
              </aside>
            </main>
          )}
        </>
      )}

      {tab === 'confirmed' && (
        <section className="confirmed-pane" aria-label="Confirmed rebooking decisions">
          <div className="toolbar">
            <div className="toolbar-group">
              <strong>Recorded Agent Decisions</strong>
              <span className="sort-note">Persisted in Supabase `rebooking_confirmations`</span>
            </div>
            <button type="button" className="btn-secondary" onClick={loadData}>
              Refresh
            </button>
          </div>
          {confirmed.length === 0 ? (
            <div className="loading-banner" style={{ color: 'var(--ink-muted)' }}>
              No bookings confirmed yet. Switch to Waiting Queue and click Confirm on a booking.
            </div>
          ) : (
            <table className="queue-table">
              <thead>
                <tr>
                  <th>Booking</th>
                  <th>Passenger</th>
                  <th>Pax</th>
                  <th>Route</th>
                  <th>Waiver</th>
                  <th>Status</th>
                  <th>Confirmed Flights</th>
                  <th>Agent</th>
                  <th>Confirmed At</th>
                </tr>
              </thead>
              <tbody>
                {confirmed.map((rec) => (
                  <tr key={rec.booking_id} style={{ cursor: 'default' }}>
                    <td className="mono cell-primary">{rec.booking_id}</td>
                    <td>{rec.lead_passenger_name ?? '—'}</td>
                    <td className="mono">{rec.party_size ?? '—'}</td>
                    <td className="mono">
                      {rec.origin_airport && rec.destination_airport
                        ? `${rec.origin_airport} → ${rec.destination_airport}`
                        : '—'}
                    </td>
                    <td className="mono">
                      {rec.waiver_eligible === null
                        ? '—'
                        : rec.waiver_eligible
                          ? 'true'
                          : 'false'}
                    </td>
                    <td>
                      <span className={`status-badge ${rec.suggestion_status}`}>
                        {rec.suggestion_status}
                      </span>
                    </td>
                    <td>
                      {rec.legs_json.length === 0 ? (
                        <span className="muted">No flight (reviewed)</span>
                      ) : (
                        <div className="confirmed-card-legs mono">
                          {rec.legs_json.map((leg) => (
                            <div key={leg.flight_no}>
                              <strong>{leg.flight_no}</strong> · {leg.passengers_assigned} pax
                              {leg.includes_lead_passenger ? ' (incl. lead)' : ''} ·{' '}
                              {formatLocalDateTime(leg.departure_datetime)}
                            </div>
                          ))}
                        </div>
                      )}
                    </td>
                    <td>{rec.confirmed_by}</td>
                    <td className="mono cell-sub" style={{ fontSize: 12 }}>
                      {formatConfirmedAt(rec.confirmed_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}

      {toast && (
        <div className={`toast ${toast.isError ? 'error' : ''}`} role="status">
          <span>{toast.text}</span>
          <button
            type="button"
            style={{
              background: 'transparent',
              border: 'none',
              color: 'inherit',
              fontWeight: 700,
              cursor: 'pointer',
            }}
            onClick={() => setToast(null)}
          >
            Dismiss
          </button>
        </div>
      )}
    </div>
  )
}
