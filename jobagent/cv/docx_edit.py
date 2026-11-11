"""Docx editing via raw document.xml, following the CV/.edit-cv-2026-08-24.py pattern:
one-match asserted replacements, paragraph moves by <w:p> span, em-dash guard on save."""
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path


class EditError(Exception):
    pass


def _para_span(xml: str, probe: str) -> tuple[int, int]:
    i = xml.index(probe)
    s = max(xml.rfind("<w:p>", 0, i), xml.rfind("<w:p ", 0, i))
    e = xml.index("</w:p>", i) + len("</w:p>")
    return s, e


class DocxPackage:
    def __init__(self, items: list[tuple[zipfile.ZipInfo, bytes]], xml: str, source: Path):
        self._items = items
        self.xml = xml
        self.source = source

    @classmethod
    def load(cls, path: Path) -> "DocxPackage":
        with zipfile.ZipFile(path) as zin:
            items = [(i, zin.read(i.filename)) for i in zin.infolist()]
        xml = next(
            (d.decode("utf8") for i, d in items if i.filename == "word/document.xml"), None
        )
        if xml is None:
            raise EditError(f"{path}: no word/document.xml")
        return cls(items, xml, Path(path))

    def replace_once(self, old: str, new: str) -> None:
        n = self.xml.count(old)
        if n != 1:
            raise EditError(f"{self.source.name}: {n} matches for {old[:80]!r}, need exactly 1")
        self.xml = self.xml.replace(old, new)

    def move_paragraph_before(self, probe_move: str, probe_anchor: str) -> None:
        for probe in (probe_move, probe_anchor):
            if self.xml.count(probe) != 1:
                raise EditError(f"{self.source.name}: probe not unique: {probe[:80]!r}")
        m0, m1 = _para_span(self.xml, probe_move)
        a0, a1 = _para_span(self.xml, probe_anchor)
        if m0 == a0:
            raise EditError("probes resolve to the same paragraph")
        moved = self.xml[m0:m1]
        without = self.xml[:m0] + self.xml[m1:]
        a0, _ = _para_span(without, probe_anchor)
        self.xml = without[:a0] + moved + without[a0:]

    def text_chunks(self) -> list[str]:
        return re.findall(r"<w:t(?: [^>]*)?>(.*?)</w:t>", self.xml, flags=re.S)

    def extract_text(self) -> str:
        paras = re.split(r"</w:p>", self.xml)
        lines = []
        for p in paras:
            chunks = re.findall(r"<w:t(?: [^>]*)?>(.*?)</w:t>", p, flags=re.S)
            if chunks:
                lines.append("".join(chunks))
        return "\n".join(lines)

    def save(self, path: Path) -> None:
        if "—" in self.xml:
            raise EditError(f"{self.source.name}: em dash present in XML, refusing to save")
        try:
            ET.fromstring(self.xml.encode("utf8"))
        except ET.ParseError as e:
            raise EditError(f"{self.source.name}: document.xml not well-formed after edits: {e}")
        data_xml = self.xml.encode("utf8")
        tmp = str(path) + ".writing"
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for info, data in self._items:
                if info.filename == "word/document.xml":
                    data = data_xml
                zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                zi.compress_type = info.compress_type
                zi.external_attr = info.external_attr
                zout.writestr(zi, data)
        os.replace(tmp, path)
