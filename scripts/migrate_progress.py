"""Перенос личного прогресса Anki со старой 6-польной колоды МФТИ (v1.x) на универсальную (v2.x).

Запуск в консоли отладки Anki Desktop (сначала сделайте резервную копию коллекции!):
    exec(open("/полный/путь/migrate_progress.py", encoding="utf-8").read())
    print(migrate_progress(mw.col, dry_run=True))   # 1. Проверить план
    print(migrate_progress(mw.col, dry_run=False))  # 2. Выполнить перенос
    mw.reset()
"""

from __future__ import annotations

import html
import re
import time
from dataclasses import dataclass

_HTML_TAG_RE = re.compile(r"<[^>]+>")

OLD_NOTETYPE_NAME = "Chinese RU Handwriting"
NEW_NOTETYPE_NAME = "Китайский МФТИ A1 [7b9e6c14]"


@dataclass(frozen=True)
class CardMapping:
    uid: str
    ordinal: int
    old_cid: int
    new_cid: int
    revlog_count: int


def _find_notetype_id(col, name: str) -> int:
    nt = col.models.by_name(name)
    if nt is None:
        raise ValueError(f"Тип записей {name!r} не найден в коллекции")
    return int(nt["id"])


def _template_names(col, mid: int) -> list[str]:
    nt = col.models.get(mid)
    if nt is None:
        raise ValueError(f"Модель с ID {mid} не найдена")
    return [str(tmpl.get("name") or "").strip() for tmpl in (nt.get("tmpls") or [])]


def _validate_template_alignment(col, old_mid: int, new_mid: int) -> list[str]:
    old_tmpls = _template_names(col, old_mid)
    new_tmpls = _template_names(col, new_mid)
    if len(old_tmpls) != len(new_tmpls) or not old_tmpls:
        raise ValueError(
            f"Несовместимое число шаблонов карточек: старый тип {old_tmpls!r}, новый тип {new_tmpls!r}"
        )
    if old_tmpls != new_tmpls:
        raise ValueError(
            f"Порядок или названия шаблонов не совпадают ({old_tmpls!r} != {new_tmpls!r}); "
            "перенос остановлен, чтобы не перепутать направления Письмо и Перевод."
        )
    return new_tmpls


def _uid_field_index(col, mid: int) -> int:
    nt = col.models.get(mid)
    if nt is None:
        raise ValueError(f"Модель с ID {mid} не найдена")
    for idx, field in enumerate(nt["flds"]):
        if field["name"] == "UID":
            return idx
    raise ValueError(f"В типе записей {nt['name']!r} отсутствует поле 'UID'")


def _collect_cards_by_key(col, mid: int, label: str) -> dict[tuple[str, int], dict[str, object]]:
    uid_idx = _uid_field_index(col, mid)
    rows = col.db.all(
        "SELECT c.id, c.nid, c.ord, c.did, c.odid, c.type, c.queue, c.due, "
        "c.ivl, c.factor, c.reps, c.lapses, c.left, c.odue, c.flags, c.data, n.flds "
        "FROM cards c JOIN notes n ON n.id = c.nid WHERE n.mid = ?",
        mid,
    )
    mapping: dict[tuple[str, int], dict[str, object]] = {}
    duplicates: list[tuple[str, int]] = []
    for row in rows:
        parts = row[16].split("\x1f")
        if uid_idx >= len(parts):
            continue
        uid = html.unescape(_HTML_TAG_RE.sub("", parts[uid_idx])).strip()
        key = (uid, int(row[2]))
        if key in mapping:
            duplicates.append(key)
            continue
        mapping[key] = {
            "cid": int(row[0]),
            "nid": int(row[1]),
            "ord": int(row[2]),
            "did": int(row[3]),
            "odid": int(row[4]),
            "type": int(row[5]),
            "queue": int(row[6]),
            "due": int(row[7]),
            "ivl": int(row[8]),
            "factor": int(row[9]),
            "reps": int(row[10]),
            "lapses": int(row[11]),
            "left": int(row[12]),
            "odue": int(row[13]),
            "flags": int(row[14]),
            "data": str(row[15]),
        }
    if duplicates:
        sample = ", ".join(f"{uid}:{ord_}" for uid, ord_ in sorted(duplicates)[:5])
        raise ValueError(f"Обнаружены дубликаты (UID, ord) в {label}: {sample}")
    return mapping


