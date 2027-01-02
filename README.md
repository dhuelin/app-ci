# app-ci

Shared CI and policies for dhuelin's apps.

- **[POLICIES.md](POLICIES.md)**: how every app is built, reviewed, released
  and run. Each app's `CLAUDE.md` points here.
- **[LESSONS.md](LESSONS.md)**: what already went wrong in one app (store
  rejections, servers, sign-in), so the next one avoids it.
- **Reusable workflows** in `.github/workflows/`. Apps call them from thin
  workflow files that keep their own triggers, path filters and concurrency.
- New apps start from [dhuelin/app-template](https://github.com/dhuelin/app-template),
  which already calls these.

This repository is public on purpose: a public app repository can only call
reusable workflows from a public repository. It holds no secrets; apps pass
their own with `secrets: inherit`.

## Workflows

| Workflow | What it does | Runner |
|---|---|---|
| `branch-name.yml` | `feature/` or `bugfix/` into dev, only dev into main | Linux |
| `ios-ci.yml` | Fast checks, XcodeGen, one build, its tests on a simulator. Skips draft PRs | macOS 27, Xcode 27 |
| `ios-testflight.yml` | Archive, cloud-sign, upload to TestFlight (dev = internal only) | macOS 27, Xcode 27 |
| `ios-nightly.yml` | Starts the TestFlight workflow on dev only if the app changed | Linux |
| `android-ci.yml` | Fast checks, Gradle assemble + unit tests | Linux |
| `android-release.yml` | Signed .aab, GitHub release asset, Play upload on tags | Linux |
| `translations.yml` | Every translation complete, placeholders and plurals intact, languages declared to the OS (`tools/check-translations.py`, the app's `l10n.json`) | Linux |
| `migrations.yml` | Database migrations (Flyway or Cloudflare D1): one number each, new ones above the base's, none on the base changed (`tools/check-migrations.py`) | Linux |

iOS builds run on GitHub's `xcode-27` image by default (`runs-on` input to
override). Built with the iOS 27 SDK an app must use the UIScene life cycle
and have a launch screen (`UILaunchScreen` or a storyboard in Info.plist),
or it does not launch. A SwiftUI `App` already uses scenes; a UIKit or
Capacitor app needs a `SceneDelegate` and `UIApplicationSceneManifest`.

Each file starts with a comment that shows a complete caller. Every build
workflow takes:

- `node-version`: set up Node with an npm cache first (web or Capacitor apps).
- `prepare`: shell run from the repository root after checkout, e.g. fetch a
  private submodule, `npm ci`, build web assets, `npx cap sync`.
- `checks`: shell run before the slow part (version, translations,
  accessibility scripts).
- `env-secret-1` to `env-secret-4`: names of secrets set as environment
  variables in `prepare` and `checks`. Only those secrets reach the scripts.

`ios-ci` starts the simulator once the build is done and gives up on one that
does not come up in seven minutes (it then tries another). Tests that run longer
than `test-timeout-minutes` (15) are stopped. After a failure the complete
`xcodebuild` output is in the run's `xcodebuild-output` artifact; artifacts are
not masked, so do not print secrets in a build. While GitHub's `xcode-27` image
is overloaded by its simulators (actions/runner-images#15553), an app without
iOS 27 code can pass `runs-on: macos-26`.

`ios-ci` also takes `action: build` for a scheme without tests, and
`ios-testflight` takes `team-id` and `version-command` (for apps whose version
lives in `package.json`), and `workspace` instead of `project` for CocoaPods
apps such as Expo (run `expo prebuild` and `pod install` in `prepare`).
`xcode-version` (e.g. `'26'`) pins the Xcode major version instead of the newest
stable one. `node-cache-dependency-path` points the npm cache at a lock file that is not
at the root (e.g. `mobile/package-lock.json`). `build-number-command` replaces
the run number for an app that already uploaded higher build numbers.

## Running workflows on the Mac

`tools/ci-local` reads an app's workflow files and runs the same pipeline on
the Mac: pull request checks any time, deploys and releases after a
confirmation. See [docs/ci-local.md](docs/ci-local.md).

## Versions

Apps call `@v1`. `v1` is a branch (it can move forward without tag
rewrites): a change that keeps every existing caller working is merged into
`main`, tried on one app, then `v1` is fast-forwarded to it
(`git push origin main:v1`). A change that would break a caller goes on a new
`v2` branch, and apps move over one at a time.

To try a change before moving `v1`, point one app's caller at the branch:
`uses: dhuelin/app-ci/.github/workflows/ios-ci.yml@feature/my-change`.

## Secrets an app sets

Repository secrets (Settings → Secrets and variables → Actions):

| Secret | Used by | Notes |
|---|---|---|
| `ASC_KEY_ID`, `ASC_ISSUER_ID`, `ASC_KEY_P8` | ios-testflight | App Store Connect Team key; one key serves every app of the team |
| `IOS_DEV_CERT_P12`, `IOS_DEV_CERT_PASSWORD` | ios-testflight | See below; same certificate for every app |

On the `android-release` environment:

| Secret / variable | Notes |
|---|---|
| `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD` | Upload key, one per app |
| `PLAY_SERVICE_ACCOUNT_JSON` | Optional. Without it the bundle is only an artifact |
| `PLAY_TRACK` (variable) | Default `internal` |
| `PLAY_RELEASE_STATUS` (variable) | `draft` until the app's first Play review, then unset |

### iOS signing certificate

The archive needs an Apple Development identity. Without a stored one, Xcode
creates a new certificate on every run; they pile up until Apple refuses new
ones, and each revoke e-mails the account holder. So:

1. In Xcode → Settings → Accounts → Manage Certificates, create an Apple
   Development certificate.
2. In Keychain Access → My Certificates, export **the certificate row** (not
   the key row) as a .p12 with a password.
3. `base64 -i cert.p12 | pbcopy` and save it as `IOS_DEV_CERT_P12`; the
   password as `IOS_DEV_CERT_PASSWORD`.

It lasts a year. The workflow warns 30 days before it expires.
