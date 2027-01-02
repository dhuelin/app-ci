# App policies

How every app project (Watch Guru, Schüssele, Coinflip Dynasty, Pitwall Guru, and new ones)
is built, reviewed, released, translated and run. Each app repo's `CLAUDE.md` points
here. An app may add rules of its own in its `CLAUDE.md`; where it differs
from this file, the app wins for that app only.

Change a policy here, in a pull request, so every app gets it at once.
[LESSONS.md](LESSONS.md) collects what already went wrong in one app and can
happen in the next.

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
- A repository without `dev` (some websites and Workers, app-ci) takes work
  branches straight into `main`. Its `CLAUDE.md` or README says so.

## 3. Pull requests

- Open every pull request as a **draft**. Expensive builds (iOS, macOS
  runners) skip drafts. Mark it ready once review fixes are in; that starts
  the full build.
- Every pull request gets a dedicated reviewer agent that checks code, UI and
  UX against the current state of the art, not just against "it works".
  When the reviewer accepts everything and CI is green, Claude may merge the
  pull request into `dev` itself. **A merge into `main` waits for the
  owner's go**, also where it does not deploy by itself.
- In a public repository, issues, pull requests, commits and docs never
  describe a weakness that is still open. Say "details kept privately".
- A pull request that changes the iOS app says how to preview it on the
  Mac: `tools/preview-ios.sh <PR number>` (Android: `tools/preview-android.sh`).
- Keep pull requests to one issue's worth of change.

## 4. CI: lean and quiet

- Workflows come from `dhuelin/app-ci` (reusable, pinned to `@v1`). Apps keep
  only thin callers with their own triggers and path filters.
- Path-filter every build to what it really uses. A change to a script that
  a build does not run builds nothing.
- iOS compiles once per run (`build-for-testing`, then the tests of that build).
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
- Before a submission, read the store part of [LESSONS.md](LESSONS.md).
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

## 7. Translations

Every app is translation-ready from its first screen, even while it ships one
language: adding a language is then one pull request of translations, not a
refactor. English is the source language unless the app's `CLAUDE.md` says
otherwise. An existing app gets there step by step: add `l10n.json` with
`"languages": []` and the CI check now, move a screen's copy into the
catalogue whenever a pull request touches that screen, and ship the first
translation once every screen is moved.

**Where copy lives.** No user-facing text in code; every string is a key in
the platform's standard catalogue, one format per platform:

| Platform | Catalogue | Plurals |
|---|---|---|
| iOS (SwiftUI, UIKit) | String Catalog `Localizable.xcstrings` (existing `.strings` files are fine until a PR touches them anyway) | Catalog plural variations |
| Android | `res/values/strings.xml`, `values-<lang>/strings.xml` | `<plurals>` |
| Web, Capacitor, React Native | One JSON file per language, `locales/<lang>.json`, ICU messages, read by FormatJS (`intl-messageformat`, or `react-intl` in React) or, in a plain-JS app, a small `t()` that uses `Intl.PluralRules` | ICU `{count, plural, ...}` (i18next `_one`/`_other` keys where i18next is already used) |
| Backend (push, email) | The same JSON or the platform's resource bundles, chosen by the user's app language | As above |

**Writing translatable copy.**
- Whole sentences with placeholders, never concatenated fragments:
  `"%1$@ watched %2$@"`, not `name + " watched " + title`. Use positional or
  named placeholders so a language can reorder them.
- Counts always go through the platform's plural rules, never `n == 1 ?`.
  Give every plural category the language has (French, Spanish, Portuguese
  and Italian have `many`; Polish and Russian `few` and `many`); `other`,
  `few` and `many` keep the number, only `zero`, `one` and `two` may drop it.
- Give translators context: a comment on any key whose meaning is not obvious
  from the text (button vs title, what a placeholder holds, length limit).
- Dates, times, numbers, currencies, lists and units come from the locale APIs
  (`Date.FormatStyle`, `DateFormat`, `Intl.*`), never a hardcoded format or
  locale such as `'en-GB'`.
- Layouts survive 40 % longer text and right-to-left: leading/trailing, not
  left/right; no fixed-width text boxes.

**One glossary.** The terminology table in `docs/DESIGN.md` has a column per
shipped language; translations use exactly those words (one word per state, in
every language). `docs/LOCALISATION.md` holds the per-language style choices
(formal or informal address, typography such as French non-breaking spaces)
and which languages a native speaker has reviewed.

**Same pull request, every language.** A pull request that adds or changes
copy updates every shipped language in the same pull request (Claude
translates with the glossary; no stale or missing keys reach `dev`). A
translation tool (Crowdin, Weblate) is only worth it once people other than
the owner translate.

**The OS knows the languages.** Apps follow the system language and appear in
the system's per-app language setting:
- Android: `res/xml/locales_config.xml` lists every language
  (`android:localeConfig`); debug builds enable pseudo-locales.
  Gradle may generate the file instead (`generateLocaleConfig`).
- iOS: an `.lproj` per language. Apps whose copy is not in `.lproj` files
  (Capacitor, React Native) list `CFBundleLocalizations` in `Info.plist`
  (Expo: `ios.infoPlist` in `app.json`); otherwise iOS treats the app as
  English-only (store page, per-app language setting, system prompts). Permission prompts and the
  display name go in `InfoPlist.xcstrings` (or one `InfoPlist.strings` per
  language).
- A web layer (Capacitor) takes the language the native app reports and may
  offer an in-app override. The backend answers requests in the app's
  language (`Accept-Language`) and stores that language with the user or
  push token, because pushes and emails are sent outside any request.

**CI checks it.** Each app has an `l10n.json` and calls the reusable
`translations.yml` (Linux, seconds): every key translated and non-empty, no
keys left over, nothing marked "needs review", placeholders intact, every
CLDR plural category present, every language declared to Android and iOS.
No user-facing literal bypasses the catalogue: Android Lint `HardcodedText`
and `SetTextI18n` as errors, ESLint `formatjs/no-literal-string-in-jsx` (or
`i18next/no-literal-string`) for web and React Native, and the reviewer agent
for SwiftUI and Compose literals.

**Testing.** Before a pull request that changes layouts is ready, look at it in
the longest shipped language and an Android pseudo-locale (`en-XA` long text,
`ar-XB` right-to-left) or the Xcode double-length pseudolanguage.

**Adding a language** (one pull request): every catalogue, `InfoPlist` strings,
`locales_config.xml` / `CFBundleLocalizations`, `l10n.json`, a glossary column,
backend content languages if any, and the store listing (title, subtitle,
description, keywords, release notes) for that language. Localized
screenshots are welcome but optional; the source language's screenshots may
stand in. Ship a language only when all of it is translated; a
half-translated app is worse than English.

## 8. Operations

- Every backend has uptime monitoring that alerts the owner (a down backend
  once went unnoticed for six days).
- Hosting accounts have a payment method on file: free trials stop machines.
- Public pages (privacy, guidelines, support) live on moonwiselabs.com
  (`moonwiselabs.com/<app>` or `<app>.moonwiselabs.com`) or the app's own
  domain, never new on huelin.dev, and are monitored by `dhuelin/huelin-ops`.
  Old huelin.dev addresses keep working or redirect: released apps and store
  pages use them.
- Write down every manual step (console settings, secrets, keys) in the
  app's `docs/DEPLOYMENT.md` the moment it is done.
