"""Тесты курса «Китайский МФТИ A1» (данные, шрифт, сборка и импорт в Anki)."""

from __future__ import annotations

import contextlib
import json
import sqlite3
import zipfile
from collections import Counter
from pathlib import Path

import pytest
from fontTools.ttLib import TTFont
from hanzi_anki.cli import _ensure_engine_path

_ensure_engine_path()

from bootstrap_audio import bootstrap_audio
from build_assets import is_cjk
from build_course import build_course, check_course_path
from build_deck import UNIVERSAL_FIELDS
from course import (
    course_model_id,
    course_model_name,
    effective_writing_target,
    load_course,
    load_course_config,
)

ROOT = Path(__file__).resolve().parents[1]
DECKS_DIR = ROOT / "decks"
MANIFEST_PATH = ROOT / "private" / "audio" / "manifest.json"


def _audio_manifest(tmp_path: Path) -> Path:
    if MANIFEST_PATH.is_file():
        return MANIFEST_PATH
    audio_dir = tmp_path / "bootstrapped_audio"
    bootstrap_audio(DECKS_DIR / "chinese-ru.apkg", ROOT / "cards.tsv", audio_dir)
    return audio_dir / "manifest.json"


def _package_structure(apkg_path: Path, db_path: Path):
    with zipfile.ZipFile(apkg_path) as pkg:
        db_path.write_bytes(pkg.read("collection.anki2"))
    with contextlib.closing(sqlite3.connect(db_path)) as db:
        decks = json.loads(db.execute("select decks from col").fetchone()[0])
        notes = db.execute("select guid, flds, tags from notes order by guid").fetchall()
        cards = [
            (guid, ord_, decks[str(did)]["name"], due)
            for guid, ord_, did, due in db.execute(
                "select n.guid, c.ord, c.did, c.due "
                "from cards c join notes n on n.id=c.nid order by n.guid, c.ord"
            )
        ]
    return notes, cards


def test_mipt_counts_context_labels_and_prompt_quality():
    loaded = load_course(ROOT)
    assert len(loaded.records) == 438
    word_counts = Counter(record.group for record in loaded.word_records)
    radical_counts = Counter(record.group for record in loaded.radical_records)
    assert dict(word_counts) == {
        "Слова::Урок 1": 12,
        "Слова::Урок 2": 43,
        "Слова::Урок 3": 51,
        "Слова::Урок 4": 72,
        "Слова::Урок 5": 68,
        "Слова::Урок 6": 57,
    }
    assert dict(radical_counts) == {
        "Ключи::Урок 1": 9,
        "Ключи::Урок 2": 28,
        "Ключи::Урок 3": 22,
        "Ключи::Урок 4": 35,
        "Ключи::Урок 5": 28,
        "Ключи::Урок 6": 13,
    }
    assert sum(word_counts.values()) == 303
    assert sum(radical_counts.values()) == 135

    for record in loaded.word_records:
        assert record.context != "слово", record.uid
    for record in loaded.radical_records:
        assert record.context.startswith("ключ"), record.uid
        assert "для рукописной проверки используются" not in record.notes.lower(), record.uid

    for record in loaded.records:
        target = effective_writing_target(record)
        answer_chars = {ch for ch in target if is_cjk(ch)}
        assert not (answer_chars & {ch for ch in record.russian if is_cjk(ch)}), record.uid
        assert not (answer_chars & {ch for ch in record.context if is_cjk(ch)}), record.uid

    by_uid = {record.uid: record for record in loaded.records}
    assert by_uid["nihao-001"].hanzi == "你好"
    assert by_uid["ma-particle-001"].russian == "частица вопроса с ответом «да/нет»"
    assert by_uid["ne-001"].russian == "частица встречного вопроса"
    assert by_uid["de-001"].russian == "частица принадлежности (указывает на обладание)"
    assert by_uid["le-001"].russian == "частица завершённости действия или изменения состояния"


def test_kaiti_font_covers_all_mipt_characters_and_preserves_notices():
    loaded = load_course(ROOT)
    chars = {
        char
        for record in loaded.records
        for char in record.hanzi + ("" if record.writing_target == "-" else record.writing_target)
        if not char.isspace()
    }
    font_path = ROOT / "assets" / "fonts" / "kaiti.woff2"
    assert font_path.is_file()
    with TTFont(font_path) as font:
        cmap = font.getBestCmap()
        missing = sorted(char for char in chars if ord(char) not in cmap)
        assert not missing, f"В kaiti.woff2 не хватает символов: {''.join(missing)}"
        assert ord("⺍") in cmap and ord("⺼") in cmap
        copyright_text = font["name"].getDebugName(0)
        assert "Founder" in copyright_text or "Beijing" in copyright_text
        assert "Adobe" in copyright_text


def test_rebuilt_13_packages_match_published_decks_and_pass_strict_check(tmp_path: Path):
    manifest = _audio_manifest(tmp_path)
    _, check_result = check_course_path(ROOT, strict=True, audio_manifest=manifest)
    assert check_result.ok
    assert not check_result.warnings

    rebuilt = build_course(
        ROOT,
        tmp_path / "out",
        assets_dir=tmp_path / "assets",
        audio_manifest=manifest,
        strict=True,
    )
    published = sorted(DECKS_DIR.glob("*.apkg"))
    assert len(rebuilt) == 13
    assert {p.name for p in rebuilt} == {p.name for p in published}

    for pkg in sorted(rebuilt):
        pub_notes, pub_cards = _package_structure(DECKS_DIR / pkg.name, tmp_path / f"pub-{pkg.stem}.anki2")
        new_notes, new_cards = _package_structure(pkg, tmp_path / f"new-{pkg.stem}.anki2")
        assert new_notes == pub_notes, f"Отличаются заметки в {pkg.name}"
        assert new_cards == pub_cards, f"Отличается маршрутизация карточек в {pkg.name}"


def test_anki_import_and_package_overlap(tmp_path: Path):
    anki = pytest.importorskip("anki")
    from anki import import_export_pb2 as anki_pb
    from anki.collection import (
        Collection,
        ImportAnkiPackageOptions,
        ImportAnkiPackageRequest,
    )

    assert anki is not None
    if_newer = anki_pb.ImportAnkiPackageUpdateCondition.IMPORT_ANKI_PACKAGE_UPDATE_CONDITION_IF_NEWER

    def import_pkg(col, path):
        return col.import_anki_package(
            ImportAnkiPackageRequest(
                package_path=str(path),
                options=ImportAnkiPackageOptions(
                    update_notes=if_newer,
                    update_notetypes=if_newer,
                ),
            )
        )

    # Проверяем свежий импорт и перекрытие пакетов без дублей.
    col = Collection(str(tmp_path / "col1.anki2"))
    try:
        import_pkg(col, DECKS_DIR / "chinese-ru-lesson-01.apkg")
        assert col.note_count() == 12
        assert col.card_count() == 24
        import_pkg(col, DECKS_DIR / "chinese-ru.apkg")
        assert col.note_count() == 438
        assert col.card_count() == 876
        config = load_course_config(ROOT)
        notetype = col.models.get(course_model_id(config))
        assert notetype is not None
        assert notetype["name"] == course_model_name(config)
        assert [f["name"] for f in notetype["flds"]] == list(UNIVERSAL_FIELDS)
        report = col.media.check()
        assert not report.missing and not report.unused
    finally:
        col.close()
