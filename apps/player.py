"""player — play sound files, one or a list of them.

    run("player")            # or the launcher's Music folder

On the left are your files: folders, and the MP3, WAV and AIFF in them.
Tap a folder to go in and a file to choose it, then `Play` plays it now
and `Add to playlist` puts it at the end of the list on the right. Tap
something in the playlist to play from there; each goes on to the next.
`-` takes one off. The list, the folder and the volume are kept.

It plays on while you are in another app, the next track included, and
stops when you quit it. Space is play and pause, left and right the
previous and the next. The sound is audiofile.py's, which is one file at a
time for the whole machine: `play()` at the prompt takes over from this.

The two lists are a fixed set of rows that are written again as they
scroll, so a folder of a thousand songs is no more nodes than one of ten.
"""
import sys

import surfer

import audiofile
import c_bus
import fs
import synth
import ui
import vumeter

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen

C_BG = surfer.rgb(24, 22, 28)
C_PLATE = surfer.rgb(38, 36, 46)
C_ROW = (surfer.rgb(38, 36, 46), surfer.rgb(44, 42, 53))
C_SEL = surfer.rgb(58, 92, 128)
C_NOW = surfer.rgb(46, 104, 84)
C_BTN = surfer.rgb(66, 64, 80)
C_INK = surfer.rgb(232, 228, 236)
C_DIM = surfer.rgb(150, 146, 160)
C_HEAD = surfer.rgb(255, 196, 96)
C_WARN = surfer.rgb(255, 140, 80)

PAD = F(10)
TOP_H = F(164)            # the transport's plate
ROW_H = F(40)             # 6 mm on the panel
BTN_H = F(44)
BAR_W = 24
MINUS_W = F(48)
KINDS = (".mp3", ".wav", ".wave", ".aif", ".aiff", ".aifc")


