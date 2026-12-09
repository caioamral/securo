import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/**
 * Accent- and case-insensitive normalization for substring matching.
 * Strips diacritics so "orcamento" matches "Orçamento", etc.
 */
export function normalizeText(s: string): string {
  return s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
}

/** Only the first letter up: a month that reads "dezembro de 2026" becomes
 *  "Dezembro de 2026", where CSS `capitalize` would give "Dezembro De 2026". */
export function upperFirst(text: string): string {
  return text.charAt(0).toLocaleUpperCase() + text.slice(1)
}
