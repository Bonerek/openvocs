import {helpField,helpControl} from '/static/field_help.js';
// Extended administration screens, kept separate from the generic entity editor.
let ui;
export function configure(value){ui=value;}
const $=s=>document.querySelector(s);
function button(text,action){const b=ui.node('button',text);b.type='button';b.onclick=async()=>{b.disabled=true;try{await action();}catch(e){ui.message(e);}finally{b.disabled=false;}};return b;}
function json(value){return ui.node('pre',JSON.stringify(value,null,2));}
async function nodes(){return await ui.api('entities/nodes');}
function picker(items,label='Server'){const select=ui.node('select');select.setAttribute('aria-label',label);for(const item of items)select.append(new Option(item.name||item.id,item.id));return select;}
function field(form,label,name,type='text',value=''){const wrap=ui.node('div',undefined,'form-field');let input;if(Array.isArray(type)){input=ui.node('select');for(const option of type)input.append(new Option(option,option));}else{input=ui.node('input');input.type=type;}input.name=name;if(type==='checkbox')input.checked=!!value;else input.value=value??'';helpField(wrap,input,label,'accounts',name);form.append(wrap);return input;}

export async function render(page,root){
 if(page==='sip_media'){await sipMedia(root);return true;}
 if(page==='accounts'){await accounts(root);return true;}
 if(page==='deployments'){await deployments(root);return true;}
 if(page==='system'){await system(root);return true;}
 if(page==='history'){await history(root);return true;}
 if(page==='alarms'){await alarms(root);return true;}
 if(page==='layout_editor'){await layoutEditor(root);return true;}
 return false;
}

async function accounts(root){
 const list=await ui.api('admin/accounts');root.replaceChildren(ui.node('p','Individual administrator accounts. Viewer: read only. Operator: monitor, acknowledge alarms and operate SIP. Admin: configuration and server control.','muted'));
 root.append(ui.table(list,['username','name','role','disabled'],r=>editor(r)),button('New administrator',()=>editor()));
 function editor(row){const dialog=ui.node('dialog'),form=ui.node('form');form.append(ui.node('h2',row?'Edit administrator':'New administrator'));
  const username=field(form,'Username','username','text',row?.username);username.required=true;username.disabled=!!row;
  field(form,'Display name','name','text',row?.name);field(form,'Role','role',['viewer','operator','admin'],row?.role||'viewer');
  const password=field(form,row?'New password (leave blank to retain)':'Password','password','password');password.minLength=12;password.autocomplete='new-password';password.required=!row;
  if(row)field(form,'Disabled','disabled','checkbox',row.disabled);
  const error=ui.node('p');error.setAttribute('role','alert');form.append(error);const cancel=button('Cancel',()=>dialog.close()),save=ui.node('button','Save account');form.append(cancel,save);
  form.onsubmit=async e=>{e.preventDefault();save.disabled=true;try{const values=Object.fromEntries(new FormData(form));if(!values.password)delete values.password;if(row)values.disabled=form.elements.disabled.checked;await ui.api('admin/accounts'+(row?'/'+row.id:''),{method:row?'PUT':'POST',body:JSON.stringify(values)});dialog.close();await accounts(root);}catch(e){error.textContent=e.message;}finally{save.disabled=false;}};
  dialog.append(form);document.body.append(dialog);dialog.addEventListener('close',()=>dialog.remove());dialog.showModal();
 }
}

