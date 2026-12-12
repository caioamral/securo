/** The "classify spending" screen (ADR 0119): read-only without write access. */
import { describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import { SpendingTypeClassifier } from '@/components/spending-type-classifier'
import { renderWithProviders, t } from '@/test/utils'

vi.mock('@/lib/api', () => ({ categories: { update: vi.fn() } }))

const BASE = {
  user_id: 'user-1', icon: 'circle-help', color: '#123456',
  is_system: true, is_hidden: false, treat_as_transfer: false, is_ignored: false,
}

describe('SpendingTypeClassifier', () => {
  it('lists the classifiable categories by group, read-only for a viewer', () => {
    renderWithProviders(
      <SpendingTypeClassifier
        open
        onOpenChange={() => {}}
        canWrite={false}
        groups={[{
          id: 'g1', user_id: 'user-1', name: 'Moradia', icon: 'house', color: '#8B5CF6', position: 0,
          is_system: true, is_hidden: false,
          categories: [
            { ...BASE, id: 'rent', name: 'Aluguel', group_id: 'g1', spending_type: 'fixed' },
            { ...BASE, id: 'old', name: 'Escondida', group_id: 'g1', is_hidden: true, spending_type: null },
          ],
        }]}
        ungrouped={[{ ...BASE, id: 'ign', name: 'Ignorada', group_id: null, is_ignored: true, spending_type: null }]}
      />,
    )
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText('Moradia')).toBeInTheDocument()
    expect(within(dialog).queryByText('Escondida')).not.toBeInTheDocument()
    expect(within(dialog).queryByText('Ignorada')).not.toBeInTheDocument()
    const row = within(dialog).getByRole('group', { name: t('spendingType.forCategory', { name: 'Aluguel' }) })
    const fixed = within(row).getByRole('button', { name: t('spendingType.fixed') })
    expect(fixed).toHaveAttribute('aria-pressed', 'true')
    expect(fixed).toBeDisabled()
    expect(within(dialog).getByText(t('spendingType.allClassified'))).toBeInTheDocument()
  })
})
