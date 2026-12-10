# App policies

How every app project (Watch Guru, Schüssele, Coinflip Dynasty, and new ones)
is built, reviewed, released and run. Each app repo's `CLAUDE.md` points
here. An app may add rules of its own in its `CLAUDE.md`; where it differs
from this file, the app wins for that app only.

Change a policy here, in a pull request, so every app gets it at once.

## 1. Issue first

- Every feature or fix starts as a short GitHub issue: what it does for the
  user, and any API or data change. The issue is the documentation, so write
  it for someone reading it a year later.
- Every pull request closes at least one issue (`Closes #N` in the body).
  `Closes` only fires on merge into the default branch: if that is not `dev`,
  close the issue by hand with a comment linking the PR.

## 2. Branches

- Two long-lived branches: `dev` (default, integration) and `main` (what
  ships).
- Work branches are named `feature/<topic>` or `bugfix/<topic>` and merge
  into `dev` (squash). No other names; the `branch-name` check enforces it.
- `dev` merges into `main` only through a release pull request, with a merge
  commit. There is no hotfix shortcut: an urgent fix goes through `dev` too.
- Releases are tags `vX.Y.Z` on `main`. `VERSION` at the root is the one
  place a release bumps; CI holds every platform's copy to it.
- Branches are deleted on merge (repository setting).

## 3. Pull requests

- Open every pull request as a **draft**. Expensive builds (iOS, macOS
  runners) skip drafts. Mark it ready once review fixes are in; that starts
  the full build.
- Every pull request gets a dedicated reviewer agent that checks code, UI and
  UX against the current state of the art, not just against "it works".
  When the reviewer accepts everything and CI is green, Claude may merge the
  pull request itself.
- A pull request that changes the iOS app says how to preview it on the
  Mac: `tools/preview-ios.sh <PR number>` (Android: `tools/preview-android.sh`).
- Keep pull requests to one issue's worth of change.

## 4. CI: lean and quiet

- Workflows come from `dhuelin/app-ci` (reusable, pinned to `@v1`). Apps keep
  only thin callers with their own triggers and path filters.
- Path-filter every build to what it really uses. A change to a script that
  a build does not run builds nothing.
- iOS compiles once per run (`xcodebuild test`, no separate build).
- No TestFlight build per merge: a nightly job builds `dev` only if the app
  changed, plus a manual "Run workflow" to build now. Tags build releases.
- A release pull request into `main` is never cancelled by a newer push, so
  it always shows a finished build.
- No failure-mail spam: a workflow whose secrets are not set yet skips with a
  notice instead of failing. A failed nightly is not retried every night.
- iOS signing uses one stored Apple Development certificate
  (`IOS_DEV_CERT_P12`), never a new certificate per run.
- Pin third-party actions to a commit SHA; workflows default to read-only
  permissions; signing material lives on GitHub environments.
- Repositories stay public while macOS minutes matter (free on public
  repos). Before making one private, audit its history for secrets.

## 5. Releases and stores

- `main` + tag ships: Android to Play's internal track, iOS to TestFlight.
- Submitting for store review is always a manual step the owner confirms.
- After each App Store release, bump `VERSION` on `dev`, or TestFlight
  refuses uploads (the version's train is closed).
- When a feature changes what data the app collects or how users interact
  (accounts, social features, ads, analytics), update Play Data safety and
  content rating and App Store privacy and age rating before it ships.

## 6. Product and design

- One word per state, the same in every platform and language: the
  terminology table in `docs/DESIGN.md` is the source. Code enums may differ;
  user-facing words may not.
- Every list designs all four states: empty, loading, error, populated.
- Background syncs and imports never undo a user's explicit action (never
  un-mark something the user marked). Only the user downgrades their data.

## 7. Operations

- Every backend has uptime monitoring that alerts the owner (a down backend
  once went unnoticed for six days).
- Hosting accounts have a payment method on file: free trials stop machines.
- Public pages (privacy, guidelines, support) live on `<app>.huelin.dev`,
  served by a Cloudflare Worker and monitored by `dhuelin/huelin-ops`.
- Write down every manual step (console settings, secrets, keys) in the
  app's `docs/DEPLOYMENT.md` the moment it is done.
