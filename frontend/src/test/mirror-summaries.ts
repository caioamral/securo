// The account page asks for its bill strip in one `summaries` call; tests stub the
// single `summary` call per window, so this answers the batch from it.
type Cycle = { start: string; end: string; billId?: string; unbilledOnly?: boolean }
type SummaryApi = {
  accounts: {
    summary: (id: string, from: string, to: string, billId?: string, unbilledOnly?: boolean) => Promise<unknown>
    summaries: { mockImplementation: (fn: (id: string, cycles: Cycle[]) => unknown) => unknown }
  }
}

export function mirrorSummaries(api: SummaryApi) {
  api.accounts.summaries.mockImplementation((id, cycles) =>
    Promise.all(cycles.map(c => api.accounts.summary(id, c.start, c.end, c.billId, c.unbilledOnly))),
  )
}
