# Matrix Axon F-Droid repository

The F-Droid repository for the Android build of [Axon](https://github.com/matrix-axon/matrix-axon), served at `https://fdroid.matrixaxon.org/fdroid/repo`.
The design is [ADR 0146](https://github.com/matrix-axon/matrix-axon/blob/main/docs/adr/0146-self-hosted-f-droid-repository.md).

## How it publishes

matrix-axon's `android-release.yml` attaches a signed APK to each release.
The [Publish](.github/workflows/publish.yml) workflow here looks for new ones every three hours, and runs on a push to `main` or by hand.
It takes the three newest releases from v0.2.4 on that carry the APK, checks each against the distribution key's certificate, runs `fdroid update`, and deploys the result to this repository's Pages site.
No APK is committed.
`published.json` records what the site holds.

A run fails, and the site keeps its last index, if an APK is signed by anything else, is not the version its release says, or is left out of the index.

GitHub disables scheduled workflows after 60 days without repository activity, so the workflow makes an empty commit after 45 quiet days.

## Two keys

| Key              | Signs     | Held in                                       |
| ---------------- | --------- | --------------------------------------------- |
| Distribution key | The APK   | matrix-axon's `release-signing` environment   |
| Index key        | The index | This repository's `index-signing` environment |

Users pin the index key's fingerprint when they add the repository, so losing it means asking each of them to add the repository again.
Keep a copy of the keystore and its password away from the machine that made them.

## Setting up

Done once.

1. **Make the index key**, in a new directory outside any repository (`fdroid` is the `fdroidserver` package):

   ```sh
   mkdir -m 700 ~/axon-fdroid-index-key && cd ~/axon-fdroid-index-key
   fdroid init --repo-keyalias axon-fdroid
   ```

   It writes `keystore.p12`, and a `config.yml` holding the generated password as `keystorepass`.
   Back both up.

2. **Commit the key's fingerprint** as `index-key.sha256`, from your clone of this repository:

   ```sh
   keytool -exportcert -keystore ~/axon-fdroid-index-key/keystore.p12 -alias axon-fdroid -file index-key.cer &&
     sha256sum index-key.cer | cut -d' ' -f1 > index-key.sha256
   rm -f index-key.cer
   ```

   Do not pipe `keytool` straight into `sha256sum`: it prints its errors on standard output, so a mistyped password yields a fingerprint of the error message.

3. **Create the `index-signing` environment** (Settings > Environments), limited to the `main` branch, and give it two secrets.
   The password is read from `config.yml`, so it is neither typed nor shown:

   ```sh
   set_secret() { gh secret set "$1" --repo matrix-axon/fdroid --env index-signing; }
   base64 < ~/axon-fdroid-index-key/keystore.p12 | set_secret INDEX_KEYSTORE
   sed -n 's/^keystorepass: *//p' ~/axon-fdroid-index-key/config.yml | tr -d '\n' | set_secret INDEX_KEYSTORE_PASSWORD
   ```

4. **Turn on Pages** (Settings > Pages) with GitHub Actions as the source and `fdroid.matrixaxon.org` as the custom domain, and enforce HTTPS.

5. **Point the name at GitHub**: a CNAME record from `fdroid.matrixaxon.org` to `matrix-axon.github.io`.
   Verify `matrixaxon.org` in the `matrix-axon` organization's Pages settings, so nobody else can claim a name under it.

## Changing fdroidserver

Edit `requirements.in`, then run the command at the top of `requirements.txt`.

## Tests

```sh
python3 -m unittest discover -s scripts -v
```

A pull request also rehearses the index: the real releases and the locked `fdroidserver`, with a key made for the run and nothing deployed.
