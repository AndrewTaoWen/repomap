# shopkit-react-jest

The [shopkit-react](../shopkit-react) example run with Jest (ts-jest and jest-environment-jsdom) instead of Vitest. repomap's React support under Jest is checked against it.

- `src/` and `expected.json` are the same as in shopkit-react. The tests are too, except that they import from `@jest/globals` and use `jest.fn()`. A test keeps them in step.

Run its tests:

```
npm ci
npx jest
```
