import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { WorkspaceContext } from '@/contexts/workspace-context'
import { RecurringForm } from '@/pages/recurring'
import { currencies, recurring as recurringApi, payees as payeesApi } from '@/lib/api'
import { renderWithProviders, t } from '@/test/utils'
import type { Payee, RecurringTransaction } from '@/types'

// Space grouping, comma decimal: the format from issue #1072.
vi.mock('@/hooks/use-display-locale', () => ({
  useDateLocale: () => 'en-GB',
  useDisplayLocale: () => 'fr-FR',
  useDisplayLocaleSettled: () => true,
}))

vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { preferences: { currency_display: 'EUR' } } }),
}))

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  currencies: { list: vi.fn() },
  payees: { list: vi.fn() },
  recurring: { holidayCalendars: vi.fn() },
}))

const account = { id: 'acct-1', name: 'Checking' }

const testPayee: Payee = {
  id: 'payee-example', user_id: 'user-1', name: 'Example Utility', type: 'company',
  source: 'manual', is_favorite: false, notes: null, email: null, phone: null,
  address: null, website: null, tax_ids: [], created_at: '2026-01-01T00:00:00Z',
  transaction_count: 0,
}

function recurring(amount: number): RecurringTransaction {
  return {
    id: 'rec-1',
    user_id: 'user-1',
    account_id: account.id,
    category_id: null,
    description: 'Rent',
    amount,
    currency: 'EUR',
    type: 'debit',
    frequency: 'monthly',
    weekend_adjustment: 'none',
    day_of_month: 8,
    start_date: '2026-01-08',
    end_date: null,
    is_active: true,
    auto_generate: true,
    next_occurrence: '2026-12-08',
    amount_primary: null,
    fx_rate_used: null,
    business_day: null,
    count_saturdays: false,
    holiday_calendar: null,
    grace_days: 0,
    match_keywords: null,
    payee_id: null,
    follows_last_payment: false,
    amount_tolerance_percent: 0,
  }
}

function renderForm(
  seed: RecurringTransaction | null,
  onSave = vi.fn(),
  accounts: Parameters<typeof RecurringForm>[0]['accounts'] = [account],
) {
  const result = renderWithProviders(
    <RecurringForm
      recurring={seed}
      categories={[]}
      categoryGroups={[]}
      currentCategory={undefined}
      accounts={accounts}
      onSave={onSave}
      onCancel={vi.fn()}
      loading={false}
    />,
  )
  return { ...result, onSave }
}

function amountField() {
  return screen.getByLabelText(t('recurring.amount'))
}

function accountField() {
  return screen.getByRole('combobox', { name: t('recurring.account') })
}

beforeEach(() => {
  vi.mocked(currencies.list).mockResolvedValue([])
  vi.mocked(payeesApi.list).mockResolvedValue([testPayee])
  vi.mocked(recurringApi.holidayCalendars).mockResolvedValue([])
})

describe('RecurringForm amount field', () => {
  it('seeds an existing amount in the workspace format', () => {
    renderForm(recurring(1234.5))

    // Money keeps both decimals, so the field reads "1234,50", never "1234,5".
    expect(amountField()).toHaveValue('1234,50')
  })

  it('reads a comma decimal when creating', async () => {
    const { user, onSave } = renderForm(null)

    await user.type(screen.getByLabelText(t('recurring.description')), 'Rent')
    await user.type(amountField(), '1234,56')
    await user.click(accountField())
    await user.click(screen.getByRole('option', { name: account.name }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave).toHaveBeenCalledTimes(1)
    expect(onSave.mock.calls[0][0].amount).toBe(1234.56)
  })

  it('keeps the cents when the amount has them', async () => {
    const { user, onSave } = renderForm(null)

    await user.type(screen.getByLabelText(t('recurring.description')), 'Rent')
    await user.type(amountField(), '50,25')
    await user.click(accountField())
    await user.click(screen.getByRole('option', { name: account.name }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave.mock.calls[0][0].amount).toBe(50.25)
  })

  it('blocks the save and explains what is wrong when the text is not an amount', async () => {
    const { user, onSave } = renderForm(null)

    await user.type(screen.getByLabelText(t('recurring.description')), 'Rent')
    await user.type(amountField(), '50.25')
    await user.click(accountField())
    await user.click(screen.getByRole('option', { name: account.name }))

    expect(screen.getByRole('alert')).toHaveTextContent(
      t('common.invalidAmount', { example: '1234,56' }),
    )
    expect(amountField()).toHaveAttribute('aria-invalid', 'true')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave).not.toHaveBeenCalled()
  })
})

describe('RecurringForm amount that follows the last payment (ADR 0112)', () => {
  it('starts off and sends the choice', async () => {
    const { user, onSave } = renderForm(recurring(1750))
    const box = screen.getByRole('switch', { name: new RegExp(t('recurring.followsLastPayment')) })
    expect(box).not.toBeChecked()

    await user.click(box)
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave.mock.calls[0][0].follows_last_payment).toBe(true)
  })

  it('seeds an existing choice', () => {
    renderForm({ ...recurring(1750), follows_last_payment: true })
    expect(
      screen.getByRole('switch', { name: new RegExp(t('recurring.followsLastPayment')) }),
    ).toBeChecked()
  })
})

