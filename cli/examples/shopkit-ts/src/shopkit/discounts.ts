export const COUPONS: Record<string, number> = { SAVE10: 0.1, HALF: 0.5 };

export function applyCoupon(subtotal: number, code: string | null): number {
  if (code === null) {
    return subtotal;
  }
  if (!(code in COUPONS)) {
    throw new Error(`unknown coupon ${JSON.stringify(code)}`);
  }
  return subtotal * (1 - COUPONS[code]);
}

/** 5% off for 10 or more items. */
export const bulkDiscount = (itemCount: number): number => (itemCount >= 10 ? 0.05 : 0.0);
