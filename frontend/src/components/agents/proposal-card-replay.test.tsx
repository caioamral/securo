import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { renderWithProviders } from '@/test/utils'
import { isProposalData } from '@/lib/agent-proposals'
import { REPLAY_KINDS, replayTool } from '@/lib/proposal-replay'
import { toast } from 'sonner'

const { applyProposal } = vi.hoisted(() => ({ applyProposal: vi.fn() }))
vi.mock('@/lib/api', () => ({
  accounts: {},
  agents: { proposals: { apply: applyProposal }, routines: {} },
  assets: {},
  budgets: {},
  categories: {},
  categoryGroups: {},
  goals: {},
  payees: {},
  recurring: {},
  rules: {},
  transactions: {},
}))
vi.mock('@/hooks/use-display-locale', () => ({
  useDateLocale: () => 'en-GB',
  useDisplayLocale: () => 'en-US',
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

import { ProposalCard } from './proposal-card'

const move = {
  kind: 'move_to_next_bill',
  transaction_id: 't1',
  purchases_moved: 3,
  to_bill_due_date: '2026-12-10',
}

describe('ProposalCard kinds applied by running the tool', () => {
  beforeEach(() => {
    localStorage.clear()
    applyProposal.mockReset()
    vi.mocked(toast.error).mockReset()
  })

  it('knows every kind', () => {
    for (const kind of REPLAY_KINDS) expect(isProposalData({ kind })).toBe(true)
  })

  it('sends the same tool and arguments back on Apply', async () => {
    applyProposal.mockResolvedValue({ applied: true })
    const { user } = renderWithProviders(
      <ProposalCard toolCallId="c1" data={move as never} toolArgs={{ transaction_id: 't1' }} />,
    )
    expect(screen.getByText('Move to the next card bill')).toBeInTheDocument()
    expect(screen.getByText(/3 purchase\(s\) go to the bill due 2026-12-10/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Apply/ }))
    await waitFor(() =>
      expect(applyProposal).toHaveBeenCalledWith(replayTool('move_to_next_bill'), { transaction_id: 't1' }),
    )
    expect(await screen.findAllByText(/applied/i)).not.toHaveLength(0)
  })

  it('reads arguments that arrive as a JSON string', async () => {
    applyProposal.mockResolvedValue({ applied: true })
    const { user } = renderWithProviders(
      <ProposalCard toolCallId="c2" data={move as never} toolArgs={'{"transaction_id":"t1"}'} />,
    )
    await user.click(screen.getByRole('button', { name: /Apply/ }))
    await waitFor(() => expect(applyProposal).toHaveBeenCalledWith('propose_move_to_next_bill', { transaction_id: 't1' }))
  })

  it('does not call it applied when the tool answers with an error', async () => {
    applyProposal.mockResolvedValue({ applied: false, error: 'only a month that is over can be closed' })
    const { user } = renderWithProviders(
      <ProposalCard toolCallId="c3" data={move as never} toolArgs={{ transaction_id: 't1' }} />,
    )
    await user.click(screen.getByRole('button', { name: /Apply/ }))
    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(screen.getByRole('button', { name: /Apply/ })).toBeInTheDocument()
  })

  it('lists what the tool will touch', () => {
    renderWithProviders(
      <ProposalCard
        toolCallId="c4"
        data={{
          kind: 'link_asset_transactions',
          asset: { id: 'a', name: 'Apt 12' },
          transactions: [{ id: '1', description: 'Parcela 1', amount: 1000 }],
        } as never}
        toolArgs={{}}
      />,
    )
    expect(screen.getByText(/1 transaction\(s\) → Apt 12/)).toBeInTheDocument()
    expect(screen.getByText('Parcela 1 · 1000')).toBeInTheDocument()
  })

  it('shows a category merge with its sources and applies it by running the tool', async () => {
    applyProposal.mockResolvedValue({ applied: true })
    const args = { source_ids: ['s1', 's2'], target_id: 't' }
    const { user } = renderWithProviders(
      <ProposalCard
        toolCallId="c5"
        data={{
          kind: 'merge_categories',
          target: { id: 't', name: 'Compras' },
          sources: [
            { id: 's1', name: 'Compras (geral)' },
            { id: 's2', name: 'Compras online' },
          ],
        } as never}
        toolArgs={args}
      />,
    )
    expect(screen.getByText('Merge categories')).toBeInTheDocument()
    expect(screen.getByText(/2 category\(ies\) → Compras/)).toBeInTheDocument()
    expect(screen.getByText('Compras (geral)')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Apply/ }))
    await waitFor(() => expect(applyProposal).toHaveBeenCalledWith('propose_merge_categories', args))
  })

  it('shows a category deletion', () => {
    renderWithProviders(
      <ProposalCard
        toolCallId="c6"
        data={{ kind: 'delete_category', target: { id: 'x', name: 'Sobrando' } } as never}
        toolArgs={{ category_id: 'x' }}
      />,
    )
    expect(screen.getByText('Delete category')).toBeInTheDocument()
    expect(screen.getByText('Delete Sobrando')).toBeInTheDocument()
  })
})
