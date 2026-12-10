import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { format } from 'date-fns'
import { CalendarIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Popover, PopoverTrigger, PopoverContent } from '@/components/ui/popover'
import { MonthPicker } from '@/components/ui/monthpicker'
import { resolveDateFnsLocale } from '@/lib/date-fns-locale'
import { monthLabel, shiftMonth } from '@/lib/month-utils'

export const MAX_MONTHS = 12

const toDate = (month: string) => new Date(`${month}-01T00:00:00`)

/** Picks the month, or months, the budgets screen shows. */
export function BudgetMonthsSelector({
  months,
  currentMonth,
  singleLabel,
  locale,
  onChange,
}: {
  months: string[]
  currentMonth: string
  singleLabel: string
  locale: string
  onChange: (months: string[]) => void
}) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const [picked, setPicked] = useState(months)

  const apply = (next: string[]) => {
    onChange([...next].sort())
    setOpen(false)
  }
  const toggle = (month: string) =>
    setPicked((previous) =>
      previous.includes(month)
        ? previous.filter((item) => item !== month)
        : previous.length < MAX_MONTHS ? [...previous, month] : previous,
    )
  const nextMonths = (count: number) => Array.from({ length: count }, (_, index) => shiftMonth(currentMonth, index))

  return (
    <Popover open={open} onOpenChange={(value) => { if (value) setPicked(months); setOpen(value) }}>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="inline-flex items-center justify-center gap-2 border border-border rounded-lg px-3 py-1.5 text-sm bg-card text-foreground hover:bg-muted/50 transition-all cursor-pointer min-w-[180px]"
        >
          <CalendarIcon className="size-3.5 text-muted-foreground" />
          {months.length > 1
            ? t('budgets.monthsRange', { from: monthLabel(months[0], locale), to: monthLabel(months[months.length - 1], locale), count: months.length })
            : singleLabel}
        </button>
      </PopoverTrigger>
      <PopoverContent align="center" className="w-auto p-0">
        <div className="w-[252px] space-y-2 px-3 pt-3">
          <p className="text-sm font-medium text-foreground">{t('budgets.selectMonths')}</p>
          <div className="flex flex-wrap gap-1">
            <Button type="button" variant="outline" size="sm" onClick={() => apply([currentMonth])}>{t('budgets.onlyCurrentMonth')}</Button>
            {[3, 6].map((count) => (
              <Button key={count} type="button" variant="outline" size="sm" onClick={() => apply(nextMonths(count))}>{t('budgets.nextMonthsPreset', { count })}</Button>
            ))}
          </div>
        </div>
        <MonthPicker
          locale={resolveDateFnsLocale(locale)}
          selectedMonths={picked.map(toDate)}
          onMonthSelect={(date) => toggle(format(date, 'yyyy-MM'))}
        />
        <div className="px-3 pb-3">
          <Button type="button" size="sm" className="w-full" disabled={picked.length === 0} onClick={() => apply(picked)}>
            {t('budgets.showMonths', { count: picked.length })}
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )
}
