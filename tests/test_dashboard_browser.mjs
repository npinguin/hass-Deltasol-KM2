import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {setTimeout as delay} from "node:timers/promises";
import {mkdtempSync,writeFileSync,readFileSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join,resolve} from "node:path";
import {pathToFileURL} from "node:url";
import test,{before,after} from "node:test";

function journey(){
  const panel=document.querySelector("deltasol-dashboard"), calls=[];
  const check=(value,message)=>{if(!value)throw new Error(message);};
  // Wait on a public DOM observation, not a component's render cycle.
  const tick=async()=>{for(let i=0;i<6;i++)await Promise.resolve();};
  const until=async(predicate,message)=>{
    for(let i=0;i<60;i++){
      if(predicate())return;
      await new Promise(resolve=>setTimeout(resolve,10));
    }
    throw new Error(message);
  };
  const state=(state,attributes={})=>({state,attributes});
  const rows=[
    {entity_id:"sensor.temp",name:"Buffer temperature",section:"overview",depth:"status",kind:"sensor"},
    {entity_id:"select.mode",name:"Heating mode",section:"heating",depth:"controls",kind:"select",control:true},
    {entity_id:"text.week",name:"Monday",section:"schedule",depth:"settings",kind:"text",control:true,schedule:true,program:1,day:"Mo",shared_references:["Heating"]},
    {entity_id:"button.discovery",name:"Discovery",section:"overview",depth:"engineering",kind:"button",control:true},
    {entity_id:"number.solar",name:"Solar store 1 target temperature",section:"solar",depth:"settings",kind:"number",control:true},
    {entity_id:"number.dhw",name:"Heating function 2 loading on temperature",section:"hot_water",depth:"settings",kind:"number",control:true},
    {entity_id:"sensor.yield",name:"Heat yield",section:"energy",depth:"status",kind:"sensor",role:"energy"},
    {entity_id:"select.relay",name:"Pump mode",renamed:true,section:"outputs",depth:"controls",kind:"select",role:"relay_mode",output_number:1,control:true},
    {entity_id:"sensor.output",name:"Pump",renamed:true,section:"outputs",depth:"status",kind:"sensor",role:"actual_speed",output_number:1},
    {entity_id:"select.relay2",name:"Return",renamed:true,section:"outputs",depth:"controls",kind:"select",role:"relay_mode",output_number:2,control:true}
  ];
  let admin=true,engineering=true,delayedAction=null,extraObjects=[],controllerName="Hoxter";
  let coverage={total:16,attempted:16,observed:12,unresolved:3,refused:1,layout_mismatch:0,pending:0};
  let hass={language:"en",themes:{darkMode:getComputedStyle(document.body).getPropertyValue("--primary-text-color").trim()==="white"},states:{"sensor.temp":state("42",{unit_of_measurement:"°C"}),"select.mode":state("Auto",{options:["Auto","Off"]}),"text.week":state("08:00-10:00"),"button.discovery":state("unknown"),"number.solar":state("60",{min:30,max:85,step:1,unit_of_measurement:"°C"}),"number.dhw":state("45",{min:10,max:80,step:1,unit_of_measurement:"°C"}),"sensor.yield":state("1200",{unit_of_measurement:"Wh"}),"select.relay":state("Auto",{options:["Auto","Off","On"]}),"sensor.output":state("100",{unit_of_measurement:"%",freshness:"stale_last_known",source:"http",observed_at:"2026-12-08T09:00:00Z"}),"select.relay2":state("Auto",{options:["Auto","Off","On"]})},callWS:async request=>{
    calls.push(request);
    if(request.type==="brands/access_token")return {token:"test-brand"};
    if(request.type.endsWith("/list"))return structuredClone([{id:"one",name:"System 1",settings:admin,engineering:admin&&engineering,health:{telemetry:true,parameter_access:true,catalogue:true,selector_coverage:coverage,checkpoint:"checkpoint_incompatible"},objects:[{id:"gateway",name:"KM2",native_name:"KM2",native_serial:"gateway-serial",category:"gateway",network_status:"active",capabilities:[]},{id:"controller",name:controllerName,native_name:"DeltaSol BX Plus",category:"physical",network_status:"active",rename_allowed:admin,capabilities:[]},{id:"native",name:"RESOL Arrangement function 1",category:"logical",physical_owner:"controller",network_status:"active",object_kind:"solid_fuel",object_number:1,native_slot:"Anlage_Wf1",native_function:{type:"Feststoffkessel",family:"arrangement",slot:1,number:1,status:"configured",activity_mode:"enabled"},capabilities:rows.filter(row=>!["solar","hot_water","energy","outputs"].includes(row.section)&&(admin||row.depth!=="engineering"&&row.depth!=="settings"))},{id:"solar_store",name:"RESOL Solar store 1",category:"logical",physical_owner:"controller",network_status:"active",object_kind:"store",object_number:1,capabilities:rows.filter(row=>row.section==="solar"&&admin)},{id:"dhw",name:"RESOL Heating function 2",category:"logical",physical_owner:"controller",network_status:"active",object_kind:"heating_function",object_number:2,capabilities:rows.filter(row=>row.section==="hot_water"&&admin)},{id:"meter",name:"RESOL HQM 1",category:"logical",physical_owner:"controller",network_status:"active",object_kind:"meter",object_number:1,capabilities:rows.filter(row=>row.section==="energy")},{id:"outputs",name:"Extension module 1",native_name:"EM #1",category:"physical",network_status:"active",capabilities:rows.filter(row=>row.section==="outputs")},{id:"inactive",name:"Inactive function",category:"logical",physical_owner:"controller",network_status:"inactive",capabilities:[]},{id:"unresolved",name:"Unresolved function",category:"logical",network_status:"unresolved",capabilities:[]},{id:"unavailable",name:"Unavailable device",category:"physical",network_status:"unavailable",capabilities:[]},...extraObjects]},{id:"two",name:"System 2",settings:admin,engineering:false,objects:[]}]);
    if(request.type==="config/device_registry/update"){if(!admin||request.device_id!=="controller")throw Error("denied");controllerName=request.name_by_user;return {id:"controller",name_by_user:controllerName};}
    if(request.type.endsWith("/engineering"))return {configuration_discovery:{parameters:{Schema:{status:"read"},["Receipt"+calls.filter(item=>item.type.endsWith("/engineering")).length]:{status:"read"},...Object.fromEntries(Array.from({length:35},(_,i)=>["ScrollFixture"+i,{status:"read"}]))}}};
    if(request.type.endsWith("/action")&&request.entity_id==="select.mode"&&delayedAction)return new Promise(resolve=>{delayedAction.resolve=resolve;});
    if(request.type.endsWith("/action"))return request.preview?{value:request.value,expected:"08:00-10:00",references:["Heating"],reference_token:"known-links"}:{outcome:"observed",value:request.value};
    throw new Error("Unexpected request "+request.type);
  }};
  const root=panel.shadowRoot;
  const nativeFetch=window.fetch;
  let brandRequest;
  window.fetch=(url,...args)=>{
    if(String(url).startsWith("/api/brands/integration/deltasol/")){
      brandRequest=String(url);
      return Promise.resolve(new Response('<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12"/>',{headers:{"Content-Type":"image/svg+xml"}}));
    }
    return nativeFetch(url,...args);
  };
  const query=selector=>root.querySelector(selector);
  const visible=text=>root.textContent.includes(text);
  const active=tab=>Boolean(query('[data-tab="'+tab+'"][aria-current="page"]'));
  const selectedInstallation=()=>query("#installation")?.value;
  const publish=(id,value)=>{
    hass={...hass,states:{...hass.states,[id]:value}};
    panel.hass=hass;
  };
  const click=selector=>{const element=query(selector);check(element,"Missing "+selector);element.click();};
  const choose=(selector,value)=>{const element=root.querySelector(selector);element.value=value;element.dispatchEvent(new Event("change",{bubbles:true}));};
  const open=id=>{if(!active("overview"))click('[data-tab="overview"]');click('[data-open-object="'+id+'"]');check(active("devices")&&query('[data-device-card="'+id+'"]')?.open,"Wrong network destination "+id);};
  const card=id=>query('[data-device-card="'+id+'"]');
  async function verifySharedRelayOwnership(){
    // Two native functions refer to one physical relay. Its reference is
    // readable in both cards, but only the selected object owns an editor.
    const relation={kind:"relay_assignment",number:15,source_object:"shared_module",source_output_number:1,resolution:"linked"};
    extraObjects=[
      {id:"shared_a",name:"Shared function A",object_kind:"solid_fuel",object_number:2,capabilities:[
        {entity_id:"sensor.shared_a",name:"Function A status",section:"heating",depth:"status",kind:"sensor"},
        {entity_id:"number.shared_a",name:"Function A target",section:"overview",depth:"settings",kind:"number",control:true}],relations:[relation]},
      {id:"shared_b",name:"Shared function B",object_kind:"solid_fuel",object_number:3,capabilities:[
        {entity_id:"sensor.shared_b",name:"Function B status",section:"heating",depth:"status",kind:"sensor"}],relations:[relation]},
      {id:"shared_module",name:"Shared module",capabilities:[
        {entity_id:"select.shared_relay",name:"Shared relay",section:"outputs",depth:"controls",kind:"select",role:"relay_mode",output_number:1,control:true},
        {entity_id:"sensor.shared_speed",name:"Shared speed",section:"outputs",depth:"status",kind:"sensor",role:"actual_speed",output_number:1},
        {entity_id:"select.independent_relay",name:"Independent relay",section:"outputs",depth:"controls",kind:"select",role:"relay_mode",output_number:2,control:true}]}
    ];
    publish("sensor.shared_a",state("41",{unit_of_measurement:"°C"}));
    publish("sensor.shared_b",state("39",{unit_of_measurement:"°C"}));
    publish("number.shared_a",state("60",{min:30,max:85,step:1,unit_of_measurement:"°C"}));
    publish("select.shared_relay",state("Auto",{options:["Auto","Off","On"]}));
    publish("sensor.shared_speed",state("100",{unit_of_measurement:"%"}));
    publish("select.independent_relay",state("Auto",{options:["Auto","Off","On"]}));
    click('[data-tab="overview"]');
    click("[data-refresh]");
    await until(()=>query('[data-network-object="shared_a"]'),"Shared function inventory missing");
    open("shared_a");
    click('[data-object-summary="shared_b"]');
    check(card("shared_a").open&&card("shared_b").open,"Shared cards not independently expanded");
    check(card("shared_a").querySelector('[data-inspect="select.shared_relay"]')&&card("shared_b").querySelector('[data-inspect="select.shared_relay"]'),"Shared relay missing from both function cards");
    check(!card("shared_a").querySelector('[data-input="select.shared_relay"]'),"Unselected function duplicates shared editor");
    check(card("shared_a").querySelector('[data-input="number.shared_a"]'),"Complete configuration missing in function card");
    const functionCard=card("shared_a");
    check(functionCard.querySelector(".function-measurements")&&functionCard.querySelector(".function-configuration"),"Common function layout missing");
    check(functionCard.textContent.includes("Outputs & operation"),"Linked relay is not in operation section");
    check(card("shared_b").querySelector('[data-input="select.shared_relay"]'),"Selected second function lost shared relay editor");
    click('[data-object-summary="shared_a"]');click('[data-object-summary="shared_a"]');
    check(card("shared_a").querySelector('[data-input="select.shared_relay"]')&&!card("shared_b").querySelector('[data-input="select.shared_relay"]'),"Selected function editor missing or duplicated");
    // A physical card may remain expanded beside the selected logical card.
    // The native relay must have one editor, without disabling its sibling.
    click('[data-object-summary="shared_module"]');
    check(card("shared_module").open&&card("shared_a").open&&card("shared_b").open,"Physical and logical cards not independently expanded");
    check(card("shared_module").querySelector('[data-input="select.shared_relay"]')&&!card("shared_a").querySelector('[data-input="select.shared_relay"]'),"Physical selection did not reclaim the shared editor");
    click('[data-object-summary="shared_a"]');click('[data-object-summary="shared_a"]');
    check(root.querySelectorAll('[data-input="select.shared_relay"]').length===1&&card("shared_a").querySelector('[data-input="select.shared_relay"]'),"Physical and logical cards duplicate the native relay editor");
    check(card("shared_module").querySelector('[data-inspect="select.shared_relay"]')&&card("shared_module").querySelector('[data-input="select.independent_relay"]'),"Physical readback or independent sibling editor lost");
    click('[data-category="physical"]');
    check(card("shared_module").querySelector('[data-input="select.shared_relay"]'),"Hidden logical selection blocked physical control");
    click('[data-category="all"]');
    check(root.querySelectorAll('[data-input="select.shared_relay"]').length===1&&card("shared_a").querySelector('[data-input="select.shared_relay"]'),"Returning to the logical selection duplicates control");
    choose('[data-input="select.shared_relay"]',"Off");
    click('[data-apply="select.shared_relay"]');
    await until(()=>calls.some(x=>x.type.endsWith("/action")&&x.entity_id==="select.shared_relay"&&x.value==="Off")&&!visible("Working…"),"Selected relay value was not dispatched and completed");
    check(!card("shared_b").querySelector('[data-input="number.shared_a"]'),"Parameter leaked into another function");
    extraObjects=[];
    click("[data-refresh]");
    await until(()=>!card("shared_a")&&!card("shared_b")&&!card("shared_module"),"Shared relay fixture not cleared");
  }
  async function verifySharedScheduleOwnership(){
    extraObjects=[
      {id:"other_controller",name:"Second controller",category:"physical",network_status:"active",capabilities:[]},
      {id:"schedule_function",name:"Scheduled function",category:"logical",physical_owner:"controller",network_status:"active",relations:[
        {kind:"weekly_reference",number:3,resolution:"linked",source_object:"weekly_owner"}],capabilities:[
        {entity_id:"sensor.schedule_link",name:"Schedule assignment",depth:"status",section:"overview",kind:"sensor",linked_program:3}]},
      {id:"weekly_owner",name:"Week programme 3",category:"logical",physical_owner:"controller",object_kind:"weekly_program",object_number:3,network_status:"active",capabilities:[
        {entity_id:"text.linked_week",name:"Monday",depth:"settings",section:"schedule",kind:"text",control:true,schedule:true,program:3,day:"Mo"}]},
      {id:"weekly_other",name:"Other controller programme 3",category:"logical",physical_owner:"other_controller",object_kind:"weekly_program",object_number:3,network_status:"active",capabilities:[
        {entity_id:"text.other_week",name:"Monday",depth:"settings",section:"schedule",kind:"text",control:true,schedule:true,program:3,day:"Mo"}]}
    ];
    publish("sensor.schedule_link",state("3"));
    publish("text.linked_week",state("08:00-10:00"));
    publish("text.other_week",state("11:00-12:00"));
    click("[data-refresh]");
    await until(()=>card("schedule_function"),"Schedule inventory missing");
    open("weekly_owner");click('[data-object-summary="weekly_other"]');
    click('[data-object-summary="schedule_function"]');
    check(card("schedule_function").querySelector('[data-edit="text.linked_week"]')&&!card("schedule_function").querySelector('[data-edit="text.other_week"]'),"Schedule link crossed physical controllers");
    check(root.querySelectorAll('[data-edit="text.linked_week"]').length===1&&!card("weekly_owner").querySelector('[data-edit="text.linked_week"]'),"Duplicate native schedule editor");
    check(card("weekly_owner").textContent.includes("08:00-10:00")&&card("weekly_other").querySelector('[data-edit="text.other_week"]'),"Native schedule readback or sibling schedule lost");
    click('[data-object-summary="schedule_function"]');
    check(card("weekly_owner").querySelector('[data-edit="text.linked_week"]'),"Native schedule editor did not return");
    extraObjects=[];
    click("[data-refresh]");
    await until(()=>!card("schedule_function")&&!card("weekly_owner")&&!card("weekly_other")&&!card("other_controller"),"Shared schedule fixture not cleared");
  }
  async function run(){
    panel.hass=hass;
    await until(()=>active("overview")&&query("header .brand"),"Initial dashboard or native brand missing");
    check(brandRequest?.startsWith("/api/brands/integration/deltasol/"),"HA brand source not used");
    check(query("header .brand")?.getAttribute("src"),"Native brand not available");
    const logo=root.querySelector("header .brand");
    check(logo.getBoundingClientRect().width>=150&&logo.getBoundingClientRect().height>=120,"Brand still too small");
    check(!query("header h1")&&logo.getAttribute("alt")==="RESOL","Duplicate or inaccessible branding");
    const menu=root.querySelector("header [data-ha-menu]");
    check(menu?.getBoundingClientRect().width>=44&&menu.getAttribute("aria-label"),"Accessible menu target missing");
    let menuEvents=0;
    document.addEventListener("hass-toggle-menu",event=>{check(event.bubbles&&event.composed,"HA navigation event must cross the panel boundary");menuEvents++;});
    click("[data-ha-menu]");
    check(menuEvents===1&&active("overview"),"Menu did not delegate to HA");
    check(visible("Solid fuel boiler 1"),"No native function object");
    check(query('[data-network-object="gateway"] [data-status="active"]'),"Missing native gateway status");
    const configured=query('[data-network-object="native"]');
    check(configured.querySelector('[data-status="configured"]'),"Configured function presented as actual operation");
    check(configured.querySelector(".identity-status").textContent.includes(panel.t("configured_enabled"))&&configured.textContent.includes(panel.t("operation_not_confirmed")),"Logical status is not explicit");
    check(getComputedStyle(configured.querySelector(".status-dot")).backgroundColor!==getComputedStyle(query('[data-network-object="unavailable"] .status-dot')).backgroundColor,"Configured and unavailable colours collide");
    check(!root.textContent.includes("Gateway connected"),"Redundant gateway banner in Overview");
    check(!root.textContent.includes("Historical discovery needs attention; live capabilities are checked separately."),"Technical checkpoint leaked into overview");
    check(!root.textContent.includes("16 / 16"),"Technical discovery counts leaked into overview");
    check(!query('[data-input="select.mode"]'),"Operational controls leaked into Overview");
    check(!query('[data-network-object="inactive"]')&&query('[data-network-object="unresolved"]')&&query('[data-network-object="unavailable"]'),"Default visibility incorrect");
    click("#show-inactive");check(query('[data-network-object="inactive"]'),"Inactive toggle failed");
    click("#show-inactive");check(!query('[data-network-object="inactive"]'),"Inactive remained visible");
    click("#show-unresolved");check(!query('[data-network-object="unresolved"]')&&query('[data-network-object="unavailable"]'),"Unresolved toggle hid unavailable");
    click("#show-unresolved");
    click('[data-network-object="native"]');
    check(query('[data-network-object="controller"]').closest(".network-card").classList.contains("related"),"Native owner not highlighted");
    check(query('[data-network-object="native"]').textContent.includes("Hoxter"),"Native owner name missing");
    open("controller");click('[data-rename-object="controller"]');
    choose("#rename-input","Renamed Hoxter");click('[data-rename-save="controller"]');
    await until(()=>card("controller")?.textContent.includes("Renamed Hoxter"),"Native device rename not projected");
    click('[data-tab="overview"]');
    check(query('[data-network-object="native"]').textContent.includes("Renamed Hoxter"),"Owner alias not updated");
    check(!root.textContent.includes("No current attention items among the visible operational capabilities."),"Normal operation has unnecessary attention text");
    open("outputs");
    const groups=root.querySelectorAll(".relay-group");
    check(groups.length===2,"Missing functional relay groups");
    check(groups[0].querySelector('[data-inspect="select.relay"]')&&groups[0].querySelector('[data-inspect="sensor.output"]'),"Mode and output not grouped");
    check(groups[0].textContent.includes("100 %")&&!groups[0].textContent.includes("Last known"),"Routine renewal interrupted or exposed technical history");
    check(!groups[0].querySelector("[data-observed]"),"Routine observation timestamps clutter relay view");
    check(getComputedStyle(groups[0].querySelector(".entity-row")).borderBottomWidth==="0px","Divider inside relay group");
    check(getComputedStyle(groups[1]).borderTopWidth!=="0px","No divider between relays");
    open("native");
    check(query('[data-input="select.mode"]'),"Inline daily mode missing");
    const measurementFold=card("native").querySelector(".object-group");
    const measurementNode=query('[data-observation-value="sensor.temp"]');
    measurementFold.open=false;publish("sensor.temp",state("41",{unit_of_measurement:"°C"}));
    await until(()=>query('[data-observation-value="sensor.temp"]')?.textContent.includes("41 °C"),"Live measurement update failed");
    check(query('[data-observation-value="sensor.temp"]')===measurementNode,"Pure measurement change replaced native observation node");
    check(!card("native").querySelector(".object-group").open,"Closed measurement fold reopened");
    card("native").querySelector(".object-group").open=true;
    publish("sensor.temp",state("42",{unit_of_measurement:"°C"}));
    // The host can deliver state and dashboard projection in either order.
    rows[0].availability="telemetry_unavailable";
    click("[data-refresh]");
    await until(()=>query('[data-observation-value="sensor.temp"]')?.textContent.includes("42 °C"),"Old projection hid a valid native measurement");
    publish("sensor.temp",state("unavailable",{ "Measurement status":"field_missing" }));
    await until(()=>query('[data-observation-value="sensor.temp"]')?.textContent.trim()==="Unavailable","Native outage not displayed on the exact measurement");
    publish("sensor.temp",state("42",{unit_of_measurement:"°C"}));
    await until(()=>query('[data-observation-value="sensor.temp"]')?.textContent.includes("42 °C"),"Native recovery still hidden by stale projection");
    delete rows[0].availability;
    // The new native contract retains the observation, not an outage state.
    const observedAt="2026-12-08T09:00:00Z";
    publish("sensor.temp",state("42",{unit_of_measurement:"°C",freshness:"stale_last_known",source:"http",observed_at:observedAt,"Measurement status":"packet_stale"}));
    await until(()=>query('[data-observation-value="sensor.temp"]')?.textContent.includes("42 °C"),"Retained native observation missing");
    check(!query('[data-observation-value="sensor.temp"]').textContent.includes("Last known"),"Technical history leaked into normal measurements");
    check(!query(".attention-list"),"Routine stale measurement raised an attention warning");
    publish("sensor.temp",state("42",{unit_of_measurement:"°C",freshness:"stale_last_known",source:"http",observed_at:observedAt,"Measurement status":"field_missing"}));
    await until(()=>query('[data-observation-value="sensor.temp"]')?.textContent.trim()==="Unavailable","Missing source shown as live");
    publish("sensor.temp",state("42",{unit_of_measurement:"°C",freshness:"stale_last_known",source:"http",observed_at:observedAt,"Measurement status":"packet_stale"}));
    await until(()=>query('[data-observation-value="sensor.temp"]')?.textContent.includes("42 °C"),"Native measurement did not recover");
    let sourceInspected;
    panel.addEventListener("hass-more-info",event=>{sourceInspected=event.detail.entityId;},{once:true});
    click('[data-inspect="sensor.temp"]');
    check(sourceInspected==="sensor.temp","Retained measurement lost native inspection");
    publish("select.mode",state("unavailable",{options:["Auto","Off"]}));
    await until(()=>query('[data-input="select.mode"]')?.disabled&&query('[data-inspect="select.mode"]')?.textContent.includes("Unavailable"),"Unavailable control not explicit or still actionable");
    check(query('[data-apply="select.mode"]')?.disabled,"Unavailable control Apply not disabled");
    publish("select.mode",state("Auto",{options:["Auto","Off"]}));
    await until(()=>query('[data-input="select.mode"]')?.disabled===false,"Native control did not recover");
    publish("sensor.temp",state("43",{unit_of_measurement:"°C",freshness:"fresh",source:"http",observed_at:"2026-12-08T09:00:01Z"}));
    await until(()=>query('[data-observation-value="sensor.temp"]')?.textContent==="43 °C","New native observation did not replace retained value");
    open("solar_store");
    check(card("solar_store").textContent.includes("Solar store 1"),"Solar preference missing");
    check(card("solar_store").querySelector('[data-input="number.solar"]'),"Solar owner control must be inline");
    check(!query('[data-object-settings]'),"Unexpected mandatory Settings navigation");
    click('[data-object-summary="dhw"]');
    check(card("dhw").open&&card("solar_store").open,"Multiple inline objects cannot be expanded");
    check(card("dhw").querySelector('[data-input="number.dhw"]')&&!card("dhw").querySelector('[data-input="number.solar"]'),"Wrong object owns parameter");
    open("meter");
    check(card("meter").querySelector('[data-inspect="sensor.yield"]')&&visible("1200 Wh"),"Observed heat yield missing");
    check(!card("meter").querySelector('[data-inspect="sensor.temp"]'),"Non-energy measurement leaked into meter");
    check(!card("meter").querySelector('[data-input="select.mode"]'),"Unrelated heating control in meter");
    open("native");
    let inspected;
    panel.addEventListener("hass-more-info",event=>{inspected=event.detail.entityId;},{once:true});
    click('[data-inspect="sensor.temp"]');
    check(inspected==="sensor.temp","Native entity inspection not delegated");
    inspected=null;
    panel.addEventListener("hass-more-info",event=>{inspected=event.detail.entityId;},{once:true});
    const measurement=root.querySelector('[data-observation-value="sensor.temp"]');
    check(measurement,"Native measurement not visible");
    measurement.click();
    check(inspected==="sensor.temp","Clicking the displayed measurement must open native HA inspection");
    check(!root.querySelector("[data-history],svg[role=img]"),"Duplicate history UI remains");
    check(root.textContent.includes("Buffer temperature"),"Native temperature missing from source overview");
    const nav=query('[data-tab="devices"]');nav.focus();
    publish("select.mode",state("Off",{options:["Auto","Off"]}));
    await until(()=>query('[data-input="select.mode"]')?.value==="Off","External mode did not update");
    check(root.activeElement?.dataset.tab==="devices","Lost keyboard focus on live update");
    publish("select.mode",state("Auto",{options:["Auto","Off"]}));
    await until(()=>query('[data-input="select.mode"]')?.value==="Auto","External mode did not restore");
    check(root.textContent.includes("Heating mode"),"Missing routine control");
    // A real structural registry-name update must not discard an unrelated
    // unapplied native choice, even after focus has moved away.
    choose('[data-input="select.mode"]',"Off");
    query('[data-tab="devices"]').focus();
    const beforeDraftBody=query("[data-dashboard-body]").firstElementChild;
    const beforeDraftActions=calls.filter(x=>x.type.endsWith("/action")).length;
    const originalControllerName=controllerName;
    controllerName=originalControllerName+" draft check";
    click("[data-refresh]");
    await until(()=>query("[data-dashboard-body]").firstElementChild!==beforeDraftBody&&card("controller")?.textContent.includes(controllerName),"Structural registry update did not render");
    check(query('[data-input="select.mode"]')?.value==="Off","Structural update discarded unrelated native draft");
    check(root.activeElement?.dataset.tab==="devices","Draft update lost focus");
    check(calls.filter(x=>x.type.endsWith("/action")).length===beforeDraftActions,"Draft restoration issued a command");
    query('[data-input="select.mode"]').focus();
    publish("select.mode",state("Auto",{options:["Auto"]}));
    await until(()=>query('[data-input="select.mode"]')?.options.length===1,"Changed native options did not render while focused");
    check(root.activeElement?.dataset.input==="select.mode","Changed native options lost authorized input focus");
    check(query('[data-input="select.mode"]')?.value==="Auto","Obsolete draft survived changed native options");
    controllerName=originalControllerName;
    publish("select.mode",state("Auto",{options:["Auto","Off"]}));
    click("[data-refresh]");
    await until(()=>query('[data-input="select.mode"]')?.options.length===2&&card("controller")?.textContent.includes(originalControllerName)&&!card("controller")?.textContent.includes("draft check"),"Native options and registry name did not restore");
    // Loss of the source must disable the focused control immediately.
    choose('[data-input="select.mode"]',"Off");
    query('[data-input="select.mode"]').focus();
    publish("select.mode",state("unavailable",{options:["Auto","Off"]}));
    await until(()=>query('[data-input="select.mode"]')?.disabled&&query('[data-apply="select.mode"]')?.disabled,"Unavailable focused control stayed enabled");
    check(calls.filter(x=>x.type.endsWith("/action")).length===beforeDraftActions,"Source loss issued a command");
    publish("select.mode",state("Auto",{options:["Auto","Off"]}));
    await until(()=>query('[data-input="select.mode"]')?.value==="Auto"&&!query('[data-input="select.mode"]')?.disabled,"Recovered control did not discard obsolete draft");
    delayedAction={};
    choose('[data-input="select.mode"]',"Off");
    click('[data-apply="select.mode"]');await tick();
    await until(()=>delayedAction.resolve&&visible("Working…"),"Missing pending action");
    check(query('[data-input="select.mode"]')?.value==="Auto","Unconfirmed state changed");
    check(query('[data-apply="select.mode"]')?.disabled,"Duplicate command not disabled");
    const count=calls.filter(x=>x.entity_id==="select.mode").length;
    click('[data-apply="select.mode"]');await tick();
    check(calls.filter(x=>x.entity_id==="select.mode").length===count,"Duplicate action");
    click('[data-tab="overview"]');
    check(active("overview"),"Pending action blocked navigation");
    open("native");
    let during;
    panel.addEventListener("hass-more-info",event=>{during=event.detail.entityId;},{once:true});
    click('[data-inspect="sensor.temp"]');
    check(during==="sensor.temp","Pending action blocked native inspection");
    publish("sensor.temp",state("43",{unit_of_measurement:"°C"}));
    await until(()=>query('[data-observation-value="sensor.temp"]')?.textContent.includes("43"),"Pending action blocked telemetry");
    choose("#installation","two");check(selectedInstallation()==="two","Pending action blocked installation navigation");
    delayedAction.resolve({outcome:"observed",value:"Off"});await tick();delayedAction=null;
    check(selectedInstallation()==="two","Late action changed installation");
    choose("#installation","one");
    check(calls.some(x=>x.entity_id==="select.mode"&&x.value==="Off"),"Missing native action");
    await verifySharedRelayOwnership();
    await verifySharedScheduleOwnership();
    open("native");click('[data-edit="text.week"]');
    check(card("native").querySelector("[data-preview]"),"Schedule editor not inline");
    click("[data-preview]");await tick();
    check(root.textContent.includes("Heating"),"Shared schedule references missing");
    click("[data-save]");await tick();
    check(calls.some(x=>x.entity_id==="text.week"&&!x.preview&&x.expected==="08:00-10:00"&&x.reference_token==="known-links"),"Missing reviewed schedule save");
    const reportCalls=()=>calls.filter(x=>x.type.endsWith("/engineering")).length;
    const beforeReport=reportCalls();
    click('[data-tab="engineering"]');await tick();
    click("[data-ha-menu]");
    check(menuEvents===2&&active("engineering"),"Menu missing in Engineering");
    check(reportCalls()===beforeReport&&!query("#inventory"),"Full report fetched without catalogue demand");
    check(query("[data-backup-download]"),"Backup depends on catalogue load");
    click("[data-report-refresh]");
    await until(()=>query("#inventory")&&root.textContent.includes("Schema"),"Missing native parameter inventory");
    check(reportCalls()===beforeReport+1,"Duplicate report request");
    // A real report replacement must preserve the catalogue scroll position,
    // even without keyboard focus. The extra rows guarantee overflow.
    const oldInventory=query("#inventory");
    oldInventory.scrollTop=100;
    check(oldInventory.scrollTop>0,"Catalogue scroll fixture did not overflow");
    const inventoryScroll=oldInventory.scrollTop;
    root.activeElement?.blur();
    click("[data-report-refresh]");
    await until(()=>!query("[data-report-refresh]")?.disabled&&query("#inventory")?.textContent.includes("Receipt"+(beforeReport+2)),"Refreshed catalogue evidence missing");
    check(query("#inventory").scrollTop===inventoryScroll,"Report replacement lost catalogue scroll");
    check(reportCalls()===beforeReport+2,"Unexpected report refresh count");
    check(!root.querySelector("[data-device-card]"),"Duplicate device cards in Engineering");
    for(const attr of ["data-engineering-discovery","data-engineering-functions","data-engineering-mapping"]){
      const selector="["+attr+"]";
      check(query(selector)&&!query(selector).open,"Engineering inventory not independently collapsed: "+attr);
      click(selector+">summary");
      await until(()=>query(selector)?.querySelector("[data-inventory-content]"),"Engineering inventory missing on expansion: "+attr);
      click(selector+">summary");
    }
    check(!root.querySelector('[data-input="select.mode"]'),"Duplicate native editor in Engineering");
    const search=root.querySelector("#technical-search");
    search.focus();
    search.value="Schema";search.dispatchEvent(new Event("input",{bubbles:true}));search.setSelectionRange(2,2);
    check(root.activeElement===search,"Inventory search did not acquire initial focus");
    coverage={...coverage,observed:13,unresolved:2};
    // Discovery coverage belongs to the backend projection, not a numeric
    // measurement update. Fetch the changed projection explicitly.
    click("[data-refresh]");
    publish("sensor.temp",state("44",{unit_of_measurement:"°C"}));
    await until(()=>visible("Live confirmed: 13"),"Updated native discovery evidence not presented");
    const replaced=query("#technical-search");
    check(root.activeElement===replaced,"Inventory search lost focus on update");
    check(replaced.value==="Schema"&&replaced.selectionStart===2,"Inventory search caret or value lost");
    choose("#object","native");
    check(!root.querySelector('[data-input="select.mode"]'),"Object filter introduced a duplicate editor");
    check(!root.textContent.includes("Buffer temperature"),"Operational measurement duplicated in Engineering");
    choose("#object","");
    check(root.textContent.includes("Historical discovery needs attention; live capabilities are checked separately."),"Missing engineering checkpoint warning");
    check(visible("Checked: 16 / 16")&&visible("Live confirmed: 13"),"Missing discovery evidence");
    check(visible("Pending: 0"),"Missing pending discovery evidence");
    choose("#installation","two");
    check(!root.querySelector('[data-tab="engineering"]'),"Engineering not scoped");
    admin=false;engineering=false;
    root.activeElement?.blur();click("[data-refresh]");
    await until(()=>!query('[data-tab="settings"]'),"Updated permissions not reflected");
    choose("#installation","one");
    check(!query('[data-tab="settings"]')&&!query('[data-tab="engineering"]'),"Role tabs leaked");
    open("controller");check(!query("[data-rename-object]"),"Resident can rename device");
    check(root.querySelector("main").scrollWidth<=innerWidth+1,"Horizontal overflow");
    document.body.dataset.result="PASS";
  }
  run().catch(error=>{document.body.dataset.result="FAIL";document.body.append(Object.assign(document.createElement("pre"),{textContent:error.stack}));});
}
// Use the same bounded browser lifecycle as native HA qualification.
// Infrastructure startup is performed once; each real-frame journey owns
// a newly created page with independent fixture data and viewport.
const browserDir=mkdtempSync(join(tmpdir(),"resol-browser-suite-"));
const browserLifecycle=resolve("tests/qualify_phase.sh");
const origin="http://127.0.0.1:9222";
function lifecycle(phase){
  execFileSync("bash",[browserLifecycle,phase,browserDir],{stdio:"inherit"});
}
before(()=>{
  try{lifecycle("browser-start");}
  catch(error){lifecycle("browser-stop");throw error;}
});
after(()=>{
  try{lifecycle("browser-stop");}
  finally{rmSync(browserDir,{recursive:true,force:true});}
});
async function runBrowser(file,width){
  const url=pathToFileURL(file).href;
  let socket,page;
  try{
    const response=await fetch(origin+"/json/new?about:blank",{method:"PUT",signal:AbortSignal.timeout(5000)});
    assert.ok(response.ok,"CDP page creation HTTP "+response.status);
    page=await response.json();
    assert.ok(page.id&&page.webSocketDebuggerUrl,"CDP page has no identity");
    socket=new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(new Error("CDP page connection timed out")),5000);
      socket.addEventListener("open",()=>{clearTimeout(timer);resolve();},{once:true});
      socket.addEventListener("error",()=>{clearTimeout(timer);reject(new Error("CDP page connection failed"));},{once:true});
    });
    let sequence=0;
    async function cdp(method,params,timeout){
      const id=++sequence;
      return new Promise((resolve,reject)=>{
        const cleanup=()=>{clearTimeout(timer);socket.removeEventListener("message",receive);socket.removeEventListener("close",closed);};
        const receive=event=>{
          const reply=JSON.parse(event.data);
          if(reply.id!==id)return;
          cleanup();
          if(reply.error)reject(new Error(method+": "+JSON.stringify(reply.error)));
          else resolve(reply.result);
        };
        const closed=()=>{cleanup();reject(new Error("CDP page closed during "+method));};
        const timer=setTimeout(()=>{cleanup();reject(new Error("CDP timed out: "+method));},timeout);
        socket.addEventListener("message",receive);
        socket.addEventListener("close",closed,{once:true});
        socket.send(JSON.stringify({id,method,params}));
      });
    }
    const deadline=Date.now()+15000;
    const remaining=()=>Math.max(1,deadline-Date.now());
    await cdp("Emulation.setDeviceMetricsOverride",{width,height:900,deviceScaleFactor:1,mobile:false},remaining());
    const navigation=await cdp("Page.navigate",{url},remaining());
    assert.ok(!navigation.errorText,"Fixture navigation failed: "+navigation.errorText);
    let result,lastDocument;
    while(Date.now()<deadline){
      let reply;
      try{
        reply=await cdp("Runtime.evaluate",{
          expression:`({url:location.href,ready:document.readyState,status:document.body?.dataset.result,error:document.querySelector("body > pre")?.textContent})`,
          returnByValue:true
        },remaining());
      }catch(error){
        // A navigation can destroy the about:blank execution context once.
        if(!/Execution context was destroyed|Cannot find context|Inspected target navigated/.test(String(error)))throw error;
        await delay(20);continue;
      }
      assert.ok(!reply.exceptionDetails,"Fixture evaluation failed: "+JSON.stringify(reply.exceptionDetails));
      lastDocument=reply.result?.value;
      if(lastDocument?.url===url&&["PASS","FAIL"].includes(lastDocument.status)){result=lastDocument;break;}
      await delay(20);
    }
    assert.ok(result,"Browser journey incomplete: "+JSON.stringify(lastDocument));
    assert.equal(result.status,"PASS",result.error||"Browser assertion failed");
  }catch(error){
    const chromeLog=readFileSync(join(browserDir,"chrome.log"),"utf8").slice(-4000);
    throw new Error(error.message+"\nChrome diagnostics:\n"+chromeLog,{cause:error});
  }finally{
    socket?.close();
    if(page?.id){
      const response=await fetch(origin+"/json/close/"+page.id,{signal:AbortSignal.timeout(5000)});
      assert.ok(response.ok,"CDP page cleanup HTTP "+response.status);
    }
  }
}
const script=pathToFileURL(resolve("custom_components/deltasol/frontend/dashboard.js")).href;
for(const width of [390,768,1280])for(const theme of ["light","dark"]){
  test("RESOL Chromium "+width+" "+theme,{timeout:35000},async()=>{
    const dir=mkdtempSync(join(tmpdir(),"resol-browser-"));
    try{
      const file=join(dir,"fixture.html");
      const colors=theme==="light"?"--primary-text-color:#15212a;--primary-background-color:#f4f5f6;--card-background-color:white;--secondary-text-color:#53616b;--divider-color:#ccd2d7":"--primary-text-color:white;--primary-background-color:#182129;--card-background-color:#26313b;--secondary-text-color:#b9c2cc;--divider-color:#46535e";
      writeFileSync(file,'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>html,body{margin:0;font:16px sans-serif}body{width:'+width+'px;max-width:100vw;'+colors+';--primary-color:#3975a8;--text-primary-color:white}</style><body data-result="PENDING"><deltasol-dashboard></deltasol-dashboard><script src="'+script+'"></script><script>('+journey.toString()+')()</script></body>');
      await runBrowser(file,width);
    }finally{rmSync(dir,{recursive:true,force:true});}
  });
}
