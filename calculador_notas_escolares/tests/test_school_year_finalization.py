import tempfile
import unittest
from pathlib import Path

import sys
APP_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP_DIR))
import app as prof_app


class SchoolYearFinalizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = prof_app.Database(self.root / "notas_escolares.db")
        self.class_id = self.db.run(
            "INSERT INTO classes(name,school_year,subject) VALUES(?,?,?)",
            ("9º B", "2026", "História")
        )
        self.student_id = self.db.run(
            "INSERT INTO students(class_id,name,observation) VALUES(?,?,?)",
            (self.class_id, "Ana", "Participativa")
        )
        self.activity_id = self.db.run(
            "INSERT INTO activities(class_id,bimester,name,kind,weight) VALUES(?,?,?,?,?)",
            (self.class_id, 1, "Prova", "regular", 1)
        )
        self.db.run(
            "INSERT INTO grades(activity_id,student_id,score) VALUES(?,?,?)",
            (self.activity_id, self.student_id, 9)
        )
        self.db.run(
            "INSERT INTO closed_bimesters(class_id,class_name,bimester,school_year,closed_at,snapshot) VALUES(?,?,?,?,?,?)",
            (self.class_id, "9º B", 1, "2026", "2026-12-01", "{}")
        )
        self.db.run(
            "INSERT INTO reopened_bimesters(class_id,bimester,reopened_at) VALUES(?,?,?)",
            (self.class_id, 1, "2026-12-02")
        )
        self.db.run(
            "INSERT INTO app_settings(key,value) VALUES(?,?)",
            ("professor_name", "Professor Exemplo")
        )
        self.db.run(
            "INSERT INTO app_settings(key,value) VALUES(?,?)",
            ("subject", "História")
        )

    def tearDown(self):
        self.db.conn.close()
        self.temp.cleanup()

    def test_finalization_deletes_school_records_and_preserves_teacher(self):
        self.db.finalize_school_year()
        for table in (
            "classes", "students", "activities", "grades", "closed_bimesters",
            "reopened_bimesters", "bimester_activity"
        ):
            with self.subTest(table=table):
                self.assertEqual(self.db.all(f"SELECT COUNT(*) FROM {table}")[0][0], 0)
        self.assertEqual(
            self.db.all("SELECT key,value FROM app_settings"),
            [("professor_name", "Professor Exemplo")]
        )

    def test_finalization_resets_generated_ids(self):
        self.db.finalize_school_year()
        new_id = self.db.conn.execute("INSERT INTO classes(name) VALUES(?)", ("Nova turma",)).lastrowid
        self.assertEqual(new_id, 1)

    def test_cache_cleanup_removes_local_backups_and_update_cache(self):
        backup_dir = self.root / "backups"
        updates_dir = self.root / "updates"
        cache_dir = self.root / "cache"
        for folder in (backup_dir, updates_dir, cache_dir):
            folder.mkdir(exist_ok=True)
            (folder / "temporary.bin").write_bytes(b"temporary")
        errors = prof_app.clear_year_data_cache(self.root, backup_dir)
        self.assertEqual(errors, [])
        self.assertFalse(backup_dir.exists())
        self.assertFalse(updates_dir.exists())
        self.assertFalse(cache_dir.exists())


if __name__ == "__main__":
    unittest.main()