describe('RecurringForm loan the bill pays (ADR 0115)', () => {
  const loans = [
    account,
    { id: 'loan-1', name: 'Mortgage', type: 'loan', currency: 'EUR' },
    { id: 'loan-usd', name: 'Car loan', type: 'loan', currency: 'USD' },
    { id: 'loan-old', name: 'Old loan', type: 'loan', currency: 'EUR', is_closed: true },
  ]

  it('is hidden without a loan account', () => {
    renderForm(recurring(1750))
    expect(screen.queryByLabelText(t('recurring.loanAccount'))).toBeNull()
  })

  it('offers open loans in the bill currency and sends the choice', async () => {
    const { user, onSave } = renderForm(recurring(1750), vi.fn(), loans)
    const select = screen.getByLabelText(t('recurring.loanAccount'))
    const options = Array.from(select.querySelectorAll('option')).map((o) => o.textContent)
    expect(options).toEqual([t('recurring.noLoan'), 'Mortgage'])

    await user.selectOptions(select, 'loan-1')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave.mock.calls[0][0].loan_account_id).toBe('loan-1')
  })

  it('seeds the linked loan and sends null when cleared', async () => {
    const { user, onSave } = renderForm(
      { ...recurring(1750), loan_account_id: 'loan-old' }, vi.fn(), loans,
    )
    const select = screen.getByLabelText(t('recurring.loanAccount'))
    expect(select).toHaveValue('loan-old')

    await user.selectOptions(select, '')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave.mock.calls[0][0].loan_account_id).toBeNull()
  })
})

describe('RecurringForm matching rules', () => {
  it('keeps both new matching settings off when creating a bill', async () => {
    const { user, onSave } = renderForm(null)
    expect(screen.getByRole('switch', { name: t('recurring.followsLastPayment') })).not.toBeChecked()
    await user.type(screen.getByLabelText(t('recurring.description')), 'Example bill')
    await user.type(amountField(), '100,00')
    await user.click(accountField())
    await user.click(await screen.findByRole('option', { name: account.name }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ payee_id: null, follows_last_payment: false }))
  })

  it('searches an expected payee and enables following the amount on create', async () => {
    const { user, onSave } = renderForm(null)
    await user.type(screen.getByLabelText(t('recurring.description')), 'Example bill')
    await user.type(amountField(), '100,00')
    await user.click(accountField())
    await user.click(await screen.findByRole('option', { name: account.name }))
    await user.click(screen.getByRole('button', { name: new RegExp(t('recurring.expectedPayee')) }))
    await user.type(screen.getByPlaceholderText(t('payees.searchPlaceholder')), 'util')
    await user.click(await screen.findByRole('option', { name: testPayee.name }))
    await user.click(screen.getByRole('switch', { name: t('recurring.followsLastPayment') }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ payee_id: testPayee.id, follows_last_payment: true }))
  })

  it('roundtrips existing settings on an unrelated edit', async () => {
    const { user, onSave } = renderForm({ ...recurring(100), payee_id: testPayee.id, follows_last_payment: true })
    expect(await screen.findByRole('button', { name: new RegExp(testPayee.name) })).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: t('recurring.followsLastPayment') })).toBeChecked()
    await user.type(screen.getByLabelText(t('recurring.description')), ' 2')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ payee_id: testPayee.id, follows_last_payment: true }))
  })

  it('clears an existing payee and turns off following the amount', async () => {
    const { user, onSave } = renderForm({ ...recurring(100), payee_id: testPayee.id, follows_last_payment: true })
    await user.click(await screen.findByRole('button', { name: new RegExp(testPayee.name) }))
    await user.click(screen.getByRole('option', { name: t('payees.noPayee') }))
    await user.click(screen.getByRole('switch', { name: t('recurring.followsLastPayment') }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ payee_id: null, follows_last_payment: false }))
  })

  it('saves a stored two-decimal tolerance when only the description changes', async () => {
    const onSave = vi.fn()
    const { user } = renderForm({ ...recurring(100), amount_tolerance_percent: 1.25 }, onSave)
    const tolerance = screen.getByDisplayValue('1.25')

    // The input's step allows the two decimals the API stores, so the
    // browser does not block the save on a step mismatch.
    expect(tolerance).toHaveAttribute('step', '0.01')
    expect((tolerance as HTMLInputElement).validity.valid).toBe(true)
    await user.type(screen.getByLabelText(t('recurring.description')), ' 2')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave).toHaveBeenCalledTimes(1)
    expect(onSave.mock.calls[0][0].amount_tolerance_percent).toBe(1.25)
  })
})

