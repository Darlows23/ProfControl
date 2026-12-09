import tempfile
import unittest
from pathlib import Path

import sys
APP_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP_DIR))
import app as prof_app


class BimesterRecencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = prof_app.Database(Path(self.temp.name) / "notas_escolares.db")
        self.class_id = self.db.run("INSERT INTO classes(name) VALUES(?)", ("9º B",))
        self.student_id = self.db.run(
            "INSERT INTO students(class_id,name) VALUES(?,?)",
            (self.class_id, "Ana")
        )

    def tearDown(self):
        self.db.conn.close()
        self.temp.cleanup()

    def add_activity(self, bimester, name):
        return self.db.run(
            "INSERT INTO activities(class_id,bimester,name,kind,weight) VALUES(?,?,?,?,?)",
            (self.class_id, bimester, name, "regular", 1)
        )

    def test_defaults_to_first_when_no_bimester_has_records(self):
        self.assertEqual(self.db.latest_recorded_bimester(self.class_id), 1)

    def test_opens_only_bimester_with_records(self):
        self.add_activity(3, "Trabalho")
        self.assertEqual(self.db.latest_recorded_bimester(self.class_id), 3)

    def test_latest_grade_interaction_wins_between_recorded_bimesters(self):
        first = self.add_activity(1, "Prova 1")
        second = self.add_activity(2, "Prova 2")
        self.db.run(
            "INSERT INTO grades(activity_id,student_id,score) VALUES(?,?,?)",
            (first, self.student_id, 7)
        )
        self.db.run(
            "INSERT INTO grades(activity_id,student_id,score) VALUES(?,?,?)",
            (second, self.student_id, 8)
        )
        self.assertEqual(self.db.latest_recorded_bimester(self.class_id), 2)

        # Editar um lançamento antigo deve tornar aquele bimestre o mais recente.
        self.db.run(
            "UPDATE grades SET score=? WHERE activity_id=? AND student_id=?",
            (9, first, self.student_id)
        )
        self.assertEqual(self.db.latest_recorded_bimester(self.class_id), 1)

    def test_moving_activities_updates_recent_bimester_without_losing_grades(self):
        activity = self.add_activity(1, "Avaliação")
        self.db.run(
            "INSERT INTO grades(activity_id,student_id,score) VALUES(?,?,?)",
            (activity, self.student_id, 8.5)
        )
        self.db.move_activities_to_bimester(self.class_id, 1, 4)
        self.assertEqual(self.db.latest_recorded_bimester(self.class_id), 4)
        self.assertEqual(
            self.db.all("SELECT score FROM grades WHERE activity_id=?", (activity,)),
            [(8.5,)]
        )


if __name__ == "__main__":
    unittest.main()
