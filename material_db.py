"""材料库结构升级与数值校验。

版本 1：缺失数值由 0 改为空（NULL）；编号改为真正的自增主键；每条记录增加数据来源、可信度、日期、备注。
原有列的顺序不变（新列追加在最后），升级前把原文件备份为 <文件名>.v0.bak。
"""
import logging
import os
import shutil
import sqlite3
import statistics

SCHEMA_VERSION = 1
PROVENANCE_COLUMNS = ("source", "confidence", "sourceDate", "note")
PROVENANCE_HEADERS = ["数据来源", "可信度", "数据日期", "备注"]
CONFIDENCE_LEVELS = ("未核实", "实测", "厂家标称", "估算")

# 表名 → (建表列, 0 视为缺失的数值列, 规格键列)
TABLES = {
    "FilmTable": (
        (("manufacture", "TEXT"), ("material", "TEXT"), ("thickness", "REAL"), ("unitWeight", "REAL"),
         ("breakingForceWarp", "REAL"), ("breakingForceWeft", "REAL"), ("tearStrengthWarp", "REAL"),
         ("tearStrengthWeft", "REAL"), ("peelStrengthWarp", "REAL"), ("peelStrengthWeft", "REAL"),
         ("elongateWarp", "REAL"), ("elongateWeft", "REAL"), ("permeability", "REAL")),
        ("thickness", "unitWeight", "breakingForceWarp", "breakingForceWeft", "tearStrengthWarp", "tearStrengthWeft",
         "peelStrengthWarp", "peelStrengthWeft", "elongateWarp", "elongateWeft", "permeability"),
        ("manufacture", "material", "thickness", "unitWeight")),
    "CableTable": (
        (("material", "TEXT"), ("diameter", "REAL"), ("unitWeight", "REAL"), ("breakingForce", "REAL")),
        ("diameter", "unitWeight", "breakingForce"), ("material", "diameter")),
    "TubeTable": (
        (("material", "TEXT"), ("diameter", "REAL"), ("thickness", "REAL"), ("unitWeight", "REAL")),
        ("diameter", "thickness", "unitWeight"), ("material", "diameter", "thickness")),
}


def parse_optional(text, label, maximum=None):
    """输入框文本 → 正数或 None（留空）；非法时抛 ValueError（消息可直接显示）。"""
    cleaned = str(text or "").strip()
    if cleaned.upper() in ("", "NULL", "NONE", "—"):
        return None
    try:
        value = float(cleaned)
    except ValueError:
        raise ValueError(f"{label}不是数值：{cleaned}") from None
    if not value > 0 or value == float("inf"):
        raise ValueError(f"{label}必须大于 0；没有数据请留空")
    if maximum is not None and value > maximum:
        raise ValueError(f"{label}超出合理范围（≤ {maximum:g}）：{value:g}")
    return value


def parse_required(text, label, maximum=None):
    value = parse_optional(text, label, maximum)
    if value is None:
        raise ValueError(f"请填写{label}")
    return value


def _columns(conn, table):
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def _review_notes(rows, key_columns):
    """升级时给可疑记录加备注（不改数据）：{编号: 备注}。"""
    notes = {}

    def add(row_id, text):
        notes[row_id] = f"{notes[row_id]}；{text}" if row_id in notes else text

    seen = {}
    for row in rows:
        text = f"{row.get('material') or ''}{row.get('manufacture') or ''}"
        if "??" in text:
            add(row["id"], "名称乱码，需按原始资料重录")
        seen.setdefault(tuple(row.get(column) for column in key_columns), []).append(row["id"])
    for ids in seen.values():
        if len(ids) > 1:
            for row_id in ids:
                add(row_id, "与另一条记录规格重复，请核对")
    # 缆绳：同一材质的米重应大致与直径平方成正比
    groups = {}
    for row in rows:
        if "thickness" not in row and row.get("diameter") and row.get("unitWeight"):
            groups.setdefault(row["material"], []).append((row["id"], row["unitWeight"] / row["diameter"] ** 2))
    for items in groups.values():
        if len(items) < 4:
            continue
        median = statistics.median(value for _, value in items)
        for row_id, value in items:
            if abs(value / median - 1.0) > 0.15:
                add(row_id, f"米重与同系列规律相差 {value / median - 1.0:+.0%}，请核对")
    return notes


