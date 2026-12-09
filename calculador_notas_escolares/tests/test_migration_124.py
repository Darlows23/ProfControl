import json
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP_DIR))
import app as prof_app
import updater as prof_updater


class Migration124Tests(unittest.TestCase):
    def test_legacy_records_survive_additive_migration(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            db_path = root / "legacy.db"
            conn = sqlite3.connect(db_path)
            try:
                conn.executescript("""
                    CREATE TABLE classes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL,
                        school_year TEXT DEFAULT ''
                    );
                    CREATE TABLE students (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        class_id INTEGER NOT NULL,
                        name TEXT NOT NULL
                    );
                    CREATE TABLE activities (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        class_id INTEGER NOT NULL,
                        bimester INTEGER NOT NULL,
                        name TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        weight REAL NOT NULL DEFAULT 1,
                        max_vistos INTEGER,
                        UNIQUE(class_id, bimester, name)
                    );
                    CREATE TABLE grades (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        activity_id INTEGER NOT NULL,
                        student_id INTEGER NOT NULL,
                        score REAL,
                        vistos INTEGER,
                        UNIQUE(activity_id, student_id)
                    );
                    CREATE TABLE closed_bimesters (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        class_id INTEGER NOT NULL,
                        class_name TEXT NOT NULL,
                        bimester INTEGER NOT NULL,
                        school_year TEXT DEFAULT '',
                        closed_at TEXT NOT NULL,
                        snapshot TEXT NOT NULL
                    );
                """)
                old_snapshot = json.dumps({
                    "activities": [{"id": 4, "name": "Prova", "weight": 1, "kind": "regular"}],
                    "students": [{"id": 8, "name": "Ana", "observation": "Registro antigo", "grades": {}, "average": 8}]
                }, ensure_ascii=False)
                conn.execute("INSERT INTO classes(id,name,school_year) VALUES(1,'9º B','2026')")
                conn.execute("INSERT INTO students(id,class_id,name) VALUES(8,1,'Ana')")
                conn.execute("INSERT INTO activities(id,class_id,bimester,name,kind,weight,max_vistos) VALUES(4,1,1,'Prova','regular',2,NULL)")
                conn.execute("INSERT INTO grades(id,activity_id,student_id,score,vistos) VALUES(9,4,8,8.5,NULL)")
                conn.execute(
                    "INSERT INTO closed_bimesters(id,class_id,class_name,bimester,school_year,closed_at,snapshot) "
                    "VALUES(3,1,'9º B',1,'2026','01/12/2026',?)", (old_snapshot,)
                )
                conn.commit()
            finally:
                conn.close()

            db = prof_app.Database(db_path)
            try:
                self.assertEqual(db.all("SELECT id,name,school_year,subject FROM classes"), [(1, "9º B", "2026", "")])
                self.assertEqual(db.all("SELECT id,class_id,name,observation FROM students"), [(8, 1, "Ana", "")])
                self.assertEqual(db.all("SELECT id,class_id,bimester,name,kind,weight,max_vistos FROM activities"), [(4, 1, 1, "Prova", "regular", 2.0, None)])
                self.assertEqual(db.all("SELECT id,activity_id,student_id,score,vistos FROM grades"), [(9, 4, 8, 8.5, None)])
                stored = db.all("SELECT snapshot FROM closed_bimesters WHERE id=3")[0][0]
                self.assertEqual(stored, old_snapshot)
                self.assertEqual(db.all("SELECT value FROM app_settings WHERE key='professor_name'"), [])
            finally:
                db.conn.close()

            backups = list((root / "backups").glob("ProfControl_pre_migracao_*.db"))
            self.assertEqual(len(backups), 1)
            backup = sqlite3.connect(backups[0])
            try:
                self.assertEqual(backup.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                columns = {row[1] for row in backup.execute("PRAGMA table_info(classes)")}
                self.assertNotIn("subject", columns)
            finally:
                backup.close()

    def test_unlaunched_activities_count_as_zero_and_later_grade_replaces_zero(self):
        with tempfile.TemporaryDirectory() as temp:
            db = prof_app.Database(Path(temp) / "notas_escolares.db")
            try:
                class_id = db.run("INSERT INTO classes(name) VALUES(?)", ("9º B",))
                student_id = db.run("INSERT INTO students(class_id,name) VALUES(?,?)", (class_id, "Beatriz Barbosa"))
                activity_a = db.run("INSERT INTO activities(class_id,bimester,name,kind,weight) VALUES(?,?,?,?,?)",
                                    (class_id, 1, "Trabalho", "regular", 1))
                db.run("INSERT INTO activities(class_id,bimester,name,kind,weight) VALUES(?,?,?,?,?)",
                       (class_id, 1, "Prova", "regular", 1))
                db.run("INSERT INTO grades(activity_id,student_id,score) VALUES(?,?,?)", (activity_a, student_id, 8))
                self.assertEqual(db.average(student_id, class_id, 1), 4.0)
                activity_b = db.all("SELECT id FROM activities WHERE name='Prova'")[0][0]
                db.run("INSERT INTO grades(activity_id,student_id,score) VALUES(?,?,?)", (activity_b, student_id, 10))
                self.assertEqual(db.average(student_id, class_id, 1), 9.0)
            finally:
                db.conn.close()

    def test_move_bimester_preserves_activity_ids_and_grade_values(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            db = prof_app.Database(root / "notas_escolares.db")
            try:
                class_id = db.run("INSERT INTO classes(name) VALUES(?)", ("9º B",))
                student_id = db.run("INSERT INTO students(class_id,name) VALUES(?,?)", (class_id, "Ana"))
                activity_id = db.run("INSERT INTO activities(class_id,bimester,name,kind,weight) VALUES(?,?,?,?,?)",
                                     (class_id, 1, "Prova", "regular", 2))
                db.run("INSERT INTO grades(activity_id,student_id,score) VALUES(?,?,?)", (activity_id, student_id, 8.5))
                moved = db.move_activities_to_bimester(class_id, 1, 2)
                self.assertEqual(moved, 1)
                self.assertEqual(db.all("SELECT id,bimester FROM activities WHERE id=?", (activity_id,)), [(activity_id, 2)])
                self.assertEqual(db.all("SELECT activity_id,student_id,score,vistos FROM grades WHERE activity_id=?", (activity_id,)),
                                 [(activity_id, student_id, 8.5, None)])
                self.assertEqual(db.average(student_id, class_id, 2), 8.5)
                backups = list((root / "backups").glob("ProfControl_pre_alteracao_bimestre_*.db"))
                self.assertEqual(len(backups), 1)
                backup = sqlite3.connect(backups[0])
                try:
                    self.assertEqual(backup.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                    self.assertEqual(backup.execute("SELECT score FROM grades WHERE activity_id=?", (activity_id,)).fetchone()[0], 8.5)
                finally:
                    backup.close()
            finally:
                db.conn.close()

    def test_move_bimester_rejects_conflict_without_moving_anything(self):
        with tempfile.TemporaryDirectory() as temp:
            db = prof_app.Database(Path(temp) / "notas_escolares.db")
            try:
                class_id = db.run("INSERT INTO classes(name) VALUES(?)", ("9º B",))
                db.run("INSERT INTO activities(class_id,bimester,name,kind,weight) VALUES(?,?,?,?,?)",
                       (class_id, 1, "Prova", "regular", 1))
                db.run("INSERT INTO activities(class_id,bimester,name,kind,weight) VALUES(?,?,?,?,?)",
                       (class_id, 2, "Prova", "regular", 1))
                with self.assertRaises(ValueError):
                    db.move_activities_to_bimester(class_id, 1, 2)
                self.assertEqual(db.all("SELECT bimester FROM activities WHERE class_id=? ORDER BY bimester", (class_id,)),
                                 [(1,), (2,)])
            finally:
                db.conn.close()

    def test_updater_creates_verified_database_backup(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            db_path = root / "notas_escolares.db"
            conn = sqlite3.connect(db_path)
            try:
                conn.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, value TEXT)")
                conn.execute("INSERT INTO sample(value) VALUES('registro preservado')")
                conn.commit()
            finally:
                conn.close()

            backup = prof_updater.create_pre_update_database_backup(db_path, root / "backups")
            conn = sqlite3.connect(backup)
            try:
                self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(conn.execute("SELECT value FROM sample").fetchone()[0], "registro preservado")
            finally:
                conn.close()

    def test_updater_rejects_path_traversal_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "unsafe.zip"
            staging = root / "stage"
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr("../outside.txt", "não pode escapar")
            with self.assertRaises(RuntimeError):
                prof_updater.extract_and_validate(archive, staging)
            self.assertFalse((root / "outside.txt").exists())


if __name__ == "__main__":
    unittest.main()
