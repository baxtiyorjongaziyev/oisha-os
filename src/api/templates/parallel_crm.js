"use strict";
const API = "/api/crm/parallel";
const $ = id => document.getElementById(id);
let data = null, selected = null, offset = 0, searchTimer, detailVersion = 0;
let pendingEdit = null;
const labels = {queued:"amoCRM’ga yuborish kutilmoqda",sending:"Yuborilmoqda",uncertain:"Natija noma’lum",
  conflict:"Tekshirish kerak",applied:"Tasdiqlandi",discarded:"Bekor qilindi"};
const reasons = {seller_changed:"Bitim sotuvchisi oʻzgargan. Kartani qayta tekshiring.",
  remote_changed:"amoCRM’da bitim o‘zgargan",readback_mismatch:"Qayta tekshiruvda farq bor",
  remote_deleted:"amoCRM’da o‘chirilgan",ambiguous_write_review_required:"Natijani tekshirib, qayta tahrirlang",
  write_outcome_unknown:"Aloqa uzilgan, qayta tekshiriladi",interrupted_write:"Yuborish vaqtida tizim to‘xtagan",
  quiet_hours_deferred:"07:00 dan keyin yuboriladi",remote_read_unavailable:"amoCRM bilan aloqa kutilmoqda"};
function el(tag, text, cls) { const node = document.createElement(tag); if(text !== undefined)node.textContent=text; if(cls)node.className=cls;return node; }
function time(value) {return value ? new Date(value*1000).toLocaleString("uz-UZ") : "Hali tekshirilmagan";}
function money(lead) {return lead.price === null || lead.price === undefined ? "Summa kiritilmagan" :
  Number(lead.price).toLocaleString("uz-UZ") + (data?.account?.currency ? " "+data.account.currency : " (valyuta noma’lum)");}
