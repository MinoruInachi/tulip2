#!/bin/sh
# Upload the device build to TestFlight, from the command line, whole.
#
#   make ios-testflight
#
# What has to be true first: `make ios` has built build/ios/app-dev,
# an Apple ID with the team is signed into Xcode, and the app record
# exists in App Store Connect (the bundle id dropdown is fed by the
# explicit App ID ios/shell registers — see Shell.entitlements).
#
# The pieces, each of which App Store validation REQUIRES:
#  - an icon: iOS takes it from a compiled asset catalog (Assets.car +
#    CFBundleIconName), never from loose PNGs. tools/gen_icon.py --ios
#    draws the tulip full-bleed and opaque; actool compiles it.
#  - a UNIQUE CFBundleVersion per upload: stamped with the minute.
#  - distribution signing: xcodebuild -exportArchive with automatic
#    signing mints the Apple Distribution certificate and App Store
#    profile, re-signs, and (destination: upload) sends it to App Store
#    Connect — all from the signed-in Xcode session. A hand-rolled
#    .xcarchive wrapper is enough for it to work on.
set -e
TULIP5=$(cd "$(dirname "$0")/.." && pwd)
IOSB=$TULIP5/build/ios
APP="$IOSB/app-dev/Tulip 5.app"
TF=$IOSB/testflight
TEAM_ID=${TEAM_ID:-Y6CQ3JU8G4}
BUILD_NUM=$(date +%Y%m%d%H%M)

test -d "$APP" || { echo "no device app — run make ios first" >&2; exit 1; }
rm -rf "$TF"
mkdir -p "$TF"

