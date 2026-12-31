from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
import unittest
from appointment_desk.store import Store,InputError,Conflict,Missing

DAY="2027-01-05"
class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"test.db";self.s=Store(self.path)
        self.a=self.s.add_service("Consultation",30)
        self.b=self.s.add_service("Workshop",60)
    def booking(self,start="09:00",day=DAY,service=None,client="Example"):
        return self.s.create(client,service or self.a,day,start)
    def test_adjacent_and_overlap(self):
        self.booking();self.booking("09:30")
        for start in ("09:00","09:05","09:25"):
            with self.assertRaises(Conflict):self.booking(start)
        self.assertNotIn("09:00",self.s.availability(DAY,self.a))
        self.assertIn("10:00",self.s.availability(DAY,self.a))
    def test_duration_and_hours(self):
        for time in ("08:55","17:35","18:00","9:00","09:03","99:99"):
            with self.assertRaises(InputError):self.booking(time)
        with self.assertRaises(InputError):self.booking("17:05",service=self.b)
        self.booking("17:30")
    def test_invalid_input(self):
        for day in ("2027-02-30","20270105","9999-12-31",None):
            with self.assertRaises(InputError):self.booking(day=day)
        for name in (""," ","x"*101,"hello\nworld",None):
            with self.assertRaises(InputError):self.booking(client=name)
        for duration in ("bad",0,7,481,True):
            with self.assertRaises(InputError):self.s.add_service("X",duration)
    def test_concurrent_only_one_booking(self):
        def work(i):
            try:return self.booking(client=f"client{i}")
            except Conflict:return None
        with ThreadPoolExecutor(max_workers=12) as ex:results=list(ex.map(work,range(12)))
        self.assertEqual(sum(x is not None for x in results),1)
        self.assertEqual(len(self.s.appointments(DAY)),1)
    def test_cancel_releases_slot_but_history_remains(self):
        i=self.booking();self.s.status(i,1,"cancelled")
        self.assertIn("09:00",self.s.availability(DAY,self.a))
        self.booking();self.assertEqual(self.s.get(i)["status"],"cancelled")
        self.assertEqual([x["action"] for x in self.s.history(i)],["cancelled","created"])
        with self.assertRaises(Conflict):self.s.status(i,2,"completed")
    def test_completed_no_show_preserve_slots(self):
        i=self.booking();self.s.status(i,1,"completed")
        j=self.booking("09:30");self.s.status(j,1,"no-show")
        with self.assertRaises(Conflict):self.booking("09:00")
        counts,busy=self.s.summary(DAY);self.assertEqual(busy,60)
        self.assertEqual(counts["completed"],1);self.assertEqual(counts["no-show"],1)
    def test_rescheduling_atomic_conflict_and_stale(self):
        i=self.booking();self.booking("10:00",service=self.b)
        with self.assertRaises(Conflict):self.s.reschedule(i,1,DAY,"10:30")
        self.assertEqual(self.s.get(i)["start_min"],540)
        self.assertEqual(len(self.s.history(i)),1)
        self.s.reschedule(i,1,DAY,"11:00")
        self.assertEqual(self.s.get(i)["end_min"],690)
        with self.assertRaises(Conflict):self.s.status(i,1,"cancelled")
        self.assertIn("09:00",self.s.availability(DAY,self.a))
    def test_archive_keeps_bookings(self):
        i=self.booking();self.s.archive_service(self.a)
        self.assertEqual(self.s.get(i)["service"],"Consultation")
        with self.assertRaises(InputError):self.booking("10:00")
        self.s.reschedule(i,1,DAY,"10:00")
    def test_reopen_and_literal_search(self):
        i=self.booking(client="O'Reilly_%")
        s=Store(self.path);self.assertEqual(s.get(i)["client"],"O'Reilly_%")
        self.assertEqual(len(s.appointments(query="_%")),1)
        self.assertEqual(s.appointments(query="' OR 1=1 --"),[])
        self.assertEqual(len(s.appointments(status="booked")),1)
        with self.assertRaises(Missing):s.get(999)
    def test_unique_service_and_rollback(self):
        with self.assertRaises(Conflict):self.s.add_service("Consultation",60)
        self.assertEqual(len(self.s.services()),2)
        self.assertEqual(self.s.appointments(),[])
