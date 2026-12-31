# shopkit-mocha

The [shopkit-ts](../shopkit-ts) example run with Mocha, with [tsx](https://tsx.is) compiling the TypeScript. repomap's Mocha support is checked against it.

- `src/` and `expected.json` are the same as in shopkit-ts. The tests have the same names, but use `node:assert` instead of `expect` and `it` instead of `test`. A test keeps them in step.
- In `checkout.test.ts`, each test builds its cart with a helper rather than a top-level `beforeEach`. Mocha runs a file's top-level hooks before every test in every file, so the cart would otherwise be set up for all 18 tests.
- `export.ts:toCsv` is never run by a test.

Run its tests (Node 22.15 or later for recording):

```
npm ci
npx mocha
```
