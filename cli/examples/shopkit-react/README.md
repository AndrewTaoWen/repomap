# shopkit-react

A small React cart page with 8 tests under Vitest, React Testing Library and jsdom. repomap's React support is checked against it (see [docs/typescript-design.md](../../../docs/typescript-design.md), section React).

- `src/shop-ui/CartPage.tsx`: the page. It has state, a memo hook, an effect that saves the cart, and a `useCallback` handler.
- `DiscountForm.tsx`: a text box and a button, with state of its own.
- `LineItem.tsx`: one row, wrapped in `memo`, so it can skip re-renders.
- `expected.json`: which named functions each test runs, written by hand from reading the code. A recording of this example should match it.

Run its tests:

```
npm ci
npx vitest run
```