function resetConsole(){
  boardVersion++;detailVersion++;salesVersion++;receiptVersion++;intakeRevision++;clearTimeout(searchTimer);
  data=selected=pendingEdit=null;
  document.body.replaceChildren();
  location.replace(API+"/console");
}
function activeOp(id) {return data.operations.find(o=>o.lead_id===id && ["queued","sending","uncertain","conflict"].includes(o.state));}
async function request(path, options={}) {
  const response = await fetch(API+path, {cache:"no-store",credentials:"same-origin",...options,
    headers:{"Content-Type":"application/json","X-Oisha-CRM":"1",...options.headers}});
  if(path==="/phone-check" && response.status>=500)return {matched:null};
  const body = await response.json().catch(()=>({}));
  if(!response.ok)throw Object.assign(new Error(typeof body.detail==="string" ? body.detail : "So‘rov bajarilmadi ("+response.status+")"),{status:response.status});
  return body;
}
function error(message) { $("error").hidden=!message; $("error").textContent=message || ""; }
function options(node, items, placeholder) {
  const previous=node.value;
  node.replaceChildren(new Option(placeholder,""),...items.map(i=>new Option(i.name,String(i.id))));
  node.value=previous;
}
function showIntakeReview(counts, gaps, overlaps, salesGaps, meta, older, oldest, unmapped) {
  const banner=$("intake-review");
  const parts=[];
  if(counts===null)parts.push("Yangi mijozlar qabulini tekshirib boʻlmadi.");
  if(counts?.uncertain)parts.push("Natijasi nomaʼlum arizalar soni "+counts.uncertain+".");
  if(counts?.sending)parts.push("Kamida 15 daqiqadan beri javob kutilayotgan arizalar soni "+counts.sending+".");
  if(counts?.rejected)parts.push("Rad etilgan arizalar soni "+counts.rejected+".");
  if(counts?.missing_lead)parts.push("Qabul qilingan, ammo Oisha nusxasida bitimi topilmagan arizalar soni "+counts.missing_lead+".");
  if(parts.length && counts)parts.push("Qayta yuborishdan avval amoCRMʼni tekshiring.");
  if(meta===null)parts.push("Meta arizalari holatini tekshirib boʻlmadi.");
  for(const [group,label] of [[meta,"Oxirgi 24 soatda tekshirilgan"],[older,"24 soatdan beri yangilanmagan"]]){
    if(!group?.ambiguous && !group?.no_channel && !group?.failed && !group?.pending)continue;
    const reasons=[];
    if(group.ambiguous)reasons.push(group.ambiguous+" tasida telefon bir nechta kontakt yoki bitimga tegishli");
    if(group.no_channel)reasons.push(group.no_channel+" tasida yaroqli aloqa maʼlumoti yoʻq");
    if(group.failed)reasons.push(group.failed+" tasini CRMga yozib boʻlmadi");
    if(group.pending)reasons.push(group.pending+" tasi tasdiq kutmoqda");
    parts.push(label+" Meta arizalaridan "+reasons.join(", ")+".");
  }
  if(oldest)parts.push("Eng eski tasdiqlanmagan ariza "+time(oldest)+" da qayd etilgan.");
  if(overlaps===null)parts.push("Meta arizalarini tekshirib boʻlmadi.");
  if(overlaps>0)parts.push("Bir nechta bitimga bogʻlangan Meta arizalari soni "+overlaps+".");
  if(gaps===null)parts.push("Bitimlarga sotuvchi biriktirilganini tekshirib boʻlmadi.");
  if(gaps>0){
    parts.push("Barcha yoʻnalishlarda sotuvchisi aniq belgilanmagan ochiq bitimlar soni "+gaps+".");
    if(Number.isInteger(salesGaps))parts.push("Shundan sotuv boʻlimida "+salesGaps+" ta.");
  }
  if(unmapped===null)parts.push("Sotuvchilarni faol akkauntlar bilan solishtirib boʻlmadi.");
  if(unmapped>0)parts.push("Sotuvdagi yana "+unmapped+" ta ochiq bitimda sotuvchi koʻrsatilgan, ammo faol akkauntga mosligi tasdiqlanmadi.");
  banner.hidden=parts.length===0;
  banner.textContent=parts.join(" ");
}
let gapsOnly=false, requestedGaps=false, boardVersion=0, boardLoading=false;
$("sales-gaps").onclick=()=>{
  clearTimeout(searchTimer);
  offset=0;
  $("search").value=$("pipeline").value=$("seller").value="";
  refreshBoard(!requestedGaps);
};
async function load(review=requestedGaps) {
  requestedGaps=review;
  const version=++boardVersion;
  boardLoading=true;
  try {
    const next=await request("/snapshot?offset="+offset+"&sales_gaps="+(review===true)+"&sales_access="+(review===true)+followupQuery(review)+"&q="+encodeURIComponent($("search").value));
    if(version!==boardVersion)return;
    if(data && (data.can_manage!==next.can_manage || data.seller_view!==next.seller_view))return resetConsole();
    if(gapsOnly!==(review===true))$("board").scrollLeft=0;
    gapsOnly=review===true;
    const toggle=$("sales-gaps");
    toggle.hidden=!gapsOnly && !(next.sales_assignment_gaps>0 || next.sales_unmapped>0);
    toggle.setAttribute("aria-pressed",String(gapsOnly));
    toggle.textContent=gapsOnly?"Barcha bitimlarga qaytish":"Sotuvchi biriktirilishini tekshirish";
    $("seller").disabled=$("pipeline").disabled=gapsOnly;
    $("add-lead").hidden = !(next.writeback && next.can_write);
    data=next;
    showFollowup(next,gapsOnly);
    resetReceiptReview(next);
    resetSalesReport(next);
    showIntakeReview(next.intake_review, next.assignment_gaps, next.meta_id_overlaps, next.sales_assignment_gaps,
      next.meta_delivery_24h, next.meta_delivery_older, next.meta_delivery_oldest_at, next.sales_unmapped);
    options($("pipeline"),data.pipelines,"Barcha voronkalar");
    const sellers=[...new Set([...data.leads.map(l=>l.seller),$("seller").value].filter(Boolean))].sort((a,b)=>a.localeCompare(b));
    options($("seller"),sellers.map(n=>({id:n,name:n})),"Barcha sotuvchilar");
    $("seller").parentElement.hidden=data.seller_view;
    $("sync").hidden=!data.can_manage;
    const status=data.sync.state;
    const messages={ready:"amoCRM bilan oxirgi tekshiruv: "+time(data.leads_checked_at),
      partial:data.sync.untrusted_scans?.length
        ? "Toʻliq tekshiruvda koʻp yozuv topilmadi. Ular saqlandi. Nusxada ortiqcha yozuvlar boʻlishi mumkin."
        : "Ma’lumotlar qismlab olinmoqda. Hozir yuklangan bitimlar ko‘rsatilgan.",
      never_synced:"Hali ma’lumot olinmagan. Sinxronlashni sozlash kerak.",
      unavailable:"Sinxronlash tugamadi. Bitimlar oxirgi marta tekshirilgan vaqt "+time(data.leads_checked_at)};
    $("notice").textContent=!data.enabled ? "Sinxronlash hali yoqilmagan. Ma’lumotlar joriy deb hisoblanmaydi." :
      (messages[status] || "Sinxronlash tekshirilmoqda.");
    if(!data.writeback)$("notice").textContent+=" Hozir ko‘rish rejimi.";
    $("notice").className=status==="ready" && data.enabled ? "" : "warn";
    if(data.enabled && status==="ready" && (!data.leads_fresh || !data.sync.checked_at || Date.now()/1000-data.sync.checked_at>180)){
      $("notice").textContent=data.leads_covered_until
        ? "Tekshiruv eskirgan yoki tugamagan. Bitimlar shu vaqtgacha tekshirilgan: "+time(data.leads_covered_until)
        : "Bitimlar qaysi vaqtgacha tekshirilgani nomaʼlum.";
      $("notice").className="warn";
    }
    if(selected && pendingEdit){
      const op=data.operations.find(item=>item.id===pendingEdit.request_id);
      if(op)$("edit-status").textContent=labels[op.state]+(reasons[op.reason]?" — "+reasons[op.reason]:"");
    }
    $("prev").disabled=offset===0;
    $("next").disabled=offset+data.limit>=data.loaded_total;
    $("page").textContent=data.loaded_total ? (offset+1)+"–"+Math.min(offset+data.limit,data.loaded_total)+" / "+data.loaded_total : "Bitim yo‘q";
    renderBoard();renderOperations();error("");
  } catch(e) {
    if(version!==boardVersion)return;
    if(data && [401,403].includes(e.status))return resetConsole();
    requestedGaps=gapsOnly;
    resetSalesReport({});
    showIntakeReview(undefined);
    if(gapsOnly && data){
      data.followup=null;
      showFollowup(data,true);
      renderBoard();
    }
    error(e.message+" Oxirgi muvaffaqiyatli ko‘rinish saqlanib turibdi.");
    $("notice").textContent="CRM bilan aloqa uzildi. Ko‘rsatilgan ma’lumot joriyligi tasdiqlanmagan.";
    $("notice").className="warn";
  } finally {
    if(version===boardVersion)boardLoading=false;
  }
}
function renderBoard() {
  if(!data)return;
  const pipeline=$("pipeline").value, seller=$("seller").value;
  const leads=data.leads.filter(l=>(!pipeline || String(l.pipeline_id)===pipeline) &&
    (!seller || l.seller===seller) && !l.is_deleted);
  $("count").textContent=leads.length+" ta ko‘rsatilmoqda";
  const stages=[];
  for(const p of data.pipelines.filter(p=>!pipeline||String(p.id)===pipeline))
    for(const s of p._embedded?.statuses || [])
      stages.push({...s,pipeline_id:p.id,title:pipeline?s.name:p.name+" / "+s.name});
  const known=new Set(stages.map(s=>s.pipeline_id+":"+s.id));
  for(const l of leads)if(!known.has(l.pipeline_id+":"+l.status_id)){
    stages.push({id:l.status_id,pipeline_id:l.pipeline_id,title:"Bosqich #"+l.status_id});
    known.add(l.pipeline_id+":"+l.status_id);
  }
  const board=$("board");board.replaceChildren();
  if(gapsOnly && !leads.length){
    board.append(el("p","Bu sahifada filtrga mos bitim yoʻq.","empty"));
    return;
  }
  if(!stages.length){board.append(el("p",data.enabled?"Hali bitim yoki voronka yuklanmagan.":"Sinxronlash yoqilgach bitimlar shu yerda ko‘rinadi.","empty"));return;}
  if(gapsOnly && data.followup)sortFollowupStages(stages,leads);
  for(const stage of stages){
    const items=leads.filter(l=>l.pipeline_id===stage.pipeline_id&&l.status_id===stage.id);
    if(gapsOnly && !items.length)continue;
    const col=el("section",undefined,"column"),head=el("div",undefined,"column-head");
    head.append(el("h2",stage.title),el("span",String(items.length)));col.append(head);
    for(const lead of items){
      const card=el("button",undefined,"lead-card");card.type="button";
      card.append(el("strong",lead.name),el("span",money(lead),"amount"));
      const meta=el("div",undefined,"card-meta");meta.append(el("span",sellerLabel(lead)),el("span","#"+lead.id));card.append(meta);
      addFollowup(card,lead);
      const op=activeOp(lead.id);if(op)card.append(el("span",labels[op.state],"pending"));
      card.addEventListener("click",()=>openLead(lead.id));col.append(card);
    }
    if(!items.length)col.append(el("div","Bu sahifada bitim yo‘q","empty"));
    board.append(col);
  }
}
function renderOperations() {
  const root=$("operations");root.replaceChildren();
  if(!data.operations.length){root.append(el("p","Hozircha o‘zgarish yo‘q.","subtle"));return;}
  for(const op of data.operations){
    const row=el("div",undefined,"op"),link=el("button","#"+op.lead_id);
    link.onclick=()=>openLead(op.lead_id);row.append(link,el("span",time(op.changed_at),"subtle"));
    const text=labels[op.state] || op.state, reason=reasons[op.reason];
    row.append(el("span",text+(reason?" — "+reason:""),"op-state "+(op.state==="applied"?"op-ok":"op-error")));
    if(data.can_write && ["queued","conflict","uncertain"].includes(op.state)){
      const b=el("button","Bekor qilish");b.onclick=async()=>{b.disabled=true;try{
        await request("/operations/"+op.id+"/discard",{method:"POST"});await load();
      }catch(e){error(e.message);}finally{b.disabled=false;}};row.append(b);
    }
    root.append(row);
  }
}
function phones(contact) {return (contact.custom_fields_values || []).filter(f=>f.field_code==="PHONE")
  .flatMap(f=>f.values || []).map(v=>v.value).filter(Boolean);}
