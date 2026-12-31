# shopkit-jest

The [shopkit-ts](../shopkit-ts) example run with Jest (and ts-jest) instead of Vitest. repomap's Jest support is checked against it.

- `src/` and `expected.json` are the same as in shopkit-ts. The tests are too, except that they import from `@jest/globals`. A test keeps them in step.
- `export.ts:toCsv` is never run by a test.

Run its tests:

```
npm ci
npx jest
```
