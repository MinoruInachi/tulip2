/* amy's macos_midi.m creates a CGEventSource it never uses — vestigial
   on the mac and nonexistent on iOS. Shimmed rather than edited: amy is
   a pinned submodule and changes go upstream by PR, not from here. */
typedef void *CGEventSourceRef;
enum { kCGEventSourceStatePrivate = -1 };
static inline CGEventSourceRef CGEventSourceCreate(int s) { (void)s; return 0; }
