# Lessons

What already cost one app time, so that it does not cost the next one. Read
the part that fits before a store submission, a new service or a server
change. Rules are in [POLICIES.md](POLICIES.md); this file says what to
expect.

Add a line when something went wrong for a reason the other apps can meet
too: what to do, then why, in one or two sentences. This repository is
public: no app's open weaknesses, account details or unreleased plans.

## App Store

- **Name no other platform** in the texts, screenshots or release notes: no
  "Google Play", no "Android" (guideline 2.3.10). The same goes for Apple
  names in Google Play texts.
- **After a "no" in the consent dialog, never show Apple's tracking prompt**
  (5.1.1(iv)).
- **The App Privacy answers and the review notes describe the build as the
  reviewer sees it.** A build that declares tracking but shows no prompt, or
  notes that promise a banner which is switched off, get questions back.
- **First submission of an app with a login:** put a demo account with
  content into App Review Information, and attach a screen recording from a
  real iPhone (launch, sign up, main feature, report and block if people see
  each other's content, delete account). Without them Apple asks (2.1).
- **Deleting an account must also revoke Sign in with Apple** (5.1.1(v)). The
  server needs a Sign in with Apple key and the authorization code from the
  sign-in, so build it with the sign-in: accounts made before have no token
  to revoke.
- **An approved version is closed.** Raise the version on `dev` the same day,
  or every later upload is refused, and a nightly that finds nothing new
  still looks green.
- **A new App Store language** needs its own privacy policy address.
- **Never submit a development build.** If an app's test builds use test ads
  or a test server, its docs say how to recognise them.

## Google Play

- **Personal accounts need 12 testers, opted in for 14 days in a row, for
  each app** before production
  ([Google](https://support.google.com/googleplay/android-developer/answer/14151465)).
  Start with 15 to 20, ask the same people for every app that needs them, and
  keep their feedback in a log: the form for production asks for it.
- **The first bundle is uploaded by hand;** the API cannot create an app.
- **Google sign-in** fails in builds from Play until the SHA-1 of the Play
  *app signing* key is on the Android OAuth client. A browser-based sign-in
  (Expo) also needs "custom URI scheme" switched on there. Until the
  consent screen is published, only listed test users can sign in.
- **"Save as draft" on a store listing sends nothing for review.**
- **Points or coins that are bet** can mean an adult rating, even without
  money. Check the questionnaire before building it.

## Servers and data

- **Migrations run before the new code**, so they must work with the version
  that is still live: only add; drop, rename or tighten one release later.
  Never edit one that has run.
- **Take the next migration number right before merging.** Two pull requests
  with the same number are both green and break `dev` together.
- **An address that a released app calls stays up**, also after a move to a new
  domain. Installed versions keep calling it.
- **Uptime checks run from `huelin-ops`, not from GitHub Actions.** Cloudflare
  can answer GitHub's machines with 403 while the server is fine.
- **Before a Worker gets a domain in another zone**, the deploy token needs
  "Workers Routes: Edit" on that zone, or the deploy fails.
- **Browser tests block the production server.** A test once wrote into a live
  table.
- **A backup counts once it lies outside the server and a restore has been
  tried.**
- **Email goes through Resend.** The free plan covers
  [3 domains, 100 mails a day and 3,000 a month](https://resend.com/pricing)
  for the whole account, so apps that share it share the limit: give each
  app a ceiling of its own.

## Privacy and analytics

- **Publish the new privacy text before the release that needs it**, then the
  store forms, then the feature.
- **Firebase shows few European players**, because it counts only after
  consent. Do not read its totals as the number of users; for that, count
  without identifiers on the app's own server.

## Working with the owner

- **Steps in a console** come as one numbered list with links, and one zip
  with every file they need.
- **Collect them across apps.** A key, a token or a tester group that several
  apps need is one session for the owner, not one for each app.
