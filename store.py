"""Данные и правила расписания. Все даты — локальное время школы."""
import sqlite3
from datetime import datetime, date, time, timedelta
from pathlib import Path
from contextlib import contextmanager

DB_PATH = Path(__file__).with_name("school-v04.db")
ACTIVE = "active"
GROUP_DURATION = 90
INDIVIDUAL_DURATION = 60
SLOT_STEP = 30
TEMP_GROUP_CAPACITY = 6
FMT = "%Y-%m-%dT%H:%M"


class RuleError(ValueError):
    pass


def now():
    return datetime.now()


def stamp(dt):
    return dt.strftime(FMT)


def parse(value):
    try:
        if not isinstance(value, str) or len(value) != 16:
            raise ValueError()
        return datetime.strptime(value, FMT)
    except ValueError:
        raise RuleError("Укажите корректные дату и время.")


def connect(path=DB_PATH):
    c = sqlite3.connect(path, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    return c


@contextmanager
def transaction(c):
    try:
        c.execute("BEGIN IMMEDIATE")
        yield
        c.commit()
    except Exception:
        c.rollback()
        raise


def rows(c, q, args=()):
    return [dict(row) for row in c.execute(q, args)]


def one(c, q, args=()):
    row = c.execute(q, args).fetchone()
    return dict(row) if row else None


def require(row, message):
    if not row:
        raise RuleError(message)
    return row


SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS teachers (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, subject TEXT NOT NULL, color TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS students (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS groups_ (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, subject TEXT NOT NULL,
 teacher_id INTEGER NOT NULL REFERENCES teachers(id), capacity INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS group_members (
 group_id INTEGER REFERENCES groups_(id), student_id INTEGER REFERENCES students(id),
 PRIMARY KEY(group_id,student_id)
);
CREATE TABLE IF NOT EXISTS recurring_slots (
 id INTEGER PRIMARY KEY, teacher_id INTEGER NOT NULL REFERENCES teachers(id),
 group_id INTEGER UNIQUE REFERENCES groups_(id), student_id INTEGER REFERENCES students(id),
 subject TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('group','individual')),
 weekday INTEGER NOT NULL CHECK(weekday BETWEEN 0 AND 6),
 minutes INTEGER NOT NULL CHECK(minutes BETWEEN 0 AND 1439),
 duration INTEGER NOT NULL CHECK((kind='group' AND duration=90) OR (kind='individual' AND duration=60)),
 CHECK((kind='group' AND group_id IS NOT NULL AND student_id IS NULL) OR
       (kind='individual' AND group_id IS NULL AND student_id IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS generated_weeks (week TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS lessons (
 id INTEGER PRIMARY KEY AUTOINCREMENT, teacher_id INTEGER NOT NULL REFERENCES teachers(id),
 group_id INTEGER REFERENCES groups_(id), subject TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('individual','group','makeup')),
 start TEXT NOT NULL, duration INTEGER NOT NULL CHECK((kind='group' AND duration=90) OR (kind IN ('individual','makeup') AND duration=60)),
 parent_lesson_id INTEGER REFERENCES lessons(id),
 template_id INTEGER REFERENCES recurring_slots(id), occurrence_date TEXT,
 UNIQUE(template_id,occurrence_date)
);
CREATE INDEX IF NOT EXISTS lessons_start ON lessons(start);
CREATE TABLE IF NOT EXISTS participants (
 lesson_id INTEGER NOT NULL REFERENCES lessons(id), student_id INTEGER NOT NULL REFERENCES students(id),
 status TEXT NOT NULL CHECK(status IN ('active','excused')),
 PRIMARY KEY(lesson_id,student_id)
);
CREATE TABLE IF NOT EXISTS requests (
 id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES lessons(id),
 student_id INTEGER NOT NULL REFERENCES students(id),
 initiator TEXT NOT NULL CHECK(initiator IN ('teacher','student')),
 reason TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('open','resolved','cancelled','undone')),
 created_at TEXT NOT NULL, resolution TEXT, target_id INTEGER,
 old_start TEXT, new_start TEXT, resolved_at TEXT, prior_target_status TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_per_student
 ON requests(source_id,student_id) WHERE status='open';
CREATE TABLE IF NOT EXISTS history (
 id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES requests(id),
 action TEXT NOT NULL, message TEXT NOT NULL, at TEXT NOT NULL
);
"""


def add_lesson(c, teacher, group, subject, kind, start, duration, students, parent=None, template=None, occurrence_date=None):
    if duration != (GROUP_DURATION if kind=="group" else INDIVIDUAL_DURATION):
        raise RuleError("Групповой урок длится 90 минут, индивидуальный — 60 минут.")
    lid = c.execute(
        "INSERT INTO lessons(teacher_id,group_id,subject,kind,start,duration,parent_lesson_id,template_id,occurrence_date) VALUES(?,?,?,?,?,?,?,?,?)",
        (teacher, group, subject, kind, start, duration, parent, template, occurrence_date)
    ).lastrowid
    c.executemany("INSERT INTO participants VALUES(?,?,'active')", [(lid, s) for s in students])
    return lid


def week_date(value):
    """Parse a Monday; limit only extreme dates, not the number of school weeks."""
    try:
        if not isinstance(value,str) or len(value)!=10:
            raise ValueError()
        d=date.fromisoformat(value)
        if d.weekday()!=0 or not 1<=d.year<=9998:
            raise ValueError()
        return d
    except (ValueError,OverflowError):
        raise RuleError("Выберите корректную неделю (понедельник).")


def monday_of(d):
    return d-timedelta(days=d.weekday())


def ensure_week(c,week):
    """Materialize one weekly timetable without ever recreating a moved occurrence.
    Call inside a transaction. The original occurrence date remains immutable.
    """
    d=week_date(week)
    first=one(c,"SELECT value FROM meta WHERE key='schedule_start'")["value"]
    if week<first or one(c,"SELECT week FROM generated_weeks WHERE week=?",(week,)):
        return d
    for template in rows(c,"SELECT * FROM recurring_slots ORDER BY id"):
        occurrence=d+timedelta(days=template["weekday"])
        minutes=template["minutes"]
        start=stamp(datetime.combine(occurrence,time(minutes//60,minutes%60)))
        if one(c,"SELECT id FROM lessons WHERE template_id=? AND occurrence_date=?",(template["id"],occurrence.isoformat())):
            continue
        students=[m["student_id"] for m in rows(c,"SELECT student_id FROM group_members WHERE group_id=?",(template["group_id"],))] if template["kind"]=="group" else [template["student_id"]]
        add_lesson(c,template["teacher_id"],template["group_id"],template["subject"],
                   template["kind"],start,template["duration"],students,
                   template=template["id"],occurrence_date=occurrence.isoformat())
    c.execute("INSERT INTO generated_weeks VALUES(?)",(week,))
    return d


def init(c):
    c.executescript(SCHEMA)
    with transaction(c):
        if one(c,"SELECT value FROM meta WHERE key='seed_week'"):
            return
        current=monday_of(date.today())
        seed=current+timedelta(days=7)
        c.executemany("INSERT INTO meta VALUES(?,?)",[("seed_week",seed.isoformat()),("schedule_start",current.isoformat())])
        teachers=[
            (1,"Павел Дуров","ОГЭ Информатика","#5469d4"),
            (2,"Уолтер Уайт","ОГЭ Химия","#008b83"),
            (3,"Сергей Голиков","ОГЭ Математика","#b66b23"),
            (4,"Руслан Мусаев","ОГЭ Русский Язык","#9261b7"),
            (5,"Дмитрий Иванов","ОГЭ Информатика","#3564a8"),
            (6,"Елена Кузнецова","ОГЭ Химия","#32876a"),
            (7,"Андрей Лебедев","ОГЭ Математика","#bd7954"),
            (8,"Ольга Смирнова","ОГЭ Русский Язык","#ae5b90"),
        ]
        c.executemany("INSERT INTO teachers VALUES(?,?,?,?)",teachers)
        names=[
            "Артём Смирнов","Софья Ким","Кирилл Иванов","Вероника Лебедева",
            "Максим Попов","Алина Морозова","Даниил Козлов","Дарья Сидорова",
            "Матвей Новиков","Екатерина Павлова","Тимур Орлов","Лиза Петрова",
            "Александр Васильев","Милана Зайцева","Ксения Волкова","Никита Романов",
            "Анна Белова","Ярослав Кузнецов","Полина Захарова","Иван Фёдоров",
            "Мария Соколова","Платон Громов","Виктория Власова","Илья Егоров",
            "Александра Макарова","Глеб Никитин","Анастасия Осипова","Артемий Титов",
            "Юлия Андреева","Михаил Гусев","Валерия Фомина","Дмитрий Алексеев",
            "Станислав Белов","Ева Степанова","Олег Борисов","Алёна Михайлова",
            "Роман Сергеев","Марк Ковалёв","Алиса Семёнова","Дарина Лукина",
        ]
        c.executemany("INSERT INTO students VALUES(?,?)",list(enumerate(names,1)))
        # Every pupil has exactly two distinct subjects. Each subject has 16 group
        # places and 4 individual places, all filled by different pupils.
        subject_students={
            "ОГЭ Информатика":list(range(1,21)),
            "ОГЭ Химия":list(range(1,11))+list(range(21,31)),
            "ОГЭ Математика":list(range(11,21))+list(range(31,41)),
            "ОГЭ Русский Язык":list(range(21,41)),
        }
        group_prefix={"ОГЭ Информатика":"Информатика ОГЭ","ОГЭ Химия":"Химия ОГЭ",
                      "ОГЭ Математика":"Математика ОГЭ","ОГЭ Русский Язык":"Русский язык ОГЭ"}
        weekdays=["понедельник","вторник","среда","четверг","пятница","суббота","воскресенье"]
        # Two group and two individual weekly slots for each teacher. A pupil
        # cannot attend chemistry & math simultaneously because these subjects
        # have disjoint enrollments (likewise informatics & Russian).
        timings={
            1:((0,15,0),(2,13,30),(4,15,0),(5,12,30)),
            5:((1,16,0),(5,11,0),(3,15,0),(6,13,0)),
            2:((1,14,30),(3,17,0),(2,16,0),(4,17,0)),
            6:((0,17,0),(6,11,0),(1,19,0),(5,15,30)),
            3:((1,14,30),(3,17,0),(2,16,0),(4,17,0)),
            7:((0,17,0),(6,11,0),(1,19,0),(5,15,30)),
            4:((0,15,0),(2,13,30),(4,15,0),(5,12,30)),
            8:((1,16,0),(5,11,0),(3,15,0),(6,13,0)),
        }
        group_id=0
        for tid,name,subject,color in teachers:
            pupils=subject_students[subject]
            second=tid>4
            group_start=8 if second else 0
            individual_start=18 if second else 16
            for i,(wd,h,m) in enumerate(timings[tid]):
                if i<2:
                    group_id+=1
                    gname=f"{group_prefix[subject]} {weekdays[wd]} {h:02d}:{m:02d}"
                    c.execute("INSERT INTO groups_ VALUES(?,?,?,?,?)",(group_id,gname,subject,tid,6))
                    members=pupils[group_start+i*4:group_start+i*4+4]
                    c.executemany("INSERT INTO group_members VALUES(?,?)",[(group_id,s) for s in members])
                    c.execute("INSERT INTO recurring_slots(teacher_id,group_id,subject,kind,weekday,minutes,duration) VALUES(?,?,?,'group',?,?,?)",
                              (tid,group_id,subject,wd,h*60+m,GROUP_DURATION))
                else:
                    student=pupils[individual_start+i-2]
                    c.execute("INSERT INTO recurring_slots(teacher_id,student_id,subject,kind,weekday,minutes,duration) VALUES(?,?,?,'individual',?,?,?)",
                              (tid,student,subject,wd,h*60+m,INDIVIDUAL_DURATION))
        # Seed the next full week first; current week is also available.
        ensure_week(c,seed.isoformat())
        ensure_week(c,current.isoformat())
        ensure_week(c,(seed+timedelta(days=7)).isoformat())
        g1=one(c,"SELECT id FROM lessons WHERE group_id=1 AND occurrence_date=?",
               (seed.isoformat(),))["id"]
        i1=one(c,"SELECT l.id,p.student_id FROM lessons l JOIN participants p ON p.lesson_id=l.id WHERE l.teacher_id=2 AND l.kind='individual' AND l.start>=? AND l.start<? ORDER BY l.start LIMIT 1",
               (seed.isoformat(),(seed+timedelta(days=7)).isoformat()))
        create_request(c,g1,1,"student","Не сможет прийти на занятие по семейным обстоятельствам.")
        create_request(c,i1["id"],i1["student_id"],"teacher","Преподаватель предложил согласовать другое время.")


def lesson(c, lid):
    return require(one(c,"SELECT * FROM lessons WHERE id=?",(lid,)), "Занятие не найдено.")


def is_temporary_group(l):
    """A one-off group has no permanent membership or recurring template."""
    return l["kind"] == "group" and l["group_id"] is None


def is_regular_group(l):
    return l["kind"] == "group" and l["group_id"] is not None


def group_capacity(c, l):
    return TEMP_GROUP_CAPACITY if is_temporary_group(l) else one(c,"SELECT capacity FROM groups_ WHERE id=?",(l["group_id"],))["capacity"]


def group_name(c, l):
    return "Разовая группа отработки" if is_temporary_group(l) else person_name(c,"groups_",l["group_id"])


def active_students(c, lid):
    return [r["student_id"] for r in rows(c,"SELECT student_id FROM participants WHERE lesson_id=? AND status='active'",(lid,))]


def person_name(c, table, i):
    return one(c, f"SELECT name FROM {table} WHERE id=?", (i,))["name"]


def end_of(l):
    return parse(l["start"])+timedelta(minutes=l["duration"])


def check_future(start):
    if parse(start) <= now():
        raise RuleError("Нельзя назначить занятие в прошлом или на текущий момент.")


def conflicts(c, teacher, students, start, duration, ignore=()):
    """Полуоткрытые интервалы: конец одного урока может совпадать с началом другого."""
    a=parse(start); b=a+timedelta(minutes=duration)
    problems=[]
    for l in rows(c,"SELECT * FROM lessons WHERE start>=? AND start<?",(a.date().isoformat(),stamp(b))):
        if l["id"] in ignore or not (a < end_of(l) and parse(l["start"]) < b):
            continue
        overlap = set(students) & set(active_students(c,l["id"]))
        if teacher and l["teacher_id"] == teacher:
            problems.append(f"Преподаватель занят: {l['subject']} ({l['start'][11:]}–{end_of(l):%H:%M}).")
        for s in sorted(overlap):
            problems.append(f"{person_name(c,'students',s)} занят(а): {l['subject']} ({l['start'][11:]}–{end_of(l):%H:%M}).")
    return list(dict.fromkeys(problems))


def reject_conflicts(*args, **kwargs):
    p=conflicts(*args, **kwargs)
    if p:
        raise RuleError(" ".join(p))


def log(c,rid,action,message):
    c.execute("INSERT INTO history(request_id,action,message,at) VALUES(?,?,?,?)",(rid,action,message,stamp(now())))


def create_request(c,lid,sid,initiator,reason):
    l=lesson(c,lid)
    check_future(l["start"])
    if is_temporary_group(l):
        raise RuleError("Это разовая отработка. Сначала отмените исходную замену в истории.")
    if sid not in active_students(c,lid):
        raise RuleError("Ученик не участвует в этом занятии.")
    if initiator not in ("teacher","student"):
        raise RuleError("Выберите инициатора.")
    if not isinstance(reason,str) or not reason.strip() or len(reason)>500:
        raise RuleError("Укажите причину (1–500 символов).")
    if one(c,"SELECT id FROM requests WHERE source_id=? AND student_id=? AND status='open'",(lid,sid)):
        raise RuleError("По этому ученику и занятию уже есть открытая заявка.")
    if one(c,"SELECT id FROM requests WHERE status='resolved' AND resolution='group' AND target_id=? AND student_id=?",(lid,sid)):
        raise RuleError("Это разовое посещение. Сначала отмените исходную замену в истории.")
    rid=c.execute("INSERT INTO requests(source_id,student_id,initiator,reason,status,created_at) VALUES(?,?,?,?,'open',?)",
                  (lid,sid,initiator,reason.strip(),stamp(now()))).lastrowid
    log(c,rid,"created",f"Создана заявка: {person_name(c,'students',sid)} · {l['subject']}")
    return rid


def get_open(c,rid):
    r=require(one(c,"SELECT * FROM requests WHERE id=?",(rid,)),"Заявка не найдена.")
    if r["status"]!="open":
        raise RuleError("Заявка уже закрыта. Обновите страницу.")
    l=lesson(c,r["source_id"])
    check_future(l["start"])
    if r["student_id"] not in active_students(c,l["id"]):
        raise RuleError("Исходное участие уже изменилось.")
    return r,l


def verify_group(c,r,l,target_id,allow_other=False):
    t=lesson(c,target_id)
    s=r["student_id"]
    check_future(t["start"])
    if not is_regular_group(l) or t["id"]==l["id"] or t["kind"]!="group" or t["group_id"]==l["group_id"]:
        raise RuleError("Выберите разовое занятие другой группы.")
    if t["subject"]!=l["subject"]:
        raise RuleError("Предмет должен совпадать.")
    if t["teacher_id"]!=l["teacher_id"] and allow_other is not True:
        raise RuleError("Нужно отдельно согласовать замену преподавателя.")
    if s in active_students(c,t["id"]):
        raise RuleError("Ученик уже записан на это занятие.")
    if one(c,"SELECT id FROM requests WHERE status='resolved' AND source_id=? AND student_id=? AND resolution IN ('group','makeup','temp_group')",(t["id"],s)):
        raise RuleError("Участие ученика в выбранном занятии уже заменено другой отработкой.")
    cap=group_capacity(c,t)
    if len(active_students(c,t["id"]))>=cap:
        raise RuleError("В выбранной группе нет свободных мест.")
    reject_conflicts(c,None,[s],t["start"],t["duration"],ignore=(l["id"],t["id"]))
    return t


def replacement_duration(l, mode="time"):
    if mode=="temp_group":
        return GROUP_DURATION
    return INDIVIDUAL_DURATION if l["kind"]=="group" else l["duration"]


def verify_time(c,r,l,start,mode="time"):
    check_future(start)
    a=parse(start)
    duration=replacement_duration(l,mode)
    if a.date() != (a+timedelta(minutes=duration-1)).date():
        raise RuleError("В этой версии урок должен помещаться в один календарный день.")
    if start==l["start"]:
        raise RuleError("Новое время должно отличаться от исходного.")
    if l["kind"]=="group":
        # The group stays scheduled: its teacher is NOT released.
        reject_conflicts(c,l["teacher_id"],[],start,duration)
        reject_conflicts(c,None,[r["student_id"]],start,duration,ignore=(l["id"],))
    else:
        reject_conflicts(c,l["teacher_id"],[r["student_id"]],start,duration,ignore=(l["id"],))


def suggestions(c,rid):
    r,l=get_open(c,rid)
    groups=[]
    base=parse(l["start"])
    first=monday_of(base.date()-timedelta(days=2))
    last=monday_of(base.date()+timedelta(days=14))
    while first<=last:
        ensure_week(c,first.isoformat())
        first+=timedelta(days=7)
    if is_regular_group(l):
        for t in rows(c,"SELECT * FROM lessons WHERE kind='group' AND group_id IS NOT NULL AND id<>? AND subject=? ORDER BY start",(l["id"],l["subject"])):
            try:
                verify_group(c,r,l,t["id"],True)
            except RuleError:
                continue
            groups.append(dict(t, same_teacher=t["teacher_id"]==l["teacher_id"], group_name=group_name(c,t),teacher_name=person_name(c,"teachers",t["teacher_id"])))
        groups.sort(key=lambda t:(not t["same_teacher"], abs((parse(t["start"])-parse(l["start"])).total_seconds())))
    options=[]
    base=parse(l["start"])
    for delta in range(-2,15):
        d=base.date()+timedelta(days=delta)
        for minutes in range(9*60,21*60-replacement_duration(l)+1,SLOT_STEP):
            start=stamp(datetime.combine(d,time(minutes//60,minutes%60)))
            try:
                verify_time(c,r,l,start)
            except RuleError:
                continue
            options.append(start)
    options.sort(key=lambda s:abs((parse(s)-base).total_seconds()))
    return {"groups":groups[:8],"times":options[:8]}


def availability(c,rid,week,mode="time"):
    """Week of potential starts and the teacher/student events relevant to this request."""
    r,l=get_open(c,rid)
    if mode not in ("time","group","temp_group") or (mode in ("group","temp_group") and not is_regular_group(l)):
        raise RuleError("Некорректный режим подбора.")
    d=ensure_week(c,week)
    until=d+timedelta(days=7)
    # We intentionally keep the original individual lesson visible as a ghost,
    # even though its interval is released when it moves. The group is not released.
    events=[]
    for event in rows(c,"SELECT l.*, t.name teacher_name,g.name group_name FROM lessons l JOIN teachers t ON t.id=l.teacher_id LEFT JOIN groups_ g ON g.id=l.group_id WHERE l.start>=? AND l.start<? ORDER BY l.start",(d.isoformat(),until.isoformat())):
        teacher_busy=event["teacher_id"]==l["teacher_id"]
        student_busy=r["student_id"] in active_students(c,event["id"])
        candidate=(event["subject"]==l["subject"] and
                   ((mode=="group" and is_regular_group(event) and event["group_id"]!=l["group_id"]) or
                    (mode=="temp_group" and is_temporary_group(event))))
        if not (teacher_busy or student_busy or candidate):
            continue
        source=event["id"]==l["id"]
        if source:
            student_busy=False
            if l["kind"]!="group":
                teacher_busy=False
        info=dict(event,teacher_busy=teacher_busy,student_busy=student_busy,source=source,candidate=candidate,
                  temporary=is_temporary_group(event))
        if info["temporary"]:
            info["group_name"]=group_name(c,event)
        if candidate:
            info.update(same_teacher=event["teacher_id"]==l["teacher_id"],
                        occupied=len(active_students(c,event["id"])),
                        capacity=group_capacity(c,event))
            try:
                verify_group(c,r,l,event["id"],True)
                info.update(eligible=True,reason="")
            except RuleError as e:
                info.update(eligible=False,reason=str(e))
        events.append(info)
    duration=GROUP_DURATION if mode=="group" else replacement_duration(l,mode)
    starts=[]
    for day_offset in range(7) if mode in ("time","temp_group") else ():
        for minutes in range(9*60,21*60-duration+1,SLOT_STEP):
            start=stamp(datetime.combine(d+timedelta(days=day_offset),time(minutes//60,minutes%60)))
            try:
                verify_time(c,r,l,start,mode)
            except RuleError:
                continue
            starts.append(start)
    return dict(week=week,mode=mode,events=events,starts=starts,duration=duration,step=SLOT_STEP,min_minutes=9*60,max_minutes=21*60)


def resolve(c,rid,mode,confirmed,start=None,target=None,allow_other=False):
    r,l=get_open(c,rid)
    if confirmed is not True:
        raise RuleError("Подтвердите согласование с участниками.")
    sid=r["student_id"]; old=l["start"]; previous=None
    if mode=="move" and l["kind"]!="group":
        check_future(start)
        ensure_week(c,monday_of(parse(start).date()).isoformat())
        verify_time(c,r,l,start)
        c.execute("UPDATE lessons SET start=? WHERE id=?",(start,l["id"]))
        target=l["id"]
        description=f"Перенос урока: {old.replace('T',' ')} → {start.replace('T',' ')}"
    elif mode=="group" and is_regular_group(l):
        t=verify_group(c,r,l,target,allow_other)
        start=t["start"]
        previous=one(c,"SELECT status FROM participants WHERE lesson_id=? AND student_id=?",(target,sid))
        previous=previous["status"] if previous else None
        c.execute("UPDATE participants SET status='excused' WHERE lesson_id=? AND student_id=?",(l["id"],sid))
        c.execute("INSERT INTO participants VALUES(?,?,'active') ON CONFLICT(lesson_id,student_id) DO UPDATE SET status='active'",(target,sid))
        description=f"Разовый перевод в {group_name(c,t)}: {start.replace('T',' ')}"
    elif mode in ("makeup","temp_group") and is_regular_group(l):
        check_future(start)
        ensure_week(c,monday_of(parse(start).date()).isoformat())
        verify_time(c,r,l,start,mode)
        c.execute("UPDATE participants SET status='excused' WHERE lesson_id=? AND student_id=?",(l["id"],sid))
        if mode=="temp_group":
            # Other pupils can join this occurrence, including from other regular groups.
            # No permanent group, recurrence, or single parent lesson is created.
            target=add_lesson(c,l["teacher_id"],None,l["subject"],"group",start,GROUP_DURATION,[sid])
            description=f"Создана разовая группа отработки: {start.replace('T',' ')}"
        else:
            target=add_lesson(c,l["teacher_id"],None,l["subject"],"makeup",start,INDIVIDUAL_DURATION,[sid],l["id"])
            description=f"Назначена индивидуальная отработка: {start.replace('T',' ')}"
    else:
        raise RuleError("Этот вариант не подходит для типа занятия.")
    c.execute("UPDATE requests SET status='resolved',resolution=?,target_id=?,old_start=?,new_start=?,resolved_at=?,prior_target_status=? WHERE id=?",
              (mode,target,old,start,stamp(now()),previous,rid))
    log(c,rid,"resolved",description)


def cancel(c,rid):
    r=require(one(c,"SELECT * FROM requests WHERE id=?",(rid,)),"Заявка не найдена.")
    if r["status"]!="open":
        raise RuleError("Можно закрыть только открытую заявку.")
    c.execute("UPDATE requests SET status='cancelled' WHERE id=?",(rid,))
    log(c,rid,"cancelled","Заявка закрыта без изменения расписания.")


def undo(c,rid):
    r=require(one(c,"SELECT * FROM requests WHERE id=?",(rid,)),"Заявка не найдена.")
    if r["status"]!="resolved":
        raise RuleError("Отменить можно только подтверждённый перенос.")
    l=lesson(c,r["source_id"]); target=lesson(c,r["target_id"]); sid=r["student_id"]
    check_future(r["old_start"]); check_future(target["start"])
    if target["start"]!=r["new_start"]:
        raise RuleError("Занятие уже изменено. Сначала отмените последующий перенос.")
    if one(c,"SELECT id FROM requests WHERE id<>? AND source_id=? AND student_id=? AND status IN ('open','resolved') AND id>? ",(rid,target["id"],sid,rid)):
        raise RuleError("На новое занятие есть более поздняя заявка. Сначала разберитесь с ней.")
    if r["resolution"]=="move":
        if sid not in active_students(c,l["id"]):
            raise RuleError("Состав занятия изменился.")
        reject_conflicts(c,l["teacher_id"],[sid],r["old_start"],l["duration"],ignore=(l["id"],))
        c.execute("UPDATE lessons SET start=? WHERE id=?",(r["old_start"],l["id"]))
    else:
        if not one(c,"SELECT 1 FROM participants WHERE lesson_id=? AND student_id=? AND status='excused'",(l["id"],sid)) or sid not in active_students(c,target["id"]):
            raise RuleError("Участие уже было изменено другим действием.")
        cap=group_capacity(c,l)
        if len(active_students(c,l["id"]))>=cap:
            raise RuleError("В исходной группе больше нет свободного места.")
        reject_conflicts(c,None,[sid],l["start"],l["duration"],ignore=(l["id"],target["id"]))
        c.execute("UPDATE participants SET status='active' WHERE lesson_id=? AND student_id=?",(l["id"],sid))
        if r["resolution"]=="group" and r["prior_target_status"]:
            c.execute("UPDATE participants SET status=? WHERE lesson_id=? AND student_id=?",(r["prior_target_status"],target["id"],sid))
        else:
            c.execute("DELETE FROM participants WHERE lesson_id=? AND student_id=?",(target["id"],sid))
        if r["resolution"]=="makeup" or (is_temporary_group(target) and not active_students(c,target["id"])):
            # An empty temporary group disappears; undoing its creator's transfer
            # while other pupils remain must not delete their lesson.
            # Never erase a lesson referenced by another request, including cancelled ones.
            if one(c,"SELECT id FROM requests WHERE source_id=?",(target["id"],)):
                raise RuleError("К отработке привязана другая заявка; безопасная отмена невозможна.")
            c.execute("DELETE FROM lessons WHERE id=?",(target["id"],))
    c.execute("UPDATE requests SET status='undone' WHERE id=?",(rid,))
    log(c,rid,"undone","Перенос отменён, исходное расписание восстановлено.")


def state(c):
    ls=rows(c,"SELECT l.*, t.name teacher_name,t.color,g.name group_name,g.capacity FROM lessons l JOIN teachers t ON t.id=l.teacher_id LEFT JOIN groups_ g ON g.id=l.group_id ORDER BY l.start,l.id")
    for l in ls:
        l["temporary"]=is_temporary_group(l)
        if l["temporary"]:
            l["group_name"]=group_name(c,l)
            l["capacity"]=TEMP_GROUP_CAPACITY
        l["participants"]=rows(c,"SELECT p.student_id,s.name,p.status FROM participants p JOIN students s ON s.id=p.student_id WHERE lesson_id=? ORDER BY s.name",(l["id"],))
    req=rows(c,"SELECT r.*,s.name student_name,l.subject,l.kind,l.start source_start,l.duration,t.name teacher_name FROM requests r JOIN students s ON s.id=r.student_id JOIN lessons l ON l.id=r.source_id JOIN teachers t ON t.id=l.teacher_id ORDER BY r.id DESC")
    return {"lessons":ls,"requests":req,"teachers":rows(c,"SELECT * FROM teachers"),"students":rows(c,"SELECT * FROM students ORDER BY name"),
            "groups":rows(c,"SELECT * FROM groups_"),"members":rows(c,"SELECT * FROM group_members"),"templates":rows(c,"SELECT * FROM recurring_slots"),
            "history":rows(c,"SELECT * FROM history ORDER BY id DESC"),
            "seed_week":one(c,"SELECT value FROM meta WHERE key='seed_week'")["value"],"now":stamp(now())}
