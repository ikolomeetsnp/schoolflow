import unittest
import tempfile
from pathlib import Path
from datetime import timedelta
import store
from app import create_app


class ScheduleTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"test.db"
        self.c=store.connect(self.path)
        store.init(self.c)
        self.r1=store.one(self.c,"SELECT * FROM requests WHERE id=1")
        self.r2=store.one(self.c,"SELECT * FROM requests WHERE id=2")
        self.g=store.lesson(self.c,self.r1["source_id"])
        self.i=store.lesson(self.c,self.r2["source_id"])

    def tearDown(self):
        self.c.close()
        self.temp.cleanup()

    def atomic(self,fn,*args,**kwargs):
        with store.transaction(self.c):
            return fn(self.c,*args,**kwargs)

    def test_seed_no_overlaps(self):
        for l in store.rows(self.c,"SELECT * FROM lessons"):
            self.assertEqual([],store.conflicts(self.c,l["teacher_id"],store.active_students(self.c,l["id"]),l["start"],l["duration"],ignore=(l["id"],)), l)

    def test_four_subjects_two_teachers_and_no_topic(self):
        names={r["name"]:r["subject"] for r in store.state(self.c)["teachers"]}
        self.assertEqual(len(names),8)
        self.assertEqual(set(names.values()),{"ОГЭ Информатика","ОГЭ Химия","ОГЭ Математика","ОГЭ Русский Язык"})
        for subject in set(names.values()):
            self.assertEqual(2,list(names.values()).count(subject))
        self.assertNotIn("topic",{r["name"] for r in store.rows(self.c,"PRAGMA table_info(lessons)")})
        self.assertNotIn("topic",store.state(self.c)["requests"][0])

    def test_weekly_workload_group_names_and_student_subjects(self):
        st=store.state(self.c)
        self.assertEqual(16,len(st["groups"]))
        self.assertEqual(40,len(st["students"]))
        self.assertEqual(32,len(st["templates"]))
        for t in st["teachers"]:
            slots=[x for x in st["templates"] if x["teacher_id"]==t["id"]]
            self.assertEqual(2,sum(x["kind"]=="group" for x in slots))
            self.assertEqual(2,sum(x["kind"]=="individual" for x in slots))
        weekdays=["понедельник","вторник","среда","четверг","пятница","суббота","воскресенье"]
        for group in st["groups"]:
            slots=[x for x in st["templates"] if x["group_id"]==group["id"]]
            self.assertEqual(1,len(slots))
            x=slots[0];self.assertIn(weekdays[x["weekday"]],group["name"])
            self.assertIn(f"{x['minutes']//60:02d}:{x['minutes']%60:02d}",group["name"])
            self.assertEqual(4,sum(m["group_id"]==group["id"] for m in st["members"]))
        for student in st["students"]:
            sid=student["id"]
            group_ids={m["group_id"] for m in st["members"] if m["student_id"]==sid}
            subjects={g["subject"] for g in st["groups"] if g["id"] in group_ids}
            subjects.update(t["subject"] for t in st["templates"] if t["student_id"]==sid)
            self.assertEqual(2,len(subjects))

    def test_distant_week_repeats_once(self):
        seed=store.state(self.c)["seed_week"]
        later=(store.week_date(seed)+timedelta(days=70)).isoformat()
        def signature(week):
            end=(store.week_date(week)+timedelta(days=7)).isoformat()
            return sorted((l["template_id"],store.parse(l["start"]).weekday(),l["start"][11:],l["duration"],tuple(store.active_students(self.c,l["id"])))
                          for l in store.rows(self.c,"SELECT * FROM lessons WHERE start>=? AND start<?",(week,end)))
        expected=signature(seed)
        self.atomic(store.ensure_week,later)
        self.atomic(store.ensure_week,later)
        self.assertEqual(32,len(expected))
        self.assertEqual(expected,signature(later))

    def test_future_move_generates_baseline_before_checking(self):
        later=store.parse(self.i["start"])+timedelta(days=70)
        collision=store.stamp(later)
        with self.assertRaises(store.RuleError):
            self.atomic(store.resolve,2,"move",True,start=collision)
        chosen=store.stamp(later.replace(hour=9,minute=0))
        template=self.i["template_id"];orig=self.i["occurrence_date"]
        self.atomic(store.resolve,2,"move",True,start=chosen)
        self.assertEqual(chosen,store.lesson(self.c,self.i["id"])["start"])
        self.assertEqual(orig,store.lesson(self.c,self.i["id"])["occurrence_date"])
        self.assertIsNotNone(store.one(self.c,"SELECT id FROM lessons WHERE template_id=? AND start=?",(template,collision)))
        self.atomic(store.ensure_week,store.monday_of(store.parse(self.i["start"]).date()).isoformat())
        self.assertEqual(1,len(store.rows(self.c,"SELECT id FROM lessons WHERE template_id=? AND occurrence_date=?",(template,orig))))
        self.atomic(store.undo,2)
        self.assertEqual(self.i["start"],store.lesson(self.c,self.i["id"])["start"])

    def test_group_calendar_future_and_teacher_initiator(self):
        rid=self.atomic(store.create_request,self.g["id"],2,"teacher","Заявка от преподавателя на ученика")
        later=(store.week_date(store.state(self.c)["seed_week"])+timedelta(days=42)).isoformat()
        d=self.atomic(store.availability,rid,later,"group")
        options=[e for e in d["events"] if e["candidate"]]
        self.assertEqual(3,len(options))
        self.assertTrue(all(g["subject"]==self.g["subject"] and g["group_id"]!=self.g["group_id"] for g in options))
        self.assertTrue(any(g["same_teacher"] and g["eligible"] for g in options))
        target=next(g for g in options if not g["same_teacher"] and g["eligible"])
        with self.assertRaisesRegex(store.RuleError,"согласовать замену"):
            self.atomic(store.resolve,rid,"group",True,target=target["id"])
        self.atomic(store.resolve,rid,"group",True,target=target["id"],allow_other=True)
        self.assertIn(2,store.active_students(self.c,target["id"]))
        self.assertNotIn(2,store.active_students(self.c,self.g["id"]))
        next_week=(store.week_date(later)+timedelta(days=7)).isoformat()
        self.atomic(store.ensure_week,next_week)
        next_occurrence=store.one(self.c,"SELECT id FROM lessons WHERE template_id=? AND occurrence_date=?",(target["template_id"],(store.parse(target["start"]).date()+timedelta(days=7)).isoformat()))
        self.assertNotIn(2,store.active_students(self.c,next_occurrence["id"]))

    def test_wrong_subject_cannot_be_substituted(self):
        target=next(l["id"] for l in store.state(self.c)["lessons"] if l["kind"]=="group" and l["subject"]!=self.g["subject"] and l["start"]>=store.state(self.c)["seed_week"])
        with self.assertRaisesRegex(store.RuleError,"Предмет должен совпадать"):
            self.atomic(store.resolve,1,"group",True,target=target,allow_other=True)

    def test_exact_durations(self):
        for l in store.state(self.c)["lessons"]:
            self.assertEqual(90 if l["kind"]=="group" else 60,l["duration"])
        with self.assertRaises(store.RuleError):
            self.atomic(store.add_lesson,1,None,self.g["subject"],"individual",self.g["start"],45,[1])

    def test_makeup_is_sixty_minutes_and_fits_before_group(self):
        start=store.stamp(store.parse(self.g["start"])-timedelta(minutes=60))
        self.assertIn(start,self.atomic(store.suggestions,1)["times"])
        self.assertTrue(store.conflicts(self.c,self.g["teacher_id"],[],start,90))
        self.atomic(store.resolve,1,"makeup",True,start=start)
        target=store.one(self.c,"SELECT target_id FROM requests WHERE id=1")["target_id"]
        self.assertEqual(60,store.lesson(self.c,target)["duration"])
        self.assertEqual(90,store.lesson(self.c,self.g["id"])["duration"])

    def test_availability_group_filters_and_checks_roles(self):
        week=store.state(self.c)["seed_week"]
        result=store.availability(self.c,1,week)
        self.assertEqual(60,result["duration"])
        self.assertEqual(30,result["step"])
        source=next(e for e in result["events"] if e["source"])
        self.assertEqual(self.g["id"],source["id"])
        self.assertTrue(source["teacher_busy"])
        self.assertFalse(source["student_busy"])
        for e in result["events"]:
            self.assertTrue(e["source"] or e["teacher_busy"] or e["student_busy"])
            self.assertTrue(e["teacher_id"]==self.g["teacher_id"] or 1 in store.active_students(self.c,e["id"]))
        self.assertTrue(any(e["student_busy"] and not e["teacher_busy"] for e in result["events"]))
        self.assertNotIn(self.g["start"],result["starts"])
        self.assertNotIn(store.stamp(store.parse(self.g["start"])-timedelta(minutes=30)),result["starts"])
        self.assertIn(store.stamp(store.parse(self.g["start"])-timedelta(minutes=60)),result["starts"])
        student_event=next(e for e in result["events"] if e["student_busy"] and not e["teacher_busy"])
        self.assertNotIn(student_event["start"],result["starts"])

    def test_availability_individual_releases_source_interval(self):
        result=store.availability(self.c,2,store.state(self.c)["seed_week"])
        src=next(e for e in result["events"] if e["source"])
        self.assertFalse(src["teacher_busy"])
        self.assertFalse(src["student_busy"])
        self.assertNotIn(self.i["start"],result["starts"])
        self.assertIn(store.stamp(store.parse(self.i["start"])+timedelta(minutes=30)),result["starts"])

    def test_availability_api_validates_week(self):
        app=create_app(self.path)
        with app.test_client() as client:
            w=store.state(self.c)["seed_week"]
            response=client.get("/api/requests/1/availability?week="+w)
            self.assertEqual(200,response.status_code)
            self.assertTrue(response.json["starts"])
            self.assertEqual(400,client.get("/api/requests/1/availability?week=bad").status_code)
            d=(store.parse(w+"T12:00")+timedelta(days=1)).date().isoformat()
            self.assertEqual(400,client.get("/api/requests/1/availability?week="+d).status_code)

    def test_seed_stable(self):
        before=store.state(self.c)
        store.init(self.c)
        self.assertEqual(before["lessons"],store.state(self.c)["lessons"])

    def test_group_prioritizes_own_teacher(self):
        groups=self.atomic(store.suggestions,1)["groups"]
        self.assertTrue(groups[0]["same_teacher"])
        self.assertTrue(all(g["subject"]==self.g["subject"] for g in groups))
        flags=[not g["same_teacher"] for g in groups]
        self.assertEqual(flags,sorted(flags))

    def test_group_transfer_and_undo_preserves_membership(self):
        target=self.atomic(store.suggestions,1)["groups"][0]["id"]
        before=store.rows(self.c,"SELECT * FROM group_members")
        self.atomic(store.resolve,1,"group",True,target=target)
        self.assertNotIn(1,store.active_students(self.c,self.g["id"]))
        self.assertIn(1,store.active_students(self.c,target))
        self.assertEqual(self.g["start"],store.lesson(self.c,self.g["id"])["start"])
        self.assertEqual(before,store.rows(self.c,"SELECT * FROM group_members"))
        self.atomic(store.undo,1)
        self.assertIn(1,store.active_students(self.c,self.g["id"]))
        self.assertNotIn(1,store.active_students(self.c,target))

    def test_other_teacher_requires_confirmation(self):
        d=self.atomic(store.availability,1,store.state(self.c)["seed_week"],"group")
        target=next(g["id"] for g in d["events"] if g["candidate"] and g["eligible"] and not g["same_teacher"])
        with self.assertRaises(store.RuleError):
            self.atomic(store.resolve,1,"group",True,target=target)
        self.atomic(store.resolve,1,"group",True,target=target,allow_other=True)

    def test_makeup_teacher_not_released(self):
        start=store.stamp(store.parse(self.g["start"])+timedelta(minutes=15))
        with self.assertRaisesRegex(store.RuleError,"Преподаватель занят"):
            self.atomic(store.resolve,1,"makeup",True,start=start)

    def test_makeup_then_undo(self):
        start=self.atomic(store.suggestions,1)["times"][0]
        before=len(store.state(self.c)["lessons"])
        self.atomic(store.resolve,1,"makeup",True,start=start)
        self.assertEqual(before+1,len(store.state(self.c)["lessons"]))
        self.assertNotIn(1,store.active_students(self.c,self.g["id"]))
        self.atomic(store.undo,1)
        self.assertEqual(before,len(store.state(self.c)["lessons"]))
        self.assertIn(1,store.active_students(self.c,self.g["id"]))

    def temp_target(self,start=None):
        start=start or store.stamp(store.parse(self.g["start"]).replace(hour=9,minute=0))
        self.atomic(store.resolve,1,"temp_group",True,start=start)
        return store.one(self.c,"SELECT target_id FROM requests WHERE id=1")["target_id"]

    def group_request(self,sid=2,source=None):
        return self.atomic(store.create_request,source or self.g["id"],sid,"student","Разовая отработка")

    def test_temp_group_creates_nonrecurring_ninety_minute_lesson(self):
        before=store.state(self.c)
        tid=self.temp_target()
        t=store.lesson(self.c,tid)
        self.assertEqual("group",t["kind"])
        self.assertEqual(90,t["duration"])
        self.assertIsNone(t["group_id"])
        self.assertIsNone(t["template_id"])
        self.assertIsNone(t["parent_lesson_id"])
        self.assertEqual([1],store.active_students(self.c,tid))
        self.assertNotIn(1,store.active_students(self.c,self.g["id"]))
        self.assertEqual([2,3,4],store.active_students(self.c,self.g["id"]))
        st=store.state(self.c)
        self.assertEqual(before["groups"],st["groups"])
        self.assertEqual(before["members"],st["members"])
        self.assertEqual(before["templates"],st["templates"])
        visible=next(l for l in st["lessons"] if l["id"]==tid)
        self.assertTrue(visible["temporary"])
        self.assertEqual(6,visible["capacity"])
        later=(store.week_date(st["seed_week"])+timedelta(days=70)).isoformat()
        self.atomic(store.ensure_week,later)
        self.assertEqual(1,len(store.rows(self.c,"SELECT * FROM lessons WHERE kind='group' AND group_id IS NULL")))

    def test_temp_group_duration_availability_and_conflict(self):
        week=store.state(self.c)["seed_week"]
        result=self.atomic(store.availability,1,week,"temp_group")
        self.assertEqual(90,result["duration"])
        # 60 minutes before the regular group is enough only for individual makeup.
        start=store.stamp(store.parse(self.g["start"])-timedelta(minutes=60))
        self.assertNotIn(start,result["starts"])
        with self.assertRaisesRegex(store.RuleError,"Преподаватель занят"):
            self.atomic(store.resolve,1,"temp_group",True,start=start)
        self.assertEqual("open",store.one(self.c,"SELECT status FROM requests WHERE id=1")["status"])

    def test_temp_group_join_and_undo_both_orders(self):
        tid=self.temp_target()
        rid=self.group_request()
        result=self.atomic(store.availability,rid,store.state(self.c)["seed_week"],"temp_group")
        candidate=next(e for e in result["events"] if e["id"]==tid)
        self.assertTrue(candidate["candidate"])
        self.assertTrue(candidate["eligible"])
        self.assertEqual(1,candidate["occupied"])
        self.assertEqual(6,candidate["capacity"])
        self.assertNotIn(candidate["start"],result["starts"])
        self.atomic(store.resolve,rid,"group",True,target=tid)
        self.assertEqual([1,2],store.active_students(self.c,tid))
        # The creator can cancel first without deleting the other pupil's lesson.
        self.atomic(store.undo,1)
        self.assertEqual([2],store.active_students(self.c,tid))
        self.assertIn(1,store.active_students(self.c,self.g["id"]))
        self.atomic(store.undo,rid)
        self.assertIsNone(store.one(self.c,"SELECT id FROM lessons WHERE id=?",(tid,)))
        self.assertEqual([1,2,3,4],store.active_students(self.c,self.g["id"]))
        # Conversely the joiner can cancel first.
        r1=self.group_request(1)
        r2=self.group_request(2)
        self.atomic(store.resolve,r1,"temp_group",True,start=store.stamp(store.parse(self.g["start"]).replace(hour=9,minute=0)))
        tid=store.one(self.c,"SELECT target_id FROM requests WHERE id=?",(r1,))["target_id"]
        self.atomic(store.resolve,r2,"group",True,target=tid)
        self.atomic(store.undo,r2)
        self.assertEqual([1],store.active_students(self.c,tid))
        self.atomic(store.undo,r1)
        self.assertIsNone(store.one(self.c,"SELECT id FROM lessons WHERE id=?",(tid,)))

    def test_temp_group_other_teacher_and_subject(self):
        tid=self.temp_target()
        other=next(l for l in store.state(self.c)["lessons"] if l["kind"]=="group" and l["group_id"] and l["subject"]==self.g["subject"] and l["teacher_id"]!=self.g["teacher_id"] and l["start"]>=store.state(self.c)["seed_week"])
        sid=store.active_students(self.c,other["id"])[0]
        rid=self.group_request(sid,other["id"])
        with self.assertRaisesRegex(store.RuleError,"согласовать замену"):
            self.atomic(store.resolve,rid,"group",True,target=tid)
        self.atomic(store.resolve,rid,"group",True,target=tid,allow_other=True)
        self.assertIn(sid,store.active_students(self.c,tid))
        wrong=next(l for l in store.state(self.c)["lessons"] if l["kind"]=="group" and l["group_id"] and l["subject"]!=self.g["subject"] and l["start"]>=store.state(self.c)["seed_week"])
        rid=self.group_request(store.active_students(self.c,wrong["id"])[0],wrong["id"])
        with self.assertRaisesRegex(store.RuleError,"Предмет должен совпадать"):
            self.atomic(store.resolve,rid,"group",True,target=tid,allow_other=True)

    def test_temp_group_individuals_cannot_join_or_create(self):
        tid=self.temp_target()
        week=store.state(self.c)["seed_week"]
        for mode in ("group","temp_group"):
            with self.assertRaises(store.RuleError):
                self.atomic(store.availability,2,week,mode)
            with self.assertRaises(store.RuleError):
                self.atomic(store.resolve,2,mode,True,start="2090-01-01T10:00",target=tid,allow_other=True)
        with self.assertRaisesRegex(store.RuleError,"разовая отработка"):
            self.atomic(store.create_request,tid,1,"student","Снова перенести")
        self.assertEqual("open",store.one(self.c,"SELECT status FROM requests WHERE id=2")["status"])

    def test_temp_group_capacity_and_join_conflict(self):
        tid=self.temp_target()
        t=store.lesson(self.c,tid)
        rid=self.group_request()
        # A conflicting lesson of the pupil (not the teacher) must block joining.
        collision=self.atomic(store.add_lesson,4,None,"ОГЭ Русский Язык","individual",t["start"],60,[2])
        with self.assertRaisesRegex(store.RuleError,"занят"):
            self.atomic(store.resolve,rid,"group",True,target=tid)
        with store.transaction(self.c):
            self.c.execute("DELETE FROM participants WHERE lesson_id=?",(collision,))
            self.c.execute("DELETE FROM lessons WHERE id=?",(collision,))
            self.c.executemany("INSERT INTO participants VALUES(?,?,'active')",[(tid,sid) for sid in (5,6,7,8,9)])
        with self.assertRaisesRegex(store.RuleError,"свободных мест"):
            self.atomic(store.resolve,rid,"group",True,target=tid)
        self.assertIn(2,store.active_students(self.c,self.g["id"]))

    def test_temp_group_api_persistence(self):
        app=create_app(self.path)
        week=store.state(self.c)["seed_week"]
        with app.test_client() as client:
            response=client.get("/api/requests/1/availability?week="+week+"&mode=temp_group")
            self.assertEqual(90,response.json["duration"])
            start=response.json["starts"][0]
            self.assertEqual(200,client.post("/api/requests/1/resolve",json={"mode":"temp_group","confirmed":True,"start":start}).status_code)
        restarted=create_app(self.path)
        with restarted.test_client() as client:
            st=client.get("/api/state").json
            group=next(l for l in st["lessons"] if l["temporary"])
            self.assertEqual(start,group["start"])
            self.assertEqual(90,group["duration"])

    def test_partial_conflict_and_boundary(self):
        start=store.stamp(store.parse(self.g["start"])+timedelta(minutes=45))
        self.assertTrue(store.conflicts(self.c,self.g["teacher_id"],[],start,60))
        end=store.stamp(store.end_of(self.g))
        self.assertEqual([],store.conflicts(self.c,self.g["teacher_id"],[],end,30))

    def test_student_conflict_with_other_teacher(self):
        self.assertTrue(store.conflicts(self.c,4,[1],self.g["start"],30))

    def test_move_retains_id_and_undo(self):
        start=self.atomic(store.suggestions,2)["times"][0]
        self.atomic(store.resolve,2,"move",True,start=start)
        self.assertEqual(start,store.lesson(self.c,self.i["id"])["start"])
        self.atomic(store.undo,2)
        self.assertEqual(self.i["start"],store.lesson(self.c,self.i["id"])["start"])

    def test_confirmation_and_past(self):
        with self.assertRaises(store.RuleError):
            self.atomic(store.resolve,2,"move",False,start=self.atomic(store.suggestions,2)["times"][0])
        with self.assertRaises(store.RuleError):
            self.atomic(store.resolve,2,"move",True,start="2000-01-01T10:00")

    def test_duplicate_and_invalid_student(self):
        for sid in (1,14):
            with self.assertRaises(store.RuleError):
                self.atomic(store.create_request,self.g["id"],sid,"student","Повтор")

    def test_closed_request_cannot_repeat(self):
        self.atomic(store.cancel,1)
        with self.assertRaises(store.RuleError):
            self.atomic(store.resolve,1,"makeup",True,start=self.g["start"])

    def test_capacity_is_rechecked(self):
        target=self.atomic(store.suggestions,1)["groups"][0]["id"]
        group=store.lesson(self.c,target)["group_id"]
        with store.transaction(self.c):
            self.c.execute("UPDATE groups_ SET capacity=4 WHERE id=?",(group,))
        with self.assertRaisesRegex(store.RuleError,"свободных мест"):
            self.atomic(store.resolve,1,"group",True,target=target)

    def test_stale_suggestion_rechecked(self):
        start=self.atomic(store.suggestions,2)["times"][0]
        self.atomic(store.add_lesson,self.i["teacher_id"],None,self.i["subject"],"individual",start,60,[13])
        with self.assertRaises(store.RuleError):
            self.atomic(store.resolve,2,"move",True,start=start)

    def test_undo_rejects_conflict_atomically(self):
        start=self.atomic(store.suggestions,2)["times"][0]
        self.atomic(store.resolve,2,"move",True,start=start)
        # New lesson at the original time; rollback must keep resolution intact.
        self.atomic(store.add_lesson,self.i["teacher_id"],None,self.i["subject"],"individual",self.i["start"],60,[13])
        with self.assertRaises(store.RuleError):
            self.atomic(store.undo,2)
        self.assertEqual(start,store.lesson(self.c,self.i["id"])["start"])
        self.assertEqual("resolved",store.one(self.c,"SELECT status FROM requests WHERE id=2")["status"])

    def test_flask_api_and_persistence(self):
        app=create_app(self.path)
        with app.test_client() as client:
            self.assertEqual(200,client.get("/").status_code)
            self.assertEqual(200,client.get("/api/state").status_code)
            opts=client.get("/api/requests/2/suggestions").json
            res=client.post("/api/requests/2/resolve",json={"mode":"move","confirmed":True,"start":opts["times"][0]})
            self.assertEqual(200,res.status_code)
            res=client.post("/api/requests/2/resolve",json={"mode":"move","confirmed":True,"start":opts["times"][1]})
            self.assertEqual(400,res.status_code)
        restarted=create_app(self.path)
        with restarted.test_client() as client:
            item=next(r for r in client.get("/api/state").json["requests"] if r["id"]==2)
            self.assertEqual("resolved",item["status"])


if __name__=="__main__":
    unittest.main()
