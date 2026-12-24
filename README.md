# TestFlight client

Downloads the latest Telegram iOS beta from TestFlight without an iPhone, decrypts the IPA and dumps its
TL layer. One run handles the newest build and saves it to `data/out/<version>-<build>/`:
`Telegram-<version>-<build>-decrypted.ipa`, `layer<N>.tl` and `layer<N>.diff`.

## Setup

1. **Credential (once, on an Apple silicon Mac with Docker).** Install any iPhone/iPad app from the
   Mac App Store with the Apple ID that is in the beta, open it once, then run:
   ```bash
   scripts/mac-credential.sh "/Applications/Some App.app"
   ```
   This creates `data/credential.bin`.
2. **Login.** It asks for the Apple ID password and the 2FA code. They are not saved.
   ```bash
   docker compose run --rm client python -m tfclient.login
   ```

## Use

```bash
docker compose run --rm client              # get the newest build
python3 -m unittest discover -s tests -t .  # tests
```

A build that is already in `data/out` is not downloaded again. An expired TestFlight session is renewed
from the saved Store cookies; if that fails, log in again. The exit code is not zero on any error.

`data/` holds secrets. It is ignored by git; do not copy it anywhere public.

Uses [apple-auth](https://github.com/apple-auth/apple-auth),
[unfairplay](https://github.com/DrWhax/unfairplay) and
[tldump](https://github.com/madrik1337/tldump), pinned to exact commits in the `Dockerfile`.
`patches/` adds the native Mac Store login to apple-auth.