def _is_studied(card: dict[str, object], revlog_count: int) -> bool:
    raw_data = str(card["data"]).strip()
    has_data = raw_data not in ("", "{}")
    return (
        int(card["reps"]) > 0
        or int(card["type"]) != 0
        or int(card["queue"]) != 0
        or int(card["flags"]) != 0
        or has_data
        or revlog_count > 0
    )


def plan_progress_migration(
    col,
    *,
    old_notetype: str = OLD_NOTETYPE_NAME,
    new_notetype: str = NEW_NOTETYPE_NAME,
) -> tuple[list[CardMapping], list[tuple[str, int]]]:
    """Построить проверенный план переноса прогресса со старых карточек на новые."""
    if old_notetype == new_notetype:
        raise ValueError("Старый и новый типы записей должны различаться")
    old_mid = _find_notetype_id(col, old_notetype)
    new_mid = _find_notetype_id(col, new_notetype)
    _validate_template_alignment(col, old_mid, new_mid)

    old_cards = _collect_cards_by_key(col, old_mid, old_notetype)
    new_cards = _collect_cards_by_key(col, new_mid, new_notetype)

    revlog_counts: dict[int, int] = dict(
        col.db.all("SELECT cid, COUNT(*) FROM revlog GROUP BY cid")
    )

    # Предохранители: фильтрованные колоды и уже изученные новые карточки.
    filtered_old = [
        f"{uid}:{ord_}"
        for (uid, ord_), card in old_cards.items()
        if int(card["odid"]) != 0 and _is_studied(card, revlog_counts.get(int(card["cid"]), 0))
    ]
    if filtered_old:
        raise ValueError(
            "Верните изученные старые карточки из фильтрованных колод перед переносом: "
            + ", ".join(filtered_old[:5])
        )

    filtered_new = [
        f"{uid}:{ord_}"
        for (uid, ord_), card in new_cards.items()
        if int(card["odid"]) != 0
    ]
    if filtered_new:
        raise ValueError(
            "Новые карточки находятся в фильтрованных колодах: " + ", ".join(filtered_new[:5])
        )

    already_studied_new = [
        f"{uid}:{ord_}"
        for (uid, ord_), card in new_cards.items()
        if _is_studied(card, revlog_counts.get(int(card["cid"]), 0))
    ]
    if already_studied_new:
        raise ValueError(
            "В новой колоде уже есть изученные карточки или история (перенос остановлен, чтобы не затереть прогресс): "
            + ", ".join(already_studied_new[:5])
        )

    mappings: list[CardMapping] = []
    missing_in_new: list[tuple[str, int]] = []
    for key, old_card in sorted(old_cards.items()):
        old_cid = int(old_card["cid"])
        revs = int(revlog_counts.get(old_cid, 0))
        if not _is_studied(old_card, revs):
            continue
        new_card = new_cards.get(key)
        if new_card is None:
            missing_in_new.append(key)
            continue
        mappings.append(
            CardMapping(
                uid=key[0],
                ordinal=key[1],
                old_cid=old_cid,
                new_cid=int(new_card["cid"]),
                revlog_count=revs,
            )
        )
    return mappings, missing_in_new


