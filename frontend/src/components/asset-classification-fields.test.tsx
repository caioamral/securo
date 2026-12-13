import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import { fireEvent, screen } from '@testing-library/react'
import { renderWithProviders } from '@/test/utils'
import { AssetClassificationFields } from './asset-classification-fields'
import { EMPTY_CLASSIFICATION_FORM, type ClassificationForm } from '@/lib/asset-classes'
import type { AssetClassification } from '@/types'

function Harness({ derived }: { derived?: AssetClassification | null }) {
  const [value, setValue] = useState<ClassificationForm>(EMPTY_CLASSIFICATION_FORM)
  return <AssetClassificationFields value={value} onChange={setValue} derived={derived} />
}

describe('AssetClassificationFields', () => {
  it('shows what the holding reads as when left on automatic', () => {
    renderWithProviders(
      <Harness
        derived={{
          asset_class: 'rf_inflation', source: 'name', indexer: 'ipca',
          indexer_pct: null, fixed_rate: null, liquidity: 'liquid',
        }}
      />,
    )
    expect(screen.getByRole('option', { name: 'Automatic: Fixed income · inflation' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Automatic: IPCA' })).toBeInTheDocument()
  })

  it('asks for the rates once an indexer is chosen', () => {
    renderWithProviders(<Harness />)
    expect(screen.queryByLabelText('Indexer')).not.toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Asset class'), { target: { value: 'rf_pos' } })
    fireEvent.change(screen.getByLabelText('Indexer'), { target: { value: 'cdi' } })
    expect(screen.getByLabelText('% of the indexer')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Indexer'), { target: { value: 'pre' } })
    expect(screen.queryByLabelText('% of the indexer')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Fixed rate (% a year)')).toBeInTheDocument()
  })
})
