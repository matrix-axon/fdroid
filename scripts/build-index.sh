#!/usr/bin/env bash
# Builds the F-Droid index from the APKs in repo/, checks it, and assembles the
# site. Run from the repository root, after `releases.py fetch`.
#
#   scripts/build-index.sh <record.json> <fingerprint-file>
#
# <record.json> is what `releases.py fetch` wrote. <fingerprint-file> holds the
# SHA-256 of the index key's certificate. Users pin the key by it, so an index
# signed by any other key must not replace the one they have.
#
# Environment: INDEX_KEYSTORE (path), INDEX_KEYSTORE_PASSWORD, ANDROID_HOME.
set -euo pipefail

if [ $# -ne 2 ]; then
	sed -n '2,11p' "$0" >&2
	exit 2
fi
record=$1
fingerprint_file=$2

: "${INDEX_KEYSTORE:?set INDEX_KEYSTORE to the index keystore path (keep it outside the repository)}"
: "${INDEX_KEYSTORE_PASSWORD:?set INDEX_KEYSTORE_PASSWORD}"

want=""
[ -f "$fingerprint_file" ] && want=$(tr -d '[:space:]' <"$fingerprint_file")
if ! [[ $want =~ ^[0-9a-f]{64}$ ]]; then
	echo "::error::$fingerprint_file does not hold the index key's fingerprint (README.md)" >&2
	exit 1
fi

# fdroid warns about a readable config that names the password.
chmod 600 config.yml
fdroid update --use-date-from-apk --pretty

jarsigner -verify repo/entry.jar >/dev/null
got=$(keytool -J-Duser.language=en -printcert -jarfile repo/entry.jar |
	sed -n 's/^.*SHA256: *\([0-9A-F:]*\)$/\1/p' | tr -d ':' | tr 'A-F' 'a-f' | sort -u)
if [ "$got" != "$want" ]; then
	echo "::error::the index is signed by '${got:-nothing readable}', expected $want" >&2
	exit 1
fi

python3 scripts/releases.py check-index --index repo/index-v2.json --record "$record"

# Served under /fdroid/repo, the path clients and fdroid.link expect.
rm -rf _site
mkdir -p _site/fdroid
cp -R repo _site/fdroid/repo
sed "s/@FINGERPRINT@/$want/g" site/index.html >_site/index.html
