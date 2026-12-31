# repomap on bulletproof-react (a real React app)

[bulletproof-react](https://github.com/alan2207/bulletproof-react) is a widely used example of how to structure a React app. Its `apps/react-vite` app has 21 tests in 12 files:
- React 18, Vitest 2, Testing Library, jsdom
- a mock API (MSW)
- tests kept next to the code, in `src/**/__tests__/`

Tried on 2026-12-31 at bulletproof-react commit 9506629, with repomap from main plus this PR.

## Results

| Step | Result |
|---|---|
| `repomap record` | 21 tests, 188 functions, 461 call edges in 9 s (the tests alone take 7.8 s) |
| What the 21 flows show | 829 component renders (with props, state and why), 13 effects, 33 clicks and typing steps |
| `impact` on 10 broken functions | **0 failing tests missed**, picking 1 to 10 of 21 tests |
| `call` | `POLICIES["comment:delete"](...)` returns `false` |
| Render with props | `<Spinner size="sm" />` returns its HTML |

Before this PR, `record` found **0 tests**, and `impact` found no changes at all.

## Breaking functions on purpose

For each change: `impact` picked some tests, then the whole suite ran to see which tests really failed.

| Change | Tests picked | Tests failed | Missed |
|---|---|---|---|
| `useDisclosure` toggle does nothing | 10 | 2 | 0 |
| `dismissNotification` keeps the notification | 1 | 1 | 0 |
| `Head` title format changed | 5 | 1 | 0 |
| register link drops `redirectTo` | 3 | 0 | 0 |
| admins can't delete comments | 1 | 1 | 0 |
| confirmation dialog doesn't close | 3 | 0 | 0 |
| API client returns the whole response | 10 | 5 | 0 |
| comments aren't refetched after posting | 1 | 1 | 0 |
| discussion query key changed | 4 | 0 | 0 |
| login form never calls `onSuccess` | 1 | 1 | 0 |

## Fixed in this PR

1. **The app's own setup file ran first.** `src/testing/setup-tests.ts` imports app code, so that code loaded before repomap's recorder was in place. Code loaded that way called each function with no arguments, and every test file failed to load (`curr is not iterable` in `src/config/env.ts`). Now repomap's setup file goes first, and code loaded without a recorder still gets its arguments.
2. **Test files inside `src` were rewritten as app code.** This recorded the tests' own callbacks. Showing their values also read Chai's `expect(...)` object, which throws on names it doesn't know. Now test files (`*.test.*`, `*.spec.*`, `__tests__/`) are left alone, and reading a value that throws can't break a test.
3. **Vite 5 couldn't load repomap's setup file.** It refused a `file://` import, so the setup file now imports repomap by its plain path.
4. **`impact` saw no changes in a project inside a repository subfolder.** git named files from the top of the repository (`apps/react-vite/src/...`), but the memory names them from the project (`src/...`). Diffs now use paths from where repomap runs.

## Not fixed yet

- The app's test helpers (`src/testing/`) count as app code, because they live in `src`. They show up in the Flow view and in `impact`'s callers. That's accurate but noisy. An option to leave a folder out could fix it.
- `npm install` needed `--legacy-peer-deps`, and the official npm registry in place of the project's `yarn.lock` mirror. That's about this setup, not repomap.
