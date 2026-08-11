#!/bin/sh
# Development-sign build/ios/app-dev/"Tulip 5.app" so a real iPhone or
# iPad will run it. The certificate, provisioning profile and
# entitlements all come from ONE xcodebuild of ios/shell — a minimal
# Xcode project whose only job is automatic signing: with an Apple ID
# signed into Xcode, -allowProvisioningUpdates mints the Apple
# Development certificate, registers the bundle id and downloads the
# team profile, none of which this script could do by hand. The shell
# is rebuilt only when its products are missing; delete
# build/ios/shell-build to force a refresh (profiles last a year).
set -e
TULIP5=$(cd "$(dirname "$0")/.." && pwd)
IOSB=$TULIP5/build/ios
APP="$IOSB/app-dev/Tulip 5.app"
SHELLB=$IOSB/shell-build
TEAM_ID=${TEAM_ID:-Y6CQ3JU8G4}

if [ ! -f "$SHELLB/Debug-iphoneos/Shell.app/embedded.mobileprovision" ]; then
    xcodebuild -project "$TULIP5/ios/shell/Shell.xcodeproj" -target Shell \
        -sdk iphoneos -configuration Debug \
        -allowProvisioningUpdates -allowProvisioningDeviceRegistration \
        SYMROOT="$SHELLB" OBJROOT="$SHELLB/obj" \
        DEVELOPMENT_TEAM="$TEAM_ID" CODE_SIGN_STYLE=Automatic \
        build > /dev/null
fi

IDENT=$(security find-identity -v -p codesigning \
        | awk -F'"' '/Apple Development/{print $2; exit}')
if [ -z "$IDENT" ]; then
    echo "no Apple Development certificate — sign into Xcode (Settings >" >&2
    echo "Accounts) and rerun; xcodebuild will create one" >&2
    exit 1
fi

XCENT=$(find "$SHELLB" -name Shell.app.xcent | head -1)
cp "$SHELLB/Debug-iphoneos/Shell.app/embedded.mobileprovision" "$APP/"
codesign --force --sign "$IDENT" --entitlements "$XCENT" \
    --generate-entitlement-der "$APP"
echo "signed: $APP ($IDENT)"
