/* Add-on for course exception order handling. Classroom-only identity model. */
function exceptionRelist(eid){
  if(typeof ME==='undefined' || !ME) return alert('请先登录');
  showModal('重新发布异常订单', `
    <p style="font-size:13px;color:#667">仅限超时无人接单、或经管理员核实爽约而取消的订单。新订单会重新冻结赏金；旧订单不会删除。</p>
    <label>新的有效取件码（不会复用原订单的取件码）</label>
    <input id="ex_pickup_code" maxlength="100" autocomplete="off" placeholder="请向快递站确认取件码仍然有效">
    <label>等待接单时长（小时，1～168）</label>
    <input id="ex_open_hours" type="number" min="1" max="168" value="24">
    <button id="ex_relist_btn" onclick="exceptionConfirmRelist(${eid})">重新发布并冻结赏金</button>`);
}
async function exceptionConfirmRelist(eid){
  const code=document.getElementById('ex_pickup_code').value.trim();
  const hours=Number(document.getElementById('ex_open_hours').value);
  if(!code || !Number.isInteger(hours) || hours<1 || hours>168) return alert('请填写新取件码与有效的接单时长');
  if(!confirm('将按原订单赏金再次冻结模拟余额并创建新任务。继续？'))return;
  const btn=document.getElementById('ex_relist_btn');btn.disabled=true;
  try{
    const r=await courseReq(`/api/course/errands/${eid}/relist`, {user_id:ME.id,pickup_code:code,open_hours:hours});
    closeModal();alert(`已重新发布为任务 #${r.id}，原订单记录仍保留`);refresh();
  }catch(err){alert('重新发布失败：'+err.message);btn.disabled=false;}
}
