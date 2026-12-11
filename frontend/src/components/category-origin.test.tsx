import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'

import { CategoryOrigin } from '@/components/category-origin'
import { renderWithProviders } from '@/test/utils'
import type { Rule, Transaction } from '@/types'

const category = { id: 'cat-1', name: 'Transport' } as Transaction['category']

function tx(extra: Partial<Transaction>): Transaction {
  return {
    category,
    category_source: null,
    category_rule_id: null,
    has_category_lines: false,
    category_lines: [],
    ...extra,
  } as Transaction
}

const rules = [{ id: 'rule-1', name: 'Uber rides' }] as Rule[]

describe('CategoryOrigin', () => {
  it('links a rule-filed category to the rule, by name', () => {
    renderWithProviders(
      <CategoryOrigin tx={tx({ category_source: 'rule', category_rule_id: 'rule-1' })} rules={rules} />,
    )

    const link = screen.getByTestId('category-origin-rule')
    expect(link).toHaveTextContent('Uber rides')
    expect(link).toHaveAttribute('href', '/rules?rule=rule-1')
  })

  it('names the rule without a link when the rules page is off', () => {
    renderWithProviders(
      <CategoryOrigin
        tx={tx({ category_source: 'rule', category_rule_id: 'rule-1' })}
        rules={rules}
        linkToRule={false}
      />,
    )

    expect(screen.getByText('Uber rides')).toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })

  it('says the rule was deleted when it is gone', () => {
    renderWithProviders(<CategoryOrigin tx={tx({ category_source: 'rule' })} rules={rules} />)

    expect(screen.getByText('Rule deleted')).toBeInTheDocument()
  })

  it('says Manual for a category the person chose', () => {
    renderWithProviders(<CategoryOrigin tx={tx({ category_source: 'manual' })} />)

    expect(screen.getByTestId('category-origin-manual')).toHaveTextContent('Manual')
  })

  it('shows nothing without a category or a known origin', () => {
    const { container } = renderWithProviders(
      <>
        <CategoryOrigin tx={tx({ category: null, category_source: 'manual' })} />
        <CategoryOrigin tx={tx({ category_source: null })} />
      </>,
    )

    expect(container).toBeEmptyDOMElement()
  })
})
