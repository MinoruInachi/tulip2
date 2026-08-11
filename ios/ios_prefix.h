/* Force-included into every unix-port TU for the iOS build.
   iOS marks system() __IOS_PROHIBITED, and ports/unix/modos.c calls it
   unconditionally — a hard error at the call site. Pull stdlib in first
   so the real (poisoned) declaration exists behind its include guard,
   then rename the CALL: a function-like macro only expands where the
   name is followed by '(', which is exactly the call in modos.c and
   nothing else. mp_ios_system lives in main_ios.c and answers ENOTSUP. */
#include <stdlib.h>
int mp_ios_system(const char *cmd);
#define system(cmd) mp_ios_system(cmd)