def _upgrade_table(conn, table):
    columns, numeric, key_columns = TABLES[table]
    existing = _columns(conn, table)
    names = [name for name, _ in columns]
    rows = []
    for index, values in enumerate(conn.execute(f"SELECT {', '.join(names)} FROM {table} ORDER BY rowid"), 1):
        row = dict(zip(names, values))
        for name in numeric:
            if row[name] in (0, "", "NULL", "None"):
                row[name] = None
        row["id"] = index
        rows.append(row)
    if "id" in existing:
        old_ids = [r[0] for r in conn.execute(f"SELECT id FROM {table} ORDER BY rowid")]
        if all(isinstance(i, int) for i in old_ids) and len(set(old_ids)) == len(old_ids):
            for row, old_id in zip(rows, old_ids):
                row["id"] = old_id
    notes = _review_notes(rows, key_columns)
    definition = ", ".join([f"{name} {kind}" for name, kind in columns])
    conn.execute(f"ALTER TABLE {table} RENAME TO {table}_old")
    conn.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, {definition}, "
                 "source TEXT, confidence TEXT, sourceDate TEXT, note TEXT)")
    all_names = ["id"] + names + list(PROVENANCE_COLUMNS)
    for row in rows:
        row.update(source=None, confidence=CONFIDENCE_LEVELS[0], sourceDate=None, note=notes.get(row["id"]))
        conn.execute(f"INSERT INTO {table} ({', '.join(all_names)}) VALUES ({', '.join('?' * len(all_names))})",
                     [row[name] for name in all_names])
    conn.execute(f"DROP TABLE {table}_old")


def migrate(conn, path=None):
    """把连接中的材料表升级到当前版本；已是当前版本或没有材料表时不做任何事。返回是否做了升级。"""
    if conn.execute("PRAGMA user_version").fetchone()[0] >= SCHEMA_VERSION:
        return False
    present = [name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'") if name in TABLES]
    if not present:
        return False
    if path and os.path.exists(path):
        backup = f"{path}.v0.bak"
        if not os.path.exists(backup):
            shutil.copy2(path, backup)
    conn.commit()
    try:
        conn.execute("BEGIN")
        for table in present:
            _upgrade_table(conn, table)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        logging.exception("材料库升级失败，保留原结构：%s", path)
        raise
    return True


def set_provenance(conn, table, row_id, source, confidence, source_date, note):
    if table not in TABLES:
        raise ValueError(f"未知的材料表：{table}")
    conn.execute(f"UPDATE {table} SET source=?, confidence=?, sourceDate=?, note=? WHERE id=?",
                 (source.strip() or None, confidence, source_date.strip() or None, note.strip() or None, row_id))
    conn.commit()


def delete_by_id(conn, table, row_id):
    if table not in TABLES:
        raise ValueError(f"未知的材料表：{table}")
    conn.execute(f"DELETE FROM {table} WHERE id=?", (row_id,))
    conn.commit()


def describe(row_values, key_count):
    """材料库一行 → “名称 规格（来源，可信度）”，用于记录计算所用数据的出处。

    row_values 为整行（含编号）；key_count 为编号之后组成名称的列数。
    """
    values = list(row_values)
    name = " ".join(f"{v:g}" if isinstance(v, float) else str(v) for v in values[1:1 + key_count] if v not in (None, ""))
    source, confidence = (values[-4], values[-3]) if len(values) > key_count + 4 else (None, None)
    return f"{name}（{source or '来源未记录'}，{confidence or CONFIDENCE_LEVELS[0]}）"