async function deployments(root){
 const server=picker(await nodes());root.replaceChildren(ui.node('p','Create a frozen plan, review the file differences and restart list, then explicitly apply it. Drift blocks deployment; backups support rollback.','muted'),server);
 helpControl(server,'Server','deployment','server');
 root.append(button('Prepare deployment plan',async()=>{const plan=await ui.api('deployments/plan',{method:'POST',body:JSON.stringify({node_id:server.value})});showPlan(plan);}));
 const list=await ui.api('deployments');root.append(ui.table(list,['created_at','node_id','state','actor'],async row=>showPlan(await ui.api('deployments/'+row.id))));
 function showPlan(plan){const dialog=ui.node('dialog'),section=ui.node('section');section.append(ui.node('h2','Deployment '+plan.id),ui.node('p','Restarts: '+(plan.restarts?.join(', ')||'none — auth changes use WebSocket reload')),ui.node('p','Stops: '+(plan.stops?.join(', ')||'none')),json(plan.diff));const confirm=ui.node('label'),check=ui.node('input');check.type='checkbox';confirm.append(check);section.append(confirm);helpControl(check,'I reviewed these changes and the service interruption shown above.','deployment','confirm');const state=ui.node('p');section.append(state);
  const run=action=>async()=>{if(!check.checked)throw Error('Review and confirm the displayed plan first');try{const result=await ui.api('deployments/'+plan.id+'/'+action,{method:'POST',body:JSON.stringify({digest:plan.digest})});state.textContent=result.state;await deployments(root);}catch(e){state.textContent=e.message;}};
  if(plan.state==='planned')section.append(button('Apply reviewed plan',run('apply')));
  if(['applied','failed','recovery_required'].includes(plan.state))section.append(button('Restore previous configuration',run('rollback')));
  section.append(button('Close',()=>dialog.close()));dialog.append(section);document.body.append(dialog);dialog.addEventListener('close',()=>dialog.remove());dialog.showModal();
 }
}

async function system(root){
 const nodeList=await nodes(),latest=await ui.api('monitor/nodes');root.replaceChildren(button('Collect now',async()=>{await ui.api('monitor/collect',{method:'POST'});await system(root);}));
 for(const node of nodeList){const sample=latest[node.id];const section=ui.node('section',undefined,'system-section');section.append(ui.node('h2',node.name||node.id));
  if(!sample||sample.stale)section.append(ui.node('p','No fresh agent sample. Metrics are unknown.','muted'));
  if(sample?.agent_error)section.append(ui.node('p',sample.agent_error));
  const host=sample?.host;
  if(host){const cards=ui.node('div',undefined,'cards');for(const [name,value] of [['CPU',host.cpu_percent==null?'Unknown':host.cpu_percent.toFixed(1)+' %'],['Memory used',((1-host.memory_available/host.memory_total)*100).toFixed(1)+' %'],['Disk free',(host.disk_free/1024**3).toFixed(1)+' GiB'],['Uptime',(host.uptime_seconds/3600).toFixed(1)+' h']]){const card=ui.node('div',name,'card');card.append(ui.node('strong',value));cards.append(card);}section.append(cards,ui.node('p','Sample: '+new Date(sample.sampled_at*1000).toISOString(),'muted'));
   section.append(ui.table(host.services,['Id','ActiveState','MainPID','cpu_percent','memory_bytes','NRestarts'],service=>serviceDialog(node,service)));
   const count=ui.node('input');count.type='number';count.min=1;count.max=128;count.value=host.services.filter(s=>s.Id.startsWith('openvocs-mixer@')&&s.ActiveState==='active').length||1;count.setAttribute('aria-label','Requested mixer process count');
   section.append(ui.node('h3','Mixer processes'),count,button('Set mixer process count',async()=>{const requested=Number(count.value),current=host.services.filter(s=>s.Id.startsWith('openvocs-mixer@')&&s.ActiveState==='active').length;let confirmStop=false;if(requested<current)confirmStop=confirm('Stopping mixer processes can interrupt active audio. Continue?');if(requested<current&&!confirmStop)return;await ui.api('nodes/'+node.id+'/mixers',{method:'POST',body:JSON.stringify({count:requested,confirm_stop:confirmStop})});await ui.api('monitor/collect',{method:'POST'});await system(root);}));
   helpControl(count,'Requested mixer process count','monitoring','count');
   section.append(ui.node('h3','Network interfaces'),ui.table(Object.entries(host.network).map(([name,value])=>({name,...value})),['name','rx_bytes','tx_bytes','rx_errors','tx_errors']));
  }root.append(section);
 }
 async function serviceDialog(node,service){const dialog=ui.node('dialog'),box=ui.node('div');const unit=service.Id.replace(/\.service$/,'');box.append(ui.node('h2',service.Id));const logs=await ui.api('nodes/'+node.id+'/logs/'+encodeURIComponent(unit));box.append(ui.node('pre',logs.text));for(const action of ['start','stop','restart'])box.append(button(action,async()=>{if(!confirm(action+' '+unit+'? This can affect active voice connections.'))return;await ui.api('nodes/'+node.id+'/service',{method:'POST',body:JSON.stringify({unit,action})});dialog.close();}));box.append(button('Close',()=>dialog.close()));dialog.append(box);document.body.append(dialog);dialog.addEventListener('close',()=>dialog.remove());dialog.showModal();}
}

