/** One of a category's two amounts: what the accounts pay, or what goes on a card. */
export function AmountInput({
  label,
  prefix,
  masked,
  invalid,
  changed,
  errorId,
  disabled,
  onFocus,
  onBlur,
  onChange,
}: {
  label: string
  prefix: string
  masked: string
  invalid: boolean
  changed: boolean
  errorId?: string
  disabled: boolean
  onFocus: () => void
  onBlur: () => void
  onChange: (value: string) => void
}) {
  return (
    <div className={`flex min-w-0 items-center gap-1 rounded-lg border bg-card px-2.5 focus-within:ring-2 focus-within:ring-primary ${invalid ? 'border-destructive' : changed ? 'border-primary/60' : 'border-border'}`}>
      <span className="shrink-0 text-[11px] text-muted-foreground">{prefix}</span>
      <input
        type="text"
        inputMode="decimal"
        aria-label={label}
        aria-invalid={invalid}
        aria-describedby={errorId}
        placeholder="0"
        value={masked}
        disabled={disabled}
        onFocus={onFocus}
        onBlur={onBlur}
        onChange={(event) => onChange(event.target.value)}
        className="h-8 w-full min-w-0 bg-transparent text-end text-sm font-semibold tabular-nums text-foreground outline-none placeholder:text-muted-foreground/50 disabled:opacity-60"
      />
    </div>
  )
}
