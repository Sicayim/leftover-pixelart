"""Draws the LO PixelArt startup intro (192x108, 50 frames at 100 ms = 5 s) and its sound.

Writes pixelart_mcp/web/intro.png (a horizontal strip of frames) and pixelart_mcp/web/intro.wav.
Run from the repo root: python tools/make_intro.py [--import]
--import also loads the strip into a running LO PixelArt as the sprite spr_lo_intro.
"""
import math
import random
import struct
import sys
import wave
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pixelart_mcp import png  # noqa: E402

W, H, N, MS = 192, 108, 50, 100
BG_EDITOR = (23, 23, 28)
SQUARES = [(230, 22, 72), (255, 150, 0), (255, 226, 0), (0, 214, 84), (40, 170, 255), (132, 122, 160)]
LETTER, LETTER_HI, LETTER_LO, SHADOW = (236, 232, 255), (255, 255, 255), (196, 188, 240), (124, 108, 230)
BAYER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]

FONT = {
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "I": ["11111", "00100", "00100", "00100", "00100", "00100", "11111"],
    "X": ["10001", "10001", "01010", "00100", "01010", "10001", "10001"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
}


def ease_out(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def mix(a, b, t):
    return tuple(int(a[k] + (b[k] - a[k]) * t) for k in range(3))


class Img:
    def __init__(self, fill=(0, 0, 0)):
        self.p = [[fill] * W for _ in range(H)]

    def put(self, x, y, c):
        x, y = int(round(x)), int(round(y))
        if 0 <= x < W and 0 <= y < H:
            self.p[y][x] = c

    def rect(self, x0, y0, x1, y1, c):
        for y in range(int(y0), int(y1) + 1):
            for x in range(int(x0), int(x1) + 1):
                self.put(x, y, c)

    def glow(self, x, y, c, a):
        x, y = int(round(x)), int(round(y))
        if 0 <= x < W and 0 <= y < H:
            self.p[y][x] = mix(self.p[y][x], c, a)


def background(img, f):
    top, mid, bot = (6, 8, 26), (22, 26, 78), (8, 10, 32)
    for y in range(H):
        t = y / (H - 1)
        base = mix(top, mid, t / 0.55) if t < 0.55 else mix(mid, bot, (t - 0.55) / 0.45)
        for x in range(W):
            # ordered dither between 4 levels for that 90s gradient
            d = (BAYER[y % 4][x % 4] / 16 - 0.5) * 10
            img.p[y][x] = tuple(max(0, min(255, int(v + d))) for v in base)
    # pulsing glow behind the logo
    pulse = 0.5 + 0.5 * math.sin(f * 0.35)
    for y in range(H):
        for x in range(W):
            d = math.hypot((x - 96) / 70, (y - 44) / 34)
            if d < 1:
                a = (1 - d) ** 2 * (0.25 + 0.12 * pulse)
                if a * 16 > BAYER[y % 4][x % 4] * 0.35:
                    img.p[y][x] = mix(img.p[y][x], (70, 60, 170), a)
    rnd = random.Random(3)
    for i in range(55):
        x, y = rnd.randrange(W), rnd.randrange(H)
        tw = (i * 7 + f) % 11
        if tw < 7:
            img.put(x, y, (150, 160, 220) if tw < 4 else (240, 240, 255))


def squares_pos(k):
    return 62 + k * 12, 57


def draw_squares(img, f, sizes):
    for k, s in enumerate(sizes):
        if s <= 0:
            continue
        x, y = squares_pos(k)
        bob = -1 if 34 <= f <= 40 and (f - 34) % 6 == k % 6 else 0
        cx, cy = x + 3.5, y + 3.5 + bob
        h = s / 2
        img.rect(cx - h + 0.5, cy - h + 0.5, cx + h - 0.5, cy + h - 0.5, SQUARES[k])
        if s >= 8:
            img.rect(cx - h + 0.5, cy - h + 0.5, cx + h - 0.5, cy - h + 0.5, mix(SQUARES[k], (255, 255, 255), 0.45))


def letter_L(img, ox, oy, c):
    img.rect(ox, oy, ox + 5, oy + 29, c)
    img.rect(ox, oy + 24, ox + 23, oy + 29, c)


def letter_O(img, ox, oy, c):
    for y in range(30):
        for x in range(28):
            edge = x < 6 or x > 21 or y < 6 or y > 23
            corner = (x < 2 or x > 25) and (y < 2 or y > 27)
            if edge and not corner:
                img.put(ox + x, oy + y, c)


def draw_logo(img, f, shine):
    # L slides in from the left, O from the right; they meet at frame 25
    t = (f - 18) / 7
    lx = 66 - (1 - ease_out(t)) * 120
    o_x = 98 + (1 - ease_out(t)) * 130
    oy = 14
    layer = Img(None)
    letter_L(layer, lx + 3, oy + 3, SHADOW)
    letter_O(layer, o_x + 3, oy + 3, SHADOW)
    letter_L(layer, lx, oy, LETTER)
    letter_O(layer, o_x, oy, LETTER)
    for y in range(H):
        for x in range(W):
            c = layer.p[y][x]
            if c is None:
                continue
            if c == LETTER:
                if layer.p[y - 1][x] is None if y else True:
                    c = LETTER_HI
                elif y + 1 < H and layer.p[y + 1][x] == SHADOW:
                    c = LETTER_LO
                if shine is not None and shine <= x - (y - 14) * 0.6 < shine + 5:
                    c = (255, 255, 255)
            img.p[y][x] = c
    # motion streaks while sliding
    if 18 <= f < 25:
        for k in range(1, 4):
            for y in range(oy + 2, oy + 28, 3):
                img.glow(lx - k * 6, y, (140, 130, 255), 0.5 / k)
                img.glow(o_x + 28 + k * 6, y, (140, 130, 255), 0.5 / k)


def draw_title(img, f):
    text = "PIXELART"
    x0 = (W - (len(text) * 12 - 2)) // 2
    for i, ch in enumerate(text):
        start = 30 + i
        if f < start:
            continue
        t = (f - start) / 3
        drop = (1 - ease_out(t)) * -12 + (1 if f - start == 3 else 0)
        y0 = 74 + drop
        rows = FONT[ch]
        for ry, row in enumerate(rows):
            for rx, bit in enumerate(row):
                if bit == "1":
                    col = mix((255, 255, 255), (150, 200, 255), ry / 6)
                    for dy in (0, 1):
                        for dx in (0, 1):
                            img.put(x0 + i * 12 + rx * 2 + dx + 1, y0 + ry * 2 + dy + 1, (40, 34, 110))
                            img.put(x0 + i * 12 + rx * 2 + dx, y0 + ry * 2 + dy, col)


def particles(img, f):
    rnd = random.Random(11)
    for i in range(66):
        k = i % 6
        tx, ty = squares_pos(k)
        tx, ty = tx + 3.5, ty + 3.5
        a0 = rnd.uniform(0, math.tau)
        r0 = rnd.uniform(110, 150)
        start = 4 + rnd.uniform(0, 3)
        arrive = 12 + k
        for trail in range(3):
            ff = f - trail * 0.6
            if not start <= ff <= arrive:
                continue
            e = ease_out((ff - start) / (arrive - start))
            ang = a0 + (1 - e) * 2.2
            r = r0 * (1 - e)
            x, y = tx + math.cos(ang) * r, ty + math.sin(ang) * r * 0.7
            c = SQUARES[k] if trail == 0 else mix(SQUARES[k], (20, 20, 60), 0.4 * trail)
            img.put(x, y, c)
            if trail == 0:
                img.put(x + 1, y, c)
                img.glow(x, y - 1, (255, 255, 255), 0.5)


def sparkle(img, x, y, size, c=(255, 255, 255)):
    for d in range(-size, size + 1):
        a = 1 - abs(d) / (size + 1)
        img.glow(x + d, y, c, a)
        img.glow(x, y + d, c, a)


def frame(f):
    img = Img()
    if f <= 4:  # CRT power-on
        if f == 1:
            for r in range(4):
                sparkle(img, 96, 54, 3 - r)
        elif f == 2:
            img.rect(66, 54, 126, 54, (255, 255, 255))
            img.rect(56, 53, 136, 55, (120, 140, 255))
            img.rect(66, 54, 126, 54, (255, 255, 255))
        elif f == 3:
            img.rect(0, 53, W - 1, 55, (170, 190, 255))
            img.rect(0, 54, W - 1, 54, (255, 255, 255))
        elif f == 4:
            full = Img()
            background(full, f)
            for y in range(40, 69):
                img.p[y] = list(full.p[y])
            img.rect(0, 39, W - 1, 39, (255, 255, 255))
            img.rect(0, 69, W - 1, 69, (255, 255, 255))
        return img
    background(img, f)
    particles(img, f)
    sizes = []
    for k in range(6):
        t = f - (12 + k)
        sizes.append(0 if t < 0 else (10 if t == 0 else 8))
    draw_squares(img, f, sizes)
    for k in range(6):
        if f == 12 + k:
            x, y = squares_pos(k)
            sparkle(img, x + 3.5, y + 3.5, 5)
    if f >= 18:
        shine = (f - 27) * 14 + 40 if 27 <= f <= 32 else None
        draw_logo(img, f, shine)
    if 25 <= f <= 30:  # impact: light streak through the logo
        w = (f - 24) * 40
        for x in range(max(0, 96 - w), min(W, 96 + w)):
            a = 0.9 * (1 - abs(x - 96) / max(1, w)) * (1 - (f - 25) / 6)
            img.glow(x, 29, (220, 230, 255), a)
            img.glow(x, 28, (120, 140, 255), a * 0.6)
            img.glow(x, 30, (120, 140, 255), a * 0.6)
        sparkle(img, 66 + 2, 14 + 1, 6 - (f - 25))
        sparkle(img, 98 + 25, 14 + 28, 5 - (f - 25))
    draw_title(img, f)
    if 38 <= f <= 43:
        sparkle(img, 49 + ((f - 38) * 17) % 94, 74 + (f % 3) * 4, 2)
    # flash on impact
    flash = {25: 0.75, 26: 0.35, 27: 0.12}.get(f, 0)
    if flash:
        for y in range(H):
            img.p[y] = [mix(c, (255, 255, 255), flash) for c in img.p[y]]
    # CRT scanlines
    for y in range(1, H, 2):
        img.p[y] = [tuple(v * 82 // 100 for v in c) for c in img.p[y]]
    if f >= 44:  # dithered fade into the editor
        t = (f - 43) / 6 * 16
        for y in range(H):
            for x in range(W):
                if BAYER[y % 4][x % 4] < t:
                    img.p[y][x] = BG_EDITOR
    return img


def write_strip(path):
    strip = bytearray(W * N * H * 4)
    for f in range(N):
        img = frame(f)
        for y in range(H):
            for x in range(W):
                o = (y * W * N + f * W + x) * 4
                strip[o:o + 4] = bytes((*img.p[y][x], 255))
    png.write(path, W * N, H, strip)


# ---- sound: an original late-90s console-style boot sound -----------------------
RATE = 32000


def write_sound(path, seconds=5.2):
    n = int(RATE * seconds)
    out = [0.0] * n

    def add_tone(t0, dur, freq, amp, attack=0.01, decay=None, fm=0.0, fm_ratio=2.0, glide=None):
        i0 = int(t0 * RATE)
        for i in range(int(dur * RATE)):
            j = i0 + i
            if j >= n:
                break
            t = i / RATE
            env = min(1.0, t / attack) if attack else 1.0
            env *= math.exp(-t / decay) if decay else 1.0
            f = freq if glide is None else freq + (glide - freq) * min(1, t / dur)
            mod = fm * math.sin(math.tau * f * fm_ratio * t) * math.exp(-t * 2.5)
            out[j] += amp * env * math.sin(math.tau * f * t + mod)

    rnd = random.Random(5)
    # 0-0.5 s: power-on glide and a soft noise whoosh
    add_tone(0.0, 0.6, 70, 0.18, attack=0.25, glide=220)
    lp = 0.0
    for i in range(int(1.6 * RATE)):
        t = i / RATE
        lp += (rnd.uniform(-1, 1) - lp) * (0.02 + 0.1 * t / 1.6)
        out[i] += lp * 0.22 * math.sin(math.pi * min(1, t / 1.6))
    # 0.4-2.5 s: deep pad swell (D) that builds into the hit
    for f, a in ((73.42, 0.16), (110.0, 0.10), (146.83, 0.08), (73.9, 0.08)):
        i0 = int(0.4 * RATE)
        for i in range(int(2.3 * RATE)):
            t = i / RATE
            env = min(1, (t / 2.1) ** 2) * (1 if t < 2.1 else math.exp(-(t - 2.1) * 6))
            out[i0 + i] += a * env * (math.sin(math.tau * f * t) + 0.3 * math.sin(math.tau * f * 2 * t))
    # 1.2-1.8 s: six crystal blips as the squares appear (D pentatonic, rising)
    for k, f in enumerate((587.3, 659.3, 740.0, 880.0, 987.8, 1174.7)):
        add_tone(1.2 + k * 0.1, 0.6, f, 0.07, attack=0.003, decay=0.18, fm=1.2, fm_ratio=3.5)
    # 2.5 s: the logo hit - a bright open chord, a sub boom
    for f, a in ((146.83, 0.16), (220.0, 0.12), (329.6, 0.10), (370.0, 0.09), (440.0, 0.08), (587.3, 0.07), (1174.7, 0.04)):
        add_tone(2.5, 2.6, f, a, attack=0.004, decay=0.9, fm=2.0, fm_ratio=2.0)
    add_tone(2.5, 1.2, 55, 0.35, attack=0.003, decay=0.35, glide=38)
    # 3.0-3.8 s: shimmer as the letters drop in
    for k, f in enumerate((1760, 1480, 1318.5, 1174.7, 1480, 1760, 2217.5, 2349.3)):
        add_tone(3.0 + k * 0.1, 0.8, f, 0.035, attack=0.002, decay=0.25, fm=0.8, fm_ratio=4.0)
    # small room: a few feedback echoes for that big 90s reverb tail
    for delay, fb in ((0.0297, 0.72), (0.0371, 0.70), (0.0411, 0.68), (0.0437, 0.66)):
        d = int(delay * RATE)
        buf = out[:]
        for i in range(d, n):
            buf[i] += buf[i - d] * fb * 0.5
        out = [o + b * 0.12 for o, b in zip(out, buf)]
    # fade out and normalize
    peak = max(abs(v) for v in out) or 1
    samples = array("h")
    for i, v in enumerate(out):
        t = i / RATE
        fade = 1.0 if t < seconds - 1.0 else max(0.0, (seconds - t) / 1.0)
        samples.append(int(max(-1, min(1, v / peak * 0.85 * fade)) * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes() if sys.byteorder == "little" else struct.pack("<%dh" % len(samples), *samples))


if __name__ == "__main__":
    web = ROOT / "pixelart_mcp" / "web"
    write_strip(web / "intro.png")
    write_sound(web / "intro.wav")
    print("wrote", web / "intro.png", web / "intro.wav")
