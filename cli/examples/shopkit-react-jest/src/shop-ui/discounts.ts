/** Discount codes: 'SAVE10' takes 10% off, 'SAVE25' 25%. Anything else is not a code. */
export interface Discount {
  code: string;
  percent: number;
}

export function parseCode(text: string): Discount | null {
  const match = /^SAVE(\d{1,2})$/.exec(text.trim().toUpperCase());
  if (!match) return null;
  const percent = Number(match[1]);
  return percent === 10 || percent === 25 ? { code: match[0], percent } : null;
}