async function history(root){
 const server=picker(await nodes());const hours=ui.node('input');hours.type='number';hours.min=1;hours.max=168;hours.value=24;hours.setAttribute('aria-label','History hours');const metric=picker(['cpu_percent','memory_used_percent','disk_free_percent','mixers_free'].map(id=>({id,name:id.replaceAll('_',' ')})),'Metric');const view=ui.node('div');root.replaceChildren(server,hours,metric,button('Load history',load),view);helpControl(server,'Server','monitoring','server');helpControl(hours,'History hours','monitoring','hours');helpControl(metric,'Metric','monitoring','metric');
 async function load(){const samples=await ui.api('monitor/history/'+server.value+'?hours='+hours.value);view.replaceChildren();const points=samples.filter(s=>s.payload.values?.[metric.value]!=null).map(s=>({time:s.sampled_at,value:s.payload.values[metric.value]}));if(!points.length){view.append(ui.node('p','No samples for this metric yet.','muted'));return;}
  const canvas=ui.node('canvas');canvas.width=1000;canvas.height=280;canvas.style.width='100%';canvas.setAttribute('role','img');canvas.setAttribute('aria-label',metric.value+' history');view.append(canvas);const c=canvas.getContext('2d'),max=Math.max(metric.value==='mixers_free'?1:100,...points.map(p=>p.value));c.fillStyle='#142131';c.fillRect(0,0,1000,280);c.strokeStyle='#4d93c8';c.lineWidth=2;c.beginPath();const first=points[0].time,span=Math.max(1,points.at(-1).time-first);points.forEach((p,i)=>{const x=45+900*(p.time-first)/span,y=240-200*p.value/max;if(!i||p.time-points[i-1].time>90)c.moveTo(x,y);else c.lineTo(x,y);});c.stroke();c.fillStyle='#bccbdd';c.font='14px system-ui';c.fillText(String(max),5,35);c.fillText('0',15,245);c.fillText(new Date(first*1000).toISOString(),45,270);c.fillText(new Date(points.at(-1).time*1000).toISOString(),700,270);view.append(ui.table(points.slice(-30).map(p=>({time:new Date(p.time*1000).toISOString(),value:p.value})),['time','value']));
 }await load();
}

async function alarms(root){const rows=await ui.api('alarms');root.replaceChildren(ui.table(rows,['name','node_id','active','acknowledged','value','last_seen'],async r=>{await ui.api('alarms/'+r.id+'/ack',{method:'POST'});await alarms(root);}));root.append(ui.node('h2','Alarm history'),ui.table(await ui.api('alarms/history'),['time','alarm_id','action','actor']));}

