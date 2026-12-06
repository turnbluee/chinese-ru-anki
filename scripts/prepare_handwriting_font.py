"""Подготовить KaiTi для колоды; два редких ключа взять из шрифта учебника."""

import argparse
import io
import json
import re
import subprocess
from pathlib import Path

from fontTools import subset
from fontTools.cffLib import CFFFontSet
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from hanzi_anki.cli import _ensure_engine_path

_ensure_engine_path()
from course import read_course_tsv

ROOT = Path(__file__).resolve().parents[1]
SUPPLEMENT_CHARACTERS = "⺍⺼"


def textbook_radicals(pdf_path: Path, units_per_em: int):
    """Извлечь контуры двух отсутствующих в KaiTi ключей из Adobe Ming в PDF."""
    def qpdf(*args):
        try:
            return subprocess.check_output(["qpdf", *args, "--", str(pdf_path)])
        except FileNotFoundError as exc:
            raise RuntimeError("Не найдена утилита qpdf. Установите qpdf и повторите попытку.") from exc
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"qpdf завершился с ошибкой ({exc.returncode}) при чтении {pdf_path}") from exc

    data = json.loads(qpdf("--json", "--json-stream-data=none"))
    objects = {key: value.get("value") for group in data["qpdf"]
               for key, value in group.items() if key.startswith("obj:")}

    def obj(ref):
        return objects["obj:" + ref]

    def stream(ref):
        return qpdf("--show-object=" + ref.split()[0], "--filtered-stream-data")

    for value in objects.values():
        if not isinstance(value, dict) or "AdobeMingStd-Light" not in value.get("/BaseFont", ""):
            continue
        if "/ToUnicode" not in value:
            continue
        descendant = obj(obj(value["/DescendantFonts"])[0])
        descriptor = obj(descendant["/FontDescriptor"])
        cff = CFFFontSet()
        cff.decompile(io.BytesIO(stream(descriptor["/FontFile3"])), TTFont())
        top = cff[cff.fontNames[0]]
        cmap = stream(value["/ToUnicode"]).decode("latin1")
        bfchar_blocks = re.findall(r"beginbfchar(.*?)endbfchar", cmap, flags=re.DOTALL)
        matches = [
            pair
            for block in bfchar_blocks
            for pair in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block)
        ]
        result = {}
        for cid, encoded in matches:
            char = bytes.fromhex(encoded).decode("utf-16-be", errors="ignore")
            if char not in SUPPLEMENT_CHARACTERS or len(char) != 1:
                continue
            pen = TTGlyphPen(None)
            # CFF учебника имеет координаты на 1000 em, KaiTi — на 256 em.
            matrix = top.FontMatrix
            scale = matrix[0] * units_per_em
            transform = TransformPen(Cu2QuPen(pen, max_err=0.1, reverse_direction=True),
                                     (scale, 0, 0, scale, 0, 0))
            top.CharStrings[f"cid{int(cid, 16):05d}"].draw(transform)
            result[ord(char)] = pen.glyph()
        if set(result) == set(map(ord, SUPPLEMENT_CHARACTERS)):
            return result, top.Notice
    raise ValueError("В PDF не найдены оба ключа ⺍ и ⺼ в Adobe Ming Std Light")


def prepare_font(source: Path, textbook: Path, output: Path) -> None:
    chars = {chr(n) for n in range(32, 127)}
    for record in read_course_tsv(ROOT / "cards.tsv"):
        chars.update(record.hanzi)
        if record.writing_target and record.writing_target != "-":
            chars.update(record.writing_target)
    with TTFont(source, recalcTimestamp=False) as font:
        if font["name"].getDebugName(1) != "KaiTi":
            raise ValueError("Ожидается исходный KaiTi (simkai.ttf)")
        best_cmap = font.getBestCmap()
        if not best_cmap:
            raise ValueError("В исходном шрифте отсутствует таблица Unicode cmap")
        missing = chars - set(map(chr, best_cmap))
        if missing - set(SUPPLEMENT_CHARACTERS):
            raise ValueError("В KaiTi отсутствуют символы: " + "".join(sorted(missing)))
        supplements, notice = textbook_radicals(textbook, font["head"].unitsPerEm)
        for codepoint, glyph in supplements.items():
            name = f"uni{codepoint:04X}"
            if codepoint in best_cmap:
                continue
            font.setGlyphOrder([*font.getGlyphOrder(), name])
            font["glyf"][name] = glyph
            glyph.recalcBounds(font["glyf"])
            font["hmtx"][name] = (font["head"].unitsPerEm, glyph.xMin)
            if "vmtx" in font:
                ref_glyph = best_cmap.get(ord("月"))
                if ref_glyph and ref_glyph in font["vmtx"].metrics:
                    font["vmtx"][name] = font["vmtx"].metrics[ref_glyph]
            for cmap in font["cmap"].tables:
                if cmap.isUnicode():
                    cmap.cmap[codepoint] = name
        # Исходные имена, copyright и fsType KaiTi сохраняются.
        base_copyright = font["name"].getDebugName(0) or ""
        copyright_text = f"{base_copyright}\n{notice}".strip()
        description = "KaiTi 5.01; U+2E8D and U+2EBC: Adobe Ming Std Light from the textbook PDF."
        for name_id, text in ((0, copyright_text), (10, description)):
            font["name"].setName(text, name_id, 3, 1, 0x409)
        options = subset.Options()
        options.name_IDs = ["*"]
        options.name_languages = ["*"]
        options.name_legacy = True
        subsetter = subset.Subsetter(options=options)
        subsetter.populate(text="".join(sorted(chars)))
        subsetter.subset(font)
        font.flavor = "woff2"
        output.parent.mkdir(parents=True, exist_ok=True)
        font.save(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument(
        "--textbook",
        type=Path,
        default=ROOT.parent.parent / "materials" / "Учебник-20260921" / "1 урок.pdf",
    )
    parser.add_argument("--output", type=Path, default=ROOT / "assets/fonts/kaiti.woff2")
    args = parser.parse_args()
    prepare_font(args.source, args.textbook, args.output)
