// Make (or remove) a CoreAudio AGGREGATE of two devices, so one stream
// records both on one clock: the way to compare a sound arriving on an
// audio interface with the same moment arriving over a second USB
// device, sample-aligned, with no guess about when two streams started.
//
//   clang -fobjc-arc -framework CoreAudio -framework Foundation \
//       tools/coreaudio_aggregate.m -o build/coreaudio_aggregate
//   build/coreaudio_aggregate create "Studio 1824c" "Tulip 2 Audio"
//   build/coreaudio_aggregate destroy
//
// The first device is the clock master; the second gets drift
// compensation. The aggregate's input channels are the first device's
// followed by the second's, in each device's own order. It is not
// private, so any process (sounddevice) sees it as "tulip2 bench agg"
// until `destroy`. Both devices should be at the same sample rate.
#import <CoreAudio/CoreAudio.h>
#import <Foundation/Foundation.h>

#define AGG_UID  @"com.tulip2.bench.agg"
#define AGG_NAME @"tulip2 bench agg"

static NSString *uid_for(NSString *part) {
    AudioObjectPropertyAddress a = {kAudioHardwarePropertyDevices, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
    UInt32 sz = 0; AudioObjectGetPropertyDataSize(kAudioObjectSystemObject, &a, 0, NULL, &sz);
    AudioObjectID ids[64]; AudioObjectGetPropertyData(kAudioObjectSystemObject, &a, 0, NULL, &sz, ids);
    for (unsigned i = 0; i < sz / sizeof(AudioObjectID); i++) {
        CFStringRef name = NULL; UInt32 nsz = sizeof name;
        AudioObjectPropertyAddress na = {kAudioObjectPropertyName, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
        AudioObjectGetPropertyData(ids[i], &na, 0, NULL, &nsz, &name);
        if (name && [(__bridge NSString *)name containsString:part]) {
            CFStringRef uid = NULL; UInt32 usz = sizeof uid;
            AudioObjectPropertyAddress ua = {kAudioDevicePropertyDeviceUID, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
            AudioObjectGetPropertyData(ids[i], &ua, 0, NULL, &usz, &uid);
            return (__bridge_transfer NSString *)uid;
        }
    }
    return nil;
}

int main(int argc, char **argv) {
    if (argc == 4 && !strcmp(argv[1], "create")) {
        NSString *a = uid_for(@(argv[2])), *b = uid_for(@(argv[3]));
        if (!a || !b) { fprintf(stderr, "device not found: %s / %s\n", a ? "" : argv[2], b ? "" : argv[3]); return 2; }
        NSDictionary *desc = @{
            @"name": AGG_NAME, @"uid": AGG_UID, @"master": a,
            @"private": @NO, @"stacked": @NO,
            @"subdevices": @[ @{@"uid": a}, @{@"uid": b, @"drift": @YES} ],
        };
        AudioObjectID agg = 0;
        OSStatus st = AudioHardwareCreateAggregateDevice((__bridge CFDictionaryRef)desc, &agg);
        if (st != noErr) { fprintf(stderr, "create failed: %d\n", (int)st); return 1; }
        printf("created %s (id %u): %s + %s\n", [AGG_NAME UTF8String], agg, argv[2], argv[3]);
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "destroy")) {
        CFStringRef uid = (__bridge CFStringRef)AGG_UID; AudioObjectID dev = 0; UInt32 dsz = sizeof dev;
        AudioValueTranslation tr = {&uid, sizeof uid, &dev, sizeof dev}; UInt32 tsz = sizeof tr;
        AudioObjectPropertyAddress ta = {kAudioHardwarePropertyDeviceForUID, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
        if (AudioObjectGetPropertyData(kAudioObjectSystemObject, &ta, 0, NULL, &tsz, &tr) != noErr || dev == 0) { (void)dsz; printf("no aggregate to destroy\n"); return 0; }
        OSStatus st = AudioHardwareDestroyAggregateDevice(dev);
        printf("destroy %s: %s\n", [AGG_NAME UTF8String], st == noErr ? "ok" : "failed");
        return st == noErr ? 0 : 1;
    }
    fprintf(stderr, "usage: create <main device name> <second device name> | destroy\n");
    return 2;
}