async function layoutEditor(root){
 const layouts=await ui.api('entities/layouts');root.replaceChildren(ui.node('p','Select a layout belonging to a mission profile. Assign loops to the profile first. Drag a loop to a cell, or select it and click a cell.','muted'));
 if(!layouts.length){root.append(ui.node('p','Create a profile and a layout in Mission profiles first.'));return;}
 const select=picker(layouts,'Layout'),panel=ui.node('div');root.append(select,panel);helpControl(select,'Layout','layout_editor','layout');select.onchange=load;await load();
 async function load(){const data=await ui.api('layout-editor/'+select.value);let items=data.items.map(i=>({loop_id:i.loop_id,page:i.page,row:i.row,column:i.column}));const loop=picker([{id:'',name:'Empty cell'},...data.loops],'Loop to place'),page=ui.node('input');page.type='number';page.min=1;page.max=100;page.value=1;page.setAttribute('aria-label','Layout page');const grid=ui.node('div',undefined,'layout-grid');grid.style.gridTemplateColumns='repeat('+(data.layout.columns||6)+',minmax(0,1fr))';panel.replaceChildren(loop,page,grid,button('Save arrangement',async()=>{const r=await ui.api('layout-editor/'+select.value,{method:'PUT',body:JSON.stringify({version:data.layout.version,items})});data.layout.version=r.version;ui.message('Arrangement saved in MariaDB. Publish a deployment to update clients.');}));helpControl(loop,'Loop to place','layout_editor','loop');helpControl(page,'Layout page','layout_editor','page');page.onchange=draw;
  function place(id,row,column){const current=items.find(i=>i.page===Number(page.value)&&i.row===row&&i.column===column),source=items.find(i=>i.loop_id===id);if(current&&source){current.page=source.page;current.row=source.row;current.column=source.column;}else if(current)items=items.filter(i=>i!==current);items=items.filter(i=>i.loop_id!==id);if(id)items.push({loop_id:id,page:Number(page.value),row,column});draw();}
  function draw(){grid.replaceChildren();for(let r=1;r<=(data.layout.rows||5);r++)for(let c=1;c<=(data.layout.columns||6);c++){const item=items.find(i=>i.page===Number(page.value)&&i.row===r&&i.column===c);const cell=button(item?(data.loops.find(l=>l.id===item.loop_id)?.name||item.loop_id):r+' / '+c,()=>place(loop.value,r,c));cell.draggable=!!item;cell.setAttribute('aria-label','Row '+r+', column '+c+(item?', '+cell.textContent:''));cell.ondragstart=e=>e.dataTransfer.setData('text/plain',item.loop_id);cell.ondragover=e=>e.preventDefault();cell.ondrop=e=>{e.preventDefault();const id=e.dataTransfer.getData('text/plain');if(data.loops.some(l=>l.id===id))place(id,r,c);};grid.append(cell);}}draw();
 }
}


