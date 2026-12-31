import { roundCents } from "./money";

export const RATES: Record<string, number> = { CA: 0.0725, NY: 0.04, OR: 0.0 };

export function taxFor(amount: number, region: string): number {
  return roundCents(amount * (RATES[region] ?? 0.05));
}