def clock(s):
    s = int(s)
    return "%d:%02d" % (s // 60, s % 60)


def base(path):
    return path.rsplit("/", 1)[-1]


class Rows:
    """A list that scrolls, a row at a time."""

    def __init__(self, app, x, y, w, n, tapped, minus=None):
        self.app, self.x, self.y, self.w, self.n = app, x, y, w, n
        self.tapped, self.minus = tapped, minus
        self.items = []                 # (text, is a folder or None)
        self.top = 0
        self.marks = {}                 # item -> its colour, if not plain
        self.rows = []
        self.drag = None
        folder, page = ui.file_icons()
        inner = w - BAR_W - F(4)
        for i in range(n):
            g = surfer.group(x, y + i * ROW_H)
            g.set_clip(inner, ROW_H - 2)
            bg = surfer.rect(0, 0, inner, ROW_H - 2, C_ROW[0])
            g.add(bg)
            pics = []
            tx = F(10)
            if minus is None and folder is not None:
                for img in (page, folder):
                    s = surfer.sprite(img, F(8), (ROW_H - 2 - img.h) // 2)
                    g.add(s)
                    pics.append(s)
                tx = F(16) + folder.w
            box = surfer.group(tx, 0)
            box.set_clip(inner - tx - (MINUS_W + F(4) if minus else F(6)), ROW_H - 2)
            lab = surfer.label("", 0, 0, C_INK, ui.FONT_MID)
            lab.y_pos = (ROW_H - 2 - lab.h) // 2
            box.add(lab)
            g.add(box)
            g.on_touch = self._touched(i)
            if minus is not None:
                m = surfer.group(inner - MINUS_W, 0)
                m.set_clip(MINUS_W, ROW_H - 2)
                m.add(surfer.rect(F(3), F(3), MINUS_W - F(6), ROW_H - F(8), C_BTN))
                m.add(surfer.rect(MINUS_W // 2 - F(8), ROW_H // 2 - F(3), F(16), F(3), C_INK))
                m.on_touch = self._minused(i)
                g.add(m)
            app.ui.add(g)
            self.rows.append((g, bg, lab, pics))
        self.bar = surfer.scrollbar(x + w - BAR_W, y, n * ROW_H - 2)
        self.bar.callback = lambda pos: self.scroll(int(pos + 0.5))
        app.ui.add(self.bar)

    def set(self, items, top=0):
        self.items = items
        self.scroll(top, True)

    def scroll(self, top, always=False):
        top = max(0, min(top, len(self.items) - self.n))
        if top != self.top or always:
            self.top = top
            self.draw()

    def draw(self):
        for i, (g, bg, lab, pics) in enumerate(self.rows):
            k = self.top + i
            g.hidden = k >= len(self.items)
            if k >= len(self.items):
                continue
            text, folder = self.items[k]
            lab.set_text(text)
            bg.set_color(self.marks.get(k, C_ROW[k & 1]))
            for j, s in enumerate(pics):
                s.hidden = bool(folder) != bool(j)
        self.bar.set_range(max(1, len(self.items)), self.n, self.top)

    def _touched(self, i):
        def touch(phase, x, y):
            if phase == surfer.TOUCH_DOWN:
                self.drag = (y, self.top, False)
            elif self.drag is None:
                return
            else:
                y0, top, moved = self.drag
                moved = moved or abs(y - y0) > 6
                self.drag = (y0, top, moved)
                if moved:
                    self.scroll(top + int((y0 - y) / ROW_H))
                if phase == surfer.TOUCH_UP:
                    self.drag = None
                    k = top + i
                    if not moved and k < len(self.items):
                        self.tapped(k)
        return touch

    def _minused(self, i):
        def touch(phase, x, y):
            if phase == surfer.TOUCH_DOWN and self.top + i < len(self.items):
                self.minus(self.top + i)
        return touch

    def wheel(self, x, y, dy):
        if (self.x <= x < self.x + self.w
                and self.y <= y < self.y + self.n * ROW_H and dy):
            self.scroll(self.top + (1 if dy < 0 else -1))


class Player(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, C_BG))
        self.track = None               # audiofile's, while it is ours
        self.path = None                # what is playing, or was
        self.at = -1                    # where that is in the playlist, or -1
        self.gone = None                # ...or was, if it has been taken off
        self.list = []                  # the playlist: paths
        self.chosen = None              # a file in the list on the left
        self.here = fs.root()
        self.seeking = None             # (where to, frames to wait)
        self.said = {}
        self.shown = None

        # ---- the top
        self.ui.add(surfer.rect(PAD, PAD, W - 2 * PAD, TOP_H, C_PLATE))
        self.ui.add(surfer.rect(PAD, PAD, W - 2 * PAD, F(4), C_HEAD))
        x0, x1 = PAD + F(12), W - PAD - F(12)
        self.time = surfer.label("00:00 / 00:00", 0, PAD + F(18), C_DIM, ui.FONT_MID)
        tw = self.time.w
        self.time.x_pos = x1 - tw
        self.ui.add(self.time)
        box = surfer.group(x0, PAD + F(10))
        box.set_clip(x1 - tw - F(16) - x0, F(40))
        self.title = surfer.label("", 0, 0, C_INK, ui.FONT_BIG)
        box.add(self.title)
        self.ui.add(box)

        y = PAD + F(56)
        x = x0
        self.pics = {}
        for what, fn in (("prev", self.prev), ("play", self.toggle),
                         ("stop", self.stop), ("next", self.next)):
            self._button(x, y, F(62), F(50), what, fn)
            x += F(68)
        vol = F(190)
        self.ui.add(surfer.label("volume", x1 - vol, y - F(2), C_DIM, ui.FONT_SMALL))
        self.vol_out = surfer.label("100%", x1 - F(34), y - F(2), C_INK, ui.FONT_SMALL)
        self.ui.add(self.vol_out)
        self.vol = surfer.slider(x1 - vol, y + F(14), vol, F(36))
        self.vol.callback = self.set_volume
        self.ui.add(self.vol)
        x += F(14)
        self.vu = vumeter.Meter(self.ui, x, y + F(1), x1 - vol - F(20) - x, C_PLATE, C_DIM)
        self.pos = surfer.slider(x0, PAD + TOP_H - F(46), x1 - x0, F(36))
        self.pos.callback = self._seek
        self.ui.add(self.pos)

        # ---- the lists
        top = PAD + TOP_H + PAD
        lw = (W - 3 * PAD) // 2
        rx = PAD * 2 + lw
        self.where = surfer.label("", PAD, top, C_HEAD, ui.FONT_MID)
        self.ui.add(self.where)
        self.count = surfer.label("", rx, top, C_HEAD, ui.FONT_MID)
        self.ui.add(self.count)
        ly = top + F(28)
        n = (H - PAD - BTN_H - F(8) - ly) // ROW_H
        self.files = Rows(self, PAD, ly, lw, n, self.choose)
        self.plays = Rows(self, rx, ly, lw, (H - PAD - ly) // ROW_H,
                          self.play_at, self.remove)
        by = H - PAD - BTN_H
        b = surfer.button(PAD, by, lw // 2 - F(4), BTN_H, "Add to playlist")
        b.callback = lambda _on: self.add()
        self.ui.add(b)
        b = surfer.button(PAD + lw // 2 + F(4), by, lw - lw // 2 - F(4), BTN_H, "Play")
        b.callback = lambda _on: self.play_chosen()
        self.ui.add(b)

        saved = self.ui.load_data({})
        self.list = [p for p in saved.get("list", ()) if isinstance(p, str)]
        v = saved.get("volume", 1.0)
        self.vol.value = v
        self.volume = v
        self._say(self.vol_out, "%d%%" % round(v * 100))
        if not self.go(saved.get("folder", self.here)):
            self.go(fs.root())
        self._playlist()
        self._title("")

    def _button(self, x, y, w, h, what, fn):
        """A transport button, its sign drawn: surfer's have only words."""
        g = surfer.group(x, y)
        g.set_clip(w, h)
        cx, cy = w // 2, h // 2
        for sign in (("play", "pause") if what == "play" else (what,)):
            img = surfer.image_new(w, h, 0)
            self.ui.own(img)
            img.fill(C_BTN)
            if sign == "play":
                img.poly([(cx - F(9), cy - F(12)), (cx + F(12), cy), (cx - F(9), cy + F(12))], C_INK)
            elif sign == "pause":
                img.fill(C_INK, cx - F(10), cy - F(11), F(7), F(22))
                img.fill(C_INK, cx + F(3), cy - F(11), F(7), F(22))
            elif sign == "stop":
                img.fill(C_INK, cx - F(10), cy - F(10), F(20), F(20))
            else:
                d = 1 if sign == "next" else -1
                img.poly([(cx - F(9) * d, cy - F(11)), (cx + F(7) * d, cy),
                          (cx - F(9) * d, cy + F(11))], C_INK)
                img.fill(C_INK, cx + F(7) if d > 0 else cx - F(11), cy - F(11), F(4), F(22))
            s = surfer.sprite(img, 0, 0)
            s.hidden = sign == "pause"
            g.add(s)
            self.pics[sign] = s

        def touch(phase, _x, _y):
            if phase == surfer.TOUCH_DOWN:
                fn()
        g.on_touch = touch
        self.ui.add(g)

    def _say(self, label, text):
        if self.said.get(id(label)) != text:
            self.said[id(label)] = text
            label.set_text(text)

    def _title(self, text):
        self.shown = text
        self._say(self.title, text or "nothing playing")

    # ---- the files

    def go(self, folder):
        """Show a folder. -> whether it could be read."""
        import os
        try:
            names = ui.listdir(folder or "/")
        except OSError:
            return False
        root = folder.rstrip("/") + "/"
        dirs, files = [], []
        for n in names:
            if ui.hidden_name(n):
                continue
            if n.lower().endswith(KINDS):
                files.append(n)
                continue
            try:
                if os.stat(root + n)[0] & 0x4000:
                    dirs.append(n)
            except (OSError, UnicodeError):
                pass
        low = lambda n: n.lower()                           # noqa: E731
        dirs.sort(key=low)
        files.sort(key=low)
        # On a desktop the music is often outside Tulip's own folder.
        home = fs.root()
        floor = "/" if sys.platform in ("darwin", "linux") else home
        if root != floor:
            dirs.insert(0, "..")
        self.here = root
        self.dirs = len(dirs)
        self.names = dirs + files
        self.chosen = None
        self.files.marks = {}
        self.files.set([(n, i < self.dirs) for i, n in enumerate(self.names)])
        text = root
        if home != "/" and root.startswith(home):
            text = "~/" + root[len(home):]
        self._say(self.where, text if len(text) < 48 else "..." + text[-45:])
        return True

    def choose(self, k):
        name = self.names[k]
        if k >= self.dirs:
            self.chosen = self.here + name
            self.files.marks = {k: C_SEL}
            self.files.draw()
        elif name == "..":
            was = base(self.here[:-1])
            if self.go(self.here[:-1].rsplit("/", 1)[0] + "/") and was in self.names:
                self.files.scroll(self.names.index(was) - 2)
        else:
            self.go(self.here + name)

    def add(self):
        if self.chosen is None:
            self._title("choose a file first")
            return
        self.list.append(self.chosen)
        self._playlist()
        self.plays.scroll(len(self.list))
        self.save()

    def play_chosen(self):
        if self.chosen is None:
            self._title("choose a file first")
            return
        self.at = -1
        self.start(self.chosen)
        self._playlist()

    # ---- the playlist

    def _playlist(self):
        n = len(self.list)
        self._say(self.count, "playlist" if not n else
                  "playlist: %d track%s" % (n, "" if n == 1 else "s"))
        self.plays.marks = {self.at: C_NOW} if self.at >= 0 else {}
        self.plays.set([(base(p), None) for p in self.list], self.plays.top)

    def play_at(self, k):
        """That one, or the first after it that will play."""
        while 0 <= k < len(self.list):
            self.at = k
            if self.start(self.list[k]):
                break
            k += 1
        else:
            self.at = -1
        self._playlist()
        if self.at >= 0 and not (self.plays.top <= self.at
                                 < self.plays.top + self.plays.n):
            self.plays.scroll(self.at - 1)

    def remove(self, k):
        """What is playing plays on, and then so does what followed it."""
        del self.list[k]
        if self.gone is not None and k < self.gone:
            self.gone -= 1
        if k < self.at:
            self.at -= 1
        elif k == self.at:
            self.at = -1
            self.gone = k
        self._playlist()
        self.save()

    # ---- the transport

    def ours(self):
        """Our track, unless it is over or something else took its place."""
        if self.track is not None and not self.track.live:
            self.track = None
        return self.track

    def start(self, path):
        """-> whether it plays."""
        self.gone = None
        # It is this app's sound whoever is asking: the end of the last
        # track asks from the host's loop, with some other app on screen.
        prev = synth.owner(self.ui.name)
        try:
            self.track = audiofile.play(path, volume=self.volume, done=self._over)
        except (OSError, ValueError) as e:
            self.failed = "%s: %s" % (base(path), "cannot be read"
                                      if isinstance(e, OSError) else e)
            self._title(self.failed)
            return False
        finally:
            synth.owner(prev)
        self.path = path
        self.seeking = None
        self._title(base(path))
        return True

    def _over(self):
        self.track = None
        if self.at >= 0:
            self.play_at(self.at + 1)
        elif self.gone is not None:     # it was taken off as it played
            self.play_at(self.gone)

    def toggle(self):
        t = self.ours()
        if t is not None:
            if t.playing:
                t.pause()
            else:
                t.resume()
        elif self.at >= 0:
            self.play_at(self.at)
        elif self.list:
            self.play_at(0)
        else:
            self.play_chosen()

    def stop(self):
        t = self.ours()
        if t is not None:
            t.stop()
            self.track = None

    def next(self):
        if self.at < 0 and self.gone is not None:
            self.play_at(self.gone)
        elif self.at + 1 < len(self.list):
            self.play_at(self.at + 1)

    def prev(self):
        """The start of this one, or the one before if it has just begun."""
        t = self.ours()
        if t is not None and (t.position > 3 or self.at <= 0):
            t.seek(0)
        elif self.at > 0:
            self.play_at(self.at - 1)

    def set_volume(self, v):
        self.volume = v
        self._say(self.vol_out, "%d%%" % round(v * 100))
        t = self.ours()
        if t is not None:
            t.volume(v)

    def _seek(self, v):
        """Once the finger has settled: it is a jump in the file."""
        self.seeking = (v, 10)

    # ---- the hooks

    def frame(self):
        for k in surfer.keys():
            if k[0] == surfer.KEY_TEXT and k[1] == " ":
                self.toggle()
            elif k[0] == surfer.KEY_LEFT:
                self.prev()
            elif k[0] == surfer.KEY_RIGHT:
                self.next()
        for x, y, _dx, dy in surfer.wheel():
            self.files.wheel(x, y, dy)
            self.plays.wheel(x, y, dy)
        t = self.ours()
        on = t is not None and t.playing
        if on != self.said.get("on"):
            self.said["on"] = on
            self.pics["play"].hidden = on
            self.pics["pause"].hidden = not on
        # before any effects rack puts on it: this is the file
        self.vu.show(*synth.meter(self.ui.name, before=True))
        if self.seeking is not None:
            v, wait = self.seeking
            self.seeking = (v, wait - 1) if wait else None
            if not wait and t is not None:
                t.seek(v * t.duration)
        elif t is None:
            if self.said.get("pos") != 0:
                self.said["pos"] = self.pos.value = 0
        else:
            px = int(t.position / max(t.duration, 0.01) * W)
            if px != self.said.get("pos"):
                self.said["pos"] = px
                self.pos.value = min(1.0, px / W)
        self._say(self.time, "%s / %s" % (clock(t.position), clock(t.duration))
                  if t is not None else "0:00 / 0:00")
        return True

    def deactivate(self):
        c_bus.meter(0)

    def save(self):
        self.ui.save_data({"list": self.list, "folder": self.here,
                           "volume": self.volume})

    def closing(self):
        self.stop()
        c_bus.meter(0)
        self.save()


APP = Player()
APP.present()
if __name__ == "__main__":
    ui.run_standalone()
