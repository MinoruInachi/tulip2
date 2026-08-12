#!/bin/sh
# Assemble "Tulip 5.app" from the build-tulip-ios-* binary and the same
# Python tree `make run` puts on MICROPYPATH. An iOS bundle is FLAT —
# binary and resources side by side — which is main_ios.c's assumption.
# The Python tree lives under py/ and NOT tulip/: SDL chdirs into the
# bundle, the unix port puts the cwd on sys.path, and a directory named
# tulip beside the binary is what `import tulip` then silently imports
# — an empty module, rc 0, black screen. It happened.
set -e
FLAVOR=${1:-sim}
TULIP5=$(cd "$(dirname "$0")/.." && pwd)
APP="$TULIP5/build/ios/app-$FLAVOR/Tulip 5.app"
BIN=$TULIP5/micropython/ports/unix/build-tulip-ios-$FLAVOR/micropython

rm -rf "$APP"
mkdir -p "$APP/py"
cp "$BIN" "$APP/Tulip5"

mkdir -p "$APP/py/amy"
cp -R "$TULIP5/amy/amy" "$APP/py/amy/amy"
rm -rf "$APP/py/amy/amy/__pycache__"
cp -R "$TULIP5/python"  "$APP/py/python"
cp -R "$TULIP5/apps"    "$APP/py/apps"
mkdir -p "$APP/py/gen"
cp "$TULIP5"/build/gen/*.py "$APP/py/gen/"
mkdir -p "$APP/py/surferbind"
cp "$TULIP5"/surfer/bindings/surfer/*.py "$APP/py/surferbind/"
cp -R "$TULIP5/surfer/bindings/surfer/examples" "$APP/py/examples"

# UILaunchScreen (empty dict) keeps a storyboard-less app out of the
# 480x320 compatibility mode. UIViewControllerBasedStatusBarAppearance
# false is what makes UIStatusBarHidden actually work. File sharing on,
# so the user's Tulip directory shows in the Files app — the machine's
# drawer should not be a secret.
cat > "$APP/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key> <string>en</string>
  <key>CFBundleExecutable</key>        <string>Tulip5</string>
  <key>CFBundleIdentifier</key>        <string>computer.tulip.tulip5</string>
  <key>CFBundleInfoDictionaryVersion</key> <string>6.0</string>
  <key>CFBundleName</key>              <string>Tulip 5</string>
  <key>CFBundleDisplayName</key>       <string>Tulip 5</string>
  <key>CFBundlePackageType</key>       <string>APPL</string>
  <key>CFBundleShortVersionString</key> <string>0.1</string>
  <key>CFBundleVersion</key>           <string>1</string>
  <key>MinimumOSVersion</key>          <string>17.0</string>
  <key>LSRequiresIPhoneOS</key>        <true/>
  <key>UIDeviceFamily</key>            <array><integer>1</integer><integer>2</integer></array>
  <key>UILaunchScreen</key>            <dict/>
  <key>UIStatusBarHidden</key>         <true/>
  <key>UIViewControllerBasedStatusBarAppearance</key> <false/>
  <key>UIRequiresFullScreen</key>      <true/>
  <key>UIFileSharingEnabled</key>      <true/>
  <key>LSSupportsOpeningDocumentsInPlace</key> <true/>
  <!-- The sentence iOS puts in the permission dialog. It is REQUIRED
       before anything opens a capture device: without it the process is
       killed outright rather than refused, which reads as a crash.
       tulip.py asks on first boot; c_amy.audio_in(True) is the ask. -->
  <key>NSMicrophoneUsageDescription</key>
  <string>Tulip uses the microphone for audio effect processing — filtering, delaying and granulating live sound through its synth.</string>
  <!-- Apple's upload scanner (ITMS-90683) finds CoreBluetooth in the
       binary — SDL2's hidapi joystick driver links it for BLE game
       controllers — and wants a purpose string even though nothing
       asks for Bluetooth unless a controller is paired. -->
  <key>NSBluetoothAlwaysUsageDescription</key>
  <string>Tulip uses Bluetooth to connect wireless game controllers and Bluetooth MIDI instruments.</string>
  <!-- Play AND record, so the mic does not force the whole machine into
       a recording-only session; mixWithOthers keeps other apps' audio
       alive alongside Tulip's. -->
  <key>UIBackgroundModes</key>         <array><string>audio</string></array>
  <key>ITSAppUsesNonExemptEncryption</key> <false/>
  <key>UISupportedInterfaceOrientations</key>
  <array>
    <string>UIInterfaceOrientationLandscapeLeft</string>
    <string>UIInterfaceOrientationLandscapeRight</string>
    <string>UIInterfaceOrientationPortrait</string>
  </array>
</dict>
</plist>
PLIST

codesign --force --sign - "$APP/Tulip5"
codesign --force --sign - "$APP"
echo "OK: $APP"
