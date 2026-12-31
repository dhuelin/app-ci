# ci-local: GitHub workflows on the Mac

`tools/ci-local` reads the workflow files in `.github/workflows/` and runs them
on this computer. There is no second description of the pipeline to maintain.
The interpreting is done by [act](https://github.com/nektos/act); jobs run
directly on the Mac, without Docker. `ci-local` adds what act leaves open: a
clean copy to test, encrypted secrets, a confirmation before anything goes
live, and an honest result.

## Set up once

```sh
brew install act gnu-sed
ln -s ~/dev/app-ci/tools/ci-local /opt/homebrew/bin/ci-local   # your app-ci folder
```

It also needs Xcode's command line tools and `gh`, signed in.

## Use

Run it inside the app's repository.

```sh
ci-local list                            # the workflows and what they need
ci-local check                           # the pull request checks, current commit
ci-local check --pr 32 --report          # a pull request; result on its commit
ci-local check --workflow build.yml --job test
ci-local live deploy.yml --ref main      # a real deploy; asks first
ci-local live release.yml --ref v1.2.0
```

- `check` tests a separate copy, never the working folder. With `--pr` it
  merges the pull request into its base first, as GitHub does.
- `live` takes the branch or tag from GitHub, never unpushed work, and starts
  only after typing the repository, workflow and ref.
- The result is `passed` only if every job that should run did run and passed.
  `INCOMPLETE` means a job was skipped because it needs another machine.
- `--report` adds a check called `local/<workflow>` to the commit.
- Ctrl-C lets the clean-up steps run first. Only one run at a time.
- Logs, built files and downloads are in `~/.ci-local`.

## Secrets

GitHub never gives a stored secret back, so each one has to be entered once on
the Mac, per repository:

```sh
ci-local secret set CLOUDFLARE_API_TOKEN
ci-local secret set ASC_KEY_P8 --file ~/Downloads/AuthKey_XXXX.p8
pbpaste | ci-local secret set IOS_DEV_CERT_P12     # long values: pipe or --file
ci-local secret list
```

They are encrypted under `~/.ci-local/secrets`; the key is in the macOS
keychain. As on GitHub, a workflow gets only the secrets it names, and the
values are masked in the log. Variables (`vars`) are read from GitHub.
`check` runs without the stored secrets unless you add `--secrets`: a workflow
that publishes a preview from a pull request would otherwise publish it. Pull
requests from other repositories are always refused.

## What differs from GitHub

- **Linux jobs run on macOS.** Tools can behave differently; a check that must
  be exact about Linux belongs on GitHub.
- **Android builds need the Android SDK** on the Mac: Android Studio's usual
  folder or `ANDROID_HOME`.
- **Xcode can wait for you.** If a build stands still while it downloads Swift
  packages, macOS may be asking for access to the keychain in a window.
- **No service containers** (a database next to the job), and a job with its own
  `container:` needs Docker. `ci-local` says so when a workflow uses them.
- **Approvals of GitHub environments are not asked.**
- **Path, branch and `types` filters are not applied.** `check` runs every workflow that
  has a `pull_request` trigger; choose with `--workflow`.
- **Nothing starts by itself**: no schedules, no run on push.
- **GitHub's own sign-in (`id-token`) does not exist here.** A workflow that
  uses it, such as a keyless upload to Google Play, is refused.
- **Run numbers.** A workflow that uses `github.run_number` as a build number
  needs `--run-number`, higher than any number already used in the store.
  GitHub does not know about it, so its next runs may be too low.
- **`GITHUB_TOKEN` is your own `gh` sign-in**, so it can do more than the
  token GitHub gives a job; `permissions:` is not applied.
- **Concurrency groups are not applied.** Do not run a deploy here while GitHub
  runs one.
- GitHub shows no workflow run, so alerts based on runs stay silent.
