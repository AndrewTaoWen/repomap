# Releasing repomap

One tag publishes everything. The workflow is [`.github/workflows/release.yml`](../.github/workflows/release.yml).

| Piece | Where | Name |
|---|---|---|
| pip package | PyPI | `repomap-tests` (commands `repomap`, `repomap-mcp`; import `repomap`) |
| VS Code extension | VS Code Marketplace, Open VSX | `repomap-tools.repomap` |
| Claude Code plugin | this repo's plugin marketplace | `/plugin install repomap@repomap` (nothing to publish) |

PyPI calls the package `repomap-tests` because it refuses new names that match an existing one once dashes, dots and
underscores are dropped, and `repo-map` already exists.

## One-time setup (needs the owner's accounts)

### PyPI: trusted publishing, no token

1. Sign in at [pypi.org](https://pypi.org) (create an account and turn on two-factor if needed).
2. Go to **Your account → Publishing** ([pypi.org/manage/account/publishing](https://pypi.org/manage/account/publishing/))
   and, under **Add a new pending publisher → GitHub**, fill in:
   - PyPI Project Name: `repomap-tests`
   - Owner: `AndrewTaoWen`
   - Repository name: `repomap`
   - Workflow name: `release.yml`
   - Environment name: `pypi`
3. **Add.** The first tagged release creates the project and claims the name.

### VS Code Marketplace

1. Create the publisher at [marketplace.visualstudio.com/manage/createpublisher](https://marketplace.visualstudio.com/manage/createpublisher),
   signed in with a Microsoft account. ID: `repomap-tools` (it must match `publisher` in `vscode-extension/package.json`).
   Name: the display name you want on the Marketplace.
2. On the publisher's page, open **Trusted Publishing → Create** and fill in:
   - Policy name: `Release workflow`
   - Repository owner: `AndrewTaoWen`
   - Repository: `repomap`
   - Workflow: `release.yml`
   - Environment: leave empty
3. If the first tagged release can't publish this way (the Marketplace may want the extension to exist first), either
   upload the `.vsix` from that run's GitHub release by hand (publisher page → **New extension → Visual Studio Code**),
   or add a `VSCE_PAT` repository secret: an Azure DevOps personal access token with the **Marketplace → Manage** scope
   and **All accessible organizations**. The workflow uses `VSCE_PAT` when it exists and trusted publishing otherwise,
   so delete the secret once a trusted publish has worked.

### Open VSX (Cursor, VSCodium): optional

1. Sign in at [open-vsx.org](https://open-vsx.org) with GitHub, link an Eclipse account and sign the publisher agreement
   (your profile page walks through both).
2. Create an access token on the **Access Tokens** tab, then create the namespace once:
   `npx ovsx create-namespace repomap-tools -p <token>`.
3. Add the token as a repository secret named `OVSX_PAT` (repo **Settings → Secrets and variables → Actions**).
   Without it the workflow skips Open VSX and says so.

## Each release

1. Set the same version in `cli/src/repomap/__init__.py`, `vscode-extension/package.json` and
   `claude-plugin/.claude-plugin/plugin.json` (a test fails if they differ), and merge.
2. Tag main and push the tag:
   ```
   git checkout main && git pull
   git tag v0.1.3
   git push origin v0.1.3
   ```
3. The workflow checks that the tag matches the version, runs the release-file and extension tests, builds the wheel,
   sdist and `.vsix`, publishes them, and attaches all three to a GitHub release.

To check a release without publishing anything, run the workflow by hand (**Actions → release → Run workflow**): it
builds and tests, and the built files are on the run's page.
