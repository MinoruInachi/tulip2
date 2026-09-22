// What CoreAudio itself says each audio device costs: its latency and
// safety offset in frames (the part every app pays), the stream's own,
// and the buffer size currently set on it. PortAudio's per-device and
// per-stream latency numbers are its own arithmetic (see usb_monitor.py),
// so this is the honest half. Build and run:
//
//   clang -fobjc-arc -framework CoreAudio -framework Foundation \
//       tools/coreaudio_latency.m -o build/coreaudio_latency && build/coreaudio_latency
//
// 2026-09-22, this Mac: Tulip 5 Audio in 68 + 68 frames (3.1 ms), the
// same as a Studio 1824c; Studio Display Speakers out 970 + 13 (22.3 ms).
#import <CoreAudio/CoreAudio.h>
#import <Foundation/Foundation.h>
static UInt32 u32(AudioObjectID id, AudioObjectPropertySelector sel, AudioObjectPropertyScope scope) {
    AudioObjectPropertyAddress a = {sel, scope, kAudioObjectPropertyElementMain};
    UInt32 v = 0, sz = sizeof v;
    if (AudioObjectGetPropertyData(id, &a, 0, NULL, &sz, &v) != noErr) return 0xFFFFFFFF;
    return v;
}
int main(void) {
    AudioObjectPropertyAddress a = {kAudioHardwarePropertyDevices, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
    UInt32 sz = 0; AudioObjectGetPropertyDataSize(kAudioObjectSystemObject, &a, 0, NULL, &sz);
    AudioObjectID ids[64]; AudioObjectGetPropertyData(kAudioObjectSystemObject, &a, 0, NULL, &sz, ids);
    for (unsigned i = 0; i < sz / sizeof(AudioObjectID); i++) {
        CFStringRef name = NULL; UInt32 nsz = sizeof name;
        AudioObjectPropertyAddress na = {kAudioObjectPropertyName, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
        AudioObjectGetPropertyData(ids[i], &na, 0, NULL, &nsz, &name);
        Float64 sr = 0; UInt32 ssz = sizeof sr;
        AudioObjectPropertyAddress sa = {kAudioDevicePropertyNominalSampleRate, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
        AudioObjectGetPropertyData(ids[i], &sa, 0, NULL, &ssz, &sr);
        for (int s = 0; s < 2; s++) {
            AudioObjectPropertyScope scope = s ? kAudioObjectPropertyScopeOutput : kAudioObjectPropertyScopeInput;
            AudioObjectPropertyAddress sc = {kAudioDevicePropertyStreams, scope, kAudioObjectPropertyElementMain};
            UInt32 stsz = 0; AudioObjectGetPropertyDataSize(ids[i], &sc, 0, NULL, &stsz);
            if (!stsz) continue;
            UInt32 lat = u32(ids[i], kAudioDevicePropertyLatency, scope);
            UInt32 safe = u32(ids[i], kAudioDevicePropertySafetyOffset, scope);
            UInt32 buf = u32(ids[i], kAudioDevicePropertyBufferFrameSize, scope);
            /* the stream's own latency, first stream in this scope */
            AudioObjectID sts[8]; UInt32 ssz2 = sizeof sts; AudioObjectGetPropertyData(ids[i], &sc, 0, NULL, &ssz2, sts);
            UInt32 slat = u32(sts[0], kAudioStreamPropertyLatency, kAudioObjectPropertyScopeGlobal);
            printf("%-30s %s  sr %5.0f  device latency %4u  safety %4u  stream latency %4u  buffer %4u frames  -> %.1f ms + buffer %.1f ms\n",
                   [(__bridge NSString *)name UTF8String], s ? "out" : "in ", sr, lat, safe, slat, buf,
                   1000.0 * (lat + safe + slat) / sr, 1000.0 * buf / sr);
        }
    }
    return 0;
}