function fieldRow(f) {const row=el("div",undefined,"field-row");row.append(el("span",f.name,"field-name"),el("span",f.value,"field-value"));return row;}
function renderFields(fields) {
  const root=$("fields");root.replaceChildren(...fields.main.map(fieldRow));
  if(!fields.main.length)root.append(el("p","Qoʻshimcha maʼlumot kiritilmagan.","subtle"));
  if(fields.tracking.length){
    const more=el("details",undefined,"tracking");more.append(el("summary","Reklama izlari ("+fields.tracking.length+")"),...fields.tracking.map(fieldRow));
    root.append(more);
  }
}
const noteKinds={sms_in:"Kiruvchi SMS",sms_out:"Chiquvchi SMS",attachment:"Fayl biriktirilgan",
  service_message:"Tizim xabari",extended_service_message:"Tizim xabari",geolocation:"Joylashuv"};
function duration(sec){if(!Number.isFinite(sec))return "davomiyligi nomaʼlum";
  const m=Math.floor(sec/60),s=sec%60;return (m?m+" daq ":"")+s+" s";}
function noteText(n){
  if(n.call){const head="Qoʻngʻiroq ("+(n.call.direction==="in"?"kiruvchi":"chiquvchi")+"), "+duration(n.call.duration);
    return n.text?head+"\n"+n.text:head;}
  return n.text || noteKinds[n.type] || "Hodisa";
}
async function openLead(id) {
  const version=++detailVersion;
  try {
    const result=await request("/leads/"+id);
    if(version!==detailVersion)return;
    selected=result.lead;pendingEdit=null;
    $("lead-id").textContent="Bitim #"+id;$("name").value=selected.name;
    $("owner").replaceChildren(...data.users.map(u=>new Option(u.name,String(u.id))));
    $("owner").value=String(selected.responsible_user_id);
    $("price").textContent=money(selected);
    const stages=data.pipelines.find(p=>p.id===selected.pipeline_id)?._embedded?.statuses || [];
    $("stage").replaceChildren(...stages.map(s=>new Option(s.name,String(s.id))));
    $("stage").value=String(selected.status_id);
    const editable=data.writeback&&data.can_write&&!activeOp(id)&&!selected.is_deleted;
    $("activity").hidden=!editable;
    $("activity-text").value=$("due").value="";
    $("owner").disabled=!editable||!data.can_manage;
    $("name").readOnly=!editable;$("stage").disabled=!editable;$("save").disabled=!editable;
    $("edit-status").textContent=activeOp(id)?"Avval kutilayotgan o‘zgarish holatini tekshiring.":editable?
      "Saqlash amoCRM’dagi shu bitimni ham o‘zgartiradi.":"Hozir ko‘rish rejimi.";
    renderFields(result.fields || {main:[],tracking:[]});
    const contactRoot=$("contacts");contactRoot.replaceChildren();
    for(const c of result.contacts)contactRoot.append(el("div",(c.name || "Kontakt #"+c.id)+"\n"+(phones(c).join(", ")||"Telefon kiritilmagan"),"contact"));
    for(const co of result.companies || [])contactRoot.append(el("div","Kompaniya: "+(co.name || "#"+co.id),"contact"));
    if(!result.contacts.length && !(result.companies || []).length)contactRoot.append(el("p","Kontakt ma’lumoti hali yuklanmagan.","subtle"));
    const taskRoot=$("tasks");taskRoot.replaceChildren();
    for(const t of result.tasks)taskRoot.append(el("div",t.text+"\n"+(t.is_completed?"Bajarilgan":"Muddat: "+time(t.complete_till)),"task"));
    if(result.tasks_total>result.tasks.length)taskRoot.append(el("p",result.tasks.length+" / "+result.tasks_total+" ta vazifa ko‘rsatilgan. Qolgan tarix amoCRM’da.","subtle"));
    if(!result.tasks.length)taskRoot.append(el("p","Yuklangan nusxada vazifa yo‘q.","subtle"));
    $("source").hidden=true;
    // The configured account URL is supplied by the backend; never infer a subdomain.
    if(data.source_url){$("source").href=data.source_url+"/leads/detail/"+id;$("source").hidden=false;}
    $("notes").replaceChildren(el("p","Izohlar yuklanmoqda…","subtle"));
    if(!$("detail").open)$("detail").showModal();
    $("name").focus();
    try {
      const notes=await request("/leads/"+id+"/notes");
      if(version!==detailVersion)return;
      $("notes").replaceChildren(...notes.notes.map(n=>el("div",time(n.created_at)+"\n"+noteText(n),"note")));
      if(!notes.notes.length)$("notes").append(el("p","So‘nggi izohlar yo‘q.","subtle"));
    }catch(e){if(version===detailVersion)$("notes").replaceChildren(el("p",e.message,"subtle"));}
  }catch(e){error(e.message);}
}
$("edit").addEventListener("submit",async event=>{
  event.preventDefault();if(!selected)return;
  const patch={};
  if($("name").value!==selected.name)patch.name=$("name").value;
  if(Number($("stage").value)!==selected.status_id)patch.status_id=Number($("stage").value);
  if(!$("owner").disabled && $("owner").value && Number($("owner").value)!==selected.responsible_user_id)
    patch.responsible_user_id=Number($("owner").value);
  const text=$("activity-text").value.trim(), due=$("due").value;
  if(due&&!text){$("edit-status").textContent="Vazifa matnini kiriting.";return;}
  if(text){
    if(Object.keys(patch).length){$("edit-status").textContent="Bitim va izohni alohida saqlang.";return;}
    if(due)patch.task={text,complete_till:Math.floor(new Date(due).getTime()/1000)};
    else patch.note=text;
  }
  if(!Object.keys(patch).length){$("edit-status").textContent="O‘zgarish kiritilmadi.";return;}
  const signature=JSON.stringify(patch);
  if(!pendingEdit || pendingEdit.signature!==signature)pendingEdit={signature,request_id:crypto.randomUUID()};
  $("save").disabled=true;
  try {
    const op=await request("/leads/"+selected.id,{method:"PATCH",body:JSON.stringify({
      request_id:pendingEdit.request_id,revision:selected.revision,patch})});
    $("edit-status").textContent=labels[op.state];$("name").readOnly=true;$("stage").disabled=true;
    $("owner").disabled=true;$("activity").hidden=true;await load();
  }catch(e){$("edit-status").textContent=e.message;$("save").disabled=false;}
});
$("detail").addEventListener("close",()=>{detailVersion++;selected=null;});
$("close").onclick=()=>$("detail").close();
$("pipeline").onchange=renderBoard;$("seller").onchange=renderBoard;
$("search").oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>{offset=0;refreshBoard();},300);};
$("prev").onclick=()=>{offset=Math.max(0,offset-200);refreshBoard();};
$("next").onclick=()=>{offset+=200;refreshBoard();};
$("sync").onclick=async()=>{ $("sync").disabled=true;try{await request("/sync",{method:"POST"});
  $("notice").textContent="Yangilash so‘raldi. Natija keyingi tekshiruvda ko‘rinadi.";
}catch(e){error(e.message);}finally{$("sync").disabled=false;}};
$("add-lead").onclick=()=>$("intake").showModal();
$("cancel-intake").onclick=()=>$("intake").close();
function clearOverlaps(){
  $("overlap-groups").replaceChildren();
  $("overlap-result").textContent="";
}
$("overlap-review").ontoggle=clearOverlaps;
function matchLabel(id,result){
  const pipelineId=result.pipeline_ids?.[id];
  const name=data?.pipelines?.find(p=>p.id===pipelineId)?.name;
  return (name ? name+" / " : "")+"Bitim #"+id;
}
$("check-overlaps").onclick=async()=>{
  const button=$("check-overlaps");
  button.disabled=true;
  clearOverlaps();
  $("overlap-result").textContent="Tekshirilmoqda…";
  try{
    const result=await request("/overlaps");
    if(!$("overlap-review").open)return;
    $("overlap-result").textContent="Bir nechta kontaktdagi raqamlar soni "+result.shared_numbers+
      ". Bir nechta ochiq bitimdagi raqamlar soni "+result.groups.length+".";
    for(const [index,ids] of result.groups.entries()){
      const row=el("p","Raqam "+(index+1)+" ");
      const common=result.common_contact?.[index];
      if(typeof common==="boolean"){
        row.append(el("span",common ? "Barcha bitimlarda umumiy kontakt bor. "
          : "Bu raqam uchun barcha bitimlarga umumiy kontakt yoʻq. "));
      }
      for(const id of ids){
        const link=el("button",matchLabel(id,result));
        link.type="button";
        link.onclick=()=>openLead(id);
        row.append(link);
      }
      $("overlap-groups").append(row);
    }
  }catch(e){$("overlap-result").textContent=e.message;}
  finally{button.disabled=false;}
};
let intakeRevision=0;
function resetCheck(){
  intakeRevision++;
  $("intake-status").replaceChildren();
}
$("intake-form").oninput=resetCheck;
$("intake").onclose=resetCheck;
function showMatches(check,body,revision){
  const status=$("intake-status");
  status.textContent=check.matched===null
    ? "CRM yangilanmoqda. Bu raqamni tekshirib boʻlmadi. "
    : "Bu raqam CRMʼda bor. Ochiq bitimlar soni "+check.open+". ";
  for(const id of check.lead_ids || []){
    const link=el("button",matchLabel(id,check)+" ni ochish");
    link.type="button";
    link.onclick=async()=>{
      $("intake").close();
      await openLead(id);
    };
    status.append(link);
  }
  const extra=el("button","Alohida kontakt va yangi bitim ochish");
  extra.type="button";
  extra.onclick=()=>submitLead(body,revision,true);
  status.append(extra);
}

