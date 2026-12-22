# shopkit-node

The [shopkit-ts](../shopkit-ts) example run with Node's own test runner (`node:test`), with [tsx](https://tsx.is) compiling the TypeScript. repomap's node:test support is checked against it.

- `src/` and `expected.json` are the same as in shopkit-ts. The tests have the same names, but use `node:assert` instead of `expect`. A test keeps them in step.
- `export.ts:toCsv` is never run by a test.

Run its tests (Node 22.15 or later):

```
npm ci
npm test
```