describe('RecurringForm without the payees module', () => {
  it('neither loads nor offers an expected payee', async () => {
    vi.mocked(payeesApi.list).mockClear()
    renderWithProviders(
      <WorkspaceContext.Provider
        value={{ canWrite: true, hasModule: (id: string) => id !== 'payees' } as unknown as React.ContextType<typeof WorkspaceContext>}
      >
        <RecurringForm
          recurring={null}
          categories={[]}
          categoryGroups={[]}
          currentCategory={undefined}
          accounts={[account]}
          onSave={vi.fn()}
          onCancel={vi.fn()}
          loading={false}
        />
      </WorkspaceContext.Provider>,
    )

    expect(await screen.findByLabelText(t('recurring.description'))).toBeInTheDocument()
    expect(screen.queryByText(t('recurring.expectedPayee'))).not.toBeInTheDocument()
    expect(payeesApi.list).not.toHaveBeenCalled()
  })
})

describe('RecurringForm holiday calendars', () => {
  it('says the calendars failed to load and retries, rather than offering none', async () => {
    vi.mocked(recurringApi.holidayCalendars)
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce([{ country: 'BR', subdivisions: [] }])
    const { user } = renderForm(recurring(100))

    expect(await screen.findByText(t('recurring.holidayCalendarsLoadError'))).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('common.retry') }))

    await user.click(screen.getByRole('combobox', { name: t('recurring.holidayCalendar') }))
    expect(await screen.findByRole('option', { name: /bra/i })).toBeInTheDocument()
    expect(screen.queryByText(t('recurring.holidayCalendarsLoadError'))).not.toBeInTheDocument()
    expect(recurringApi.holidayCalendars).toHaveBeenCalledTimes(2)
  })
})

describe('RecurringForm yearly schedules', () => {
  it('keeps a yearly bill\'s business day and holiday calendar on an unchanged save', async () => {
    vi.mocked(recurringApi.holidayCalendars).mockResolvedValue([
      { country: 'BR', subdivisions: [{ code: 'SP', name: 'São Paulo' }] },
    ])
    const onSave = vi.fn()
    const { user } = renderForm(
      {
        ...recurring(100),
        frequency: 'yearly',
        business_day: 5,
        count_saturdays: true,
        holiday_calendar: 'BR-SP',
      },
      onSave,
    )

    // The API treats yearly as month-based, so the rules show and are saved.
    expect(await screen.findByDisplayValue('5')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave).toHaveBeenCalledTimes(1)
    expect(onSave.mock.calls[0][0]).toMatchObject({
      frequency: 'yearly',
      business_day: 5,
      count_saturdays: true,
      holiday_calendar: 'BR-SP',
    })
  })
})