async function sipMedia(root){
 const [monitor,loops,lines,gateways]=await Promise.all([ui.api('monitor'),ui.api('entities/loops'),ui.api('entities/sip_lines'),ui.api('entities/sip_gateways')]);
 root.replaceChildren(button('Refresh media diagnostics',()=>sipMedia(root)),ui.node('p','Live values are read from the connected voice gateway. Configured values are drafts; inactive media stays unknown. Packet TX/RX directions are relative to the SIP gateway.','muted'));
 const status=monitor.sip?.status;
 root.append(ui.node('p','Checked: '+monitor.time,'muted'));
 if(!status)root.append(ui.node('p',monitor.sip?.error||monitor.error||'Live SIP diagnostics are unavailable.','empty'));
 const rows=lines.map(line=>{
  const gateway=gateways.find(g=>g.id===line.gateway_id),loop=loops.find(l=>l.id===line.loop_id);
  const matches=status&&(status.sip_host?gateway?.sip_host===status.sip_host&&(gateway?.sip_port||5060)===status.sip_port:gateways.length===1);
  const candidate=matches?status.lines?.[line.loop_id]:null;
  const live=candidate?.id===line.id?candidate:null,media=live?.media||{},actual=media.live||{},rtp=actual.rtp||{};
  return {id:line.id,loop:loop?.name||line.loop_id,state:live?.media_closing?'Closing previous call':live?.state||'Unavailable',peer:live?.peer||'—',codec:actual.codec?actual.codec+'/'+actual.clock_rate+'/'+actual.channels:'Unknown',tx_ptime_ms:actual.tx_ptime_ms??'Unknown',local_rtp:endpoint(actual.local_rtp),remote_rtp:endpoint(actual.remote_rtp),multicast:endpoint(media.multicast)+(media.multicast?.scope==='last_resolved'?' (last resolved)':''),rx_packets:rtp.rx_packets??'Unknown',tx_packets:rtp.tx_packets??'Unknown',rx_lost:rtp.rx_lost??'Unknown',rx_jitter_ms:rtp.rx_jitter_ms??'Unknown',draft:line,gateway,loopConfig:loop,live};
 });
 root.append(ui.table(rows,['loop','state','peer','codec','tx_ptime_ms','local_rtp','remote_rtp','multicast','rx_packets','tx_packets','rx_lost','rx_jitter_ms'],details,'Details'));
 function endpoint(value){return value?.host&&value.port!=null?value.host+':'+value.port:'Unknown';}
 function details(row){
  const dialog=ui.node('dialog'),box=ui.node('section');box.append(ui.node('h2',row.loop));
  const media=row.live?.media||{},actual=media.live||{},rtp=actual.rtp||{},g=row.gateway||{},line=row.draft;
  const entries=[['State',row.state],['Peer',row.peer],['Actual codec',row.codec],['Actual TX packetization (ms)',actual.tx_ptime_ms],['Draft TX packetization (ms)',g.ptime_ms??20],['Actual local RTP',endpoint(actual.local_rtp)],['Actual local RTCP',endpoint(actual.local_rtcp)],['Draft local RTP',endpoint({host:g.sip_host,port:line.rtp_port})],['Draft local RTCP',endpoint({host:g.sip_host,port:line.rtp_port==null?undefined:line.rtp_port+1})],['Remote RTP from SDP',endpoint(actual.remote_rtp)],['Remote RTCP from SDP',endpoint(actual.remote_rtcp)],['RTP received from',endpoint(actual.received_rtp_from)],['RTCP received from',endpoint(actual.received_rtcp_from)],['RTCP mux policy (live)',row.live?.rtcp_mux_policy],['RTCP mux policy (draft)',line.rtcp_mux||'no'],['RTCP multiplexed',actual.rtcp_mux],['Live multicast',row.multicast],['Draft multicast',endpoint({host:row.loopConfig?.multicast_ip,port:row.loopConfig?.multicast_port})],['Mixer return socket',endpoint({host:media.mixer_host,port:media.mixer_port})],['Internal codec',media.internal_codec],['Internal frame duration (ms)',media.internal_ptime_ms],['SIP RTP packets received',rtp.rx_packets],['SIP RTP packets sent',rtp.tx_packets],['SIP RTP packets lost (RX)',rtp.rx_lost],['SIP RTP duplicates (RX)',rtp.rx_duplicates],['SIP RTP reordered (RX)',rtp.rx_reordered],['SIP RTP discarded (RX)',rtp.rx_discarded],['RX jitter (ms)',rtp.rx_jitter_ms],['Round-trip time (ms)',rtp.rtt_ms],['SIP → loop Opus frames',media.sip_to_loop_frames],['Loop → SIP Opus frames',media.loop_to_sip_frames],['PCM underruns',media.underruns],['Opus discarded packets',media.discarded],['PCM queue (ms)',media.pcm_queue_ms],['Bridge counter scope',media.counter_scope]];
  box.append(ui.table(entries.map(([metric,value])=>({metric,value:value??'Unknown'})),['metric','value']),button('Close',()=>dialog.close()));dialog.append(box);document.body.append(dialog);dialog.addEventListener('close',()=>dialog.remove());dialog.showModal();
 }
}
