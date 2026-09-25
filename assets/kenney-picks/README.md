# kenney-picks — the build-time art, vendored small

The ~900 Kenney sprites (CC0, 1.4 MB) that tulip2's own generators bake
at build time: the card deck (gen_cards), the pipes set (gen_pipes),
the app/taskbar/editor icons. Copied out of the full library —
shorepine/kenney, which the asset service serves — so that `make` works
on any checkout with no network and no 300 MB clone: CI builds the
boards and the .app from exactly this.

The full library never lives in a build checkout any more (it used to
be vendored inside surfer, culled to 39,713 sprites); a Tulip reaches
it through atlas and friend. To add a pick, copy the file from a
shorepine/kenney checkout keeping its path, and name it in the
generator that bakes it.