describe('RecurringForm multi-year and 4-week schedules', () => {
  it.each(['biennial', 'triennial'] as const)(
    'keeps a %s bill\'s business day on an unchanged save',
    async (frequency) => {
      vi.mocked(recurringApi.holidayCalendars).mockResolvedValue([])
      const onSave = vi.fn()
      const { user } = renderForm({ ...recurring(100), frequency, business_day: 5 }, onSave)

      // Month-based like yearly: the business-day rule shows and is saved.
      expect(await screen.findByDisplayValue('5')).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: t('common.save') }))

      expect(onSave).toHaveBeenCalledTimes(1)
      expect(onSave.mock.calls[0][0]).toMatchObject({ frequency, business_day: 5 })
    },
  )

  it.each([
    ['recurring.fourweekly', 'fourweekly'],
    ['recurring.biennial', 'biennial'],
    ['recurring.triennial', 'triennial'],
  ] as const)('offers %s in the frequency picker and saves it', async (label, frequency) => {
    vi.mocked(recurringApi.holidayCalendars).mockResolvedValue([])
    const onSave = vi.fn()
    const { user } = renderForm(recurring(100), onSave)

    await user.click(screen.getByRole('combobox', { name: t('recurring.frequency') }))
    await user.click(await screen.findByRole('option', { name: t(label) }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave).toHaveBeenCalledTimes(1)
    expect(onSave.mock.calls[0][0]).toMatchObject({ frequency })
  })
})

describe('RecurringForm end date', () => {
  function endDateButton() {
    return screen.getByRole('button', { name: new RegExp(t('recurring.endDate').replace(/[()]/g, '\\$&')) })
  }

  it('offers no day before the start date', async () => {
    const { user } = renderForm({ ...recurring(100), start_date: '2026-03-15' })

    await user.click(endDateButton())

    // The calendar opens on the start's month with the days before it off.
    expect(screen.getByRole('button', { name: '14' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '15' })).toBeEnabled()
    expect(screen.getByRole('button', { name: '16' })).toBeEnabled()
  })

  const storedInvalid = { start_date: '2026-03-15', end_date: '2026-03-01' }

  it('saves a description edit on a stored end before the start, without the dates', async () => {
    const { user, onSave } = renderForm({ ...recurring(100), ...storedInvalid })

    expect(screen.getByRole('alert')).toHaveTextContent(t('recurring.endBeforeStart'))
    const description = screen.getByLabelText(t('recurring.description'))
    await user.clear(description)
    await user.type(description, 'Gym')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave).toHaveBeenCalledTimes(1)
    const payload = onSave.mock.calls[0][0]
    expect(payload.description).toBe('Gym')
    expect(payload).not.toHaveProperty('start_date')
    expect(payload).not.toHaveProperty('end_date')
  })

  it('pauses a stored end before the start, without the dates', async () => {
    const { user, onSave } = renderForm({ ...recurring(100), ...storedInvalid })

    await user.click(screen.getByRole('switch', { name: t('recurring.active') }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave).toHaveBeenCalledTimes(1)
    const payload = onSave.mock.calls[0][0]
    expect(payload.is_active).toBe(false)
    expect(payload).not.toHaveProperty('start_date')
    expect(payload).not.toHaveProperty('end_date')
  })

  it('blocks the save when the edit moves the start past the end', async () => {
    const { user, onSave } = renderForm({
      ...recurring(100), start_date: '2026-03-01', end_date: '2026-03-15',
    })

    // The start is the first date field; a new start after the end.
    await user.click(screen.getByRole('button', { name: /March 1(st)?,? 2026|01\/03\/2026|03\/01\/2026|2026-03-01/ }))
    await user.click(screen.getByRole('button', { name: '20' }))
    expect(screen.getByRole('alert')).toHaveTextContent(t('recurring.endBeforeStart'))
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    expect(onSave).not.toHaveBeenCalled()
  })

  it('saves an end on the start day', async () => {
    const { user, onSave } = renderForm({
      ...recurring(100), start_date: '2026-03-15', end_date: '2026-03-15',
    })

    expect(screen.queryByRole('alert')).toBeNull()
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    // Unchanged dates stay out of the edit; the save itself goes through.
    expect(onSave).toHaveBeenCalledTimes(1)
  })
})