# ---- the icon: draw, catalog, compile, wire into the plist ----------
# EVERY size, explicitly, downscaled from the 1024 master. The modern
# single-size catalog entry compiled without complaint and produced an
# Assets.car the App Store validator then rejected for having no
# 152x152 iPad icon in it — asked-for sizes are the only sizes that
# provably exist.
python3 "$TULIP5/tools/gen_icon.py" --ios "$TF/icon1024.png"
ICONSET="$TF/Assets.xcassets/AppIcon.appiconset"
mkdir -p "$ICONSET"
cp "$TF/icon1024.png" "$ICONSET/"
IMAGES='{"filename": "icon1024.png", "idiom": "ios-marketing", "scale": "1x", "size": "1024x1024"}'
for spec in \
    "iphone 20 2" "iphone 20 3" "iphone 29 2" "iphone 29 3" \
    "iphone 40 2" "iphone 40 3" "iphone 60 2" "iphone 60 3" \
    "ipad 20 1" "ipad 20 2" "ipad 29 1" "ipad 29 2" \
    "ipad 40 1" "ipad 40 2" "ipad 76 1" "ipad 76 2" "ipad 83.5 2"; do
    set -- $spec
    idiom=$1; pt=$2; scale=$3
    px=$(echo "$pt $scale" | awk '{printf "%d", $1 * $2}')
    f="icon-$pt-$scale.png"
    sips -z "$px" "$px" "$TF/icon1024.png" --out "$ICONSET/$f" > /dev/null
    IMAGES="$IMAGES,
    {\"filename\": \"$f\", \"idiom\": \"$idiom\", \"scale\": \"${scale}x\", \"size\": \"${pt}x${pt}\"}"
done
cat > "$ICONSET/Contents.json" <<EOF
{
  "images": [
    $IMAGES
  ],
  "info": {"author": "xcode", "version": 1}
}
EOF
cat > "$TF/Assets.xcassets/Contents.json" <<'EOF'
{"info": {"author": "xcode", "version": 1}}
EOF
# actool wants its output directory to already exist, and reports
# errors as a PLIST on stdout with exit status 0 — so make the dir and
# then ask for the one file that proves it worked.
mkdir -p "$TF/car"
xcrun actool "$TF/Assets.xcassets" --compile "$TF/car" \
    --platform iphoneos --minimum-deployment-target 17.0 \
    --app-icon AppIcon --output-partial-info-plist "$TF/icon.plist" \
    > "$TF/actool.log" 2>&1
test -f "$TF/car/Assets.car" || { cat "$TF/actool.log" >&2; exit 1; }
cp "$TF/car/Assets.car" "$APP/"
# actool's partial plist carries the CFBundleIcons dictionaries the App
# Store validator actually reads — CFBundleIconName alone is not enough
# (the "no 120x120 icon" failure with every size sitting in the car).
python3 - "$TF/icon.plist" "$APP/Info.plist" <<'EOF'
import plistlib, sys
part = plistlib.load(open(sys.argv[1], 'rb'))
plist = plistlib.load(open(sys.argv[2], 'rb'))
plist.update(part)
plistlib.dump(plist, open(sys.argv[2], 'wb'))
EOF
plutil -replace CFBundleIconName -string AppIcon "$APP/Info.plist"
plutil -replace CFBundleVersion -string "$BUILD_NUM" "$APP/Info.plist"

# The platform stamps Xcode puts in every plist and makeapp.sh's hand
# one lacks. Without them IDEDistribution decides this is a MAC archive
# and fails wanting a "3rd Party Mac Developer Installer" identity —
# the exporter reads the platform off the APP, not the archive.
SDKV=$(xcrun --sdk iphoneos --show-sdk-version)
SDKB=$(xcrun --sdk iphoneos --show-sdk-build-version)
XCB=$(xcodebuild -version | awk '/Build version/{print $3}')
# DTXcode is the version with the dots squeezed out: 26.1.1 -> 2611
XCV=$(xcodebuild -version | awk '/^Xcode/{split($2,v,"."); printf "%d%d%d", v[1], v[2], v[3]}')
plutil -replace CFBundleSupportedPlatforms -json '["iPhoneOS"]' "$APP/Info.plist"
plutil -replace DTPlatformName -string iphoneos "$APP/Info.plist"
plutil -replace DTPlatformVersion -string "$SDKV" "$APP/Info.plist"
plutil -replace DTSDKName -string "iphoneos$SDKV" "$APP/Info.plist"
# ...and the TOOLCHAIN stamps. App Store Connect reads these to decide
# what built the app; a plist without them was refused as "a beta
# version of Xcode" with a release Xcode doing the building.
plutil -replace DTXcode -string "$XCV" "$APP/Info.plist"
plutil -replace DTXcodeBuild -string "$XCB" "$APP/Info.plist"
plutil -replace DTPlatformBuild -string "$SDKB" "$APP/Info.plist"
plutil -replace DTSDKBuild -string "$SDKB" "$APP/Info.plist"
plutil -replace DTCompiler -string com.apple.compilers.llvm.clang.1_0 "$APP/Info.plist"
plutil -replace BuildMachineOSBuild -string "$(sw_vers -buildVersion)" "$APP/Info.plist"
# a 64-bit binary must SAY so, apparently
plutil -replace UIRequiredDeviceCapabilities -json '["arm64"]' "$APP/Info.plist"

# the archive wrapper: an .xcarchive is a folder with a manifest
ARCH="$TF/Tulip5.xcarchive"
mkdir -p "$ARCH/Products/Applications"
cp -R "$APP" "$ARCH/Products/Applications/"
cat > "$ARCH/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>ArchiveVersion</key> <integer>2</integer>
  <key>Name</key> <string>Tulip 5</string>
  <key>SchemeName</key> <string>Tulip 5</string>
  <key>CreationDate</key> <date>$(date -u +%Y-%m-%dT%H:%M:%SZ)</date>
  <key>ApplicationProperties</key>
  <dict>
    <key>ApplicationPath</key> <string>Applications/Tulip 5.app</string>
    <key>CFBundleIdentifier</key> <string>computer.tulip.tulip5</string>
    <key>CFBundleShortVersionString</key> <string>0.1</string>
    <key>CFBundleVersion</key> <string>$BUILD_NUM</string>
    <key>SigningIdentity</key> <string>Apple Development</string>
    <key>Team</key> <string>$TEAM_ID</string>
  </dict>
</dict>
</plist>
EOF

cat > "$TF/export.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>method</key> <string>app-store-connect</string>
  <key>teamID</key> <string>$TEAM_ID</string>
  <key>signingStyle</key> <string>automatic</string>
  <key>destination</key> <string>upload</string>
  <key>uploadSymbols</key> <false/>
</dict>
</plist>
EOF

# On a laptop the signed-in Xcode session carries provisioning and the
# upload. On CI there is no session: an App Store Connect API KEY
# stands in — ASC_KEY_PATH (the .p8 file), ASC_KEY_ID, ASC_ISSUER_ID —
# and xcodebuild's cloud signing mints the Apple Distribution
# certificate against it. The key needs the App Manager role or better.
if [ -n "${ASC_KEY_PATH:-}" ]; then
    set -- -authenticationKeyPath "$ASC_KEY_PATH" \
           -authenticationKeyID "$ASC_KEY_ID" \
           -authenticationKeyIssuerID "$ASC_ISSUER_ID"
else
    set --
fi
xcodebuild -exportArchive -archivePath "$ARCH" \
    -exportOptionsPlist "$TF/export.plist" \
    -exportPath "$TF/out" -allowProvisioningUpdates "$@"
echo "uploaded build $BUILD_NUM — App Store Connect processes it for a"
echo "few minutes, then it appears under the app's TestFlight tab"
