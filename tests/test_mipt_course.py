"""Тесты курса «Китайский МФТИ A1» (данные, шрифт, сборка, импорт в Anki и перенос прогресса)."""

from __future__ import annotations

import contextlib
import json
import sqlite3
import zipfile
from collections import Counter
from pathlib import Path

import genanki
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
    effective_writing_target,
    load_course,
    load_course_config,
)
from migrate_progress import NEW_NOTETYPE_NAME, OLD_NOTETYPE_NAME, migrate_progress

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


def test_anki_import_upgrade_and_progress_migration(tmp_path: Path):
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

    # 1. Проверяем свежий импорт и перекрытие пакетов.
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
        assert notetype["name"] == NEW_NOTETYPE_NAME
        assert [f["name"] for f in notetype["flds"]] == list(UNIVERSAL_FIELDS)
        report = col.media.check()
        assert not report.missing and not report.unused
    finally:
        col.close()

    # 2. Проверяем перенос прогресса с v1.x ("Chinese RU Handwriting") на v2.0.0.
    col2 = Collection(str(tmp_path / "col2.anki2"))
    try:
        legacy_pkg = tmp_path / "legacy-v1.apkg"
        legacy_model = genanki.Model(
            1729041801,
            OLD_NOTETYPE_NAME,
            fields=[{"name": name} for name in ("UID", "Hanzi", "Pinyin", "Russian", "RussianAccepted", "Notes")],
            templates=[
                {"name": "Russian → Chinese", "qfmt": "{{Russian}}", "afmt": "{{Hanzi}}"},
                {"name": "Chinese → Russian", "qfmt": "{{Hanzi}}", "afmt": "{{Russian}}"},
            ],
        )
        legacy_deck = genanki.Deck(1729041802, "Китайский МФТИ A1 — Письмо::Слова::Урок 1")
        for uid, hanzi, pinyin, russian in (
            ("ni-001", "你", "ni3", "ты"),
            ("zher-004", "这儿", "zhe4er0", "здесь"),
            ("rad-l01-ge", "个", "ge4", "счётное слово"),
        ):
            legacy_deck.add_note(
                genanki.Note(
                    model=legacy_model,
                    fields=[uid, hanzi, pinyin, russian, russian, "Урок 1"],
                    guid=genanki.guid_for("chinese-ru", uid),
                )
            )
        genanki.Package([legacy_deck]).write_to_file(str(legacy_pkg))
        import_pkg(col2, legacy_pkg)
        assert col2.note_count() == 3

        old_cids = sorted(col2.find_cards('"UID:ni-001" OR "UID:zher-004" OR "UID:rad-l01-ge"'))
        assert len(old_cids) == 6
        expected = {}
        for idx, cid in enumerate(old_cids):
            card = col2.get_card(cid)
            uid = card.note()["UID"]
            fsrs = f'{{"s":{12.0 + idx},"d":5.0,"dr":0.9}}'
            card.type = card.queue = 2
            card.reps = 6 + idx
            card.lapses = 1
            card.ivl = 15 + idx
            card.factor = 2500
            card.due = 400 + idx
            card.flags = 1
            col2.update_card(card)
            col2.db.execute("update cards set data = ? where id = ?", fsrs, cid)
            col2.db.execute(
                "insert into revlog values (?, ?, -1, 3, ?, ?, 2500, 1000, 1)",
                1700009000000 + idx,
                cid,
                15 + idx,
                6 + idx,
            )
            expected[(uid, card.ord)] = (6 + idx, 400 + idx, fsrs)

        import_pkg(col2, DECKS_DIR / "chinese-ru.apkg")
        assert col2.note_count() == 441

        assert "карточек — 6" in migrate_progress(col2, dry_run=True)
        col2.db.execute("update cards set odid = 1 where id = ?", old_cids[0])
        with pytest.raises(ValueError, match="фильтрованных"):
            migrate_progress(col2, dry_run=False)
        col2.db.execute("update cards set odid = 0 where id = ?", old_cids[0])

        done_msg = migrate_progress(col2, dry_run=False)
        assert "Перенос завершён: карточек — 6" in done_msg
        assert "Upload to AnkiWeb" in done_msg
        col2.close()
        col2.reopen()

        # Старые перенесённые карточки приостановлены (queue == -1), чтобы избежать дублей.
        for old_cid in old_cids:
            assert col2.get_card(old_cid).queue == -1

        new_cids = col2.find_cards(
            f'"note:{NEW_NOTETYPE_NAME}" ("UID:ni-001" OR "UID:zher-004" OR "UID:rad-l01-ge")'
        )
        assert len(new_cids) == 6
        for cid in new_cids:
            card = col2.get_card(cid)
            uid = card.note()["UID"]
            exp_reps, exp_due, exp_fsrs = expected[(uid, card.ord)]
            assert card.reps == exp_reps
            assert card.due == exp_due
            assert col2.db.scalar("select data from cards where id = ?", cid) == exp_fsrs
            assert col2.db.scalar("select count(*) from revlog where cid = ?", cid) == 1

        with pytest.raises(ValueError, match="уже есть изученные карточки"):
            migrate_progress(col2, dry_run=False)
    finally:
        col2.close()

    # 3. H1 + L7: переставленный порядок шаблонов блокирует миграцию, а allow_missing=True точно сообщает о пропусках.
    col3 = Collection(str(tmp_path / "col3.anki2"))
    try:
        swapped_pkg = tmp_path / "legacy-swapped.apkg"
        swapped_model = genanki.Model(
            1729041803,
            OLD_NOTETYPE_NAME,
            fields=[{"name": name} for name in ("UID", "Hanzi", "Pinyin", "Russian", "RussianAccepted", "Notes")],
            templates=[
                {"name": "Chinese → Russian", "qfmt": "{{Hanzi}}", "afmt": "{{Russian}}"},
                {"name": "Russian → Chinese", "qfmt": "{{Russian}}", "afmt": "{{Hanzi}}"},
            ],
        )
        swapped_deck = genanki.Deck(1729041804, "Swapped")
        swapped_deck.add_note(
            genanki.Note(
                model=swapped_model,
                fields=["ni-001", "你", "ni3", "ты", "ты", "Урок 1"],
                guid=genanki.guid_for("chinese-ru", "ni-001-swapped"),
            )
        )
        genanki.Package([swapped_deck]).write_to_file(str(swapped_pkg))
        import_pkg(col3, swapped_pkg)
        import_pkg(col3, DECKS_DIR / "chinese-ru.apkg")
        with pytest.raises(ValueError, match="Порядок или названия шаблонов"):
            migrate_progress(col3, dry_run=True)
    finally:
        col3.close()

    col4 = Collection(str(tmp_path / "col4.anki2"))
    try:
        missing_pkg = tmp_path / "legacy-missing.apkg"
        missing_model = genanki.Model(
            1729041805,
            OLD_NOTETYPE_NAME,
            fields=[{"name": name} for name in ("UID", "Hanzi", "Pinyin", "Russian", "RussianAccepted", "Notes")],
            templates=[
                {"name": "Russian → Chinese", "qfmt": "{{Russian}}", "afmt": "{{Hanzi}}"},
                {"name": "Chinese → Russian", "qfmt": "{{Hanzi}}", "afmt": "{{Russian}}"},
            ],
        )
        missing_deck = genanki.Deck(1729041806, "Missing")
        missing_deck.add_note(
            genanki.Note(
                model=missing_model,
                fields=["nonexistent-uid-999", "你", "ni3", "ты", "ты", "Урок 1"],
                guid=genanki.guid_for("chinese-ru", "nonexistent-uid-999"),
            )
        )
        genanki.Package([missing_deck]).write_to_file(str(missing_pkg))
        import_pkg(col4, missing_pkg)
        for cid in col4.find_cards('"UID:nonexistent-uid-999"'):
            card = col4.get_card(cid)
            card.type = card.queue = 2
            card.reps = 3
            col4.update_card(card)
        import_pkg(col4, DECKS_DIR / "chinese-ru.apkg")
        msg = migrate_progress(col4, dry_run=True, allow_missing=True)
        assert "совпадений в новой колоде — 0" in msg
        assert "без пары в новой колоде — 2" in msg
    finally:
        col4.close()
