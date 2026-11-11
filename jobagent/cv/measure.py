"""Width of a string in a TrueType font, in points. Reads cmap+hmtx directly."""
import os
import struct


class TTF:
    def __init__(self, path):
        d = open(path, 'rb').read(); self.d = d
        num = struct.unpack('>H', d[4:6])[0]
        self.tables = {}
        for i in range(num):
            o = 12 + 16*i
            tag = d[o:o+4].decode('latin1')
            off, ln = struct.unpack('>II', d[o+8:o+16])
            self.tables[tag] = (off, ln)
        ho, _ = self.tables['head']
        self.upem = struct.unpack('>H', d[ho+18:ho+20])[0]
        hh, _ = self.tables['hhea']
        self.numH = struct.unpack('>H', d[hh+34:hh+36])[0]
        self.hmtx = self.tables['hmtx'][0]
        self.cmap = self._cmap()
    def _cmap(self):
        d = self.d; off = self.tables['cmap'][0]
        n = struct.unpack('>H', d[off+2:off+4])[0]
        best = None
        for i in range(n):
            pid, eid, so = struct.unpack('>HHI', d[off+4+8*i:off+12+8*i])
            if (pid, eid) in ((3,1),(3,10),(0,3),(0,4)): best = off+so
        sub = best; fmt = struct.unpack('>H', d[sub:sub+2])[0]
        m = {}
        if fmt == 4:
            segX2 = struct.unpack('>H', d[sub+6:sub+8])[0]; seg = segX2//2
            ends = struct.unpack('>%dH'%seg, d[sub+14:sub+14+segX2])
            p = sub+14+segX2+2
            starts = struct.unpack('>%dH'%seg, d[p:p+segX2]); p += segX2
            deltas = struct.unpack('>%dh'%seg, d[p:p+segX2]); p += segX2
            rangeOffBase = p
            rangeOffs = struct.unpack('>%dH'%seg, d[p:p+segX2])
            for i in range(seg):
                for c in range(starts[i], min(ends[i], 0xFFFF)+1):
                    if rangeOffs[i] == 0: g = (c + deltas[i]) & 0xFFFF
                    else:
                        gp = rangeOffBase + 2*i + rangeOffs[i] + 2*(c - starts[i])
                        if gp+2 > len(d): continue
                        g = struct.unpack('>H', d[gp:gp+2])[0]
                        if g: g = (g + deltas[i]) & 0xFFFF
                    if g: m[c] = g
        return m
    def adv(self, g):
        if g < self.numH:
            return struct.unpack('>H', self.d[self.hmtx+4*g:self.hmtx+4*g+2])[0]
        return struct.unpack('>H', self.d[self.hmtx+4*(self.numH-1):self.hmtx+4*(self.numH-1)+2])[0]
    def width(self, text: str, pt: float) -> float:
        u = 0
        for ch in text:
            g = self.cmap.get(ord(ch))
            if g is None: g = self.cmap.get(0x20)
            u += self.adv(g)
        return u / self.upem * pt


def _find(candidates: list[str]) -> str | None:
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


# Arial, or Liberation Sans (metric-compatible) where Arial is not installed.
ARIAL = _find([
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/msttcorefonts/Arial.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
])
# Bold is about two percent wider than regular, and the lines this module protects (the
# headline and every job heading) are bold, so they are measured with the bold face.
ARIAL_BOLD = _find([
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/msttcorefonts/Arial_Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf",
]) or ARIAL
# Without either font, width is estimated from character count (about 0.5em per char).
USABLE_PT = (11906 - 964 - 964) / 20.0  # page twips minus margins -> points

_cache: dict[str, "TTF"] = {}


def _width(text: str, pt: float, font_path: str | None = ARIAL) -> float:
    if not font_path:
        return len(text) * pt * 0.5
    if font_path not in _cache:
        _cache[font_path] = TTF(font_path)
    return _cache[font_path].width(text, pt)


def _face(bold: bool, font_path: str | None) -> str:
    if font_path:
        return font_path
    return ARIAL_BOLD if bold else ARIAL


def fits_one_row(text: str, pt: float, bold: bool = False,
                 font_path: str | None = None) -> bool:
    return _width(text, pt, _face(bold, font_path)) <= USABLE_PT


def fits_before_tab(segments, tab_pt: float = USABLE_PT) -> bool:
    """Whether a tabbed line fits on one row.

    A job heading is title, then employer, then a right-aligned tab carrying the dates,
    so what has to fit is everything before the tab PLUS the tabbed text itself. Each
    segment is (text, pt, bold). Returns False when the row would wrap, which in a CV
    means the year falls onto a line by itself.
    """
    return sum(_width(t, pt, _face(bold, None)) for t, pt, bold in segments) <= tab_pt