async function submitLead(body,revision,confirmed){
  if($("submit-intake").disabled || revision!==intakeRevision)return;
  $("submit-intake").disabled=true;
  $("intake-status").textContent="Tekshirilmoqda…";
  try{
    if(!confirmed){
      const check=await request("/phone-check",{method:"POST",body:JSON.stringify(body)});
      if(revision!==intakeRevision || !$("intake").open)return;
      if(check.matched!==false){
        showMatches(check,body,revision);
        return;
      }
    }
    $("intake-status").textContent="Saqlanmoqda…";
    $("lead-name").readOnly=$("lead-phone").readOnly=true;
    const result=await request("/leads",{method:"POST",body:JSON.stringify({...body,confirm_separate:confirmed})});
    $("intake-form").reset();$("intake-status").textContent="";$("intake").close();
    offset=0;$("search").value="";await load(false);
    $("notice").textContent="Mijoz saqlandi. Bitim #"+result.lead_id;
  }catch(e){if(revision===intakeRevision)$("intake-status").textContent=e.message;}
  finally{
    $("lead-name").readOnly=$("lead-phone").readOnly=false;
    $("submit-intake").disabled=false;
  }
}
$("intake-form").onsubmit=event=>{
  event.preventDefault();
  const body={name:$("lead-name").value,phone:$("lead-phone").value};
  return submitLead(body,intakeRevision,false);
};
function refreshBoard(review=requestedGaps){
  load(review).catch(()=>error("Bitimlarni yangilab boʻlmadi."));
}
refreshBoard();
setInterval(()=>{if(!document.hidden && !boardLoading)refreshBoard();},15000);
