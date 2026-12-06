import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {mkdtempSync,writeFileSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join,resolve} from "node:path";
import {pathToFileURL} from "node:url";
import test from "node:test";

function journey(){
  const panel=document.querySelector("deltasol-dashboard"), calls=[];
  const check=(value,message)=>{if(!value)throw new Error(message);};
  const tick=async()=>{for(let i=0;i<6;i++)await Promise.resolve();};
  const state=(state,attributes={})=>({state,attributes});
  const rows=[
    {entity_id:"sensor.temp",name:"Buffer temperature",section:"overview",depth:"status",kind:"sensor"},
    {entity_id:"select.mode",name:"Heating mode",section:"heating",depth:"controls",kind:"select",control:true},
    {entity_id:"text.week",name:"Monday",section:"schedule",depth:"settings",kind:"text",control:true,schedule:true,shared_references:["Heating"]},
    {entity_id:"button.discovery",name:"Discovery",section:"overview",depth:"engineering",kind:"button",control:true},
    {entity_id:"number.solar",name:"Solar store 1 target temperature",section:"solar",depth:"settings",kind:"number",control:true},
    {entity_id:"number.dhw",name:"Heating function 2 loading on temperature",section:"hot_water",depth:"settings",kind:"number",control:true},
    {entity_id:"sensor.yield",name:"Heat yield",section:"energy",depth:"status",kind:"sensor",role:"energy"}
  ];
  let admin=true,engineering=true,delayedAction=null;
  const hass={language:"en",themes:{darkMode:getComputedStyle(document.body).getPropertyValue("--primary-text-color").trim()==="white"},states:{"sensor.temp":state("42",{unit_of_measurement:"°C"}),"select.mode":state("Auto",{options:["Auto","Off"]}),"text.week":state("08:00-10:00"),"button.discovery":state("unknown"),"number.solar":state("60",{min:30,max:85,step:1,unit_of_measurement:"°C"}),"number.dhw":state("45",{min:10,max:80,step:1,unit_of_measurement:"°C"}),"sensor.yield":state("1200",{unit_of_measurement:"Wh"})},callWS:async request=>{
    calls.push(request);
    if(request.type==="brands/access_token")return {token:"test-brand"};
    if(request.type.endsWith("/list"))return [{id:"one",name:"System 1",settings:admin,engineering:admin&&engineering,health:{telemetry:true,parameter_access:true,catalogue:true,selector_coverage:{total:16,attempted:16,observed:12,unresolved:3,refused:1,layout_mismatch:0,pending:0},checkpoint:"checkpoint_incompatible"},objects:[{id:"native",name:"RESOL Arrangement function 1",object_kind:"solid_fuel",object_number:1,capabilities:rows.filter(row=>admin||row.depth!=="engineering"&&row.depth!=="settings")}]},{id:"two",name:"System 2",settings:admin,engineering:false,objects:[]}];
    if(request.type.endsWith("/engineering"))return {configuration_discovery:{parameters:{Schema:{status:"read"}}}};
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
  const click=selector=>{const element=root.querySelector(selector);check(element,"Missing "+selector);element.click();};
  const choose=(selector,value)=>{const element=root.querySelector(selector);element.value=value;element.dispatchEvent(new Event("change",{bubbles:true}));};
  async function run(){
    panel.hass=hass;await tick();
    for(let i=0;i<50&&!panel.brandUrl;i++)await new Promise(resolve=>setTimeout(resolve,0));
    check(brandRequest?.startsWith("/api/brands/integration/deltasol/"),"HA brand source not used");
    check(panel.brandUrl,"Native brand not available");
    const logo=root.querySelector("header .brand");
    check(logo.getBoundingClientRect().width>=60&&logo.getBoundingClientRect().height>=60,"Brand still too small");
    const menu=root.querySelector("header [data-ha-menu]");
    check(menu?.getBoundingClientRect().width>=44&&menu.getAttribute("aria-label"),"Accessible menu target missing");
    let menuEvents=0;
    document.addEventListener("hass-toggle-menu",event=>{check(event.bubbles&&event.composed,"HA navigation event must cross the panel boundary");menuEvents++;});
    click("[data-ha-menu]");
    check(menuEvents===1&&panel.tab==="overview","Menu did not delegate to HA");
    check(panel.current().objects.some(asset=>asset.object_kind==="solid_fuel"),"No native function object");
    check(root.textContent.includes(panel.t("telemetry_ok")),"Missing understandable connection status");
    check(!root.textContent.includes(panel.t("checkpoint")),"Technical checkpoint leaked into overview");
    check(!root.textContent.includes("16 / 16"),"Technical discovery counts leaked into overview");
    check(root.textContent.includes(panel.t("routine_controls")),"Missing resident daily controls");
    check(root.querySelector('[data-input="select.mode"]'),"Daily mode control not reachable");
    check(root.textContent.includes(panel.t("all_clear")),"Missing operational attention summary");
    hass.states["sensor.temp"]=state("unavailable");
    panel.hass=hass;panel.render();
    check(root.textContent.includes(panel.t("unknown_action")),"Missing actionable unavailable state");
    hass.states["sensor.temp"]=state("42",{unit_of_measurement:"°C"});
    panel.hass=hass;panel.render();
    click('[data-tab="solar"]');
    check(root.textContent.includes("Solar store 1"),"Solar preference missing");
    click('[data-object-settings="native"]');
    check(root.querySelector('[data-input="number.solar"]'),"Solar owner control not reachable");
    click('[data-tab="hot_water"]');
    check(root.textContent.includes("Heating function 2"),"Hot water preference missing");
    check(!root.querySelector('[data-input="number.solar"]'),"Solar setting leaked into hot water");
    choose("#object","");
    click('[data-tab="energy"]');
    check(root.textContent.includes(panel.t("energy_measurements")),"Heat yield group missing");
    check(root.querySelector('[data-inspect="sensor.yield"]')&&root.textContent.includes(panel.value(panel.row("sensor.yield"))),"Observed heat yield missing");
    check(!root.querySelector('[data-inspect="sensor.temp"]'),"Non-energy measurement leaked into energy");
    check(!root.querySelector('[data-input="select.mode"]'),"Unrelated heating control in energy view");
    click('[data-all-sources]');
    let inspected;
    panel.addEventListener("hass-more-info",event=>{inspected=event.detail.entityId;},{once:true});
    click('[data-inspect="sensor.temp"]');
    check(inspected==="sensor.temp","Native entity inspection not delegated");
    inspected=null;
    panel.addEventListener("hass-more-info",event=>{inspected=event.detail.entityId;},{once:true});
    const measurement=root.querySelector('[data-live-value="sensor.temp"]');
    check(measurement,"Native measurement not visible");
    measurement.click();
    check(inspected==="sensor.temp","Clicking the displayed measurement must open native HA inspection");
    check(!root.querySelector("[data-history],svg[role=img]"),"Duplicate history UI remains");
    check(root.textContent.includes("Buffer temperature"),"Native temperature missing from source overview");
    click('[data-tab="heating"]');
    const nav=root.querySelector('[data-tab="heating"]');nav.focus();panel.render();
    check(root.activeElement?.dataset.tab==="heating","Lost keyboard focus on rerender");
    check(root.textContent.includes("Heating mode"),"Missing routine control");
    delayedAction={};
    choose('[data-input="select.mode"]',"Off");
    click('[data-apply="select.mode"]');await tick();
    check(delayedAction.resolve&&panel.pending,"Missing pending action");
    check(panel.state(panel.row("select.mode")).state==="Auto","Unconfirmed state changed");
    const count=calls.filter(x=>x.entity_id==="select.mode").length;
    click('[data-apply="select.mode"]');await tick();
    check(calls.filter(x=>x.entity_id==="select.mode").length===count,"Duplicate action");
    click('[data-tab="overview"]');
    check(panel.tab==="overview","Pending action blocked navigation");
    let during;
    panel.addEventListener("hass-more-info",event=>{during=event.detail.entityId;},{once:true});
    click('[data-inspect="sensor.temp"]');
    check(during==="sensor.temp","Pending action blocked native inspection");
    const nextHass={...hass,states:{...hass.states,"sensor.temp":state("43",{unit_of_measurement:"°C"})}};
    panel.hass=nextHass;await tick();
    hass.states=nextHass.states;
    check(root.querySelector('[data-live-value="sensor.temp"]')?.textContent.includes("43"),"Pending action blocked telemetry");
    choose("#installation","two");check(panel.context==="two","Pending action blocked installation navigation");
    delayedAction.resolve({outcome:"observed",value:"Off"});await tick();delayedAction=null;
    check(panel.context==="two","Late action changed installation");
    choose("#installation","one");
    check(calls.some(x=>x.entity_id==="select.mode"&&x.value==="Off"),"Missing native action");
    click('[data-tab="settings"]');click('[data-edit="text.week"]');
    click("[data-preview]");await tick();
    check(root.textContent.includes("Heating"),"Shared schedule references missing");
    click("[data-save]");await tick();
    check(calls.some(x=>x.entity_id==="text.week"&&!x.preview&&x.expected==="08:00-10:00"&&x.reference_token==="known-links"),"Missing reviewed schedule save");
    click('[data-tab="engineering"]');await tick();
    click("[data-ha-menu]");
    check(menuEvents===2&&panel.tab==="engineering","Menu missing in Engineering");
    check(root.textContent.includes("Schema"),"Missing native parameter inventory");
    const transport=root.querySelector('details[data-disclosure="transport"]');
    check(transport,"Missing Engineering transport disclosure");
    transport.open=true;transport.querySelector("summary").focus();
    check(root.activeElement===transport.querySelector("summary"),"Transport summary did not acquire initial focus");
    panel.notice="Structural refresh";panel.render();
    const replaced=root.querySelector('details[data-disclosure="transport"]');
    check(replaced?.open,"Open transport disclosure lost on update");
    check(root.activeElement===replaced.querySelector("summary"),"Transport summary lost focus on update");
    panel.notice="";panel.render();
    choose("#object","native");
    check(root.textContent.includes("Buffer temperature"),"Engineering cannot trace a readable measurement");
    choose("#object","");
    check(root.textContent.includes(panel.t("checkpoint")),"Missing engineering checkpoint warning");
    const coverage=panel.current().health.selector_coverage;
    check(root.textContent.includes(String(coverage.attempted))&&root.textContent.includes(panel.t("selectors_read"))&&root.textContent.includes(String(coverage.observed)),"Missing discovery evidence");
    check(root.textContent.includes(panel.t("selectors_pending")),"Missing pending discovery evidence");
    choose("#installation","two");
    check(!root.querySelector('[data-tab="engineering"]'),"Engineering not scoped");
    admin=false;engineering=false;
    root.activeElement?.blur();await panel.load();choose("#installation","one");
    check(!root.querySelector('[data-tab="settings"]')&&!root.querySelector('[data-tab="engineering"]'),"Role tabs leaked");
    check(root.querySelector("main").scrollWidth<=innerWidth+1,"Horizontal overflow");
    document.body.dataset.result="PASS";
  }
  run().catch(error=>{document.body.dataset.result="FAIL";document.body.append(Object.assign(document.createElement("pre"),{textContent:error.stack}));});
}
const script=pathToFileURL(resolve("custom_components/deltasol/frontend/dashboard.js")).href;
for(const width of [390,768,1280])for(const theme of ["light","dark"]){
  test("RESOL Chromium "+width+" "+theme,()=>{
    const dir=mkdtempSync(join(tmpdir(),"resol-browser-"));
    try{
      const file=join(dir,"fixture.html");
      const colors=theme==="light"?"--primary-text-color:#15212a;--primary-background-color:#f4f5f6;--card-background-color:white;--secondary-text-color:#53616b;--divider-color:#ccd2d7":"--primary-text-color:white;--primary-background-color:#182129;--card-background-color:#26313b;--secondary-text-color:#b9c2cc;--divider-color:#46535e";
      writeFileSync(file,'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>html,body{margin:0;font:16px sans-serif}body{width:'+width+'px;max-width:100vw;'+colors+';--primary-color:#3975a8;--text-primary-color:white}</style><body data-result="PENDING"><deltasol-dashboard></deltasol-dashboard><script src="'+script+'"></script><script>('+journey.toString()+')()</script></body>');
      const result=spawnSync(process.env.RESOL_BROWSER||"google-chrome",["--headless","--no-sandbox","--disable-dev-shm-usage","--disable-background-networking","--no-first-run","--window-size="+width+",900","--virtual-time-budget=3000","--dump-dom",pathToFileURL(file).href],{encoding:"utf8",timeout:30000});
      assert.ifError(result.error);assert.equal(result.status,0,result.stderr);
      assert.equal(result.stdout.match(/<body[^>]*data-result="([^"]+)"/)?.[1],"PASS",result.stdout.match(/<pre>[\s\S]*?<\/pre>/)?.[0]||"Browser journey incomplete");
    }finally{rmSync(dir,{recursive:true,force:true});}
  });
}
