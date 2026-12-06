/* Four course assignment tasks. Uses upstream showModal(), refresh(), ME on homepage.
   Inherited demo identity model is not real authentication; see README. */
const ceEsc = x => String(x ?? '').replace(/[<>&"']/g, c => ({'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;',"'":'&#39;'}[c]));
async function courseReq(path, body){
  const res = await fetch(path, body===undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  let payload; try {payload=await res.json();}catch(e){payload={detail:'网络响应格式错误'};}
  if(!res.ok) throw new Error(payload.detail || `HTTP ${res.status}`);
  return payload;
}
const courseStatus = {normal:'正常',warning:'警告',suspended:'暂停接单',blocked:'已封禁'};

async function courseLoadProfile(){
  const el=document.getElementById('course_profile');
  if(!el || typeof ME==='undefined' || !ME){if(el) el.textContent='请先登录';return;}
  try{
    const p=await courseReq(`/api/course/credit/${ME.id}`);
    el.innerHTML=`<p>信用分：<b>${p.score}/100</b> · 状态：<b>${ceEsc(courseStatus[p.risk_status])}</b></p>
       <p>发布任务冻结赏金：¥${Number(p.requester_reward_held).toFixed(2)} · 接单押金冻结：¥${Number(p.runner_deposit_held).toFixed(2)}</p>
       <details><summary>处罚与处理记录（${p.sanctions.length}）</summary>
       ${p.sanctions.map(s=>`<div style="padding:8px;border-top:1px solid #eee">
         #${s.id} · ${ceEsc(s.kind)} · ${ceEsc(s.reason)} · ${ceEsc(s.status)}
         ${s.expires_at?` · 截止 ${ceEsc(s.expires_at)} UTC`:''}
         ${s.status==='active'?`<button class="sm ghost" onclick="courseAppeal(${s.id})">提交申诉</button>`:''}
       </div>`).join('') || '暂无处罚'}</details>`;
  }catch(e){el.textContent='加载信用信息失败：'+e.message;}
}

function courseHandover(eid){
  if(!ME)return alert('请先登录');
  showModal('交接核对：两码一致 + 照片留证',`
    <p style="font-size:13px;color:#667">将物品上的编号与取件码逐项核对。两个编号都正确并上传真实照片，才能提交发布者核对。</p>
    <label>物品编号（读取包裹标签）</label><input id="ce_item_number" maxlength="100" placeholder="请输入实际物品编号">
    <label>取件码（仅绑定的跑腿员可见）</label><input id="ce_pickup_code" maxlength="100" autocomplete="off" placeholder="请输入该包裹取件码">
    <label>交接照片（JPG/PNG/WEBP，最多5MB）</label>
    <input type="file" id="ce_photo" accept="image/jpeg,image/png,image/webp" capture="environment">
    <img id="ce_preview" style="display:none;max-width:100%;max-height:250px;margin-top:10px" alt="交接照片预览">
    <label>交接备注（可选）</label><textarea id="ce_note" maxlength="500" rows="2" placeholder="描述外包装状态，不要拍到个人隐私"></textarea>
    <button id="ce_send" style="margin-top:10px" onclick="courseSubmitHandover(${eid})">提交双重核对</button>`);
  document.getElementById('ce_photo').onchange=ev=>{
    const f=ev.target.files[0],img=document.getElementById('ce_preview');
    if(!f)return;
    const url=URL.createObjectURL(f);img.src=url;img.style.display='block';img.onload=()=>URL.revokeObjectURL(url);
  };
}
async function courseSubmitHandover(eid){
  const f=document.getElementById('ce_photo').files[0];
  const item=document.getElementById('ce_item_number').value.trim();
  const code=document.getElementById('ce_pickup_code').value.trim();
  if(!f || !item || !code)return alert('请填写物品编号、取件码并上传交接照片');
  if(f.size>5*1024*1024)return alert('图片不能超过5MB');
  const btn=document.getElementById('ce_send');btn.disabled=true;
  const fd=new FormData();
  fd.append('user_id',ME.id);fd.append('item_number',item);fd.append('pickup_code',code);
  fd.append('note',document.getElementById('ce_note').value);fd.append('photo',f);
  try{
    const res=await fetch(`/api/errands/${eid}/handover`,{method:'POST',body:fd});
    const out=await res.json();
    if(!res.ok)throw new Error(out.detail || res.status);
    closeModal();alert(out.message);refresh();
  }catch(err){alert('交接核对失败：'+err.message);btn.disabled=false;}
}
function courseReview(eid){
  if(!ME)return alert('请先登录');
  showModal('发布者核对交接凭证',`
    <p style="font-size:13px;color:#667">请将照片和实际交接包裹进行比较。发现损坏可先发起争议，管理员裁定前不会扣押金。</p>
    <img id="ce_review_image" style="display:block;max-width:100%;max-height:350px;margin:8px auto" alt="交接照片">
    <label>拒绝原因</label><textarea id="ce_reject_note" rows="2" maxlength="500" placeholder="如：图片模糊、物品与预期不符"></textarea>
    <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap">
      <button id="ce_accept" class="green" onclick="courseDecideHandover(${eid},true)">确认交接并结算</button>
      <button id="ce_reject" class="ghost" onclick="courseDecideHandover(${eid},false)">拒绝并要求重拍</button>
      <button class="ghost" onclick="courseReportCase(${eid},'damage')">物品损坏：发起核查</button>
    </div>`);
  const im=document.getElementById('ce_review_image');
  im.src=`/api/errands/${eid}/handover/photo?user_id=${ME.id}&v=${Date.now()}`;
  im.onerror=()=>{im.alt='照片加载失败，请确认照片已提交';};
}
async function courseDecideHandover(eid,approved){
  const reason=document.getElementById('ce_reject_note').value.trim();
  if(!approved && reason.length<3)return alert('拒绝原因至少3个字');
  if(approved && !confirm('确认后将释放冻结的悬赏并返还接单押金。确认继续？'))return;
  document.getElementById('ce_accept').disabled=true;document.getElementById('ce_reject').disabled=true;
  try{
    const out=await courseReq(`/api/errands/${eid}/handover/review`,{user_id:ME.id,approved,reason});
    closeModal();alert(out.message);refresh();
  }catch(err){alert(err.message);document.getElementById('ce_accept').disabled=false;document.getElementById('ce_reject').disabled=false;}
}
function courseReportCase(eid,kind){
  if(!ME)return alert('请先登录');
  const msg=kind==='no_show'?'申请核实：跑腿员未履约':'申请核实：物品损坏';
  showModal(msg,`
    <p style="font-size:13px;color:#667">提交争议本身不会罚款，只有管理员查证属实才能没收接单押金。请写下可核查的事实与证据来源。</p>
    <label>事实说明与证据（至少12字）</label><textarea id="ce_case_evidence" rows="5" maxlength="2000" placeholder="例如：约定时间、聊天记录、包裹照片显示的问题"></textarea>
    <button style="margin-top:10px" onclick="courseSubmitCase(${eid},'${kind}')">提交平台人工核实</button>`);
}
async function courseSubmitCase(eid,kind){
  const evidence_note=document.getElementById('ce_case_evidence').value.trim();
  if(evidence_note.length<12)return alert('请至少填写12字的证据说明');
  try{
    const out=await courseReq('/api/course/cases',{user_id:ME.id,errand_id:eid,kind,evidence_note});
    closeModal();alert(out.message);refresh();
  }catch(e){alert('提交失败：'+e.message);}
}
function courseRate(eid){
  showModal('双方满意度评价（信用评分接口）',`
    <p style="font-size:13px;color:#667">完成交接后，每人只能评价对方一次。此接口以后可以对接队友的正式评分页面。</p>
    <label>评分（1=差，5=很好）</label>
    <select id="ce_rating"><option value="5">5 星</option><option value="4">4 星</option><option value="3">3 星</option><option value="2">2 星</option><option value="1">1 星</option></select>
    <button style="margin-top:10px" onclick="courseSubmitRating(${eid})">提交评价</button>`);
}
async function courseSubmitRating(eid){
  try{
    await courseReq('/api/course/ratings',{user_id:ME.id,errand_id:eid,score:Number(document.getElementById('ce_rating').value)});
    closeModal();alert('评价已登记，并用于计算对方信用分');courseLoadProfile();
  }catch(e){alert('评价失败：'+e.message);}
}
function courseAppeal(sanctionId){
  showModal('申诉处罚 #'+sanctionId,`
    <p style="font-size:13px;color:#667">解释你认为处罚有误的原因。管理员审核通过会撤销处罚；涉及误没收押金时可返还模拟币。</p>
    <textarea id="ce_appeal_reason" rows="5" maxlength="2000" placeholder="至少8字"></textarea>
    <button style="margin-top:10px" onclick="courseSubmitAppeal(${sanctionId})">正式提交申诉</button>`);
}
async function courseSubmitAppeal(sanction_id){
  const reason=document.getElementById('ce_appeal_reason').value.trim();
  if(reason.length<8)return alert('请填写至少8个字');
  try{
    await courseReq('/api/course/appeals',{user_id:ME.id,sanction_id,reason});
    closeModal();alert('申诉已提交，等待平台人工处理');
  }catch(e){alert('申诉失败：'+e.message);}
}
async function courseMyAppeals(){
  if(!ME)return alert('请先登录');
  try{
    const a=await courseReq(`/api/course/appeals?user_id=${ME.id}`);
    showModal('我的申诉记录',a.length?a.map(x=>`<p>#${x.id} | 处罚 #${x.sanction_id} | ${ceEsc(x.status)}<br>
       <small>${ceEsc(x.reason)}<br>管理员说明：${ceEsc(x.admin_note || '尚未处理')}</small></p>`).join('<hr>'):'暂无申诉');
  }catch(e){alert(e.message);}
}

/* Separate administrator entry: /course-admin */
const courseAdminKey = () => document.getElementById('course_admin_key')?.value.trim() || '';
async function courseAdminLoad(){
  const root=document.getElementById('course_admin_content');if(!root)return;
  const key=courseAdminKey();if(!key){root.textContent='先输入管理员口令';return;}
  try{
    const q='?key='+encodeURIComponent(key);
    const [overview,cases,appeals]=await Promise.all([
      courseReq('/api/course/admin/overview'+q),
      courseReq('/api/course/admin/cases'+q),
      courseReq('/api/course/admin/appeals'+q),
    ]);
    root.innerHTML=`<section><h3>用户信用和分级管理</h3>
      <p>平台已没收的模拟押金资金池：¥${overview.platform_pool_rmb}</p>
      ${overview.users.map(u=>`<p>#${u.id} ${ceEsc(u.name)} · ${u.score}/100 · ${ceEsc(courseStatus[u.risk_status])}
        <button class="ce-small" onclick="courseAdminManual(${u.id},'warning')">警告</button>
        <button class="ce-small" onclick="courseAdminManual(${u.id},'suspend')">暂停7天</button>
        <button class="ce-small" onclick="courseAdminManual(${u.id},'block')">封禁</button></p>`).join('')}</section>
      <section><h3>履约/物损争议</h3>${cases.map(c=>`<article>
          <b>Case #${c.id}</b> · 任务 #${c.errand_id} · ${ceEsc(c.kind)} · ${ceEsc(c.status)}<br>
          投诉内容：${ceEsc(c.evidence_note)}<br>管理员说明：${ceEsc(c.admin_note || '')}<br>
          ${c.status==='open'?`<button onclick="courseAdminDecideCase(${c.id},true)">核实属实（扣押金）</button>
            <button onclick="courseAdminDecideCase(${c.id},false)">证据不足/不成立</button>`:''}
         </article>`).join('') || '暂无争议'}</section>
      <section><h3>用户申诉</h3>${appeals.map(a=>`<article>
         <b>Appeal #${a.id}</b> · 用户 #${a.user_id} · ${ceEsc(a.kind)} · ${ceEsc(a.status)}<br>
         申诉原因：${ceEsc(a.reason)}<br>原处罚：${ceEsc(a.penalty_reason)}<br>
         ${a.status==='pending'?`<button onclick="courseAdminDecideAppeal(${a.id},true)">申诉成立（撤销处罚）</button>
           <button onclick="courseAdminDecideAppeal(${a.id},false)">驳回申诉</button>`:''}
         </article>`).join('') || '暂无申诉'}</section>`;
  }catch(e){root.textContent='加载失败：'+e.message;}
}
async function courseAdminManual(uid,kind){
  const reason=prompt(`对用户 #${uid} 发出 ${kind}，请写明证据和规则依据（不少于8字）：`);
  if(!reason)return;
  if(reason.trim().length<8)return alert('原因需要至少8字');
  try{
    await courseReq('/api/course/admin/sanctions',{key:courseAdminKey(),user_id:uid,kind,reason});
    alert('处罚已记录，用户可申诉');courseAdminLoad();
  }catch(e){alert(e.message);}
}
async function courseAdminDecideCase(cid,confirmed){
  const note=prompt('请写入人工查证结果、证据和理由（至少8字）');
  if(!note)return;
  if(note.trim().length<8)return alert('理由需要至少8字');
  if(confirmed&&!confirm('确认为真将没收接单押金、取消任务并退还发布方悬赏。确定？'))return;
  try{
    await courseReq(`/api/course/admin/cases/${cid}/decision`,{key:courseAdminKey(),confirmed,note});
    alert('裁定完成');courseAdminLoad();
  }catch(e){alert(e.message);}
}
async function courseAdminDecideAppeal(aid,approved){
  const note=prompt('写入申诉裁定的事实和理由（至少8字）');
  if(!note)return;
  if(note.trim().length<8)return alert('理由需要至少8字');
  try{
    await courseReq(`/api/course/admin/appeals/${aid}/decision`,{key:courseAdminKey(),approved,note});
    alert('申诉处理完成');courseAdminLoad();
  }catch(e){alert(e.message);}
}
