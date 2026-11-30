// SPDX-License-Identifier: Apache-2.0
// Presentation profiles never grant loop permissions; role_loops is authoritative.
import * as Websockets from '/lib/ov_websocket_list.js';
import * as Vocs from '/lib/ov_vocs.js';
import * as DB from '/lib/ov_db.js';
let active='',storageKey='',saved={},saveHandler,enabled=false;
function read(key){try{return JSON.parse(localStorage.getItem(key)||'{}');}catch{return {};}}
function write(){try{localStorage.setItem(storageKey,JSON.stringify(saved));}catch{}}
function restoredState(state){return state==='send'?'recv':(state==='recv'?'recv':'none');}
function capture(){
    const grid=document.querySelector('#loops');const state=saved[active]||{};state.loops={};
    for(const page of grid?.pages||[])for(const loop of page.values)state.loops[loop.loop_id]={state:restoredState(loop.state),volume:loop.volume};
    state.page=grid?.page_index||0;saved[active]=state;write();
}
export function page(fallback){return enabled?(saved[active]?.page??fallback):fallback;}
export function rememberPage(value){if(!enabled||!storageKey)return;saved[active]={...saved[active],page:value};write();}
export function rememberLoop(loop){if(!enabled)return;saved[active]??={};saved[active].loops??={};saved[active].loops[loop.loop_id]={state:restoredState(loop.state),volume:loop.volume};write();}
export async function syncVolume(loop){if(!enabled||loop.state==='none')return;const value=saved[active]?.loops?.[loop.loop_id]?.volume;if(value===undefined)return;const result=await Vocs.switch_loop_volume(loop.loop_id,value);if(result)loop.volume=result.volume;}
export async function configure(data,settings,stopTalking){
    enabled=false;
    let manifest;
    try{const response=await fetch('/mission_profiles.json',{cache:'no-store'});if(!response.ok)return {data,settings};manifest=await response.json();}catch{return {data,settings};}
    const user=Websockets.user();storageKey=`openvocs.profile.${user.id}.${user.role}`;saved=read(storageKey);active=saved.selected||'';
    const profiles=(manifest.profiles||[]).filter(p=>p.users?.includes(user.id)||p.roles?.includes(user.role));
    if(!profiles.some(p=>p.id===active))active='';
    document.querySelector('#mission-profile-control')?.remove();
    if(!profiles.length)return {data,settings};
    enabled=true;
    const box=document.createElement('fieldset');box.id='mission-profile-control';
    const legend=document.createElement('legend');legend.textContent='Mission profile';box.append(legend);
    const select=document.createElement('select');select.setAttribute('aria-label','Mission profile');select.style.width='100%';select.append(new Option('All permitted loops',''));
    for(const p of profiles)select.append(new Option(p.name,p.id));select.value=active;box.append(select);
    const error=document.createElement('p');error.setAttribute('role','alert');box.append(error);
    const anchor=document.querySelector('#switch_role_select');(anchor?.closest('fieldset')||anchor)?.after(box);
    select.onchange=async()=>{
        select.disabled=true;
        try{
            capture();await stopTalking();
            const current=await DB.collect_loops(Websockets.current_lead_websocket);
            for(const [id,loop] of Object.entries(current))if(loop.state&&loop.state!=='none'){
                const result=await Vocs.switch_loop_state(id,loop.state,'none',false);
                if(!result?.response||result.error||result.response.state!=='none')throw Error('Could not deactivate all loops. Profile switch cancelled.');
            }
            saved.selected=select.value;write();window.removeEventListener('beforeunload',saveHandler);location.reload();
        }catch(e){error.textContent=e.message;select.value=active;select.disabled=false;}
    };
    if(saveHandler)window.removeEventListener('beforeunload',saveHandler);saveHandler=capture;window.addEventListener('beforeunload',saveHandler);
    const selected=profiles.find(p=>p.id===active);let filtered=data;
    if(selected){
        const allowed=new Set(selected.loops);filtered={};
        for(const [id,loop] of Object.entries(data)){
            if(allowed.has(id))filtered[id]={...loop};
            else if(loop.state&&loop.state!=='none'){
                const result=await Vocs.switch_loop_state(id,loop.state,'none',false);
                if(!result?.response||result.error||result.response.state!=='none'){error.textContent='Unable to deactivate hidden loops. Showing all permitted loops.';enabled=false;active='';select.value='';return {data,settings};}
            }
        }
        const layout=selected.layouts?.[0];const columns=layout?.columns||6,rows=layout?.rows||5;
        const positions=new Map((layout?.positions||[]).map(p=>[p.loop_id,p]));const occupied=new Set([...positions.values()].map(p=>`${p.page}/${p.row}/${p.column}`));let cursor=0;
        for(const [id,loop] of Object.entries(filtered)){
            let position=positions.get(id);
            if(!position){do{position={page:Math.floor(cursor/(rows*columns))+1,row:Math.floor(cursor/columns)%rows+1,column:cursor%columns+1};cursor++;}while(occupied.has(`${position.page}/${position.row}/${position.column}`));}
            loop.layout_position=[position];
        }
        settings={...settings,grid_columns:columns,grid_rows:rows,layout:'auto_grid'};
    }
    for(const [id,loop] of Object.entries(filtered)){
        const remembered=saved[active]?.loops?.[id];
        if(remembered){loop.state=restoredState(remembered.state);loop.volume=remembered.volume??loop.volume;}
    }
    return {data:filtered,settings};
}
