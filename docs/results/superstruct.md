# repomap on superstruct (a real TypeScript library)

[superstruct](https://github.com/ianstormtaylor/superstruct) validates data in TypeScript. It has 225 Vitest tests (Vitest 1.6), and 188 of them are built from fixture files.

Tried on 2026-12-31 at superstruct commit e414c8a, with repomap from main plus this PR.

## Results

| Step | Result |
|---|---|
| `repomap record` | 225 tests, 117 functions, 242 call edges in 4 s (the tests alone take 1.9 s) |
| Source graph | 157 functions, 22 that no test runs |
| `impact` on 10 broken functions | **0 failing tests missed** (table below) |
| `refresh` after an edit | 188 tests re-run in 3 s |
| `call` | `print(Symbol('a'))` and `string().is(5)` both run |
| `call --from` | works after this PR's fix (before it, ran nothing) |

## Breaking functions on purpose

For each change: `impact` picked some tests, then the whole suite ran to see which tests really failed.

| Change | Tests picked | Tests failed | Missed |
|---|---|---|---|
| `string` accepts non-strings | 219 | 115 | 0 |
| `isObject` accepts null | 225 | 0 | 0 |
| `max` exclusive off by one | 188 | 1 | 0 |
| `trimmed` stops trimming | 188 | 1 | 0 |
| `print` stops quoting strings | 204 | 0 | 0 |
| `date` accepts invalid dates | 188 | 1 | 0 |
| `integer` accepts decimals | 188 | 1 | 0 |
| `omit` keeps the key | 188 | 7 | 0 |
| `instance` check inverted | 188 | 2 | 0 |
| `mask` keeps unknown keys | 13 | 7 | 0 |

Nothing was missed. But most changes picked 188 tests, where a few would do. See "Too many tests picked" below.

## Fixed in this PR

1. **An empty test pattern.** With 40 or more tests picked, the "Run them" line printed `-t '^()$'`, which runs nothing.
2. **Vitest 1 skipped every test.** Each Vitest version spells a test's full name differently for `-t`:
   - Vitest 5: `Cart > adds`
   - Vitest 2 and 3: `Cart adds`
   - Vitest 1: ` Cart adds` (with a leading space)

   repomap used the Vitest 5 spelling everywhere, so on Vitest 1 `refresh` and `call --from` ran no tests. The pattern now follows the installed version.
3. **Shorter commands.** When every test of a file is picked, the command names just the file.

## Not fixed yet

**Too many tests picked (188 of 225).** superstruct's fixtures call `string()`, `max()` and the like while Vitest loads the test files, before any test runs. Each call creates an inner function on the same line. repomap gives that line to the inner function, so every fixture test seems to run every validator.

It's safe (nothing missed), just slow. The fix: when an inner function is created, credit the outer function, which is the one running. This needs the recorder to note which function ran a line.

**Generator functions aren't calls.** `function*` isn't rewritten (an arrow can't `yield`). So `run`, `toFailures` and the `entries` generators have no rows in the Flow view, and 15 of the 22 "no test runs" functions are generators. Their lines are still recorded, so `impact` is unaffected.
