"use strict";
const app=document.querySelector("#app"), modal=document.querySelector("#modal"), mc=document.querySelector("#modal-content");
let db, view="schedule", week, teacher="", kind="", toastTimer, requestFilter="all";
const weekdays=["ПН","ВТ","СР","ЧТ","ПТ","СБ","ВС"];
const monthFmt=new Intl.DateTimeFormat("ru-RU",{month:"long"});
const dayFmt=new Intl.DateTimeFormat("ru-RU",{day:"numeric",month:"long"});
const fullDateFmt=new Intl.DateTimeFormat("ru-RU",{weekday:"long",day:"numeric",month:"long",year:"numeric"});
const fmt=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const localDate=d=>[d.getFullYear(),String(d.getMonth()+1).padStart(2,"0"),String(d.getDate()).padStart(2,"0")].join("-");
const day=d=>new Date(d+"T12:00");
const addDays=(d,n)=>{let x=day(d);x.setDate(x.getDate()+n);return localDate(x)};
const monday=d=>{let x=day(d);x.setDate(x.getDate()-((x.getDay()+6)%7));return localDate(x)};
const dateLabel=s=>s?fullDateFmt.format(day(s.slice(0,10)))+" · "+s.slice(11,16):"—";
const timeMinutes=s=>Number(s.slice(11,13))*60+Number(s.slice(14,16));
const clock=m=>String(Math.floor(m/60)).padStart(2,"0")+":"+String(m%60).padStart(2,"0");
const lessonKind=l=>l.temporary?"Разовая групповая отработка":kindLabel(l.kind);
const kindLabel=k=>({group:"Групповое",individual:"Индивидуальное",makeup:"Отработка"}[k]||k);
const statLabel=s=>({open:"На согласовании",resolved:"Подтверждена",cancelled:"Закрыта",undone:"Отменена"}[s]||s);
const lesson=id=>db.lessons.find(l=>l.id===id);
const req=id=>db.requests.find(r=>r.id===id);
const active=l=>l.participants.filter(p=>p.status==="active");
const title=l=>l.group_name||active(l).map(p=>p.name).join(", ")||"Индивидуальное занятие";
const isFuture=l=>l.start>db.now;
async function api(url,body){
  const res=await fetch(url,body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  let result;try{result=await res.json()}catch{throw Error("Сервер вернул неожиданную ошибку. Проверьте терминал.")}
  if(!res.ok)throw Error(result.error||"Не удалось выполнить операцию.");
  return result;
}
let refreshSerial=0;
async function refresh(){const serial=++refreshSerial;const state=await api("/api/state"+(week?"?week="+encodeURIComponent(week):""));if(serial!==refreshSerial)return;db=state;if(!week)week=db.seed_week;document.querySelector("#nav-count").textContent=db.requests.filter(r=>r.status==="open").length;render()}
function toast(message){const t=document.querySelector("#toast");t.textContent=message;t.classList.add("show");clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.classList.remove("show"),3500)}
function showView(v){view=v;document.querySelectorAll(".nav").forEach(n=>n.classList.toggle("active",n.dataset.view===v));document.querySelector("#breadcrumb").textContent={schedule:"Расписание",requests:"Заявки на перенос",people:"Участники",history:"История изменений"}[v];render()}
document.querySelectorAll(".nav").forEach(n=>n.onclick=()=>showView(n.dataset.view));
function render(){if(!db)return;({schedule:renderSchedule,requests:renderRequests,people:renderPeople,history:renderHistory}[view])()}
function heading(title,sub,action=""){return '<div class="heading"><div><h1>'+title+'</h1><p class="muted">'+sub+'</p></div>'+action+'</div>'}
function renderSchedule(){
  const all=db.lessons.filter(l=>l.start.slice(0,10)>=week&&l.start.slice(0,10)<addDays(week,7));
  const ls=all.filter(l=>(!teacher||l.teacher_id===Number(teacher))&&(!kind||l.kind===kind));
  const open=db.requests.filter(r=>r.status==="open").length;
  const min=Math.min(9*60,...ls.map(l=>Math.floor(timeMinutes(l.start)/60)*60));
  const max=Math.max(20*60,...ls.map(l=>Math.ceil((timeMinutes(l.start)+l.duration)/60)*60));
  const hour=90, height=(max-min)/60*hour;
  const fmtWeek=dayFmt.format(day(week))+" — "+dayFmt.format(day(addDays(week,6)));
  app.innerHTML=heading("Расписание","Управляйте занятиями и оформляйте изменения по заявкам.")+
  '<div class="stats">'+stat("Занятия на неделе",all.length,"▦")+stat("Преподаватели",db.teachers.length,"♙")+stat("Открытые заявки",open,"⇄")+'</div>'+
  '<div class="panel"><div class="calendar-tools"><div class="date-controls"><button class="btn icon-btn" aria-label="Предыдущая неделя" onclick="shiftWeek(-7)">‹</button><div class="week-label">'+fmtWeek+'</div><button class="btn icon-btn" aria-label="Следующая неделя" onclick="shiftWeek(7)">›</button><button class="btn" onclick="setWeek(monday(db.now.slice(0,10)))">Сегодня</button><button class="btn" onclick="setWeek(db.seed_week)">Демо-неделя</button></div><div class="filters"><select aria-label="Преподаватель" onchange="teacher=this.value;render()"><option value="">Все преподаватели</option>'+db.teachers.map(t=>'<option value="'+t.id+'" '+(String(t.id)===teacher?"selected":"")+'>'+fmt(t.name)+'</option>').join("")+'</select><select aria-label="Тип занятия" onchange="kind=this.value;render()"><option value="">Все типы</option>'+["group","individual","makeup"].map(k=>'<option value="'+k+'" '+(kind===k?"selected":"")+'>'+kindLabel(k)+'</option>').join("")+'</select></div></div>'+
  '<div class="calendar-scroll"><div class="calendar"><div class="day-heads"><div></div>'+weekdays.map((w,i)=>{const d=addDays(week,i);return '<div class="day-head '+(d===db.now.slice(0,10)?"today":"")+'">'+w+'<strong>'+Number(d.slice(8))+'</strong></div>'}).join("")+'</div>'+
  '<div class="calendar-body" style="height:'+height+'px;--hour:'+hour+'px"><div class="time-col">'+Array.from({length:(max-min)/60},(_,i)=>'<span class="time-label" style="top:'+(i*hour+8)+'px">'+clock(min+60*i)+'</span>').join("")+'</div>'+
  weekdays.map((_,i)=>'<div class="day-col">'+dayLessons(ls.filter(l=>l.start.slice(0,10)===addDays(week,i)),min,hour)+'</div>').join("")+'</div></div></div>'+
  '<div class="legend">'+db.teachers.map(t=>'<span><i style="background:'+fmt(t.color)+'"></i>'+fmt(t.name)+'</span>').join("")+'<span class="muted">● Есть открытая заявка</span></div></div>';
}
function stat(label,num,symbol){return '<div class="stat"><div><span class="muted small">'+label+'</span><b>'+num+'</b></div><div class="stat-icon">'+symbol+'</div></div>'}
async function setWeek(value){
  week=value;
  try{await refresh()}catch(e){toast(e.message)}
}
function shiftWeek(n){setWeek(addDays(week,n))}
function dayLessons(items,min,hour){
  items.sort((a,b)=>a.start.localeCompare(b.start));let clusters=[],current=[],end=-1;
  for(const l of items){const s=timeMinutes(l.start);if(s>=end&&current.length){clusters.push(current);current=[];end=-1}current.push(l);end=Math.max(end,s+l.duration)}
  if(current.length)clusters.push(current);
  return clusters.map(cluster=>{let lanes=[];let positioned=cluster.map(l=>{let s=timeMinutes(l.start),i=lanes.findIndex(x=>x<=s);if(i<0){i=lanes.length;lanes.push(0)}lanes[i]=s+l.duration;return {l,i}});return positioned.map(({l,i})=>{let s=timeMinutes(l.start);let pending=db.requests.some(r=>r.source_id===l.id&&r.status==="open");let top=(s-min)/60*hour+2,h=l.duration/60*hour-4,w=100/lanes.length;
    return '<button class="lesson '+(pending?"alert":"")+'" title="'+fmt((l.group_name||l.subject)+" · "+l.teacher_name+" · "+active(l).map(p=>p.name).join(", "))+'" onclick="showLesson('+l.id+')" style="--teacher:'+fmt(l.color)+';--lessonbg:'+fmt(l.color)+'18;top:'+top+'px;height:'+h+'px;left:calc('+(i*w)+'% + 3px);width:calc('+w+'% - 6px)"><span class="lesson-time">'+clock(s)+'–'+clock(s+l.duration)+'</span><span class="lesson-title">'+fmt(l.subject)+'</span><span class="lesson-teacher">'+fmt(l.teacher_name)+'</span><span class="lesson-students">'+fmt(l.temporary?"Отработка · "+active(l).length+"/"+l.capacity+" уч.":l.kind==="group"?active(l).length+" уч. · "+weekdays[(day(l.start.slice(0,10)).getDay()+6)%7].toLowerCase()+" "+clock(s):active(l).map(p=>p.name).join(", "))+'</span></button>'
  }).join("")}).join("");
}
function renderRequests(){
  const open=db.requests.filter(r=>r.status==="open"), closed=db.requests.filter(r=>r.status!=="open");
  app.innerHTML=heading("Заявки на перенос","Согласуйте изменения, не нарушая расписание других участников.")+
  '<div class="split" style="margin-bottom:15px"><div class="tabbar">'+[["all","Все"],["open","Открытые ("+open.length+")"],["closed","Завершённые"]].map(([key,t])=>'<button class="'+(requestFilter===key?"selected":"")+'" onclick="requestFilter=\''+key+'\';render()">'+t+'</button>').join("")+'</div></div>'+
  '<div class="request-layout">'+(requestFilter!=="closed"?'<div class="section-label">На согласовании</div>'+(open.map(requestCard).join("")||'<div class="empty">Нет открытых заявок</div>'):"")+
  (requestFilter!=="open"?'<div class="section-label">Завершённые</div>'+(closed.map(requestCard).join("")||'<div class="empty">Пока нет завершённых заявок</div>'):"")+'</div>';
}
function requestCard(r){
  return '<article class="request-card"><div><div class="row"><span class="tag '+r.status+'">'+statLabel(r.status)+'</span><span class="muted small">#'+r.id+' · '+(r.initiator==="teacher"?"Преподаватель":"Ученик")+'</span></div><h3>'+fmt(r.student_name)+' · '+fmt(r.subject)+'</h3><div class="muted small">'+fmt(r.teacher_name)+' · '+dateLabel(r.old_start||r.source_start)+' · '+kindLabel(r.kind)+'</div><p class="reason">'+fmt(r.reason)+'</p>'+(r.status==="resolved"?'<div style="margin-top:8px;color:#1b8065;font-weight:600">Новое время: '+dateLabel(r.new_start)+'</div>':'')+'</div><div class="actions">'+(r.status==="open"?'<button class="btn primary" onclick="openResolve('+r.id+')">Подобрать вариант</button><button class="btn" onclick="openCancel('+r.id+')">Закрыть</button>':r.status==="resolved"?'<button class="btn" onclick="openUndo('+r.id+')">Отменить перенос</button>':'')+'</div></article>';
}
function studentSubjects(id){
  const groups=db.members.filter(m=>m.student_id===id).map(m=>db.groups.find(g=>g.id===m.group_id)?.subject);
  const individual=db.templates.filter(t=>t.student_id===id).map(t=>t.subject);
  return [...new Set([...groups,...individual].filter(Boolean))];
}
function renderPeople(){
  app.innerHTML=heading("Участники","Преподаватели, постоянные группы и направления подготовки.")+
    '<h2>Преподаватели · '+db.teachers.length+'</h2><div class="person-grid">'+db.teachers.map(t=>`<div class="person"><div class="person-head"><div class="avatar" style="background:${fmt(t.color)}20;color:${fmt(t.color)}">${fmt(t.name[0])}</div><b>${fmt(t.name)}</b></div><div class="muted small">${fmt(t.subject)}</div><p class="small" style="margin-top:7px">${db.templates.filter(x=>x.teacher_id===t.id&&x.kind==="group").length} группы · ${db.templates.filter(x=>x.teacher_id===t.id&&x.kind==="individual").length} индивидуальных/нед.</p></div>`).join("")+'</div>'+
    '<h2>Учебные группы · '+db.groups.length+'</h2><div class="person-grid">'+db.groups.map(g=>`<div class="person"><div class="split"><b>${fmt(g.name)}</b><span class="tag group">${db.members.filter(m=>m.group_id===g.id).length}/${g.capacity}</span></div><p class="small muted" style="margin:5px 0 10px">${fmt(db.teachers.find(t=>t.id===g.teacher_id).name)} · раз в неделю</p>${db.members.filter(m=>m.group_id===g.id).map(m=>'<div class="participant small">'+fmt(db.students.find(s=>s.id===m.student_id).name)+'</div>').join("")}</div>`).join("")+'</div>'+
    '<h2>Все ученики · '+db.students.length+'</h2><div class="person-grid">'+db.students.map(s=>`<div class="person"><b>${fmt(s.name)}</b><p class="small muted" style="margin-top:6px">${studentSubjects(s.id).map(fmt).join(" · ")}</p></div>`).join("")+'</div>';
}
function renderHistory(){
  app.innerHTML=heading("История изменений","Все заявки и изменения расписания в хронологическом журнале.")+
  '<div class="panel history">'+(db.history.map(h=>{let r=req(h.request_id);return '<div class="history-row"><div class="history-icon">'+({created:"＋",resolved:"✓",cancelled:"×",undone:"↶"}[h.action]||"·")+'</div><div class="history-content"><b>'+fmt(h.message)+'</b><div class="muted small" style="margin-top:5px">Заявка #'+h.request_id+' · '+fmt(r?.student_name||"")+' · Менеджер (демо)</div></div><div class="history-time">'+dateLabel(h.at)+'</div>'+(h.action==="resolved"&&r?.status==="resolved"?'<button class="btn" onclick="openUndo('+r.id+')">Отменить</button>':"")+'</div>'}).join("")||'<div class="empty">История пуста</div>')+'</div>';
}
function openModal(title,sub,body,footer,wide=false){
  modal.classList.toggle("wide",wide);
  mc.innerHTML='<header class="modal-head"><div><h2>'+title+'</h2><p class="small muted">'+sub+'</p></div><button class="modal-close" aria-label="Закрыть" onclick="modal.close()">×</button></header><div class="modal-body">'+body+'<div class="error" id="error" role="alert"></div></div><footer class="modal-footer">'+footer+'</footer>';
  if(!modal.open)modal.showModal();
}
const closeBtn='<button class="btn" onclick="modal.close()">Закрыть</button>';
function showError(message){const e=document.querySelector("#error");if(e){e.textContent=message;e.classList.add("show");e.scrollIntoView({block:"nearest"})}else toast(message)}
function detail(l){return '<div class="detail-grid"><div><span>Дата и время</span><b>'+dateLabel(l.start)+' · '+l.duration+' мин</b></div><div><span>Преподаватель</span><b>'+fmt(l.teacher_name)+'</b></div><div><span>Предмет</span><b>'+fmt(l.subject)+'</b></div><div><span>Тип занятия</span><b>'+lessonKind(l)+'</b></div></div>'}
function showLesson(id){
  const l=lesson(id);
  const participants=l.participants.map(p=>{
    const pending=db.requests.find(r=>r.source_id===id&&r.student_id===p.student_id&&r.status==="open");
    const guest=l.kind==="group"&&!db.members.some(m=>m.group_id===l.group_id&&m.student_id===p.student_id);
    const status=p.status!=="active"?"Назначена замена":pending?"На согласовании":l.temporary?"Участник отработки":guest?"Разовый гость":"Участвует";
    const color=p.status!=="active"?"cancelled":pending?"open":"resolved";
    const canMove=isFuture(l)&&p.status==="active"&&!guest;
    const action=canMove?`<button class="btn move-student" onclick="${pending?'openResolve('+pending.id+')':'newRequest('+id+','+p.student_id+')'}">Перенести занятие</button>`:"";
    return `<div class="participant lesson-participant"><div class="participant-info"><b>${fmt(p.name)}</b><span class="tag ${color}">${status}</span></div>${action}</div>`;
  }).join("");
  openModal(fmt(l.subject),fmt(l.group_name||kindLabel(l.kind)),
    detail(l)+'<div><h3>Ученики'+(l.temporary?' · '+active(l).length+'/'+l.capacity:'')+'</h3>'+participants+'</div>'+
    (l.temporary?'<div class="notice">Разовое занятие. Чтобы изменить участие ученика, отмените его перенос в истории и согласуйте новый.</div>':'')+
    (!isFuture(l)?'<div class="notice warn">Прошедшие или текущие занятия изменить нельзя.</div>':''),closeBtn);
}
function newRequest(id,sid){
  const l=lesson(id), p=active(l).find(p=>p.student_id===sid);
  if(!p)return;
  openModal("Перенос занятия",fmt(p.name+" · "+l.subject),
    detail(l)+`<div class="field"><label for="initiator">Инициатор</label><select id="initiator"><option value="student">Ученик</option><option value="teacher">Преподаватель</option></select></div>
    <div class="field"><label for="reason">Причина переноса</label><textarea id="reason" maxlength="500" placeholder="Например, не получается прийти на занятие"></textarea></div>
    <div class="notice">${l.kind==="group"?"Занятие группы остаётся в расписании. Подберём замену только для выбранного ученика.":"До подтверждения исходное занятие останется в расписании."}</div>`,
    `<button class="btn" onclick="showLesson(${id})">Назад</button><button class="btn primary" onclick="saveRequest(${id},${sid},this)">Выбрать новое время</button>`);
}
async function busy(btn,fn){btn.disabled=true;try{await fn()}catch(e){showError(e.message)}finally{btn.disabled=false}}
async function saveRequest(id,sid,btn){
  await busy(btn,async()=>{let r=await api("/api/requests",{lesson_id:id,student_id:sid,initiator:document.querySelector("#initiator").value,reason:document.querySelector("#reason").value});await refresh();showView("requests");toast("Заявка создана");await openResolve(r.id)});
}
let resolving=null;
modal.addEventListener("close",()=>{resolving=null});
async function openResolve(id){
  const r=req(id);if(!r)return;
  const l=lesson(r.source_id);
  resolving={id,r,mode:r.kind==="group"?"group":"move",selected:null,selectedTarget:null,
    week:monday(l.start.slice(0,10)),availability:null};
  renderResolve();
}
function chooseMode(mode){
  if(!resolving)return;
  resolving.mode=mode;resolving.selected=null;resolving.selectedTarget=null;resolving.availability=null;
  renderResolve();
}
function clearTransferError(){document.querySelector("#error")?.classList.remove("show")}
function selectGroup(value){
  const target=resolving.availability?.events.find(g=>g.id===value&&g.candidate);
  if(!target)return;
  if(!target.eligible){showError(target.reason||"Эта группа недоступна.");return}
  resolving.selected=value;resolving.selectedTarget=target;
  const manual=document.querySelector("#manual");if(manual)manual.value="";

  document.querySelector("#error")?.classList.remove("show");
  document.querySelector("#confirmed").checked=false;
  updateSelectedTime();
}
function renderResolve(){
  const {id,r,mode,selected}=resolving,l=lesson(r.source_id);
  const group=mode==="group", temporary=mode==="temp_group", duration=temporary?90:60;
  const tab=r.kind==="group"?`<div class="tabbar transfer-tabs"><button class="${group?"selected":""}" onclick="chooseMode('group')">Другая группа · 90 мин</button><button class="${mode==="makeup"?"selected":""}" onclick="chooseMode('makeup')">Индивидуальная отработка · 60 мин</button><button class="${temporary?"selected":""}" onclick="chooseMode('temp_group')">Разовая группа · 90 мин</button></div>`:"";
  let body=`<div class="transfer-context"><div><span class="muted small">Исходное: </span><b>${dateLabel(l.start)} · ${l.duration} мин · ${fmt(l.teacher_name)}</b></div><p class="small muted" title="${fmt(r.reason)}">Причина: ${fmt(r.reason)}</p></div>`+tab+'<div id="availability"><div class="loading">Загружаем расписание…</div></div>';
  const actions=`<div class="transfer-actions"><button class="btn danger" onclick="openCancel(${id})">Закрыть без переноса</button><button class="btn primary" onclick="applyResolution(this)">Подтвердить перенос</button></div>`;
  const confirmed='<label class="check"><input id="confirmed" type="checkbox" onchange="clearTransferError()">Новое время согласовано с учеником и преподавателем (преподавателями)</label>';
  let footer;
  if(group){
    footer=`<div class="transfer-footer"><div id="picked-time" class="selected-readout"><span class="muted small">Разовое посещение · 90 мин</span><strong>Выберите группу на календаре</strong></div><div id="other-warning"></div>
      <div class="transfer-footer-bottom">${confirmed}${actions}</div></div>`;
  }else{
    footer=`<div class="transfer-footer"><div class="selected-time"><div class="field"><label for="manual">${temporary?"Создать группу: новое время":"Новое время (можно задать вручную)"}</label><input id="manual" type="datetime-local" value="${fmt(typeof selected==="string"?selected:"")}" min="${fmt(db.now)}" onchange="manualChanged()"></div>
      <div id="picked-time" class="selected-readout"><span class="muted small">Выбранное занятие · ${duration} мин</span><strong>Выберите свободное время</strong></div></div><div id="other-warning"></div>
      <div class="transfer-footer-bottom">${confirmed}${actions}</div></div>`;
  }
  openModal("Перенос занятия",fmt(r.student_name+" · "+r.subject+" · заявка #"+id),body,footer,true);
  updateSelectedTime();loadAvailability(true);
}