def migrate_progress(
    col,
    *,
    old_notetype: str = OLD_NOTETYPE_NAME,
    new_notetype: str = NEW_NOTETYPE_NAME,
    dry_run: bool = True,
    allow_missing: bool = False,
) -> str:
    """Перенести расписание (включая FSRS data) и revlog со старой колоды на новую."""
    if dry_run:
        mappings, missing_in_new = plan_progress_migration(
            col,
            old_notetype=old_notetype,
            new_notetype=new_notetype,
        )
        if missing_in_new and not allow_missing:
            sample = ", ".join(f"{uid}:{ord_}" for uid, ord_ in missing_in_new[:10])
            raise ValueError(
                f"Не найдены соответствующие новые карточки для {len(missing_in_new)} изученных записей ({sample}). "
                "Проверьте импорт новой колоды или передайте allow_missing=True."
            )
        old_mid = _find_notetype_id(col, old_notetype)
        tmpl_names = _template_names(col, old_mid)
        total_revlogs = sum(item.revlog_count for item in mappings)
        if not mappings:
            if missing_in_new:
                return (
                    f"План переноса (dry-run): совпадений в новой колоде — 0, "
                    f"изученных карточек без пары в новой колоде — {len(missing_in_new)}."
                )
            return "Перенос не требуется: изученных карточек в старой колоде не найдено."
        return (
            f"План переноса (dry-run): карточек — {len(mappings)}, записей истории revlog — {total_revlogs}, "
            f"не найдено в новой колоде — {len(missing_in_new)}, шаблоны: {' | '.join(tmpl_names)}. "
            "Для выполнения вызовите migrate_progress(mw.col, dry_run=False)."
        )

    now = int(time.time())
    # Атомарная проверка и перенос внутри одного SAVEPOINT (защита от изменения
    # целевой карточки между проверкой и записью, а также от уже открытой транзакции).
    col.db.execute("SAVEPOINT hanzi_migrate")
    try:
        mappings, missing_in_new = plan_progress_migration(
            col,
            old_notetype=old_notetype,
            new_notetype=new_notetype,
        )
        if missing_in_new and not allow_missing:
            sample = ", ".join(f"{uid}:{ord_}" for uid, ord_ in missing_in_new[:10])
            raise ValueError(
                f"Не найдены соответствующие новые карточки для {len(missing_in_new)} изученных записей ({sample}). "
                "Проверьте импорт новой колоды или передайте allow_missing=True."
            )
        total_revlogs = sum(item.revlog_count for item in mappings)
        if not mappings:
            col.db.execute("RELEASE SAVEPOINT hanzi_migrate")
            if missing_in_new:
                return (
                    f"Перенос не выполнен: совпадений в новой колоде — 0, "
                    f"пропущено изученных карточек без пары — {len(missing_in_new)}."
                )
            return "Перенос не требуется: изученных карточек в старой колоде не найдено."

        old_mid = _find_notetype_id(col, old_notetype)
        old_cards = _collect_cards_by_key(col, old_mid, old_notetype)
        for item in mappings:
            old_card = old_cards[(item.uid, item.ordinal)]
            col.db.execute(
                "UPDATE cards SET mod = ?, usn = -1, type = ?, queue = ?, due = ?, "
                "ivl = ?, factor = ?, reps = ?, lapses = ?, left = ?, odue = 0, "
                "flags = ?, data = ? WHERE id = ?",
                now,
                old_card["type"],
                old_card["queue"],
                old_card["due"],
                old_card["ivl"],
                old_card["factor"],
                old_card["reps"],
                old_card["lapses"],
                old_card["left"],
                old_card["flags"],
                old_card["data"],
                item.new_cid,
            )
            if item.revlog_count:
                col.db.execute(
                    "UPDATE revlog SET cid = ?, usn = -1 WHERE cid = ?",
                    item.new_cid,
                    item.old_cid,
                )
            col.db.execute(
                "UPDATE cards SET mod = ?, usn = -1, queue = -1 WHERE id = ?",
                now,
                item.old_cid,
            )
        col.db.execute("RELEASE SAVEPOINT hanzi_migrate")
    except Exception:
        col.db.execute("ROLLBACK TO SAVEPOINT hanzi_migrate")
        col.db.execute("RELEASE SAVEPOINT hanzi_migrate")
        raise

    schema_warn = ""
    if hasattr(col, "mod_schema"):
        try:
            col.mod_schema(check=False)
        except Exception as exc:  # noqa: BLE001
            schema_warn = (
                f" Внимание: не удалось автоматически пометить схему для полной синхронизации ({exc}) — "
                "принудительно выберите «Принудительная полная синхронизация» в настройках Anki."
            )

    skipped_note = f", пропущено (нет в новой колоде) — {len(missing_in_new)}" if missing_in_new else ""
    return (
        f"Перенос завершён: карточек — {len(mappings)}, записей истории revlog — {total_revlogs}{skipped_note}. "
        "Проверьте карточки в Anki. Если используете AnkiWeb, выполните полную одностороннюю выгрузку "
        "коллекции (Upload to AnkiWeb) с этого компьютера, а на остальных устройствах выберите Download from AnkiWeb "
        "(обычная синхронизация не перепривязывает уже синхронизированные записи revlog)."
        + schema_warn
    )
