# shopkit-ts

The [shopkit](../shopkit) example rewritten in TypeScript, with the same 18 tests under Vitest. repomap's TypeScript support is checked against it (see [docs/typescript-design.md](../../../docs/typescript-design.md)).

- `expected.json`: which named functions each test runs, written by hand from reading the code. A recording of this example should match it.
- `export.ts:toCsv` is never run by a test, like `export.py:to_csv` in the Python version.

Run its tests:

```
npm ci
npx vitest run
```