const availabilityMode=mode=>["group","temp_group"].includes(mode)?mode:"time";
async function loadAvailability(scrollToSource=false){
  const flow=resolving;
  if(!flow)return;
  const target=document.querySelector("#availability");
  if(!target)return;
  const requested=flow.week,mode=availabilityMode(flow.mode);
  target.innerHTML='<div class="loading">Загружаем занятость…</div>';
  try{
    const availability=await api("/api/requests/"+flow.id+"/availability?week="+encodeURIComponent(requested)+"&mode="+mode);
    if(resolving!==flow||flow.week!==requested||availabilityMode(flow.mode)!==mode||!modal.open||!target.isConnected)return;
    flow.availability=availability;
    renderAvailability(scrollToSource);
  }catch(e){
    if(resolving!==flow||flow.week!==requested||!target.isConnected)return;
    target.innerHTML=`<div class="notice warn">${fmt(e.message)} <button class="link" onclick="loadAvailability()">Повторить</button></div>`;
  }
}
function shiftAvailability(n){
  resolving.week=addDays(resolving.week,n);
  loadAvailability();
}
function jumpAvailability(value){
  if(value){resolving.week=monday(value);loadAvailability()}
}
function renderAvailability(scrollToSource=false){
  const d=resolving.availability,r=resolving.r;
  const l=lesson(r.source_id), target=document.querySelector("#availability");
  if(!d||!target)return;
  const group=d.mode==="group", temporary=d.mode==="temp_group";
  const eventMin=d.events.length?Math.min(...d.events.map(e=>Math.floor(timeMinutes(e.start)/60)*60)):d.min_minutes;
  const eventMax=d.events.length?Math.max(...d.events.map(e=>Math.ceil((timeMinutes(e.start)+e.duration)/60)*60)):d.max_minutes;
  const from=group?eventMin:Math.min(d.min_minutes,eventMin);
  const until=group?Math.max(eventMin+180,eventMax):Math.max(d.max_minutes,eventMax);
  const hour=group?44:56, cell=hour*d.step/60, height=(until-from)/60*hour;
  const valid=new Set(d.starts);
  const dates=weekdays.map((_,i)=>addDays(d.week,i));
  const weekLabel=dayFmt.format(day(d.week))+(d.week.slice(0,4)!==dates[6].slice(0,4)?" "+d.week.slice(0,4):"")+" — "+dayFmt.format(day(dates[6]))+" "+dates[6].slice(0,4);
  target.innerHTML=`<div class="availability-panel">
    <div class="availability-toolbar"><div><h3>${group?"Выберите группу на календаре":temporary?"Создайте разовую группу или присоединитесь к существующей":"Выберите свободное время"}</h3><span class="small muted">${group?"Группы по предмету "+fmt(r.subject)+" и занятость ученика/преподавателя":temporary?"Разовые группы по предмету · 90 минут":"Занятия: "+fmt(l.teacher_name)+" и "+fmt(r.student_name)}</span></div>
    <div class="availability-controls"><button class="btn icon-btn" aria-label="Предыдущая неделя подбора" onclick="shiftAvailability(-7)">‹</button><b>${fmt(weekLabel)}</b><button class="btn icon-btn" aria-label="Следующая неделя подбора" onclick="shiftAvailability(7)">›</button><input type="date" aria-label="Перейти к дате" value="${d.week}" onchange="jumpAvailability(this.value)"></div></div>
    <div class="availability-legend">${(group||temporary)?'<span><i class="legend-own"></i> Свой преподаватель (приоритет)</span><span><i class="legend-other"></i> Другой преподаватель</span><span><i class="legend-unavailable"></i> Недоступная группа</span>':''}<span><i class="legend-teacher"></i> Преподаватель занят</span><span><i class="legend-student"></i> Ученик занят</span><span><i class="legend-both"></i> Оба заняты</span>${group?'':'<span><i class="legend-free"></i> Доступное начало</span>'}</div>
    <div class="availability-scroll" id="availability-scroll"><div class="availability-grid">
      <div class="availability-days"><div></div>${dates.map((date,i)=>`<div class="availability-day"><span>${["Понедельник","Вторник","Среда","Четверг","Пятница","Суббота","Воскресенье"][i]}</span><b>${dayFmt.format(day(date))}</b></div>`).join("")}</div>
      <div class="availability-body" style="height:${height}px;--hour:${hour}px">
        <div class="time-col">${Array.from({length:(until-from)/60},(_,i)=>`<span class="time-label" style="top:${i*hour+8}px">${clock(from+60*i)}</span>`).join("")}</div>
        ${dates.map(date=>{
          const cells=group?"":Array.from({length:Math.ceil((until-from)/d.step)},(_,i)=>{
            const m=from+i*d.step, start=date+"T"+clock(m), available=valid.has(start);
            return `<button class="slot-cell ${available?"free":"blocked"}" type="button" data-start="${start}" aria-label="${fmt(dateLabel(start))} · ${available?"доступно":"недоступно"}" title="${clock(m)} · ${available?"доступно":"нет свободных "+d.duration+" минут"}" style="top:${i*cell}px;height:${cell}px" ${available?`onclick="pickCalendarStart('${start}')"`:"disabled"}><span>${clock(m)}</span></button>`;
          }).join("");
          return `<div class="availability-col" data-day="${date}">${cells}${busyEvents(d.events.filter(e=>e.start.slice(0,10)===date),from,hour)}</div>`;
        }).join("")}
      </div>
    </div></div><div class="availability-hint small muted">${group?"Нажмите на подходящую группу. Разовое посещение не меняет постоянный состав. "+(!d.events.some(e=>e.candidate&&e.eligible)?"На этой неделе нет доступных групп.":""):(temporary?"Свободная ячейка создаёт новую группу на 90 минут; цветная карточка добавляет ученика в готовую разовую группу. ":"Нажмите свободную ячейку для урока на 60 минут. ")+(!d.starts.length?"На этой неделе свободных вариантов нет.":"")}</div>
  </div>`;
  target.dataset.from=from;target.dataset.until=until;target.dataset.hour=hour;
  updateSelectedTime();
  if(scrollToSource){
    const sc=document.querySelector("#availability-scroll");
    sc.scrollTop=group?0:Math.max(0,(timeMinutes(l.start)-from-120)/60*hour);
  }
}
function busyEvents(events,from,hour){
  // Pack intersecting teacher/student events into separate lanes (like the main calendar).
  let clusters=[],current=[],end=-1;
  for(const e of events){const start=timeMinutes(e.start);if(start>=end&&current.length){clusters.push(current);current=[];end=-1}current.push(e);end=Math.max(end,start+e.duration)}
  if(current.length)clusters.push(current);
  return clusters.map(cluster=>{
    const lanes=[],positions=cluster.map(e=>{const start=timeMinutes(e.start);let i=lanes.findIndex(x=>x<=start);if(i<0){i=lanes.length;lanes.push(0)}lanes[i]=start+e.duration;return {e,i}});
    return positions.map(({e,i})=>{
      const start=timeMinutes(e.start);
      const role=e.teacher_busy&&e.student_busy?"both":e.teacher_busy?"teacher":e.student_busy?"student":"source";
      const label=role==="both"?"Оба заняты":role==="teacher"?"Преподаватель":role==="student"?"Ученик":"Переносимый урок";
      const w=100/lanes.length,top=(start-from)/60*hour+2,h=e.duration/60*hour-4;
      const position=`top:${top}px;height:${h}px;left:calc(${w*i}% + 2px);width:calc(${w}% - 4px)`;
      if(e.candidate){
        const css=!e.eligible?"unavailable":e.same_teacher?"own":"other";
        const selected=resolving.selected===e.id?" selected":"";
        const label=e.eligible?(e.same_teacher?"Свой преподаватель":"Другой преподаватель"):"Недоступно";
        return `<button class="busy-event group-candidate ${css}${selected}" data-group-id="${e.id}" type="button" style="${position}" onclick="selectGroup(${e.id})" title="${fmt(e.group_name+" · "+e.teacher_name+" · "+(e.reason||label))}" aria-label="${fmt(e.group_name+" · "+dateLabel(e.start)+" · "+e.teacher_name+" · "+label)}"><strong>${clock(start)}–${clock(start+e.duration)}</strong><span>${e.temporary?"Разовая группа":fmt(e.teacher_name)}</span><span>${e.temporary?fmt(e.teacher_name):label} · ${e.occupied}/${e.capacity}</span>${!e.eligible?`<span>${fmt(e.reason)}</span>`:""}</button>`;
      }
      return `<div class="busy-event ${role}" style="${position}"><strong>${clock(start)}–${clock(start+e.duration)}</strong><span>${label}</span><span>${fmt(e.subject)}</span>${e.source&&role!=="source"?'<span>Исходная группа</span>':""}</div>`;
    }).join("");
  }).join("");
}
function pickCalendarStart(start){
  resolving.selected=start;resolving.selectedTarget=null;document.querySelector("#manual").value=start;
  document.querySelector("#confirmed").checked=false;
  updateSelectedTime();
}
function manualChanged(){
  const start=document.querySelector("#manual").value;
  resolving.selected=start||null;resolving.selectedTarget=null;
  document.querySelector("#confirmed").checked=false;
  if(start&&monday(start.slice(0,10))!==resolving.week){
    resolving.week=monday(start.slice(0,10));loadAvailability(true);
  }
  updateSelectedTime();
}
function updateSelectedTime(){
  if(!resolving)return;
  const start=resolving.selected, readout=document.querySelector("#picked-time");
  if(!readout)return;
  const g=resolving.selectedTarget, group=resolving.mode==="group", temporary=resolving.mode==="temp_group", duration=temporary?90:60;
  document.querySelectorAll(".group-candidate").forEach(el=>el.classList.toggle("selected",Number(el.dataset.groupId)===resolving.selected));
  const warning=document.querySelector("#other-warning");
  if(warning){
    const prior=warning.querySelector("#other")?.checked===true;
    const prevId=warning.dataset.groupId;
    warning.dataset.groupId=g?String(g.id):"";
    warning.innerHTML=g&&!g.same_teacher?`<label class="check other-confirm"><input id="other" type="checkbox" onchange="clearTransferError()" ${prior&&prevId===String(g.id)?"checked":""}><span><b>Другой преподаватель.</b> Перенос к нему рекомендуется только в крайнем случае, когда нет подходящего варианта у своего. Ученик и оба преподавателя согласны.</span></label>`:"";
  }
  if(group||g){
    readout.innerHTML=`<span class="muted small">${temporary?"Присоединение к разовой группе":"Разовое посещение"} · 90 мин</span><strong>${g?fmt(g.group_name)+" · "+dateLabel(g.start)+" · "+fmt(g.teacher_name):"Выберите группу на календаре"}</strong>`;
  }else{
    readout.innerHTML=`<span class="muted small">${temporary?"Новая разовая группа":"Выбранное занятие"} · ${duration} мин</span><strong>${start?dateLabel(start)+"–"+clock(timeMinutes(start)+duration):temporary?"Выберите свободное время или разовую группу":"Выберите свободное время"}</strong>`;
  }
  const target=document.querySelector("#availability");
  if(!target)return;
  target.querySelectorAll(".slot-cell.selected").forEach(e=>e.classList.remove("selected"));
  target.querySelectorAll(".selection-preview").forEach(e=>e.remove());
  if(typeof start!=="string"||!start||!target.querySelector(".availability-grid"))return;
  const cell=Array.from(target.querySelectorAll(".slot-cell.free")).find(x=>x.dataset.start===start);
  cell?.classList.add("selected");
  const col=Array.from(target.querySelectorAll(".availability-col")).find(x=>x.dataset.day===start.slice(0,10));
  const m=timeMinutes(start),from=Number(target.dataset.from),until=Number(target.dataset.until),hour=Number(target.dataset.hour);
  if(col&&m>=from&&m+duration<=until){
    const box=document.createElement("div");box.className="selection-preview"+(cell?"":" manual");
    box.style.top=((m-from)/60*hour+2)+"px";box.style.height=(hour*duration/60-4)+"px";
    box.textContent=clock(m)+"–"+clock(m+duration)+(temporary?" · Разовая группа":" · Перенос");
    col.appendChild(box);
  }
}
async function applyResolution(btn){
  const {id,mode,selected,selectedTarget}=resolving;
  await busy(btn,async()=>{
    const joining=mode==="group"||Boolean(selectedTarget);
    if(joining?!selectedTarget:!document.querySelector("#manual")?.value)throw Error("Сначала выберите вариант переноса.");
    const body={mode:joining?"group":mode,confirmed:document.querySelector("#confirmed").checked,allow_other:document.querySelector("#other")?.checked===true};
    if(joining)body.target_id=selectedTarget.id;else body.start=document.querySelector("#manual").value;
    await api("/api/requests/"+id+"/resolve",body);modal.close();await refresh();showView("requests");toast("Расписание обновлено");
  });
}
function openCancel(id){openModal("Закрыть заявку #"+id,"Без изменения расписания.",'<p>Исходное занятие сохранится. Создать новую заявку можно в любой момент до занятия.</p>', '<button class="btn" onclick="openResolve('+id+')">Назад</button><button class="btn danger" onclick="mutate('+id+',\'cancel\',this)">Закрыть заявку</button>')}
function openUndo(id){const r=req(id);openModal("Отменить перенос #"+id,fmt(r.student_name),'<div class="detail-grid"><div><span>Восстановить</span><b>'+dateLabel(r.old_start)+'</b></div><div><span>Текущее время</span><b>'+dateLabel(r.new_start)+'</b></div></div><div class="notice warn">Исходное время будет восстановлено только если оно по-прежнему доступно и последующих изменений нет.</div>',closeBtn+'<button class="btn danger" onclick="mutate('+id+',\'undo\',this)">Отменить перенос</button>')}
async function mutate(id,action,btn){await busy(btn,async()=>{await api("/api/requests/"+id+"/"+action,{});modal.close();await refresh();toast(action==="undo"?"Исходное расписание восстановлено":"Заявка закрыта")})}
refresh().catch(e=>{app.innerHTML='<div class="empty">Не удалось загрузить данные. '+fmt(e.message)+'</div>'});
