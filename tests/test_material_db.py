"""材料库结构升级、数值校验与按编号维护。"""
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import material_db  # noqa: E402

OLD_CABLE = """CREATE TABLE CableTable (id INTEGER INTEGER PRIMARY KEY, material TEXT, diameter FLOAT,
                                       unitWeight FLOAT, breakingForce FLOAT)"""


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = os.path.join(self.folder, "Cable.db")
        conn = sqlite3.connect(self.path)
        conn.execute(OLD_CABLE)
        rows = [("绳", d, 0.001 * d * d, 2.0 * d) for d in (3.0, 4.0, 5.0)]
        rows += [("绳", 6.0, 0.05, 0.0), ("绳", 4.0, 0.016, 8.0), ("?????", 8.0, 0.064, 16.0)]
        conn.executemany("INSERT INTO CableTable (material, diameter, unitWeight, breakingForce) VALUES (?,?,?,?)", rows)
        conn.commit()
        conn.close()
        self.conn = sqlite3.connect(self.path)
        self.addCleanup(self.conn.close)

    def test_upgrade_marks_missing_values_assigns_ids_and_keeps_column_order(self):
        self.assertTrue(material_db.migrate(self.conn, self.path))
        columns = [r[1] for r in self.conn.execute("PRAGMA table_info(CableTable)")]
        self.assertEqual(columns, ["id", "material", "diameter", "unitWeight", "breakingForce",
                                   "source", "confidence", "sourceDate", "note"])
        rows = self.conn.execute("SELECT * FROM CableTable ORDER BY id").fetchall()
        self.assertEqual([r[0] for r in rows], [1, 2, 3, 4, 5, 6])
        self.assertIsNone(rows[3][4])
        self.assertIn("重复", rows[1][8])
        self.assertIn("米重", rows[3][8])
        self.assertIn("乱码", rows[5][8])
        self.assertTrue(os.path.exists(self.path + ".v0.bak"))
        self.assertFalse(material_db.migrate(self.conn, self.path))
        new_id = self.conn.execute("INSERT INTO CableTable (material, diameter) VALUES ('x', 1)").lastrowid
        self.assertEqual(new_id, 7)

    def test_delete_and_provenance_act_on_one_record(self):
        material_db.migrate(self.conn, self.path)
        material_db.set_provenance(self.conn, "CableTable", 2, "样本 A", "厂家标称", "2026-01", "")
        row = self.conn.execute("SELECT * FROM CableTable WHERE id=2").fetchone()
        self.assertEqual(material_db.describe(row, 2), "绳 4（样本 A，厂家标称）")
        material_db.delete_by_id(self.conn, "CableTable", 2)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM CableTable WHERE diameter=4").fetchone()[0], 1)

    def test_input_validation(self):
        self.assertIsNone(material_db.parse_optional(" ", "克重"))
        self.assertEqual(material_db.parse_optional("0.6", "克重", 10), 0.6)
        for bad in ("abc", "0", "-1", "99", "inf"):
            with self.assertRaises(ValueError):
                material_db.parse_optional(bad, "克重", 10)
        with self.assertRaises(ValueError):
            material_db.parse_required("", "米重")


if __name__ == "__main__":
    unittest.main()
