import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {spawnSync} from "node:child_process";
import test from "node:test";
import vm from "node:vm";
import {gzipSync} from "node:zlib";

let Panel;
const scope = {
  atob, Uint8Array, Blob, Response, DecompressionStream, CustomEvent,
  HTMLElement: class {},
  customElements: {get:()=>undefined,define:(_name,cls)=>{Panel=cls;}},
};
vm.runInNewContext(readFileSync(new URL("../custom_components/deltasol/frontend/dashboard.js",import.meta.url),"utf8"),scope);

function model(admin=false,engineering=false){
  const panel=Object.create(Panel.prototype);
  panel.context="one";panel.tab="overview";panel.object="";panel.actions=new Map();
  panel.installations=[{id:"one",settings:admin,engineering,objects:[{id:"device",name:"Hoxter",native_name:"DeltaSol BX Plus",category:"physical",network_status:"active",rename_allowed:admin,capabilities:[
    {entity_id:"sensor.temperature",depth:"status",section:"overview",kind:"sensor"},
    {entity_id:"select.heating",depth:"controls",section:"heating",kind:"select",control:true},
    {entity_id:"text.week",depth:"settings",section:"schedule",kind:"text",control:admin,schedule:true},
    {entity_id:"button.discovery",depth:"engineering",section:"overview",role:"configuration_discovery",kind:"button",control:engineering}
  ]}]}];
  panel._hass={language:"nl",states:{"sensor.temperature":{state:"42",attributes:{unit_of_measurement:"°C"}},"select.heating":{state:"Auto",attributes:{}},"text.week":{state:"08:00-10:00",attributes:{}},"button.discovery":{state:"unknown",attributes:{}}}};
  return panel;
}
test("physical terminal grouping preserves native values, names and unproven rows",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  p._hass.language="en";p.tab="devices";p.object=asset.id;
  const rows=[
    {entity_id:"sensor.resistance",kind:"sensor",depth:"status",input_port:"input/S1",name:"Resistance"},
    {entity_id:"binary_sensor.switch",kind:"binary_sensor",depth:"status",input_port:"input/S1",renamed:true,name:"My contact"},
    {entity_id:"sensor.other",kind:"sensor",depth:"status",name:"Unmapped input"}
  ];
  asset.capabilities.push(...rows);
  p._hass.states["sensor.resistance"]={state:"1000",attributes:{unit_of_measurement:"Ω"}};
  p._hass.states["binary_sensor.switch"]={state:"on",attributes:{}};
  p._hass.states["sensor.other"]={state:"20",attributes:{}};
  const html=p.objectDetail(asset);
  assert.equal(html.split('data-input-port="input/S1"').length-1,1);
  const group=html.split('data-input-port="input/S1"')[1].split("</section>")[0];
  assert.ok(group.includes("1000 Ω")&&group.includes("My contact"));
  assert.ok(!group.includes("Unmapped input"));
  assert.ok(html.includes("Unmapped input"));
  p._hass.states["binary_sensor.switch"].state="unavailable";
  assert.ok(p.objectDetail(asset).includes("My contact"));
  const row={kind:"number",native_label:"Arrangement function 6 solid fuel mixer interval",function_group:"function_mixer"};
  assert.equal(p.capabilityLabel(row),"solid fuel mixer interval");
  assert.equal(p.capabilityLabel({...row,renamed:true,name:"My mixer"}),"My mixer");
});
test("single navigation, object context, role and unavailable state",()=>{
  const p=model();
  assert.ok(p.tabs().includes("devices"));
  assert.ok(!p.tabs().includes("engineering"));
  assert.ok(!p.tabs().includes("settings"));
  assert.equal(p.value(p.row("sensor.temperature")),"42 °C");
  assert.equal(p.visibleRows(p.current().objects[0]).length,3);
  p._hass.states["select.heating"].state="unavailable";
  assert.equal(p.allowed(p.row("select.heating")),false);
  assert.equal(p.value(p.row("select.heating")),"Niet beschikbaar");
});
test("logical configuration, unavailable evidence and actual operation stay distinct",()=>{
  const p=model(),asset=p.current().objects[0];
  asset.category="logical";asset.native_function={status:"configured",activity_mode:"enabled",type:"Funktionsblock",number:1,family:"arrangement"};
  for(const language of ["en","nl","fr","de","it"]){
    p._hass.language=language;
    asset.network_status="configured";
    const html=p.identity(asset);
    assert.ok(html.includes('data-status="configured"'));
    assert.ok(html.includes('icon="mdi:shape"'));
    assert.ok(html.includes(p.t("configured_enabled")));
    assert.ok(html.includes(p.t("operation_not_confirmed")));
    assert.notEqual(p.t("operation_not_confirmed"),"operation_not_confirmed");
    asset.network_status="unavailable";
    const lost=p.identity(asset);
    assert.ok(lost.includes('data-status="unavailable"'));
    assert.ok(lost.includes(p.t("configured_enabled")));
    assert.ok(lost.includes(p.t("unavailable")));
    asset.network_status="unresolved";asset.native_function.activity_mode=null;
    assert.ok(p.identity(asset).includes(p.t("activation_not_confirmed")));
    asset.native_function.activity_mode="enabled";
  }
  asset.network_status="inactive";asset.native_function.activity_mode="disabled";
  assert.ok(p.identity(asset).includes('data-status="inactive"'));
  assert.ok(p.identity(asset).includes(p.t("configured_disabled")));
});
test("runtime operation is independent of configured activity and requires dated exact evidence",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  p._hass.language="en";asset.category="logical";asset.network_status="configured";asset.native_slot="Anlage_Wf1";asset.native_function={status:"configured",family:"arrangement",type:"Feststoffkessel",number:1,activity_mode:"enabled"};
  asset.capabilities.push({entity_id:"sensor.function_inventory",depth:"status",role:"configured_activity",kind:"sensor"});
  const status={label:"runtime_status",value:"Inaktiv",quality:"read",applicability:"applicable",value_kind:"status",observed_at:"2026-12-19T10:00:00+00:00"};
  p._hass.states["sensor.function_inventory"]={state:"enabled",attributes:{native_function_slot:asset.native_slot,rpt_settings:{status}}};
  assert.ok(p.identity(asset).includes(" · Inactive"));
  assert.ok(p.objectDetail(asset).includes("Runtime status"));
  assert.ok(p.objectDetail(asset).includes("2026-12-19T10:00:00+00:00"));
  status.value="OK";assert.ok(p.identity(asset).includes(" · OK"));
  for(const quality of ["cached","timestamp_unconfirmed","not_confirmed","raw_only"]){
    status.quality=quality;assert.ok(p.identity(asset).includes(p.t("operation_not_confirmed")));
  }
  status.quality="read";status.observed_at=null;assert.ok(p.identity(asset).includes(p.t("operation_not_confirmed")));
});
test("operating reason, effective temperature and SD health preserve native evidence",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  p._hass.language="en";asset.category="logical";asset.native_slot="Heizung_Heizkreis1";asset.native_function={status:"configured",family:"heating_circuit",type:"Intern",number:1,activity_mode:"enabled"};
  asset.capabilities.push({entity_id:"sensor.function_inventory",depth:"status",role:"configured_activity",kind:"sensor"});
  const stamp="2026-12-19T11:00:00+00:00";
  const values={
    reason:{label:"runtime_reason",value:"Frostschutz",quality:"read",applicability:"applicable",value_kind:"status",observed_at:stamp},
    target:{label:"effective_flow_target",value:42.5,unit:"°C",quality:"read",applicability:"applicable",value_kind:"status",observed_at:stamp},
    dew:{label:"actual_dew_point",value:12,unit:"°C",quality:"read",applicability:"applicable",value_kind:"status",observed_at:stamp},
    days:{label:"sd_card_remaining_days",value:0,unit:"d",quality:"read",applicability:"applicable",value_kind:"status",observed_at:stamp},
    fault:{label:"sd_card_write_error",value:false,quality:"read",applicability:"applicable",value_kind:"status",observed_at:stamp}
  };
  p._hass.states["sensor.function_inventory"]={state:"enabled",attributes:{native_function_slot:asset.native_slot,rpt_settings:values}};
  let html=p.objectDetail(asset);
  for(const label of ["Operating reason","Frost protection","Effective flow target","42.5 °C","Dew point","Recording days remaining","0 d","SD card write error",stamp])assert.ok(html.includes(label),label);
  values.target.quality="cached";values.days.applicability="inactive";values.days.quality="not_confirmed";
  html=p.objectDetail(asset);assert.ok(html.includes(p.t("cached")));assert.ok(html.includes(p.t("not_confirmed")));
  for(const lang of ["en","nl","fr","de","it"]){
    p._hass.language=lang;
    for(const key of ["runtime_reason","effective_flow_target","actual_dew_point","effective_demand_target","effective_drying_target","sd_card_absent","sd_card_present","sd_card_write_error","sd_card_unrecognized","sd_card_unformatted","sd_card_full","sd_card_write_protected","sd_card_remaining_days","reason_Frostschutz","reason_FeuchteNotAus"]){assert.notEqual(p.t(key),key,lang+" "+key);}
  }
});
test("controller message presence and new-message quality are independent read-only evidence",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  p._hass.language="en";asset.category="physical";
  asset.capabilities.push({entity_id:"sensor.controller_discovery_status",depth:"status",role:"configuration_discovery_status",kind:"sensor"});
  const stamp="2026-12-19T11:00:00+00:00";
  const values={
    interruption:{label:"message_sensor_interruption",value:true,quality:"read",applicability:"applicable",value_kind:"status",observed_at:stamp,write_access:"not_confirmed"},
    old:{label:"message_sensor_interruption_new",value:false,quality:"read",applicability:"applicable",value_kind:"status",observed_at:stamp,write_access:"not_confirmed"},
    pressure:{label:"message_high_pressure",value:true,quality:"value_conflict",applicability:"applicable",value_kind:"status",observed_at:stamp,write_access:"not_confirmed"}
  };
  p._hass.states["sensor.controller_discovery_status"]={state:"complete",attributes:{rpt_settings:values}};
  const html=p.objectDetail(asset);
  for(const label of ["Sensor interruption · message present","Sensor interruption · new message","High pressure · message present",p.t("value_conflict"),stamp])assert.ok(html.includes(label),label);
  p.current().engineering=false;p.current().settings=false;
  assert.ok(p.objectDetail(asset).includes("Sensor interruption · message present"));
  assert.ok(p.objectDetail(asset).includes("Sensor interruption · new message"));
  const keys=["sensor_interruption","sensor_short_circuit","excessive_differential","night_circulation","reversed_flow_return","high_pressure","low_pressure","restarts","store_maximum","data_storage","real_time_clock","flow_monitoring"];
  for(const lang of ["en","nl","fr","de","it"]){
    p._hass.language=lang;
    for(const key of keys)for(const suffix of ["","_new"]){
      const label="message_"+key+suffix;assert.notEqual(p.t(label),label,lang+" "+label);
    }
  }
});
test("native RPT read-only settings share function groups and never merge foreign slots",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  p._hass.language="en";p.tab="devices";p.object=asset.id;
  asset.native_slot="Anlage_Wf1";
  asset.capabilities.push({entity_id:"sensor.function_inventory",depth:"status",role:"configured_activity",kind:"sensor"});
  p._hass.states["sensor.function_inventory"]={state:"enabled",attributes:{native_function_slot:asset.native_slot,rpt_settings:{
    threshold:{label:"Verified threshold",value:65,unit:"°C",quality:"read",applicability:"applicable",function_group:"function_thermostat_a"},
    inactive:{label:"Inactive option",value:5,quality:"read",applicability:"inactive",function_group:"function_thermostat_a"},
    target:{label:"Observed flow target",value:42,unit:"°C",quality:"cached",applicability:"applicable",value_kind:"status",observed_at:"2026-12-13T19:00:00+00:00",function_group:"function_thermostat_a"},
    hours:{label:"Relay balance",value:1.5,unit:"h",quality:"read",applicability:"not_confirmed",value_kind:"history"},
    humidity:{label:"Stored humidity balance",value:55,unit:"%",quality:"read",applicability:"not_confirmed",value_kind:"history",technical_only:true,observed_at:"2026-12-13T19:01:00+00:00"},
    engineering:{label:"Stored engineering flag",value:false,quality:"read",applicability:"not_confirmed",value_kind:"engineering",technical_only:true}
  }}};
  p._hass.states["sensor.temperature"].attributes.rpt_settings={foreign:{label:"Foreign preference",value:123,quality:"read",applicability:"applicable"}};
  const rows=p.readOnlyRows(asset);
  assert.equal(rows.length,6);
  const html=p.objectDetail(asset);
  const measured=html.indexOf("Observed flow target"),configured=html.indexOf("Verified threshold");
  assert.ok(measured>=0&&measured<configured);
  assert.ok(html.indexOf("Relay balance")<configured);
  assert.ok(html.indexOf("Stored humidity balance")>configured);
  assert.ok(html.indexOf("Stored engineering flag")>configured);
  assert.equal(html.split("Stored humidity balance").length-1,1);
  assert.ok(html.includes("2026-12-13T19:01:00+00:00"));
  assert.equal(html.split("Observed flow target").length-1,1);
  assert.ok(html.includes("2026-12-13T19:00:00+00:00"));
  assert.ok(html.includes(p.t("rpt_applicability_not_confirmed")));
  assert.ok(html.includes(p.t("cached")));
  assert.equal(html.split("Verified threshold").length-1,1);
  assert.ok(html.includes(p.t("function_thermostat_a")));
  const inactiveSection=html.indexOf(p.t("not_configured")),diagnosticSection=html.indexOf(p.t("technical_information"));
  assert.ok(inactiveSection>configured&&diagnosticSection>inactiveSection);
  assert.ok(html.indexOf("Inactive option")>inactiveSection&&html.indexOf("Inactive option")<diagnosticSection);
  assert.ok(html.indexOf("Stored engineering flag")>diagnosticSection);
  assert.ok(html.includes(p.t("rpt_other_settings")));
  assert.ok(!html.includes("Foreign preference"));
  p._hass.states["sensor.function_inventory"].state="unavailable";
  assert.equal(p.readOnlyRows(asset).length,0);
  p._hass.states["sensor.function_inventory"].state="enabled";
  asset.capabilities.push({entity_id:"sensor.duplicate_inventory",depth:"status",kind:"sensor"});
  p._hass.states["sensor.duplicate_inventory"]={state:"enabled",attributes:{native_function_slot:asset.native_slot,rpt_settings:{threshold:{value:90}}}};
  assert.equal(p.readOnlyRows(asset)[0][1].label,"mapping_ambiguous");
  assert.ok(!p.objectDetail(asset).includes("Verified threshold"));
});

test("cached RPT preference does not duplicate its current permitted native property",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  asset.native_slot="Anlage_Wf1";p.object=asset.id;p.tab="devices";
  const name="Anlage_Wf1_Feststoffkessel_dTEin";
  const control={entity_id:"number.differential",kind:"number",depth:"settings",control:true};
  const inventory={entity_id:"sensor.function_inventory",kind:"sensor",depth:"status",role:"function_inventory"};
  asset.capabilities.push(control,inventory);
  const preference={value:5,quality:"cached",applicability:"applicable"};
  p._hass.states[inventory.entity_id]={state:"enabled",attributes:{native_function_slot:asset.native_slot,rpt_settings:{
    [name]:preference,unrelated:{...preference},history:{...preference,value_kind:"history"}
  }}};
  const state={state:"7",attributes:{parameter:name,native_function_slot:asset.native_slot,
    command_identity_current:true,observation_quality:"available"}};
  p._hass.states[control.entity_id]=state;
  const names=()=>Array.from(p.readOnlyRows(asset),([key])=>key);
  assert.deepEqual(names(),["unrelated","history"]);
  // A read-only resident sees the same admitted native value.
  control.control=false;
  assert.deepEqual(names(),["unrelated","history"]);
  for(const [key,value] of [
    ["command_identity_current",false],["observation_quality","parameter_unavailable"],
    ["native_function_slot","Anlage_Wf2"],["parameter","Different"]
  ]){
    const original=state.attributes[key];state.attributes[key]=value;
    assert.ok(names().includes(name));
    state.attributes[key]=original;
  }
  state.state="unavailable";
  assert.ok(names().includes(name));
  state.state="7";
  for(const quality of ["read","value_conflict","not_confirmed"]){
    preference.quality=quality;assert.ok(names().includes(name));
  }
  preference.quality="read";
  preference.label="Independent duplicate";
  const detail=p.objectDetail(asset);
  assert.ok(detail.indexOf("Independent duplicate")>detail.indexOf(p.t("technical_information")));
  assert.equal(detail.split("Independent duplicate").length-1,1);
  preference.quality="cached";preference.applicability="inactive";
  assert.ok(names().includes(name));
  preference.applicability="applicable";preference.technical_only=true;
  assert.ok(names().includes(name));
  delete preference.technical_only;preference.value_kind="history";
  assert.ok(names().includes(name));
  delete preference.value_kind;
  asset.capabilities=asset.capabilities.filter(row=>row!==control);
  assert.ok(names().includes(name));
});

test("confirmed native activity inventory is evidence, not a duplicate operating row",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  p._hass.language="en";p.tab="devices";p.object=asset.id;
  asset.category="logical";asset.native_slot="Anlage_Wf1";
  asset.native_function={status:"configured",activity_mode:"enabled",type:"Funktionsblock",number:1};
  const row={entity_id:"sensor.function_inventory",depth:"status",role:"function_inventory",kind:"sensor"};
  asset.capabilities.push(row);
  p._hass.states[row.entity_id]={state:"enabled",attributes:{native_function_slot:asset.native_slot,rpt_settings:{threshold:{value:65}}}};
  assert.equal(p.confirmedInventorySummary(asset,row),true);
  assert.equal(p.readOnlyRows(asset).length,1);
  const html=p.objectDetail(asset);
  const technical=html.lastIndexOf(p.t("technical_information"));
  assert.ok(technical>=0);
  assert.ok(html.lastIndexOf("sensor.function_inventory")>technical);
  assert.ok(!html.slice(0,technical).includes("sensor.function_inventory"));
  for(const [state,slot,mode,conflict] of [
    ["unavailable",asset.native_slot,"enabled",false],
    ["disabled",asset.native_slot,"enabled",false],
    ["enabled","Anlage_Wf2","enabled",false],
    ["enabled",asset.native_slot,null,false],
    ["enabled",asset.native_slot,"enabled",true],
  ]){
    p._hass.states[row.entity_id].state=state;
    p._hass.states[row.entity_id].attributes.native_function_slot=slot;
    asset.native_function.activity_mode=mode;
    asset.native_function.identity_conflict=conflict;
    assert.equal(p.confirmedInventorySummary(asset,row),false);
  }
});

test("registry reset distinguishes reload from native identity readback",()=>{
  const p=model(true,true);
  p._hass.language="en";
  const result={removed:["sensor.obsolete"],removed_devices:[],reload_succeeded:true,registry_readback:{status:"incomplete",retained_entities_changed:["sensor.retained"],removed_entities_reappeared:["sensor.obsolete"]}};
  const html=p.registryResetView({resetResult:result},false);
  assert.ok(html.includes(p.t("reset_reload_ok")));
  assert.ok(html.includes(p.t("reset_readback_incomplete")));
  assert.ok(html.includes("sensor.retained"));
  assert.ok(html.includes("sensor.obsolete"));
  assert.ok(!html.includes(p.t("reset_readback_observed")));
});

test("live unsupported relay mode offers Auto only, never on unavailable evidence",async()=>{
  const p=model(true,true),row=p.row("select.heating");
  p._hass.language="en";
  Object.assign(row,{role:"relay_mode",availability:"unknown",last_observed_value:"Min",return_auto_only:true});
  p._hass.states[row.entity_id]={state:"unknown",attributes:{options:["Auto","Off","On"]}};
  assert.equal(p.value(row),"Min");
  assert.equal(p.allowed(row),true);
  const html=p.control(row);
  assert.ok(html.includes('data-value="&quot;Auto&quot;"'));
  assert.ok(!html.includes("<select"));
  assert.ok(!html.includes("disabled"));
  let calls=0;
  p._hass.callWS=async()=>{calls++;return {outcome:"observed",value:"Auto"};};
  await p.action(row,"On");
  assert.equal(calls,0);
  p._hass.states[row.entity_id].state="unavailable";
  assert.equal(p.allowed(row),false);
  assert.equal(p.value(row),p.t("unavailable"));
  assert.ok(p.control(row).includes("disabled"));
  p._hass.states[row.entity_id].state="unknown";
  row.return_auto_only=false;row.control=false;
  assert.equal(p.allowed(row),false);
});
test("retained verified binding permits explicit relay choice without fabricating a mode",()=>{
  const p=model(true,true),row=p.row("select.heating"),sensor=p.row("sensor.temperature");
  Object.assign(row,{role:"relay_mode",availability:"unknown",last_observed_value:"On",last_observed_at:"2026-12-07T10:00:00Z"});
  p._hass.states[row.entity_id]={state:"unknown",attributes:{command_identity_current:true,options:["Auto","Off","On"]}};
  assert.equal(p.valid(row),false);
  assert.equal(p.allowed(row),true);
  assert.ok(p.control(row).includes('value="" selected disabled'));
  assert.ok(p.control(row).includes('data-value="&quot;Auto&quot;"'));
  assert.ok(!p.detail(row,true,undefined,false).includes(p.t("last_known")));
  assert.ok(p.detail(row,true,undefined,true).includes(p.t("last_known")));
  Object.assign(sensor,{availability:"packet_stale",last_observed_at:"2026-12-07T10:00:00Z",last_observed_value:42});
  p._hass.states[sensor.entity_id].state="unavailable";
  assert.equal(p.attentionItems().filter(item=>item.reason==="refresh_incomplete").length,1);
  // Eligibility comes from the backend projection, not raw attribute heuristics.
  p._hass.states[row.entity_id].attributes.command_identity_current=false;
  assert.equal(p.allowed(row),true);
  row.control=false;
  assert.equal(p.allowed(row),false);
});

test("administrator Settings and optional Engineering share same object",()=>{
  const p=model(true,true);
  assert.ok(p.tabs().includes("settings"));
  assert.ok(p.tabs().includes("engineering"));
  p.tab="settings";
  assert.ok(!p.settingsView().includes("data-input"));
  p.tab="devices";p.object="device";
  assert.ok(p.devicesView().includes('data-input="select.heating"'));
  p.tab="engineering";p.object="";
  assert.equal(p.visibleRows(p.current().objects[0]).length,1);
  assert.equal(p.allowed(p.row("button.discovery")),true);
});
test("observation timestamps update independently of displayed value markup",()=>{
  const p=model();
  p.tab="engineering";
  const row=p.row("sensor.temperature");
  const node={dataset:{observed:row.entity_id},textContent:"",hidden:true};
  p.shadowRoot={querySelectorAll:()=>[node]};
  p._hass.states[row.entity_id].attributes.observed_at="2026-12-03T08:00:00Z";
  const first=p.detail(row,false);
  p.updateObservationLabels();
  const original=node.textContent;
  p._hass.states[row.entity_id].attributes.observed_at="2026-12-03T08:01:00Z";
  assert.equal(p.detail(row,false),first);
  p.updateObservationLabels();
  assert.notEqual(node.textContent,original);
  assert.equal(node.hidden,false);
});
test("valid measurement updates do not cause repeated full dashboard rebuilds",()=>{
  const p=model();
  p.loaded=true;p.tab="devices";p.object="device";
  const row=p.row("sensor.temperature");
  const node={dataset:{observationValue:row.entity_id},textContent:""};
  let replacements=0;
  p.shadowRoot={querySelectorAll:()=>[node],querySelector:()=>null,set innerHTML(_markup){replacements++;}};
  p.render();
  assert.ok(replacements<=1);
  const initialReplacements=replacements;
  assert.equal(node.textContent,"42 °C");
  p._hass.states[row.entity_id].state="43";
  p.render();
  assert.equal(node.textContent,"43 °C");
  assert.equal(replacements,initialReplacements);
  p._hass.states[row.entity_id].state="unavailable";
  p.render();
  assert.equal(p.valid(row),false);
  assert.ok(replacements<=initialReplacements+1);
});

test("native sensor and switch readbacks remain live during another edit",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  p.tab="devices";p.object=asset.id;
  const sensor=p.row("sensor.temperature"),editor=p.row("select.heating");
  const sw={entity_id:"binary_sensor.input",depth:"status",kind:"binary_sensor",section:"inputs"};
  asset.capabilities.push(sw);
  const nodes=[sensor,sw].map(row=>({dataset:{observationValue:row.entity_id},textContent:""}));
  const focus={value:"Manual",matches:()=>true};
  let renders=0;
  p.shadowRoot={querySelectorAll:()=>nodes,activeElement:focus};
  p.isConnected=true;p.loaded=true;p.projectionSubscription={};
  p.connectProjection=()=>{};p.loadNativeLabels=()=>{};p.loadBrand=()=>{};
  p.render=()=>{renders++;};p.scheduleRender=()=>{renders++;};
  const advance=(row,state)=>{p.hass={...p._hass,states:{...p._hass.states,[row.entity_id]:state}};};
  p._hass.states[sensor.entity_id]={state:"unavailable",attributes:{}};
  p._hass.states[sw.entity_id]={state:"off",attributes:{}};
  assert.ok(p.detail(sensor,false).includes('data-observation-value="sensor.temperature"'));
  assert.ok(p.detail(sw,false).includes('data-observation-value="binary_sensor.input"'));
  assert.ok(!p.detail(editor,true).includes("data-observation-value"));
  p.updateObservationLabels();
  assert.equal(nodes[0].textContent,p.t("unavailable"));
  assert.equal(nodes[1].textContent,p.t("off"));
  advance(sensor,{state:"42",attributes:{unit_of_measurement:"°C"}});
  advance(sw,{state:"on",attributes:{}});
  assert.equal(nodes[0].textContent,"42 °C");
  assert.equal(nodes[1].textContent,p.t("on"));
  advance(sw,{state:"unavailable",attributes:{observation_quality:"inactive"}});
  assert.equal(nodes[1].textContent,p.t("inactive"));
  advance(sw,{state:"unknown",attributes:{}});
  assert.equal(nodes[1].textContent,p.t("unknown"));
  assert.equal(p.control(sw),"");
  assert.equal(p.shadowRoot.activeElement,focus);
  assert.equal(focus.value,"Manual");
  assert.equal(renders,0);
});

test("live updates preserve navigation while a relay action is pending",async()=>{
  const p=model(true,true);p.loaded=true;p.object="";
  const row=p.row("select.heating");
  row.role="relay_mode";row.availability="available";row.last_observed_at="2026-12-07T09:00:00Z";
  p._hass.states[row.entity_id].attributes.options=["Auto","Off","On"];
  let full=0,bodyChanges=0,mounted=false,reject;
  const body={set innerHTML(_markup){bodyChanges++;}};
  p.shadowRoot={querySelectorAll:()=>[],querySelector:selector=>selector==="[data-dashboard-body]"&&mounted?body:null,set innerHTML(_markup){full++;mounted=true;}};
  p._hass.callWS=()=>new Promise((_resolve,fail)=>{reject=fail;});
  p.render();
  const action=p.action(row,"On");
  assert.equal(p.pending,true);
  assert.equal(full,1);
  assert.ok(bodyChanges>0);
  assert.ok(p.feedback().includes(p.t("working")));
  assert.equal(p.allowed(row),false);
  p.selectTab("devices");
  assert.equal(p.tab,"devices");
  assert.equal(p.pending,true);
  const navigated=full;
  p._hass.states["sensor.temperature"].state="44";
  p.render();
  assert.equal(full,navigated);
  reject({code:"action_uncertain"});
  await action;
  assert.equal(p.pending,false);
  assert.ok(p.feedback().includes(p.t("action_uncertain")));
  p._hass.states[row.entity_id].state="On";
  assert.ok(p.feedback().includes(p.t("action_uncertain")));
  row.last_observed_at="2026-12-07T09:02:00Z";
  assert.ok(p.feedback().includes(p.t("action_uncertain")));
  assert.ok(!p.actionHint(row).includes(p.t("requested_mode_observed_after_recovery")));
  p._hass.states[row.entity_id].attributes.relay_recovery={outcome:"requested_mode_observed_after_recovery",mode:"On",observed_at:"2026-12-07T09:02:00Z"};
  assert.ok(p.actionHint(row).includes(p.t("requested_mode_observed_after_recovery")));
  assert.ok(p.feedback().includes(p.t("action_uncertain")));
  row.availability="parameter_unavailable";
  p._hass.states[row.entity_id].state="unavailable";
  assert.ok(p.feedback().includes(p.t("action_uncertain")));
});

test("live render scheduling coalesces updates without delaying explicit navigation",()=>{
  const p=model();p.isConnected=true;
  const callbacks=[];let renders=0;
  scope.requestAnimationFrame=callback=>callbacks.push(callback);
  p.render=()=>{p.renderQueued=false;renders++;};
  try{
    p.scheduleRender();p.scheduleRender();p.scheduleRender();
    assert.equal(callbacks.length,1);
    assert.equal(renders,0);
    callbacks.shift()();
    assert.equal(renders,1);
    p.scheduleRender();
    p.selectTab("devices");
    assert.equal(p.tab,"devices");
    assert.equal(renders,2);
    callbacks.shift()();
    assert.equal(renders,2);
  }finally{delete scope.requestAnimationFrame;}
});

test("focused inline controls reconcile native changes without waiting for blur",()=>{
  const p=model(true,true);p.isConnected=true;p.loaded=true;p.tab="devices";
  p.projectionSubscription={connection:p._hass.connection};
  p.shadowRoot={activeElement:{dataset:{input:"select.heating"},matches:()=>true},querySelectorAll:()=>[]};
  p.connectProjection=()=>{};p.loadNativeLabels=()=>{};p.loadBrand=()=>{};
  let renders=0;
  p.render=()=>{renders++;};
  p.scheduleRender=()=>{};
  assert.equal(p.editingNativeValue(),false);
  const old=p._hass;
  p.hass={...old,states:{...old.states,"select.heating":{state:"Auto",attributes:{options:["Auto"]}}}};
  assert.equal(renders,1);
  p.hass={...p._hass,states:{...p._hass.states,"select.heating":{state:"unavailable",attributes:{}}}};
  assert.equal(renders,2);
  assert.equal(p.allowed(p.row("select.heating")),false);
  const next=JSON.parse(JSON.stringify(p.installations));
  next[0].objects[0].name="New controller name";
  p.applyProjection(next);
  assert.equal(renders,3);
  assert.equal(p.current().objects[0].name,"New controller name");
});

test("structural replacement restores exact disclosures and unambiguous action focus",()=>{
  const p=model(true,true);
  const oldDetail={dataset:{disclosure:"controller-source"},open:true};
  const oldNested={dataset:{disclosure:"inventory-parameter"},open:true};
  const active={tagName:"BUTTON",dataset:{action:"select.relay",value:'"Auto"'}};
  const before={activeElement:active,querySelectorAll:()=>[oldDetail,oldNested]};
  p.shadowRoot=before;
  const snapshot=p.captureInteraction(before);
  const make=key=>({dataset:{disclosure:key},open:false});
  const retained=make("controller-source"),nested=make("inventory-parameter"),unrelated=make("other");
  let correct=0,wrong=0;
  const auto={...active,focus:()=>{correct++;}};
  const off={tagName:"BUTTON",dataset:{action:"select.relay",value:'"Off"'},focus:()=>{wrong++;}};
  const after={querySelectorAll:selector=>selector==="[data-disclosure]"?[unrelated,retained,nested]:[off,auto]};
  p.restoreInteraction(after,snapshot);
  assert.equal(retained.open,true);
  assert.equal(nested.open,true);
  assert.equal(unrelated.open,false);
  assert.equal(correct,1);
  assert.equal(wrong,0);
  p.restoreInteraction({querySelectorAll:selector=>selector==="[data-disclosure]"?[]:[auto,auto]},snapshot);
  assert.equal(correct,1);
  auto.disabled=true;
  p.restoreInteraction(after,snapshot);
  assert.equal(correct,1);
  assert.equal(p.captureInteraction(before,false).focus,null);
  assert.equal(p.captureInteraction(before,false).open.size,0);
});
test("structural updates retain only unchanged authorized inline drafts",()=>{
  const p=model(true,true);
  const control=(overrides={})=>({tagName:"INPUT",type:"number",dataset:{input:"number.target"},value:"50",defaultValue:"40",min:"0",max:"80",step:"1",disabled:false,closest:()=>({dataset:{deviceCard:"device"}}),...overrides});
  const old=control();
  const root=nodes=>({querySelectorAll:selector=>selector==="[data-input]"?nodes:[]});
  p.shadowRoot=root([old]);
  const snapshot=p.captureInteraction(p.shadowRoot);
  const next=control({value:"40"});
  p.restoreInteraction(root([next]),snapshot);
  assert.equal(next.value,"50");
  for(const changed of [
    control({value:"41",defaultValue:"41"}),
    control({value:"40",max:"45"}),
    control({value:"40",disabled:true}),
    control({value:"40",closest:()=>({dataset:{deviceCard:"other"}})})
  ]){
    const prior=changed.value;
    p.restoreInteraction(root([changed]),snapshot);
    assert.equal(changed.value,prior);
  }
  const duplicate=control({value:"40"}),other=control({value:"40"});
  p.restoreInteraction(root([duplicate,other]),snapshot);
  assert.equal(duplicate.value,"40");assert.equal(other.value,"40");
  assert.deepEqual(Array.from(p.captureInteraction(p.shadowRoot,false).drafts),[]);
  assert.deepEqual(Array.from(p.captureInteraction(root([old,old])).drafts),[]);
  const select=(options,value)=>control({tagName:"SELECT",type:"select-one",dataset:{input:"select.heating"},options,value,defaultValue:undefined,min:undefined,max:undefined,step:undefined});
  const opts=[{value:"Auto",defaultSelected:true,disabled:false},{value:"Off",defaultSelected:false,disabled:false}];
  const oldSelect=select(opts,"Off");
  p.shadowRoot=root([oldSelect]);
  const selectSnapshot=p.captureInteraction(p.shadowRoot);
  const same=select(opts,"Auto");
  p.restoreInteraction(root([same]),selectSnapshot);
  assert.equal(same.value,"Off");
  const changed=select(opts.slice(0,1),"Auto");
  p.restoreInteraction(root([changed]),selectSnapshot);
  assert.equal(changed.value,"Auto");
});

test("Engineering owns inventory, not device cards or diagnostic export",()=>{
  const p=model(true,true);p.tab="engineering";
  const asset=p.current().objects[0];
  const row={entity_id:"number.native",name:"Native setting",kind:"number",depth:"engineering",section:"overview",control:true,parameter:"Native"};
  asset.capabilities.push(row);
  p._hass.states[row.entity_id]={state:"10",attributes:{min:0,max:20,step:1}};
  p.report={configuration_discovery:{parameters:{Native:{status:"read"}}}};
  const html=p.engineeringPage();
  assert.ok(html.includes('id="inventory"'));
  assert.ok(!html.includes('data-device-card'));
  assert.ok(!html.includes('data-input="number.native"'));
  assert.ok(!html.includes("data-export"));
  p.tab="devices";p.object=asset.id;
  assert.ok(p.objectDetail(asset).includes('data-input="number.native"'));
  p.tab="diagnostics";
  assert.ok(p.diagnosticsView().includes("data-export"));
});

test("Diagnostics is reachable and reads native states without Engineering",()=>{
  const p=model(true,false);
  const asset=p.current().objects[0];
  asset.capabilities.push({entity_id:"sensor.http",depth:"diagnostics",section:"diagnostics",kind:"sensor",role:"http_communication"});
  p._hass.states["sensor.http"]={state:"connected",attributes:{desired_poll_interval_seconds:0,effective_poll_interval_seconds:6,error_rate_percent:1.07,recent_error_rate_percent:0,recent_error_rate_attempts:100,last_recalibration_at:"2026-12-03T14:56:00+00:00",last_recalibration_result:"measured"}};
  assert.ok(p.tabs().includes("diagnostics"));
  assert.ok(!p.tabs().includes("engineering"));
  p.current().engineering=true;
  assert.ok(p.tabs().includes("engineering"));
  assert.ok(p.tabs().includes("diagnostics"));
  assert.ok(!p.visibleRows(asset,"overview").some(row=>row.depth==="diagnostics"));
  p.tab="diagnostics";
  for(const language of ["nl","fr","en","de","it"]){
    p._hass.language=language;
    assert.ok(p.diagnosticsView().includes(p.t("Minimum polling (0 = automatic)")));
    assert.ok(p.diagnosticsView().includes(p.t("Effective polling")));
    assert.match(p.diagnosticsView(),/>0 s</);
    assert.match(p.diagnosticsView(),/>6 s</);
    assert.ok(p.diagnosticsView().includes(p.t("Error rate")));
    assert.ok(p.diagnosticsView().includes(p.t("Last recalibration")));
    assert.match(p.diagnosticsView(),/<details data-disclosure=/);
  }
  p._hass.language="en";
  assert.equal(p.visibleRows(asset).length,1);
});
test("Diagnostics separates passive evidence and fresh active TCP from legacy reuse",()=>{
  const p=model(true,false),asset=p.current().objects[0];
  asset.capabilities.push({entity_id:"sensor.bus",depth:"diagnostics",section:"diagnostics",kind:"sensor",role:"vbus_communication"});
  p._hass.language="en";
  p._hass.states["sensor.bus"]={state:"waiting",attributes:{connection_reuse_percent:75,effective_timing:{connection_retention:"per_grant",idle_seconds:0},passive_observation:{status:"observing",source:"dedicated_passive_socket",matched_field_count:8,relevant_http_field_count:12}}};
  p.tab="diagnostics";
  const rendered=p.diagnosticsView();
  assert.ok(rendered.includes("Passive telemetry"));
  assert.ok(rendered.includes("observing"));
  assert.ok(rendered.includes("per grant"));
  assert.ok(rendered.includes("dedicated passive socket"));
  assert.ok(rendered.includes("Matched fields"));
  assert.ok(!rendered.includes("TCP idle timeout"));
  assert.ok(!rendered.includes("VBus Protocol Test"));
});

test("Diagnostics separates release deadlines, recovery and current session outcome",()=>{
  const p=model(true,false),asset=p.current().objects[0];
  asset.capabilities.push({entity_id:"sensor.bus",depth:"diagnostics",section:"diagnostics",kind:"sensor",role:"vbus_communication"});
  p._hass.states["sensor.bus"]={state:"connected",attributes:{release_failures:3,release_deadline_misses:2,release_unconfirmed_sessions:1,release_recoveries:2,last_session_outcome:"successful"}};
  p.tab="diagnostics";
  for(const language of ["nl","fr","en","de","it"]){
    p._hass.language=language;
    const rendered=p.diagnosticsView();
    for(const label of ["Release deadline or confirmation issues","Release deadline misses","Unconfirmed releases","Release recoveries","Last session outcome"])assert.ok(rendered.includes(p.t(label)),label);
    assert.ok(rendered.includes(">3<"));
    assert.ok(rendered.includes(">2<"));
    assert.ok(rendered.includes(">1<"));
  }
  delete p._hass.states["sensor.bus"].attributes.release_unconfirmed_sessions;
  assert.ok(p.diagnosticsView().includes(p.t("not_confirmed")));
});

test("Diagnostics distinguishes completed VBus attempts from applied timing",()=>{
  const p=model(true,false),asset=p.current().objects[0];
  asset.capabilities.push({entity_id:"sensor.bus",depth:"diagnostics",section:"diagnostics",kind:"sensor",role:"vbus_communication"},{entity_id:"sensor.calibration",depth:"diagnostics",section:"diagnostics",kind:"sensor",role:"vbus_performance"});
  p._hass.states["sensor.bus"]={state:"connected",attributes:{effective_timing:{communication_load:{observed_percent:18,target_percent:50,maximum_percent:50,benchmark_percent:2.26},operational_target_seconds:24,coordinator_refresh_seconds:5}}};
  p._hass.states["sensor.calibration"]={state:"idle",attributes:{commissioning_status:"retained_profile",last_recalibration_result:"stopped",last_recalibration_at:"2026-12-04T15:00:00+00:00",last_verified_at:"2026-12-03T15:00:00+00:00",last_recalibration_applied:false}};
  p._hass.states["sensor.calibration"].attributes.latest={status:"complete",maximum_verified_batch:1,stages:{"1":{passed:3,samples:3,mean_seconds:2.5,failed_sessions:0,release_failures:0,max_http_stale_before:95,max_http_stale_after:95}}};
  p.tab="diagnostics";
  for(const language of ["nl","fr","en","de","it"]){
    p._hass.language=language;
    const rendered=p.diagnosticsView();
    for(const label of ["Effective communication load","Maximum communication load","Benchmark communication load","Operating refresh target","Coordinator refresh interval","Last verified profile","Latest attempt applied","retained_profile"])assert.ok(rendered.includes(p.t(label)==="retained_profile"?"retained profile":p.t(label)),label);
    assert.match(rendered,/50/);
    assert.ok(rendered.includes(`>${new Intl.NumberFormat(language).format(2.26)} %<`));
    assert.match(rendered,/24/);
    assert.ok(rendered.includes(p.t("Max stale HTTP fields (before / after)")));
    assert.ok(rendered.includes(">95 / 95<"));
  }
  delete p._hass.states["sensor.calibration"].attributes.latest.stages["1"].max_http_stale_before;
  assert.ok(!p.diagnosticsView().includes(">undefined / 95<"));
});
test("weekly preview carries authoritative baseline to native action",async()=>{
  const p=model(true,true);
  p.editor={id:"text.week",windows:[["08:00","10:00"]],review:null};
  p.render=()=>{};
  let request;
  p._hass.callWS=async msg=>{
    request=msg;
    return msg.preview?{value:"08:00-10:00",expected:"07:00-09:00",references:["Heating"],reference_token:"verified-owners"}:{outcome:"observed",value:msg.value};
  };
  await p.action(p.row("text.week"),"08:00-10:00",true);
  assert.equal(p.editor.review.expected,"07:00-09:00");
  await p.action(p.row("text.week"),p.editor.review.value);
  assert.equal(request.expected,"07:00-09:00");
  assert.equal(request.references[0],"Heating");
  assert.equal(request.reference_token,"verified-owners");
  assert.equal(request.entry_id,"one");
  assert.equal(p.editor,null);
});

test("settings-only native function remains visible in the object overview",()=>{
  const p=model(true,false);
  const object={id:"thermostat",capabilities:[{entity_id:"number.thermostat",depth:"settings",section:"overview",kind:"number",control:true}]};
  assert.equal(p.visibleRows(object).length,1);
});

test("engineering inventory merges live and historical evidence without claiming write access",()=>{
  const p=model(true,true);
  p.query="";p.filter="all";p.report={configuration_discovery:{parameters:{Old:{status:"stale"}},comparison:{changes:{Old:{before_raw:1,after_raw:2}}}},configuration_controls:{Live:{status:"supported",write_access:"profile_verified"}},operational_contracts:{Live:{label:"Heating target"},Other:{label:"Unverified"}}};
  assert.equal(p.inventoryEntries().length,3);
  p.filter="live";assert.equal(p.inventoryEntries()[0][0],"Live");
  p.filter="changes";assert.equal(p.inventoryEntries()[0][0],"Old");
  p.filter="all";p.query="heating";assert.equal(p.inventoryEntries()[0][0],"Live");
});

test("reference inventory remains searchable without a historical capture",()=>{
  const p=model(true,true);
  p.filter="all";p.query="14014";p.report={reference_inventory:{HeatingMode:{reference_index:14014,status:"reference_only",write_access:"not_confirmed"}}};
  assert.equal(p.inventoryEntries()[0][0],"HeatingMode");
  assert.equal(p.inventoryEntries()[0][1].reference.write_access,"not_confirmed");
  p.filter="live";assert.equal(p.inventoryEntries().length,0);
});

test("native labels retain custom names and localize known capability semantics",()=>{
  const p=model(true,true);
  assert.equal(p.capabilityLabel({name:"Heating circuit 1 configured mode"}),"Verwarmingscircuit 1 · Bedrijfsmodus");
  assert.equal(p.capabilityLabel({name:"Hoxter target",renamed:true,native_label:"Heating circuit 1 configured mode"}),"Hoxter target");
  p._hass.language="fr";
  assert.equal(p.capabilityLabel({name:"Heating circuit 1 heating curve"}),"Circuit de chauffage 1 · Courbe de chauffe");
});

test("native translations and safe action outcomes reuse existing presentation",async()=>{
  const p=model(true,true);
  const row=p.row("select.heating");
  Object.assign(row,{name:"Ingestelde verwarmingsmodus",translation_key:"heating_mode",native_label:"Heating circuit 1 configured mode"});
  assert.equal(p.capabilityLabel(row),"Ingestelde verwarmingsmodus");
  let loads=0;
  p._hass.loadBackendTranslation=async(category,integrations)=>{
    loads++;
    assert.equal(category,"entity");
    assert.equal(integrations[0],"deltasol");
    return (key,values)=>key.endsWith(".room_setpoint.name")?"Thermostat "+values.number:key.endsWith(".heating_mode.name")?"Mode de chauffage configuré":key;
  };
  await p.loadNativeLabels();
  await p.loadNativeLabels();
  assert.equal(loads,1);
  assert.equal(p.capabilityLabel(row),"Mode de chauffage configuré");
  assert.equal(p.capabilityLabel({kind:"number",translation_key:"room_setpoint",translation_placeholders:{number:"3"}}),"Thermostat 3");
  row.renamed=true;row.name="My heating";
  assert.equal(p.capabilityLabel(row),"My heating");
  p.render=()=>{};
  p._hass.callWS=async()=>{throw {code:"action_rejected"};};
  await p.action(row,"Day");
  assert.equal(p.notice,p.t("action_rejected"));
  p._hass.callWS=async()=>{throw {code:"action_uncertain"};};
  await p.action(row,"Day");
  assert.equal(p.notice,p.t("action_uncertain"));
  assert.notEqual(p.t("action_rejected"),p.t("action_uncertain"));
  p._hass.callWS=async()=>{throw {code:"action_confirmed_incomplete"};};
  await p.action(row,"Day");
  assert.equal(p.notice,p.t("action_confirmed_incomplete"));
  assert.notEqual(p.t("action_confirmed_incomplete"),p.t("action_uncertain"));
});

test("delayed actions preserve native values and independent installation navigation",async()=>{
  const p=model(true,true),row=p.row("select.heating"),requests=[];
  p.render=()=>{};
  p.installations.push({id:"two",settings:true,objects:[{id:"other",capabilities:[{...row,entity_id:"select.other"}]}]});
  p._hass.states["select.other"]={state:"Auto",attributes:{}};
  p._hass.callWS=request=>new Promise(resolve=>requests.push({request,resolve}));
  const first=p.action(row,"Day");
  assert.ok(p.pending);assert.equal(p.value(row),p.optionLabel("Auto"));
  assert.ok(p.feedback().includes(p.t("working")));
  assert.equal((p.objectDetail(p.current().objects[0]).match(/data-input="select.heating"/g)||[]).length,1);
  await p.action(row,"Day");assert.equal(requests.length,1);
  p.selectTab("devices");assert.equal(p.tab,"devices");
  p.change({target:{id:"installation",value:"two",dataset:{}}});
  assert.equal(p.context,"two");assert.ok(!p.pending);
  const second=p.action(p.row("select.other"),"Off");
  assert.equal(requests.length,2);
  requests[0].resolve({outcome:"observed",value:"Day"});await first;
  assert.ok(p.pending);assert.equal(p.context,"two");
  assert.ok(p.feedback().includes(p.t("working")));
  requests[1].resolve({outcome:"observed",value:"Off"});await second;
  assert.ok(!p.pending);
  p.change({target:{id:"installation",value:"one",dataset:{}}});
  assert.ok(p.feedback().includes(p.t("observed")));
  // Revoked projection must not disclose a retained action label or outcome.
  p.applyProjection([{id:"one",objects:[],settings:false}]);
  assert.ok(!p.feedback().includes(p.t("observed")));
});
test("weekly programs use native object and program identity, not duplicate schedules",()=>{
  const p=model(true,true);
  const asset=p.current().objects[0];
  const row=p.row("text.week");row.program=1;row.day="Mo";row.shared_references=["Heating"];
  asset.capabilities.push({...row,entity_id:"text.tuesday",day:"Di"});
  assert.equal(p.weekPrograms().length,1);
  assert.equal(p.weekPrograms()[0].days.size,2);
  assert.equal(p.capabilityLabel(row),"Weekprogramma 1 · Maandag");
  assert.ok(p.weekView().includes("08:00-10:00"));
  p.object="other";assert.equal(p.weekPrograms().length,0);
});

test("uniform object sections keep all real observations and prioritize measurements",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  const temperature=p.row("sensor.temperature");temperature.priority=95;
  asset.capabilities.push({entity_id:"sensor.alarm",name:"Alarm",kind:"sensor",depth:"status",priority:120});
  p._hass.states["sensor.alarm"]={state:"0",attributes:{}};
  const html=p.objectDetail(asset);
  assert.ok(html.indexOf('data-inspect="sensor.alarm"')<html.indexOf('data-inspect="sensor.temperature"'));
  assert.ok(html.includes('data-input="select.heating"'));
  assert.ok(html.includes(p.t("configuration")));
});

test("function detail follows a positively observed shared program without duplicating it",()=>{
  const p=model(true,true);
  const asset=p.current().objects[0], row=p.row("text.week");
  row.program=3;row.day="Mo";
  asset.capabilities=asset.capabilities.filter(item=>item!==row);
  asset.capabilities[0].linked_program=3;
  asset.relations=[{kind:"weekly_reference",number:3,resolution:"linked",source_object:"program-owner"}];
  asset.physical_owner="controller";
  p.current().objects.push({id:"program-owner",physical_owner:"controller",capabilities:[row]});
  p.object=asset.id;
  assert.equal(p.weekPrograms().length,1);
  assert.equal(p.weekPrograms()[0].number,3);
  assert.ok(!p.weekView(false).includes("data-edit"));
  assert.ok(p.weekView(true).includes("data-edit"));
  // A stale property reference cannot revive the withdrawn native link.
  asset.relations[0].resolution="last_known";
  assert.equal(p.weekPrograms().length,0);
  for(const resolution of ["unassigned","unresolved","ambiguous","stored_reference","native_reference_only"]){
    asset.relations[0].resolution=resolution;
    assert.equal(p.weekPrograms().length,0);
  }
  asset.relations[0].resolution="linked";
  asset.relations[0].function_applicable=false;
  assert.equal(p.weekPrograms().length,0);
  delete asset.relations[0].function_applicable;
  asset.relations[0].source_object="denied";
  assert.equal(p.weekPrograms().length,0);
});

test("live native values win over older dashboard metadata, never over native outage",()=>{
  const p=model(true,true),row=p.row("sensor.temperature");
  row.availability="telemetry_unavailable";
  assert.equal(p.valid(row),true);
  assert.equal(p.value(row),"42 °C");
  row.availability="module_not_observed";
  assert.ok(p.visibleRows(p.current().objects[0]).includes(row));
  p._hass.states[row.entity_id].state="unavailable";
  row.availability="available";
  assert.equal(p.valid(row),false);
  assert.equal(p.value(row),"Niet beschikbaar");
  p._hass.states[row.entity_id].state="42";
  assert.equal(p.value(row),"42 °C");
});
test("historical property value and time are explicit and never enable controls",()=>{
  const p=model(true,true),row=p.row("select.heating");
  row.availability="parameter_unavailable";
  p._hass.states[row.entity_id].state="unavailable";
  row.last_observed_value="Auto";
  row.last_observed_at="2026-11-29T08:00:00Z";
  assert.equal(p.allowed(row),false);
  const html=p.detail(row,true,undefined,false);
  assert.ok(!html.includes("Laatst gekend"));
  assert.ok(!html.includes(p.optionLabel("Auto")));
  assert.ok(html.includes(p.t("unavailable")));
  assert.ok(html.includes("disabled"));
  const technical=p.detail(row,true,undefined,true);
  assert.ok(technical.includes("Laatst gekend"));
  assert.ok(technical.includes(p.optionLabel("Auto")));
  assert.ok(technical.includes("disabled"));
  row.availability="inactive";
  assert.equal(p.value(row),"Functie niet actief");
  assert.equal(p.allowed(row),false);
  assert.ok(!p.attentionItems().some(item=>item.reason==="inactive"));
});
test("native inspection delegates the scoped entity to HA",()=>{
  const p=model(true,true);let event;
  p.dispatchEvent=e=>{event=e;};
  p.inspect(p.row("sensor.temperature"));
  assert.equal(event.type,"hass-more-info");
  assert.equal(event.detail.entityId,"sensor.temperature");
  assert.equal(event.bubbles,true);
  assert.equal(event.composed,true);
  assert.ok(p.detail(p.row("sensor.temperature"),false).includes('data-inspect="sensor.temperature"'));
  const day=p.row("text.week");
  Object.assign(day,{program:1,day:"Mo"});
  const week=p.weekView(false);
  assert.match(week,/data-inspect="text.week"[^>]*>[^<]*<span class="value">08:00-10:00<\/span>/);
  assert.ok(!week.includes("data-edit"));
  p.inspect(day);
  assert.equal(event.detail.entityId,"text.week");
  assert.ok(!p.detail(p.row("sensor.temperature"),false).includes("data-history"));
  event=null;p.inspect({entity_id:"sensor.foreign"});assert.equal(event,null);
  p.context="missing";p.inspect({entity_id:"sensor.temperature"});assert.equal(event,null);
});

test("object relations use a readable source object and do not fabricate sensor readings",()=>{
  const p=model(true,true);
  const asset=p.current().objects[0];
  p.current().objects.push({id:"module",name:"EM 1",capabilities:[]});
  asset.relations=[{kind:"relay_assignment",number:15,source_object:"module",resolution:"linked"},{kind:"sensor_reference",number:3,resolution:"native_reference_only"}];
  const html=p.relationView(asset);
  assert.ok(html.includes('data-source-object="module"'));
  assert.ok(html.includes("bronmeting niet bevestigd"));
  assert.ok(!html.includes("42 °C"));
  const module=p.current().objects[1];
  module.capabilities.push({entity_id:"select.relay",kind:"select",depth:"outputs",section:"outputs",role:"relay_mode",output_number:1,control:true},{entity_id:"sensor.speed",kind:"sensor",depth:"status",section:"outputs",role:"actual_speed",output_number:1},{entity_id:"sensor.other",kind:"sensor",depth:"status",section:"outputs",role:"actual_speed",output_number:2});
  p._hass.states["select.relay"]={state:"Auto",attributes:{options:["Auto","Off"]}};
  p._hass.states["sensor.speed"]={state:"45",attributes:{unit_of_measurement:"%"}};
  asset.relations[0].source_output_number=1;
  const second={id:"another_function",name:"Second function",capabilities:[],relations:[{...asset.relations[0]}]};
  p.current().objects.push(second);
  for(const reference of [asset,second]){
    const shared=p.relationView(reference);
    assert.ok(shared.includes("45 %"));
    assert.ok(shared.includes('data-inspect="select.relay"'));
    assert.ok(!shared.includes('data-input="select.relay"'));
    assert.ok(!shared.includes('data-action="select.relay"'));
  }
  p.object=asset.id;
  const linked=p.relationView(asset);
  assert.ok(linked.includes('data-input="select.relay"'));
  assert.ok(!p.relationView(second).includes('data-input="select.relay"'));
  p.row("select.relay").control=false;
  assert.ok(!p.relationView(asset).includes('data-input="select.relay"'));
  p.row("select.relay").control=true;
  assert.ok(linked.includes("45 %"));
  assert.ok(!linked.includes("sensor.other"));
  asset.relations[0].resolution="last_known";
  assert.ok(!p.relationView(asset).includes('data-input="select.relay"'));
  assert.ok(!p.relationView(asset).includes('data-source-object="module"'));
});

test("ambiguous native assignments stay visible without source navigation or editors",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  const module={id:"module",name:"EM 1",capabilities:[{entity_id:"select.relay",kind:"select",depth:"controls",section:"outputs",role:"relay_mode",output_number:1,control:true}]};
  p.current().objects.push(module);
  p._hass.states["select.relay"]={state:"Auto",attributes:{options:["Auto","Off"]}};
  p.object=asset.id;
  asset.relations=[{kind:"relay_assignment",number:null,candidate_numbers:[15,16],resolution:"ambiguous",source_object:null,source_output_number:null}];
  for(const lang of ["en","nl","fr","de","it"]){
    p._hass.language=lang;
    const html=p.relationView(asset);
    assert.ok(html.includes("15 / 16"));
    assert.ok(html.includes(p.t("network_unresolved")));
    assert.ok(!html.includes("data-source-object"));
    assert.ok(!html.includes('data-input="select.relay"'));
  }
  p.tab="engineering";
  assert.ok(p.relationView(asset).includes(p.t("mapping_ambiguous")));
  assert.ok(!p.relationView(asset).includes("data-source-object"));
  p.tab="devices";
  assert.ok(!p.relatedObjects(asset.id).has(module.id));
  asset.relations[0].resolution="last_known";
  assert.ok(!p.relationView(asset).includes(p.t("last_known")));
  p.tab="engineering";
  assert.ok(p.relationView(asset).includes(p.t("last_known")));
  assert.ok(!p.relationView(asset).includes("data-source-object"));
});

test("Apply uses the clicked row only and rejects ambiguous or invalid inputs",()=>{
  const p=model(true,true),row=p.row("select.heating"),calls=[];
  const first={dataset:{input:row.entity_id},value:"Min",reportValidity:()=>true};
  const clicked={dataset:{input:row.entity_id},value:"Auto",reportValidity:()=>true};
  let local=[clicked];
  const button={dataset:{apply:row.entity_id},closest:selector=>selector===".entity-row"?{querySelectorAll:()=>local}:null};
  p.shadowRoot={querySelectorAll:()=>[first,clicked]};
  p.action=(target,value)=>calls.push([target.entity_id,value]);
  const apply=()=>p.click({target:{closest:selector=>selector==="button"?button:null}});
  apply();
  assert.deepEqual(calls,[[row.entity_id,"Auto"]]);
  for(const invalid of [[],[first,clicked],[{...clicked,disabled:true}],[{...clicked,dataset:{input:"select.other"}}],[{...clicked,value:""}],[{...clicked,reportValidity:()=>false}]]){
    local=invalid;apply();
  }
  assert.equal(calls.length,1);
});

test("attention is grouped by observed condition and gateway failure is not repeated per entity",()=>{
  const p=model(true,true),asset=p.current().objects[0];asset.name="Heating";
  p.current().health={telemetry:true,parameter_access:true,parameter_current:true};
  const row=p.row("sensor.temperature");row.availability="requirements_not_confirmed";
  p._hass.states[row.entity_id].state="unavailable";
  assert.equal(p.attentionItems().length,1);
  assert.equal(p.attentionItems()[0].reason,"requirements_not_confirmed");
  assert.ok(p.attentionView().includes(p.t("requirements_not_confirmed")));
  p.current().health.telemetry=false;
  row.availability="telemetry_unavailable";
  assert.equal(p.attentionItems().length,1);assert.equal(p.attentionItems()[0].reason,"telemetry_unavailable");
  const relay=p.row("select.heating");relay.role="relay_mode";
  p._hass.states[relay.entity_id].state="On";
  assert.ok(p.attentionItems().some(item=>item.reason==="override"));
});
test("attention reports the same native entity and condition only once across objects",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  p.current().health={telemetry:true,parameter_access:true,parameter_current:true};
  const row=p.row("sensor.temperature");
  row.availability="requirements_not_confirmed";
  p._hass.states[row.entity_id].state="unavailable";
  const alias={...asset,id:"alias",name:"Alias",capabilities:[{...row}]};
  p.current().objects.push(alias);
  assert.equal(p.attentionItems().filter(item=>item.reason==="requirements_not_confirmed").length,1);
  p.object="alias";
  assert.equal(p.attentionItems()[0].asset.id,"alias");
  p.object="";
  row.availability="parameter_unavailable";
  alias.capabilities[0].availability="parameter_unavailable";
  row.last_observed_at="2026-12-07T10:00:00Z";
  alias.capabilities[0].last_observed_at=row.last_observed_at;
  const delayed=p.attentionItems().find(item=>item.reason==="refresh_incomplete");
  assert.equal(delayed.rows.length,1);
});
test("pending verification and disabled monitoring are not faults but genuine failures remain",()=>{
  const p=model(true,true),row=p.row("select.heating");
  p.current().health={telemetry:true,parameter_access:true,parameter_current:false,parameter_starting:true};
  p._hass.states[row.entity_id].state="unavailable";
  row.availability="parameter_unavailable";row.verification_pending=true;
  assert.equal(p.attentionItems().length,0);
  p.current().health.parameter_starting=false;
  assert.ok(p.attentionItems().some(item=>item.reason==="parameter_unavailable"));
  p.current().health.parameter_current=true;row.verification_pending=false;
  row.availability="monitoring_disabled";
  assert.equal(p.attentionItems().length,0);
  row.availability="requirements_not_confirmed";
  assert.ok(p.attentionItems().some(item=>item.reason==="requirements_not_confirmed"));
  p.current().health.refresh_failed=true;
  assert.ok(p.attentionItems().some(item=>item.reason==="refresh_incomplete"));
});
test("unprofiled controller shows measurements, not advanced faults or empty tabs",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  asset.capabilities=[p.row("sensor.temperature")];
  p.current().health={telemetry:true,parameter_access:false,parameter_current:false,generic_controller:true};
  assert.equal(p.attentionItems().length,0);
  assert.ok(p.summary().includes(p.t("telemetry_ok")));
  assert.ok(!p.summary().includes(p.t("generic_controller")));
  assert.ok(!p.summary().includes(p.t("parameter_pending")));
  assert.ok(!p.tabs().includes("heating"));
  assert.ok(!p.tabs().includes("energy"));
  assert.ok(!p.tabs().includes("outputs"));
  assert.equal(p.visibleRows(asset).length,1);
  p.current().health.telemetry=false;
  assert.equal(p.attentionItems()[0].reason,"telemetry_unavailable");
});
test("daily controls only use currently permitted native capabilities",()=>{
  const p=model(true,true),asset=p.current().objects[0];asset.name="Heating";
  const row=p.row("select.heating"),markup=()=>p.objectDetail(asset);
  assert.equal((markup().match(/data-input="select.heating"/g)||[]).length,1);
  row.control=false;assert.ok(!markup().includes('data-input="select.heating"'));
  row.control=true;row.availability="parameter_unavailable";
  assert.equal((markup().match(/data-input="select.heating"/g)||[]).length,1);
  p._hass.states[row.entity_id].state="unavailable";
  assert.ok(!p.allowed(row));assert.ok(markup().includes(p.t("unavailable")));
});

test("engineering separates live relay controls from captured values and reference evidence",()=>{
  const p=model(true,true);p.filter="all";p.query="";p.report={configuration_discovery:{parameters:{Schema:{decoded_value:42,status:"read"},Old:{decoded_value:12,status:"read",write_access:"profile_verified"}}},reference_inventory:{Schema:{reference_index:1,write_access_reason:"hardware_or_topology_assignment"}},parameter_access:{relays:{R1:{parameter:"Relais_Regler_R1_Handbetrieb",status:"supported",mode:"Auto",writable_options:["Auto","Off"]}}}};
  const rows=new Map(p.inventoryEntries());assert.equal(rows.get("Old").liveVerified,false);assert.equal(rows.get("Relais_Regler_R1_Handbetrieb").liveVerified,true);
  const html=p.inventoryEvidence(rows.get("Schema"));assert.ok(html.includes("Hardware- of topologietoewijzing"));assert.ok(html.includes("Historische snapshot: 42"));assert.ok(!html.includes("Actueel: 42"));
  p.filter="readonly";assert.ok(!new Map(p.inventoryEntries()).has("Relais_Regler_R1_Handbetrieb"));
});

test("engineering details navigate only to the existing scoped entity and show typed limits",()=>{
  const p=model(true,true),asset=p.current().objects[0],row=p.row("select.heating");asset.name="Heating";row.parameter="Mode";p.query="";p.filter="all";p.report={configuration_controls:{Mode:{status:"supported",write_access:"profile_verified",value:"Auto"}},operational_contracts:{Mode:{variants:[{kind:"number",storage_action:"save",limits:["5","90","1"],unit:"°C",prerequisites:[{parameter:"Type",reference_index:10}],relative_constraints:[]}]}}};
  const item=new Map(p.inventoryEntries()).get("Mode");const html=p.inventoryDetails(item);assert.ok(html.includes('data-parameter-entity="select.heating"'));assert.ok(html.includes('data-inspect="select.heating"'));assert.ok(html.includes("5 – 90"));assert.ok(html.includes("Type · 10"));assert.ok(html.includes("live validatie vereist"));
  row.control=false;assert.ok(p.inventoryDetails(item).includes("Alleen lezen of geen toestemming"));
});

test("all upstream locales retain native HA translation keys and dashboard labels",()=>{
  const read=lang=>JSON.parse(readFileSync(new URL("../custom_components/deltasol/translations/"+lang+".json",import.meta.url),"utf8"));
  const leaves=(obj,prefix="")=>Object.entries(obj).flatMap(([key,value])=>typeof value==="object"?leaves(value,prefix+key+"."):[[prefix+key,value]]);
  const canonical=leaves(read("en"));
  const p=model(true,true);
  for(const lang of ["en","nl","fr","de","it"]){
    p._hass.language=lang+"-XX";
    assert.equal(p.language(),lang);
    const translations=new Map(leaves(read(lang)));
    for(const [key,value] of canonical){
      assert.ok(translations.has(key),lang+" "+key);
      assert.deepEqual((String(translations.get(key)).match(/\{[a-z_]+\}/g)||[]).sort(),(value.match(/\{[a-z_]+\}/g)||[]).sort(),lang+" "+key);
    }
    for(const key of ["overview","diagnostics","inspect","override_help","Desired polling","Comparison evidence"])assert.ok(p.t(key));
  }
  p._hass.language="unknown";assert.equal(p.language(),"en");
});
test("one locale dictionary covers all shell keys and preserves native numeric input",()=>{
  const p=model(true,true);p._hass.states["sensor.temperature"].state="42.5";assert.equal(p.value(p.row("sensor.temperature")),"42,5 °C");
  for(const lang of ["en","nl","fr","de","it"]){p._hass.language=lang;for(const key of ["overview","settings","engineering","save","live_verified","requirements_not_confirmed","native_index","navigation"])assert.notEqual(p.t(key),key);}
  p._hass.language="nl";assert.equal(p.capabilityLabel({native_label:"Arrangement function 1 mixer target temperature"}),"Controllerfunctie 1 · Mengklepdoeltemperatuur");
});
test("network click-through opens exact native object and clears unrelated page context",()=>{
  const p=model(true,true);p.render=()=>{};p.shadowRoot={querySelectorAll:()=>[]};
  const target={id:"solar",name:"Solar store",network_status:"inactive",capabilities:[]};
  p.current().objects.push(target);p.editor={id:"text.week"};
  p.openObject(target.id);
  assert.equal(p.tab,"devices");assert.equal(p.object,"solar");assert.equal(p.editor,null);assert.equal(p.showInactive,true);
  p.selectTab("overview");assert.equal(p.object,"");
  p.current().settings=false;p.selectTab("settings");assert.equal(p.tab,"overview");
});

test("linked native schedule is reachable inline without installation Settings",()=>{
  const p=model(true,true);p.render=()=>{};const asset=p.current().objects[0],row=p.row("text.week");row.program=3;row.day="Mo";asset.capabilities=[{entity_id:"sensor.temperature",depth:"status",section:"overview"}];asset.relations=[{kind:"weekly_reference",number:3,resolution:"linked",source_object:"program-owner"}];asset.physical_owner="controller";p.current().objects.push({id:"program-owner",physical_owner:"controller",capabilities:[row]});
  p.tab="devices";p.object=asset.id;
  assert.equal(p.weekPrograms().length,1);
  assert.ok(p.objectDetail(asset).includes('data-edit="text.week"'));
  assert.ok(!p.settingsView().includes('data-edit'));
});

test("engineering entry and projection updates do not fetch the complete report until requested",async()=>{
  const p=model(true,true);p.render=()=>{};p.scheduleRender=()=>{};
  const calls=[];
  p._hass.callWS=async request=>{calls.push(request.type);return {configuration_discovery:{parameters:{Schema:{status:"read"}}}};};
  p.selectTab("engineering");
  p.applyProjection(JSON.parse(JSON.stringify(p.installations)));
  assert.deepEqual(calls,[]);
  assert.ok(p.engineeringView().includes(p.t("report_load")));
  assert.ok(!p.engineeringView().includes('id="inventory"'));
  assert.ok(p.configurationCapture().includes("data-backup-download"));
  await p.engineering();
  assert.deepEqual(calls,["deltasol/dashboard/engineering"]);
  assert.ok(p.engineeringView().includes('id="inventory"'));
  assert.equal(p.report.configuration_discovery.parameters.Schema.status,"read");
  p.applyProjection(JSON.parse(JSON.stringify(p.installations)));
  assert.equal(calls.length,1);
});

test("stale engineering response cannot replace a newer authorized request",async()=>{
  const p=model(true,true);p.tab="engineering";p.render=()=>{};const requests=[];p._hass.callWS=()=>new Promise(resolve=>requests.push(resolve));const first=p.engineering(),second=p.engineering();requests[1]({newer:true});await second;requests[0]({older:true});await first;assert.equal(p.report.newer,true);assert.equal(p.report.older,undefined);
});


test("failed Engineering request ends loading and permits an explicit retry without projection retries",async()=>{
  const p=model(true,true);p.tab="engineering";p.render=()=>{};p.scheduleRender=()=>{};
  let calls=0;
  p._hass.callWS=async()=>{calls++;throw Error("report unavailable");};
  await p.engineering();
  assert.ok(p.engineeringView().includes('role="alert"'));
  assert.ok(p.engineeringView().includes("data-report-refresh"));
  assert.ok(!p.engineeringView().includes(p.t("loading")));
  p.applyProjection(JSON.parse(JSON.stringify(p.installations)));
  assert.equal(calls,1);
  assert.equal(p.value(p.row("sensor.temperature")),"42 °C");
  p._hass.callWS=async()=>{calls++;return {configuration_discovery:{parameters:{}}};};
  await p.engineering();
  assert.equal(calls,2);
  assert.ok(p.report);
  assert.ok(!p.engineeringView().includes('role="alert"'));
});
test("older Engineering failure cannot mark a newer report as failed",async()=>{
  const p=model(true,true);p.tab="engineering";p.render=()=>{};
  let rejectOld;
  p._hass.callWS=()=>new Promise((_resolve,reject)=>{rejectOld=reject;});
  const old=p.engineering();
  p._hass.callWS=async()=>({newer:true});
  await p.engineering();
  rejectOld(Error("old request"));await old;
  assert.equal(p.report.newer,true);
  assert.ok(!p.engineeringRequest.failed);
});

test("registry fallback detaches stale connections and late subscription replies",async()=>{
  const p=model(true,true);p.isConnected=true;p.render=()=>{};
  p.loadNativeLabels=()=>{};p.loadBrand=()=>{};p.load=()=>{loads++;};
  let loads=0,oldCallback,newCallback,resolveOld,resolveNew,oldRemoved=0,newRemoved=0;
  const oldConnection={subscribeEvents:callback=>{oldCallback=callback;return new Promise(resolve=>{resolveOld=resolve;});}};
  const newConnection={subscribeEvents:callback=>{newCallback=callback;return new Promise(resolve=>{resolveNew=resolve;});}};
  p._hass.connection=oldConnection;
  p.subscribeRegistry();
  p.hass={...p._hass,connected:false};
  p.hass={...p._hass,connected:true,connection:newConnection};
  assert.equal(p.registrySubscription.connection,newConnection);
  resolveOld(()=>oldRemoved++);
  await Promise.resolve();
  assert.equal(oldRemoved,1);
  oldCallback();
  assert.equal(p.registryTimer,null);
  resolveNew(()=>newRemoved++);
  await Promise.resolve();
  assert.equal(p.registrySubscription.connection,newConnection);
  const baseline=loads;
  p.hass={...p._hass,connected:false};
  assert.equal(newRemoved,1);
  newCallback();
  assert.equal(loads,baseline);
  assert.equal(p.registryTimer,null);
  assert.equal(p.registrySubscription,null);
});

test("Engineering report requests cannot survive loss of projection or reconnect",async()=>{
  const p=model(true,true);p.tab="engineering";p.render=()=>{};p.isConnected=true;
  const connection={};
  p._hass.connection=connection;
  p.connectProjection=()=>{};p.loadNativeLabels=()=>{};p.loadBrand=()=>{};
  let resolveOld;
  p._hass.callWS=()=>new Promise(resolve=>{resolveOld=resolve;});
  const old=p.engineering();
  p.hass={...p._hass,connected:false};
  assert.equal(p.engineeringRequest,null);
  assert.ok(p.engineeringView().includes("data-report-refresh disabled"));
  p.hass={...p._hass,connected:true,connection:{}};
  p.applyProjection(p.installations);
  assert.equal(p.report,undefined);
  assert.equal(p.engineeringRequest,null);
  p._hass.callWS=async()=>({current:true});
  await p.engineering();
  resolveOld({old:true});await old;
  assert.equal(p.report.current,true);
  assert.equal(p.report.old,undefined);
  assert.equal(p.engineeringRequest.complete,true);
});

test("native projection updates invalidate reviewed values and permission changes even while editing",()=>{
  const p=model(true,true),row=p.row("text.week");
  p.render=()=>{};p.object="device";row.reference_token="original";
  p.editor={id:row.entity_id,review:{expected:"08:00-10:00",reference_token:"original"}};
  const snapshot=JSON.parse(JSON.stringify(p.installations));
  snapshot[0].objects[0].capabilities.find(item=>item.entity_id===row.entity_id).reference_token="changed";
  p.applyProjection(snapshot);assert.equal(p.editor.review,null);
  p.editor={id:row.entity_id};
  const denied=JSON.parse(JSON.stringify(snapshot));
  denied[0].objects[0].capabilities.find(item=>item.entity_id===row.entity_id).control=false;
  p.applyProjection(denied);assert.equal(p.editor,null);
  assert.equal(p.row(row.entity_id).control,false);
});

test("newer native subscription projection wins over an older list response",async()=>{
  const p=model(true,true);p.render=()=>{};
  let resolveList;p._hass.callWS=()=>new Promise(resolve=>resolveList=resolve);
  const older=JSON.parse(JSON.stringify(p.installations));
  const loading=p.load();
  p.projectionRevision=1;
  const newer=JSON.parse(JSON.stringify(older));newer[0].engineering=false;
  p.applyProjection(newer);
  resolveList(older);await loading;
  assert.equal(p.current().engineering,false);
});


test("room controls and native schedule owner labels use the selected locale",()=>{
  const p=model(true,true);
  assert.equal(p.capabilityLabel({native_label:"Heating circuit 2 thermostat 3 room setpoint"}),"Verwarmingscircuit 2 · Kamerthermostaat 3 · Gewenste kamertemperatuur");
  assert.equal(p.weeklyOwnerLabel("Heating circuit 2 / Room thermostat 3"),"Verwarmingscircuit 2 / Kamerthermostaat 3");
  assert.equal(p.capabilityLabel({native_label:"Solar standby cooling priority 2"}),"Zonnefunctie stand-by · Koelvoorrang 2");
  p._hass.language="fr";
  assert.equal(p.capabilityLabel({native_label:"Heating function 1 loading on temperature"}),"Fonction de chauffage 1 · Température d’enclenchement de charge");
  assert.equal(p.weeklyOwnerLabel("Heating circuit 2 / Room thermostat 3"),"Circuit de chauffage 2 / Thermostat d’ambiance 3");
});

test("selected Engineering object exposes exact telemetry source without promoting it to a control",()=>{
  const p=model(true,true);p.tab="engineering";p.object="device";
  const row=p.row("sensor.temperature");row.telemetry_packet="00_0010_7112_0100";row.telemetry_field="000_2_0";
  assert.ok(p.visibleRows(p.current().objects[0]).includes(row));
  assert.ok(p.detail(row,false).includes("000_2_0"));
  p.tab="overview";assert.ok(!p.detail(row,false).includes("000_2_0"));
});
test("configured function with no observed measurement explicitly shows unknown measurement coverage",()=>{
  const p=model(true,true);const asset=p.current().objects[0];
  asset.name="RESOL Heating circuit 1";asset.object_kind="circuit";asset.object_number=1;
  asset.capabilities=asset.capabilities.filter(row=>row.kind!=="sensor");
  p.tab="devices";p.object=asset.id;
  const html=p.devicesView();assert.ok(html.includes(p.t("unconfirmed")));assert.ok(!html.includes("1 / 1"));
});

test("every supported entity depth is reachable in the shared dashboard navigation",()=>{
  const p=model(true,true);const asset=p.current().objects[0];
  asset.capabilities.push({entity_id:"number.solar",depth:"settings",section:"solar",kind:"number",control:true},{entity_id:"switch.dhw",depth:"settings",section:"hot_water",kind:"switch",control:true},{entity_id:"sensor.yield",depth:"status",section:"energy",kind:"sensor"});
  p.object="device";
  for(const row of asset.capabilities){
    p.tab=row.depth==="engineering"?"engineering":"devices";
    assert.ok(p.tabs().includes(p.tab));assert.ok(p.visibleRows(asset).includes(row),row.entity_id);
  }
  p.current().engineering=false;
  assert.ok(!p.tabs().includes("engineering"));
});

test("technical history stays inspectable without becoming operational measurements",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  const command={entity_id:"sensor.command",kind:"sensor",depth:"engineering",section:"overview",role:"module_command",availability:"module_not_observed",last_observed_value:0,last_observed_unit:"%",last_observed_at:"2026-01-01T00:00:00Z"};
  const absent={entity_id:"sensor.absent",kind:"sensor",depth:"status",section:"overview",availability:"module_not_observed"};
  const fault={entity_id:"sensor.lost",kind:"sensor",depth:"status",section:"overview",availability:"previously_observed_unavailable"};
  asset.capabilities.push(command,absent,fault);
  for(const row of [command,absent,fault])p._hass.states[row.entity_id]={state:"unavailable",attributes:{}};
  assert.ok(!p.visibleRows(asset).includes(command));
  assert.ok(!p.visibleRows(asset).includes(absent));
  assert.ok(p.visibleRows(asset).includes(fault));
  assert.equal(p.value(absent),p.t("module_not_observed"));
  p.tab="engineering";
  assert.ok(p.visibleRows(asset).includes(command));
  assert.ok(p.visibleRows(asset).includes(absent));
  assert.ok(p.visibleRows(asset).includes(fault));
  const markup=p.technicalDetails(p.visibleRows(asset),asset);
  assert.ok(markup.includes(command.entity_id)&&markup.includes(absent.entity_id)&&markup.includes(fault.entity_id));
  assert.ok(markup.includes(p.t("last_known")));
  absent.availability="available";
  p._hass.states[absent.entity_id]={state:"40",attributes:{unit_of_measurement:"°C"}};
  p.tab="overview";
  assert.ok(p.visibleRows(asset).includes(absent));
  assert.ok(p.valid(absent));
});
test("unconfirmed inputs stay in details without obscuring real sensor faults",()=>{
  const p=model(true,true),a=p.current().objects[0];
  const unused={entity_id:"sensor.input3",depth:"status",section:"overview",kind:"sensor",availability:"input_unconfirmed"};
  const fault={entity_id:"sensor.input2",depth:"status",section:"overview",kind:"sensor",availability:"sensor_fault"};
  a.capabilities.push(unused,fault);
  p._hass.states[unused.entity_id]={state:"unavailable",attributes:{}};
  p._hass.states[fault.entity_id]={state:"unavailable",attributes:{}};
  assert.ok(!p.visibleRows(a).includes(unused));
  assert.ok(p.visibleRows(a).includes(fault));
  assert.ok(p.attentionItems().some(item=>item.reason==="sensor_fault"));
  assert.ok(!p.attentionItems().some(item=>item.reason==="input_unconfirmed"));
  p.object=a.id;
  assert.ok(p.visibleRows(a).includes(unused));
  p.object=null;p.tab="engineering";
  assert.ok(p.visibleRows(a).includes(unused));
  p.tab="overview";unused.renamed=true;
  assert.ok(p.visibleRows(a).includes(unused));
  assert.ok(p.attentionItems().some(item=>item.reason==="input_unconfirmed"));
});

test("energy and temperature retain their own source, no duplicated domain view",()=>{
  const p=model(true,true),a=p.current().objects[0];a.name="Source";
  a.capabilities.push({entity_id:"sensor.yield",depth:"status",section:"energy",kind:"sensor",role:"energy"});
  p._hass.states["sensor.yield"]={state:"1200",attributes:{unit_of_measurement:"Wh"}};
  p.tab="devices";p.object=a.id;
  assert.ok(p.objectsForTab().includes(a));
  assert.ok(p.devicesView().includes("1200 Wh"));
  assert.ok(p.devicesView().includes("42 °C"));
  assert.ok(p.devicesView().includes('data-input="select.heating"'));
  assert.ok(!p.tabs().includes("energy"));
  p._hass.states["sensor.yield"].state="unavailable";
  assert.ok(p.devicesView().includes(p.t("unavailable")));
});

test("object detail exposes existing preferences directly with native permissions",()=>{
  const p=model(true,true),a=p.current().objects[0];a.name="Heating";
  a.capabilities.push({entity_id:"number.limit",name:"Limit",depth:"settings",section:"heating",kind:"number",control:true});
  p._hass.states["number.limit"]={state:"50",attributes:{min:0,max:100,step:1}};
  p.tab="devices";p.object=a.id;
  const html=p.devicesView();
  assert.equal((html.match(/data-input="select.heating"/g)||[]).length,1);
  assert.ok(html.includes('data-input="number.limit"'));
  assert.ok(!p.settingsView().includes('data-input'));
  p.row("number.limit").control=false;
  assert.ok(!p.devicesView().includes('data-input="number.limit"'));
  assert.ok(p.devicesView().includes('data-inspect="number.limit"'));
});

test("native function cards co-locate existing cross-section capabilities in inline detail",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  Object.assign(asset,{name:"Function 1",object_kind:"solid_fuel",object_number:1,category:"logical"});
  asset.capabilities.push({entity_id:"number.limit",name:"Limit",depth:"settings",section:"overview",kind:"number",control:true});
  p._hass.states["number.limit"]={state:"50",attributes:{min:0,max:100,step:1}};
  p.tab="devices";p.object="";
  assert.ok(!p.devicesView().includes('data-input="number.limit"'));
  p.object=asset.id;
  assert.ok(p.devicesView().includes('data-inspect="sensor.temperature"'));
  assert.ok(p.devicesView().includes('data-input="select.heating"'));
  assert.ok(p.devicesView().includes('data-input="number.limit"'));
  assert.ok(!p.devicesView().includes('data-inspect="button.discovery"'));
  p.row("number.limit").control=false;
  assert.ok(p.devicesView().includes('data-inspect="number.limit"'));
  assert.ok(!p.devicesView().includes('data-input="number.limit"'));
});

test("all physical and logical kinds share complete foldable sections without guessed sensor links",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  asset.name="RESOL Arrangement function 1";asset.object_number=1;
  asset.relations=[{kind:"sensor_reference",number:3,resolution:"native_reference_only"}];
  for(let n=0;n<6;n++){
    const id="sensor.extra"+n;
    asset.capabilities.push({entity_id:id,depth:"status",section:"overview",kind:"sensor"});
    p._hass.states[id]={state:String(20+n),attributes:{unit_of_measurement:"°C"}};
  }
  asset.capabilities.push({entity_id:"number.limit",name:"Limit",depth:"settings",section:"overview",kind:"number",control:true});
  p._hass.states["number.limit"]={state:"50",attributes:{min:0,max:100,step:1}};
  p.tab="devices";p.object=asset.id;
  for(const kind of [null,"solid_fuel","function","circuit","heating_function","solar_function","store","collector","meter"]){
    asset.object_kind=kind;asset.category=kind?"logical":"physical";
    const html=p.devicesView();
    assert.ok(html.includes('class="device-card"'),kind);
    const headings=["measurements","outputs_operation","configuration","relations","technical_information"].map(key=>html.indexOf("<summary>"+p.t(key).replace(/&/g,"&amp;")+"</summary>"));
    assert.ok(headings.every((offset,i)=>offset>=0&&(!i||offset>headings[i-1])),kind+" misordered headings: "+headings);
    assert.ok(html.includes('data-inspect="sensor.extra5"'),kind+" truncated measurements");
    assert.ok(html.includes('data-input="number.limit"'),kind+" missing setting");
    assert.ok(html.includes(p.t("native_reference_only")));
    assert.ok(html.indexOf(p.t("native_reference_only"))>headings[3],kind+" unclassified reference leaked into operation");
    assert.ok(!html.includes('data-inspect="button.discovery"'));
    assert.equal((html.match(/data-inspect="sensor.temperature"/g)||[]).length,1);
  }
  for(const lang of ["en","nl","fr","de","it"]){
    p._hass.language=lang;
    for(const key of ["network","devices","physical_devices","logical_functions","show_inactive","show_unresolved","outputs_operation","configuration"])assert.notEqual(p.t(key),key);
  }
  p.row("number.limit").control=false;
  assert.ok(p.devicesView().includes('data-inspect="number.limit"'));
  assert.ok(!p.devicesView().includes('data-input="number.limit"'));
});

test("sparse native object cards keep only applicable sections and exact measurements",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  p._hass.language="en";p.tab="devices";p.object=asset.id;
  asset.capabilities=[{entity_id:"sensor.hqm_power",depth:"status",section:"energy",kind:"sensor",role:"power"}];
  p._hass.states["sensor.hqm_power"]={state:"1000",attributes:{unit_of_measurement:"W"}};
  for(const kind of [null,"meter"]){
    asset.object_kind=kind;asset.category=kind?"logical":"physical";
    const html=p.devicesView();
    assert.deepEqual([...html.matchAll(/<details class="object-group [^"]*".*?<summary>(.*?)<\/summary>/g)].map(match=>match[1]),
      [p.t("measurements"),p.t("technical_information")]);
    assert.equal((html.match(/data-inspect="sensor.hqm_power"/g)||[]).length,1);
    assert.ok(html.includes("1000 W"));
    assert.ok(!html.includes("data-input="));
  }
});

test("native meter, solar and controller preferences localize without changing their native identity",()=>{
  const p=model(true,true);
  assert.equal(p.capabilityLabel({native_label:"HQM 2 alternative display unit"}),"Warmtemeter 2 · Alternatieve weergave-eenheid");
  assert.equal(p.capabilityLabel({native_label:"Solar exchanger 1 target temperature"}),"Zonnewarmtewisselaar 1 · Doeltemperatuur");
  assert.equal(p.capabilityLabel({native_label:"Controller-wide holiday remaining days"}),"Resterende vakantiedagen (hele regelaar)");
  p._hass.language="fr";
  assert.equal(p.capabilityLabel({native_label:"Heating demand 1 minimum runtime"}),"Demande de chauffage 1 · Durée minimale de fonctionnement");
});

test("all typed BX Plus profile labels and option values have EN/NL/FR coverage",()=>{
  const code=`
import importlib, json, pathlib, sys, types
package = types.ModuleType("_resol_label_inventory")
package.__path__ = [str(pathlib.Path("custom_components/deltasol").resolve())]
sys.modules[package.__name__] = package
profile = importlib.import_module(f"{package.__name__}.bx_plus")
labels = sorted({s.label for s in profile.SETTINGS})
options = sorted({name for s in profile.SETTINGS for name, _ in s.options})
print(json.dumps({"labels": labels, "options": options}))
`;
  const result=spawnSync("python",["-c",code],{encoding:"utf8"});
  assert.equal(result.status,0,result.stderr);
  const inventory=JSON.parse(result.stdout);
  assert.ok(inventory.labels.length>100);
  const p=model(true,true);
  for(const lang of ["en","nl","fr","de","it"]){
    p._hass.language=lang;
    const missing=inventory.labels.filter(label=>!p.nativeLabelTranslation(label));
    assert.deepEqual(missing,[],lang+" native labels");
    assert.deepEqual(inventory.options.filter(value=>!p.optionTranslation(value)),[],lang+" native options");
  }
  console.log("RESOL_LOCALIZATION_PASS "+inventory.labels.length+" labels / "+inventory.options.length+" options");
});


test("compressed Engineering metadata is lossless for details and full export",async()=>{
  const p=model(true,true);
  const metadata={unit:"°C",value_text:[{value:"1",label:"Auto"}],menu_refs:[{menu:"Heating"}]};
  const packed={reference_inventory:{Schema:{reference_index:86,metadata_ref:0}},configuration_discovery:{parameters:{Schema:{status:"read",raw_value:1,metadata_ref:0}}},metadata_pool:[[{unit:"°C"},{value_text:0,menu_refs:1}]],metadata_values:[metadata.value_text,metadata.menu_refs]};
  p.report=await p.decodeEngineeringReport({encoding:"gzip+base64",data:gzipSync(JSON.stringify(packed)).toString("base64")});
  p.query="86";p.filter="all";
  const row=p.inventoryEntries()[0][1];
  assert.ok(p.inventoryDetails(row).includes("Heating"));
  assert.equal(JSON.stringify(p.engineeringRow(row.reference).metadata),JSON.stringify(metadata));
  const exported=p.engineeringExport();
  assert.equal(JSON.stringify(exported.reference_inventory.Schema.metadata),JSON.stringify(metadata));
  assert.equal(JSON.stringify(exported.configuration_discovery.parameters.Schema.metadata),JSON.stringify(metadata));
  assert.equal(exported.metadata_pool,undefined);
  assert.equal(p.report.reference_inventory.Schema.metadata_ref,0);
});

test("outputs remain visible without granting relay control and pending is not failure",()=>{
  const p=model(false,false),asset=p.current().objects[0];
  const relay={entity_id:"select.relay",kind:"select",name:"R1",depth:"outputs",section:"outputs",role:"relay_mode",output_number:1,control:false};
  asset.capabilities.push(relay);
  p._hass.states[relay.entity_id]={state:"Auto",attributes:{options:["Auto","Off","On"]}};
  p.current().health={telemetry:true,refresh_incomplete:true,refresh_failed:false};
  assert.ok(p.tabs().includes("devices"));
  assert.equal(p.attentionItems().length,0);
  p.tab="devices";p.object=asset.id;
  assert.ok(p.devicesView().includes("R1"));
  assert.ok(p.devicesView().includes('class="relay-group"'));
  assert.ok(!p.devicesView().includes('data-input="select.relay"'));
  p._hass.states[relay.entity_id].state="Off";
  assert.ok(p.attentionItems().some(item=>item.reason==="override"));
  p.current().health.refresh_failed=true;
  assert.ok(p.attentionItems().some(item=>item.reason==="refresh_incomplete"));
});
test("relay presentation groups native mode and output and retains sensor freshness without alarm",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  const mode={entity_id:"select.relay",kind:"select",name:"Pump mode",renamed:true,depth:"controls",section:"outputs",role:"relay_mode",output_number:1,control:true};
  const speed={entity_id:"sensor.speed",kind:"sensor",name:"Pump",renamed:true,depth:"status",section:"outputs",role:"actual_speed",output_number:1};
  const other={...mode,entity_id:"select.relay2",name:"Relay 2",output_number:2};
  asset.capabilities.push(mode,speed,other);
  p._hass.states[mode.entity_id]={state:"Auto",attributes:{options:["Auto","Off","On"]}};
  p._hass.states[other.entity_id]={state:"Off",attributes:{options:["Auto","Off","On"]}};
  p._hass.states[speed.entity_id]={state:"100",attributes:{unit_of_measurement:"%",freshness:"stale_last_known",source:"http",observed_at:"2026-12-08T09:00:00Z","Measurement status":"packet_stale"}};
  p.tab="devices";p.object=asset.id;
  const markup=p.devicesView();
  assert.equal((markup.match(/class="relay-group"/g)||[]).length,2);
  assert.equal((markup.match(/data-inspect="select.relay"/g)||[]).length,1);
  assert.equal((markup.match(/data-inspect="sensor.speed"/g)||[]).length,1);
  assert.ok(markup.indexOf('data-inspect="select.relay"')<markup.indexOf('data-inspect="sensor.speed"'));
  assert.ok(markup.indexOf('data-inspect="sensor.speed"')<markup.indexOf('data-inspect="select.relay2"'));
  assert.ok(markup.includes("100 %"));
  assert.ok(!markup.includes(p.t("last_known")));
  assert.ok(p.detail(speed,false,undefined,true).includes(p.t("last_known")));
  p._hass.states[speed.entity_id].attributes["Measurement status"]="telemetry_unavailable";
  assert.equal(p.value(speed),p.t("unavailable"));
  p._hass.states[speed.entity_id].attributes["Measurement status"]="input_unconfirmed";
  assert.equal(p.status(speed),"input_unconfirmed");
  assert.notEqual(p.value(speed),"100 %");
  p._hass.states[speed.entity_id].attributes["Measurement status"]="packet_stale";
  assert.ok(!markup.includes("2026-12-08"));
  assert.ok(!markup.includes("data-observed"));
  assert.ok(!p.attentionItems().some(item=>item.rows.includes(speed)));
  assert.ok(markup.includes('data-action="select.relay2"'));
  p._hass.states[mode.entity_id].state="unavailable";
  assert.ok(!p.allowed(mode));assert.ok(p.devicesView().includes(p.t("unavailable")));
});
test("configuration review is scoped and delegates only reviewed change tokens",async()=>{
  const p=model(true,true),row=p.row("select.heating");
  row.change={original:"Auto",current:"Day",previous:"Night",status:"change_confirmed",restore:true,undo:true,token:"reviewed"};
  p.render=()=>{};p.load=async()=>{};
  let request;
  p._hass.callWS=async msg=>{request=msg;return {outcome:"observed"};};
  assert.ok(p.changesView().includes("Auto"));
  assert.ok(p.changesView().includes('data-change-action="restore"'));
  await p.changeSetting(row,"restore");
  assert.equal(request.change_token,"reviewed");
  assert.equal(request.change_action,"restore");
  assert.equal(request.value,null);
  p.current().settings=false;
  assert.equal(p.changesView(),"");
  request=null;await p.changeSetting(row,"accept");assert.equal(request,null);
});

test("selector progress counts attempts separately from successful reads",()=>{
  const p=model(true,true);p.tab="engineering";
  p.current().health={telemetry:true,parameter_access:true,catalogue:true,parameter_current:true,selector_coverage:{total:169,attempted:169,observed:156,unresolved:12,refused:1,layout_mismatch:0,pending:0}};
  const summary=p.summary();
  assert.ok(summary.includes('value="169"'));
  assert.ok(summary.includes(p.t("selectors_read")+": 156"));
  assert.ok(summary.includes(p.t("selectors_unresolved")+": 12"));
  assert.ok(summary.includes(p.t("selectors_refused")+": 1"));
  assert.ok(summary.includes(p.t("selectors_pending")+": 0"));
  p.current().health.selector_coverage.cached=16;
  p.current().health.selector_coverage.observed=140;
  assert.ok(p.summary().includes(p.t("selectors_cached")+": 16"));
  assert.ok(p.summary().includes(p.t("selectors_read")+": 140"));
  p.current().health.selector_coverage.pending=153;
  p.current().health.selector_coverage.attempted=16;
  p.current().health.selector_wait_reason="selectors_wait_controls";
  assert.ok(p.summary().includes(p.t("selectors_wait_controls")));
  p.current().health.selector_coverage.pending=0;
  p.current().health.selector_coverage.attempted=169;
  // Retained selectors still require live verification, even when every slot was attempted.
  assert.ok(p.summary().includes(p.t("selectors_wait_controls")));
  p.current().health.selector_coverage.cached=0;
  p.current().health.selector_coverage.observed=156;
  assert.ok(!p.summary().includes(p.t("selectors_wait_controls")));
});


test("capture failure and retry progress are independent from live selector coverage",()=>{
  const p=model(true,true);p.tab="engineering";
  p.current().health={telemetry:true,parameter_access:true,parameter_current:true,selector_coverage:{total:169,attempted:169,observed:156,unresolved:12,refused:1,pending:0},capture:{status:"recovering",scanned:128,total:512,error:"bus_acquisition",retry_count:3,retry_in_seconds:10,pause_requested:false}};
  let summary=p.configurationCapture();
  assert.ok(summary.includes(p.t("capture_recovering")));
  assert.ok(summary.includes(p.t("capture_pause")));
  assert.ok(summary.includes("128 / 512"));
  assert.ok(summary.includes("bus_acquisition"));
  assert.ok(summary.includes(p.t("capture_retry_delay")+": 10"));
  assert.ok(p.summary().includes(p.t("selectors_pending")+": 0"));
  assert.ok(!summary.includes(p.t("selectors_pending")));
  assert.ok(!p.summary().includes("bus_acquisition"));
  p.current().health.capture.pause_requested=true;
  assert.ok(p.configurationCapture().includes(p.t("capture_pause_requested")));
  p.current().health.capture={status:"incomplete",scanned:128,total:512,error:"parameter_error"};
  assert.ok(p.configurationCapture().includes(p.t("capture_incomplete")));
  assert.ok(p.configurationCapture().includes('data-action="button.discovery"'));
  assert.ok(p.configurationCapture().includes(p.t("capture_resume")));
  p.current().health.capture={status:"complete",scanned:512,total:512};
  assert.ok(p.configurationCapture().includes('data-action="button.discovery"'));
  assert.ok(p.configurationCapture().includes(p.t("capture_restart")));
  assert.ok(!p.objectDetail(p.current().objects[0]).includes('data-action="button.discovery"'));
  delete p.current().health.capture;
  assert.ok(p.configurationCapture().includes('data-action="button.discovery"'));
  assert.ok(p.configurationCapture().includes(p.t("capture_start")));
  p.row("button.discovery").control=false;
  assert.ok(!p.configurationCapture().includes('data-action="button.discovery"'));
  p.tab="overview";
  assert.ok(p.summary().includes(p.t("telemetry_ok")));
  assert.ok(!p.summary().includes("parameter_error"));
});


test("administrator configuration snapshot and native SET comparison use the read-only backup endpoint",async()=>{
  const panel=model(true,true);
  panel.tab="engineering";
  panel.render=()=>{};
  const calls=[],downloads=[],blobs=[];
  const old={URL:scope.URL,document:scope.document,setTimeout:scope.setTimeout,btoa:scope.btoa};
  scope.URL={createObjectURL:blob=>{blobs.push(blob);return "blob:test";},revokeObjectURL:()=>{}};
  scope.document={createElement:()=>({click(){downloads.push(this.download);}})};
  scope.setTimeout=callback=>callback();
  scope.btoa=btoa;
  panel._hass.callWS=async message=>{
    calls.push(message);
    return {format:"resol-configuration-backup-v1",observed_words:5,required_words:8214,comparison:{counts:{changed:1,not_observed:2}}};
  };
  try{
    await panel.backup();
    assert.equal(calls[0].type,"deltasol/dashboard/backup");
    assert.equal(calls[0].entry_id,"one");
    assert.equal(calls[0].native_set,undefined);
    assert.equal(downloads[0],"resol-configuration-snapshot.json");
    assert.equal(JSON.parse(await blobs[0].text()).required_words,8214);
    await panel.backup(new Blob([Uint8Array.of(0,1,255)]));
    assert.equal(calls[1].native_set,"AAH/");
    assert.equal(downloads[1],"resol-set-comparison.json");
    let resolveOld;
    panel._hass.callWS=()=>new Promise(resolve=>{resolveOld=resolve;});
    const oldBackup=panel.backup();
    panel._hass.callWS=async()=>{throw Error("projection lost");};
    await panel.load();
    assert.equal(panel.backupRequest,null);
    assert.ok(panel.configurationCapture().includes("data-backup-download disabled"));
    panel.applyProjection(panel.installations);
    resolveOld({observed_words:5,required_words:8214});
    await oldBackup;
    assert.equal(downloads.length,2);
    panel._hass.callWS=async message=>{
      calls.push(message);
      return {observed_words:5,required_words:8214};
    };
    await panel.backup();
    assert.equal(downloads.length,3);
    panel.installations[0].engineering=false;
    await panel.backup();
    assert.equal(calls.length,3);
  }finally{Object.assign(scope,old);}
});


test("protocol console requires Engineering and sends the selected bounded sequence",async()=>{
  const p=model(true,true);
  p.current().objects[0].capabilities.push({entity_id:"select.relay",kind:"select",role:"relay_mode",control:true});
  p.render=()=>{};
  const s=p.protocolState();
  assert.ok(p.protocolView().includes("VBus Protocol Test"));
  assert.ok(!p.protocolView().includes('id="protocol-relay"'));
  p.protocolMode(false);
  assert.ok(p.protocolView().includes("select.relay"));
  assert.ok(!p.protocolView().includes('id="protocol-address"'));
  s.checked=true;s.entity="select.relay";s.confirmed=true;s.script="ACQUIRE\nGET\nRELEASE";s.repeats=3;s.reuse=false;s.isolate=true;s.passive=true;
  const calls=[];
  p._hass.callWS=async request=>{
    calls.push(request);
    if(request.operation==="status")return {status:"complete",run_id:"run",step_count:1,result:{status:"complete"}};
    if(request.operation==="evidence")return {value:"Auto"};
    return {status:"running",run_id:"run"};
  };
  await p.protocolAction();
  assert.equal(calls.length,3);
  assert.equal(calls[0].type,"deltasol/dashboard/protocol_test");
  assert.equal(calls[0].script,s.script);
  assert.equal(calls[0].repeats,3);
  assert.equal(calls[0].reuse,false);
  assert.equal(calls[0].isolate_http,true);
  assert.equal(calls[0].passive,true);
  assert.equal(s.result.status,"complete");
  assert.equal(s.confirmed,false);
  assert.ok(p.protocolView().includes("Auto"));
  await p.protocolAction(true);
  assert.equal(calls[1].operation,"status");
  assert.equal(calls[2].operation,"evidence");
  assert.equal(calls[3].operation,"stop");
  p.current().engineering=false;
  assert.equal(p.protocolView(),"");
  await p.protocolAction();
  assert.equal(calls.length,6);
});


test("protocol clipboard copies and pastes exact text without starting wire operations",async()=>{
  const p=model(true,true);p.render=()=>{};
  const s=p.protocolState(),calls=[];
  p._hass.callWS=async()=>{throw new Error("unexpected wire action");};
  const cb={writeText:async value=>calls.push(value),readText:async()=>"ACQUIRE\nGET CHANGESET\nRELEASE"};
  await p.protocolClipboard("copy-script",cb);
  assert.equal(calls[0],s.script);
  s.confirmed=true;
  await p.protocolClipboard("paste",cb);
  assert.equal(s.script,"ACQUIRE\nGET CHANGESET\nRELEASE");
  assert.equal(s.confirmed,false);
  s.result={status:"complete",steps:[{cycle:1,kind:"grant",steps:[{command:"GET",value:"Auto"}]}]};
  await p.protocolClipboard("copy-output",cb);
  assert.deepEqual(JSON.parse(calls[1]),s.result);
  s.running=true;await p.protocolClipboard("clear",cb);assert.ok(s.script);
  s.running=false;await p.protocolClipboard("clear",cb);assert.equal(s.script,"");
  assert.ok(p.protocolView().includes('data-protocol-clipboard="paste"'));
});
test("protocol console preserves original frames and structured websocket errors",async()=>{
  const p=model(true,true);p.render=()=>{};
  const s=p.protocolState();
  s.checked=true;s.entity="select.relay";s.confirmed=true;
  const error={code:"unknown_error",message:"Observer failed",details:{phase:"handshake"}};
  p._hass.callWS=async()=>{throw error;};
  await p.protocolAction();
  assert.deepEqual(JSON.parse(p.protocolTrace(s.result)),{status:"admission_unknown",error});
  assert.equal(s.running,true);
  assert.equal(s.checked,false);
  const result={status:"complete",steps:[{active:{raw_chunks:[{direction:"rx",hex:"aaff00"}],frames:[{disposition:"unmatched"}]}}]};
  assert.deepEqual(JSON.parse(p.protocolTrace(result)),result);
});


test("raw protocol console starts without any relay, preserves raw address and timeout",async()=>{
  const p=model(true,true);p.render=()=>{};
  const s=p.protocolState(),calls=[];
  assert.equal(s.raw,true);assert.equal(s.entity,"");assert.equal(s.confirmed,false);
  assert.ok(p.protocolView().includes("data-protocol-run disabled"));
  s.checked=true;
  assert.ok(p.protocolView().includes("data-protocol-run >"));
  s.address="0x7112";s.timeout=2.3;s.script="ACQUIRE\nGET CHANGESET\nRELEASE";
  p._hass.callWS=async request=>{
    calls.push(request);
    return request.operation==="status"?{status:"complete",run_id:"run",step_count:0,result:{status:"complete"}}:{status:"running"};
  };
  await p.protocolAction();
  assert.equal(calls.length,2);assert.equal(calls[0].raw,true);
  assert.equal(calls[0].entity_id,"");assert.equal(calls[0].address,"0x7112");
  assert.equal(calls[0].timeout,2.3);assert.equal(calls[0].confirmed,false);
});


test("protocol console recovers backend evidence after admission disconnect without replay",async()=>{
  const p=model(true,true);p.render=()=>{};
  const s=p.protocolState(),calls=[];
  s.checked=true;
  p._hass.callWS=async request=>{
    calls.push(request);
    if(request.operation==="run")throw {code:3,message:"Connection lost"};
    if(request.operation==="status")return {status:"complete",run_id:"retained",step_count:1,has_passive_final:true,result:{status:"complete"}};
    return request.step===-1?{rx_sequence:26}:{steps:[{response:{value:2}}]};
  };
  await p.protocolAction();
  assert.equal(s.result.status,"admission_unknown");
  await p.protocolAction();
  assert.equal(calls.length,1);
  await p.protocolRefresh();
  assert.equal(s.running,false);
  assert.equal(s.checked,true);
  assert.equal(s.result.steps[0].steps[0].response.value,2);
  assert.equal(s.result.passive_final.rx_sequence,26);
  assert.equal(calls.filter(r=>r.operation==="run").length,1);
});


test("Diagnostics protocol modes keep independent drafts and relevant fields",()=>{
  const p=model(true,true);p.render=()=>{};
  const s=p.protocolState();
  assert.equal(s.reuse,false);
  assert.equal(s.repeats,1);
  assert.equal(s.script,"ACQUIRE\nGET CHANGESET\nRELEASE");
  assert.ok(p.protocolView().includes("Advanced test options"));
  assert.ok(p.protocolView().includes("Command reference"));
  assert.ok(p.protocolView().includes('id="protocol-address"'));
  assert.ok(!p.protocolView().includes('id="protocol-relay"'));
  s.script="ACQUIRE\nGET 2173\nRELEASE";s.confirmed=true;
  p.protocolMode(false);
  assert.equal(s.confirmed,false);
  assert.equal(s.script,"ACQUIRE\nGET\nRELEASE");
  assert.ok(p.protocolView().includes('id="protocol-relay"'));
  assert.ok(!p.protocolView().includes('id="protocol-address"'));
  assert.ok(!p.protocolView().includes('id="protocol-timeout"'));
  s.script="ACQUIRE\nREADBACK\nRELEASE";
  p.protocolMode(true);
  assert.equal(s.script,"ACQUIRE\nGET 2173\nRELEASE");
  p.protocolMode(false);
  assert.equal(s.script,"ACQUIRE\nREADBACK\nRELEASE");
  s.running=true;p.protocolMode(true);assert.equal(s.raw,false);
});

test("Diagnostics opens the retained protocol status instead of Engineering",()=>{
  const p=model(true,true);p.render=()=>{};
  p.current().objects[0].capabilities.push({entity_id:"sensor.bus",depth:"diagnostics",section:"diagnostics",kind:"sensor",role:"vbus_communication"});
  const calls=[];
  p.engineering=()=>calls.push("engineering");
  p.protocolRefresh=poll=>calls.push(["status",poll]);
  p.selectTab("diagnostics");
  assert.deepEqual(calls,[["status",true]]);
  p.selectTab("engineering");
  assert.deepEqual(calls,[["status",true]]);
  assert.ok(p.engineeringView().includes("data-report-refresh"));
});

test("network cards expose native identity and owner, hide only confirmed inactive",()=>{
  const p=model(true,true),controller=p.current().objects[0];
  Object.assign(controller,{native_serial:"verified-device-serial"});
  p.current().objects.push({id:"module",name:"EM1",native_name:"Extension module 1",category:"physical",network_status:"unavailable",capabilities:[]});
  p.current().objects.push({id:"on",name:"Fireplace",object_kind:"solid_fuel",object_number:1,category:"logical",physical_owner:"device",network_status:"active",capabilities:[],relations:[{source_object:"module",resolution:"linked"}]});
  p.current().objects.push({id:"off",name:"Inactive",category:"logical",physical_owner:"device",network_status:"inactive",capabilities:[]});
  p.current().objects.push({id:"unknown",name:"Unknown",category:"logical",network_status:"unresolved",capabilities:[]});
  const html=p.overviewView();
  assert.ok(html.includes("verified-device-serial")&&html.includes("Hoxter")&&html.includes("DeltaSol BX Plus"));
  assert.ok(html.includes('data-network-object="on"')&&html.includes('data-network-object="module"'));
  assert.ok(!html.includes('data-network-object="off"')&&html.includes('data-network-object="unknown"'));
  assert.ok(html.includes('data-status="unavailable"')&&html.includes('data-status="unresolved"'));
  p.showInactive=true;p.showUnresolved=false;
  assert.ok(p.overviewView().includes('data-network-object="off"')&&!p.overviewView().includes('data-network-object="unknown"'));
  assert.deepEqual([...p.relatedObjects("on")].sort(),["device","module","on"]);
  const relation=p.current().objects.find(asset=>asset.id==="on").relations[0];
  relation.function_applicable=false;
  assert.deepEqual([...p.relatedObjects("on")].sort(),["device","on"]);
  assert.ok(!p.relatedObjects("module").has("on"));
  delete relation.function_applicable;
  relation.function_technical_only=true;
  assert.deepEqual([...p.relatedObjects("on")].sort(),["device","on"]);
  delete relation.function_technical_only;
  assert.equal(p.ownerAccent(controller),p.ownerAccent(p.current().objects[2]));
  controller.name="Renamed controller";
  assert.ok(p.identity(p.current().objects[2]).includes("Renamed controller"));
});
test("native device rename is scoped and only updates through HA registry",async()=>{
  const p=model(true,true);p.render=()=>{};p.load=async()=>{};
  const requests=[];p._hass.callWS=async request=>requests.push(request);
  await p.renameDevice("device","Fireplace");
  assert.equal(requests.length,1);assert.equal(requests[0].type,"config/device_registry/update");assert.equal(requests[0].device_id,"device");assert.equal(requests[0].name_by_user,"Fireplace");
  assert.equal(p.current().objects[0].name,"Hoxter");
  p.current().settings=false;await p.renameDevice("device","Denied");await p.renameDevice("foreign","Denied");
  assert.equal(requests.length,1);
});

 test("one selected visible logical object reserves only its exact linked physical output editor",()=>{
  const p=model(true,true),physical=p.current().objects[0];
  physical.category="physical";physical.capabilities=[
    {entity_id:"select.shared",name:"Shared",section:"outputs",depth:"controls",kind:"select",role:"relay_mode",output_number:1,control:true},
    {entity_id:"select.sibling",name:"Sibling",section:"outputs",depth:"controls",kind:"select",role:"relay_mode",output_number:2,control:true}];
  for(const row of physical.capabilities)p._hass.states[row.entity_id]={state:"Auto",attributes:{options:["Auto","Off"]}};
  const logical={id:"linked",name:"Linked",category:"logical",capabilities:[],relations:[{kind:"relay_assignment",source_object:physical.id,source_output_number:1,number:1,resolution:"linked"}]};
  p.current().objects.push(logical);p.tab="devices";p.object=logical.id;
  assert.ok(p.objectDetail(logical).includes('data-input="select.shared"'));
  const physicalDetail=p.objectDetail(physical,logical);
  assert.ok(physicalDetail.includes('data-inspect="select.shared"'));
  assert.ok(!physicalDetail.includes('data-input="select.shared"'));
  assert.ok(physicalDetail.includes('data-input="select.sibling"'));
  assert.ok(p.objectDetail(physical,null).includes('data-input="select.shared"'));
  logical.relations[0].resolution="last_known";
  assert.ok(p.objectDetail(physical,logical).includes('data-input="select.shared"'));
  assert.ok(!p.objectDetail(logical).includes('data-input="select.shared"'));
  logical.relations[0].resolution="linked";
  for(const flag of ["function_technical_only","function_applicable"]){
    logical.relations[0][flag]=flag==="function_technical_only";
    assert.ok(p.objectDetail(physical,logical).includes('data-input="select.shared"'));
    assert.ok(!p.objectDetail(logical).includes('data-input="select.shared"'));
    delete logical.relations[0][flag];
  }
  logical.relations[0].function_group="function_reference_logic";
  assert.ok(p.objectDetail(physical,logical).includes('data-input="select.shared"'));
  assert.ok(!p.objectDetail(logical).includes('data-input="select.shared"'));
});

 test("weekly program references stay controller-local and expose one editor across expanded objects",()=>{
  const p=model(true,true),logical=p.current().objects[0],row=p.row("text.week");
  row.program=3;row.day="Mo";logical.category="logical";logical.physical_owner="controller-a";
  logical.capabilities=logical.capabilities.filter(item=>item!==row);logical.capabilities[0].linked_program=3;
  logical.relations=[{kind:"weekly_reference",number:3,resolution:"linked",source_object:"weekly-a"}];
  const own={id:"weekly-a",category:"logical",physical_owner:"controller-a",object_kind:"weekly_program",capabilities:[row]};
  const otherRow={...row,entity_id:"text.other_week"};
  p._hass.states[otherRow.entity_id]={state:"11:00-12:00",attributes:{}};
  const other={id:"weekly-b",category:"logical",physical_owner:"controller-b",object_kind:"weekly_program",capabilities:[otherRow]};
  p.current().objects.push(own,other);p.tab="devices";p.object=logical.id;
  assert.deepEqual(Array.from(p.weekPrograms(logical.id),program=>program.owner),[own.id]);
  assert.ok(p.objectDetail(logical).includes('data-edit="text.week"'));
  assert.ok(!p.objectDetail(logical).includes('data-edit="text.other_week"'));
  assert.ok(!p.objectDetail(own,logical).includes('data-edit="text.week"'));
  assert.ok(p.objectDetail(own,logical).includes("08:00-10:00"));
  assert.ok(p.objectDetail(other,logical).includes('data-edit="text.other_week"'));
  assert.ok(p.objectDetail(own,null).includes('data-edit="text.week"'));
  logical.physical_owner=null;
  assert.equal(p.weekPrograms(logical.id).length,0);
  logical.physical_owner="controller-a";
  other.physical_owner="controller-a";
  assert.equal(p.weekPrograms(logical.id).length,0);
  assert.ok(p.objectDetail(own,logical).includes('data-edit="text.week"'));
});


test("retained native identity is recognizable without claiming current allocation",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  p._hass.language="en";
  asset.name="RESOL Arrangement function 6";
  asset.renamed=false;
  asset.native_function={type:null,number:null,slot:6,status:"unknown",activity_mode:null,retained_identity:{type:"Funktionsblock",number:3}};
  assert.equal(p.objectTitle(asset),"Function block 3 · "+p.t("last_known"));
  assert.equal(asset.native_function.status,"unknown");
  asset.renamed=true;asset.name="User named function";
  assert.equal(p.objectTitle(asset),"User named function");
  assert.ok(p.identity(asset).includes("Function block 3"));
  asset.renamed=false;delete asset.native_function.retained_identity;
  assert.ok(p.objectTitle(asset).includes(p.t("not_confirmed")));
  assert.ok(!p.objectTitle(asset).includes("Arrangement function 6"));
  asset.native_function={type:"Funktionsblock",number:3,slot:6,status:"configured",activity_mode:"switch_controlled"};
  assert.equal(p.objectTitle(asset),"Function block 3");
});

test("native function type uses native instance number rather than allocation slot",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  asset.native_function={type:"Funktionsblock",slot:7,number:4,status:"configured",activity_mode:"enabled"};
  asset.name="User named function";asset.renamed=true;
  const expected={en:"Function block 4",nl:"Functieblok 4",fr:"Bloc de fonctions 4",de:"Funktionsblock 4",it:"Blocco funzione 4"};
  for(const [language,label] of Object.entries(expected)){
    p._hass.language=language;
    assert.equal(p.nativeTitle(asset),label);
    assert.equal(p.objectTitle(asset),"User named function");
  }
  p._hass.language="en";
  asset.renamed=false;asset.name="Controller function 7";
  assert.equal(p.objectTitle(asset),"Function block 4");
  asset.native_function.number=3;
  assert.equal(p.objectTitle(asset),"Function block 3");
  assert.equal(asset.id,"device");
  asset.native_function.number=null;
  assert.equal(p.nativeTitle(asset),"Function block slot 7");
  assert.equal(p.objectTitle(asset),"Function block slot 7");
  asset.native_function={type:"Frei",slot:8,number:null,status:"unused"};
  asset.network_status="inactive";
  p.showInactive=false;
  assert.equal(p.nativeTitle(asset),"Free slot 8");
  assert.equal(p.visibleObject(asset),false);
  p.showInactive=true;
  assert.equal(p.visibleObject(asset),false);
  asset.native_function={type:"Funktionsblock",slot:8,number:4,status:"configured",activity_mode:"disabled"};
  assert.equal(p.visibleObject(asset),true);
  p.showInactive=false;
  assert.equal(p.visibleObject(asset),false);
});


test("native sensor and analog links show only exact readable source values",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  const source={id:"em",name:"EM1",capabilities:[
    {entity_id:"sensor.input",name:"Native input",kind:"sensor",depth:"status",section:"overview"},
    {entity_id:"sensor.other",name:"Unrelated input",kind:"sensor",depth:"status",section:"overview"}
  ]};
  p.current().objects.push(source);
  p._hass.states["sensor.input"]={state:"47.2",attributes:{unit_of_measurement:"°C"}};
  p._hass.states["sensor.other"]={state:"99",attributes:{unit_of_measurement:"°C"}};
  asset.relations=[{kind:"sensor_reference",number:22,source_slot:"M1/S1",source_port:"input/S1",source_object:source.id,source_entity:"sensor.input",resolution:"linked"}];
  const html=p.relationView(asset);
  assert.ok(html.includes("M1/S1"));
  assert.ok(html.includes("47,2 °C"));
  assert.ok(html.includes('data-source-object="em"'));
  assert.ok(!html.includes("Unrelated input"));
  assert.ok(!html.includes('data-input="sensor.input"'));
  assert.ok(!p.relationView(asset,asset.relations,false,false).includes("47,2"));
  p._hass.language="en";
  assert.ok(p.relationView(asset).includes("47.2 °C"));
  asset.relations[0].resolution="last_known";
  assert.ok(!p.relationView(asset).includes("47.2"));
});


test("native delta patches only observed rows and rechecks authorization changes",()=>{
  const p=model(true,true);p.tab="devices";p.renderedView=JSON.stringify(["one","devices",""]);p.loaded=true;
  const asset=p.current().objects[0],old=asset.capabilities[0];
  Object.assign(old,{last_observed_value:42,last_observed_at:"old",availability:"available"});
  let labels=0,renders=0;
  p.updateObservationLabels=()=>labels++;p.render=()=>renders++;p.scheduleRender=()=>renders++;
  const patch={patch:[{id:"one",fields:{},objects:[],rows:[{id:asset.id,capabilities:[{...old,last_observed_value:43,last_observed_at:"new"}]}]}]};
  assert.equal(p.applyProjectionPatch(patch),true);
  assert.equal(p.row("sensor.temperature").last_observed_value,43);
  assert.equal(labels,1);assert.equal(renders,0);
  assert.equal(asset.capabilities[0].last_observed_value,42);
  p.editor={id:"select.heating"};
  const current=p.current().objects[0];
  assert.equal(p.applyProjectionPatch({patch:[{id:"one",fields:{},objects:[{...current,capabilities:current.capabilities.filter(row=>row.entity_id!=="select.heating")}],rows:[]}]}),true);
  assert.equal(p.editor,null);assert.ok(renders>0);
  assert.equal(p.applyProjectionPatch({patch:[{id:"missing",fields:{},objects:[],rows:[]}]}),false);
  const duplicate=model(true,true);const target=duplicate.current().objects[0];
  target.capabilities.push({...target.capabilities[0]});
  assert.equal(duplicate.applyProjectionPatch({patch:[{id:"one",fields:{},objects:[],rows:[{id:target.id,capabilities:[target.capabilities[0]]}]}]}),false);

});
test("ordinary measurement updates avoid page rebuild on every mounted tab",()=>{
  for(const tab of ["overview","devices","settings","engineering","diagnostics"]){
    const p=model(true,true);p.tab=tab;p.loaded=true;p.renderedView=p.renderViewKey();
    const asset=p.current().objects[0],row=asset.capabilities[0];
    Object.assign(row,{role:"temperature",last_observed_value:42,last_observed_at:"old",availability:"available"});
    let labels=0,renders=0;
    p.updateObservationLabels=()=>labels++;p.render=()=>renders++;p.scheduleRender=()=>renders++;
    const before=p.state(row);
    p._hass.states[row.entity_id]={state:"43",attributes:{...before.attributes}};
    assert.ok(p.numericObservationOnly(row,before),tab);
    const patch={patch:[{id:"one",fields:{},objects:[],rows:[{id:asset.id,capabilities:[{...row,last_observed_value:43,last_observed_at:"new"}]}]}]};
    assert.equal(p.applyProjectionPatch(patch),true,tab);
    assert.equal(labels,1,tab);assert.equal(renders,0,tab);
    assert.equal(p.row(row.entity_id).last_observed_value,43,tab);
    if(tab!=="devices"){
      assert.ok(!p.numericObservationOnly({...row,parameter:"Native"},before));
      assert.ok(!p.numericObservationOnly({...row,role:"http_communication"},before));
    }
    const current=p.row(row.entity_id);
    assert.ok(!p.projectionObservationOnly(current,{...current,control:true,last_observed_value:44}));
    p._hass.states[row.entity_id]={state:"unavailable",attributes:before.attributes};
    assert.ok(!p.numericObservationOnly(row,before));
  }
});
test("selected device detail is first and technical evidence is built only when opened",()=>{
  const p=model(true,true);p.tab="devices";
  const first=p.current().objects[0],second={...first,id:"second",name:"Second",category:"logical",capabilities:[]};
  p.current().objects.push(second);p.object=second.id;
  const compact=p.devicesView();
  assert.ok(compact.indexOf('data-device-card="second"')<compact.indexOf('data-device-card="device"'));
  assert.equal(compact.split('data-device-card="second"').length-1,1);
  assert.ok(compact.includes('data-object-technical="second"'));
  assert.ok(!compact.includes("data-technical-content"));
  p.shadowRoot={querySelectorAll:selector=>selector==="[data-object-technical]"?[{open:true,dataset:{objectTechnical:"second"}}]:[]};
  assert.ok(p.devicesView().includes("data-technical-content"));
});

test("native subscription is the initial projection owner; a failed explicit list retains scope without controls",async()=>{
  const p=model(true,true);p.render=()=>{};p.isConnected=true;
  let received,subscriptions=0,lists=0;
  p._hass.connection={subscribeMessage(callback){received=callback;subscriptions++;return Promise.resolve(()=>{});}};
  p._hass.callWS=async()=>{lists++;throw Error("transport lost");};
  p.connectProjection();p.connectProjection();
  assert.equal(subscriptions,1);assert.equal(lists,0);
  received(p.installations);
  assert.equal(p.loaded,true);
  await p.load();
  assert.equal(lists,1);assert.equal(p.context,"one");assert.equal(p.current().objects.length,1);
  assert.equal(p.projectionUnavailable,true);
  assert.equal(p.allowed(p.row("select.heating")),false);
  p.connectProjection();
  assert.equal(lists,1);
  received(p.installations);
  assert.equal(p.projectionUnavailable,false);
  assert.equal(p.allowed(p.row("select.heating")),true);
  p._hass.callWS=async()=>{throw {code:"not_allowed"};};
  await p.load();
  assert.equal(p.installations.length,0);
  assert.equal(p.projectionUnavailable,true);
});


test("installation settings show configured preferences, not device controls",()=>{
  const p=model(true,true);p._hass.language="en";
  p.current().name="KM2 installation";
  p.current().installation_configuration={gateway_type:"KM2",gateway_host:"gateway.local",gateway_port:80,http_credentials:true,vbus_credentials:false,dashboard_option:true,engineering_option:false,http_minimum:0,vbus_maximum:20,performance_option:true};
  const html=p.settingsView();
  assert.ok(html.includes("KM2 installation"));
  assert.ok(html.includes("gateway.local"));
  assert.ok(html.includes("HTTP credentials configured"));
  assert.ok(html.includes("Application preferences"));
  assert.ok(html.includes("Automatic"));
  assert.ok(html.includes("20 %"));
  assert.ok(html.includes("/config/integrations/integration/deltasol"));
  assert.ok(!html.includes("data-input"));
  assert.ok(!html.includes("Keep connection open"));
  const asset=p.current().objects[0];
  const http={entity_id:"sensor.http",role:"http_communication",kind:"sensor",depth:"diagnostics"};
  const vbus={entity_id:"sensor.vbus",role:"vbus_communication",kind:"sensor",depth:"diagnostics"};
  asset.capabilities.push(http,vbus);
  p._hass.states[http.entity_id]={state:"available",attributes:{effective_poll_interval_seconds:7,effective_packet_age_seconds:19}};
  p._hass.states[vbus.entity_id]={state:"available",attributes:{effective_timing:{operational_target_seconds:11,communication_load:{target_percent:15}}}};
  const observed=p.settingsView();
  for(const value of ["7 s","19 s","11 s","15 %"])assert.ok(observed.includes(value));
  p._hass.states[http.entity_id].state="unavailable";
  assert.ok(!p.settingsView().includes("19 s"));
  assert.ok(p.settingsView().includes(p.t("not_confirmed")));
});
test("native discovery hardware inventory is owned by Engineering and rendered on demand",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  const row={entity_id:"sensor.discovery",name:"Native discovery",kind:"sensor",depth:"engineering",section:"overview",role:"configuration_discovery_status"};
  asset.capabilities.push(row);
  p._hass.states[row.entity_id]={state:"complete",attributes:{hardware_discovery:{native_function_inventory:{functions:{Anlage_Wf1:{type:"Funktionsblock",number:3,status:"configured",activity_mode:"enabled"}}}}}};
  p.tab="devices";p.object=asset.id;
  assert.ok(!p.objectDetail(asset).includes("Anlage_Wf1"));
  p.tab="engineering";
  assert.ok(!p.engineeringDiscovery(false).includes("Anlage_Wf1"));
  assert.ok(!p.engineeringDiscovery(true).includes("Anlage_Wf1"));
  assert.ok(p.functionalInventory(true).includes("Anlage_Wf1"));
  p._hass.states[row.entity_id].attributes.hardware_discovery.native_function_inventory.evidence_summary={
    configured_slots:1,activity_confirmed:1,fully_understood:null,
    reference_evidence:{admitted_reference:1,unresolved:2},
    by_slot:{Anlage_Wf1:{references:{admitted_reference:1,unresolved:2},mapping_evidence:{native_reference_only:1},read_only_applicability:{applicable:3,not_confirmed:2},applicable_read_only_quality:{read:2,read_refused:1},fully_understood:false,completion_evidence:{identity_confirmed:true,activity:"confirmed",scope_confirmed:true,expected_property_count:5,expected_reference_count:3,unresolved_properties:{Exact_Property:"read_refused"},unresolved_references:{"Exact<Reference>":"ambiguous"}}}}
  };
  const hardware=p._hass.states[row.entity_id].attributes.hardware_discovery;
  hardware.groups={M1:{address:"0x6651",source_status:"source_observed",registry_coverage:{modules:{expected:2,attempted:1,read:1,unresolved:0,pending:1},inputs:{expected:null,attempted:1,read:1,unresolved:0,pending:null,definitions_verified:2,read_candidates_verified:1}}}};
  const hardwareView=p.hardwareDiscoveryDetails(row,hardware);
  assert.ok(hardwareView.includes("M1 / 0x6651"));
  assert.ok(hardwareView.includes(p.t("Hardware inventory coverage")));
  assert.ok(hardwareView.includes(p.t("Verified read candidates")));
  assert.ok(hardwareView.includes(p.t("not_confirmed")));
  const metrics=p.functionalInventory(true);
  assert.ok(metrics.includes(p.t("configured_slots")));
  assert.ok(metrics.includes(p.t("reference_unresolved")+": 2"));
  assert.ok(metrics.includes(p.t("fully_understood")));
  assert.ok(metrics.includes(p.t("rpt_applicability_applicable")+": 3"));
  assert.ok(metrics.includes(p.t("read_refused")+": 1"));
  assert.ok(metrics.includes(p.t("native_reference_only")+": 1"));
  assert.ok(metrics.includes("Exact_Property"));
  assert.ok(metrics.includes("Exact&lt;Reference&gt;"));
  assert.ok(!metrics.includes("Exact<Reference>"));
  assert.ok(!p.functionalInventory(true).includes("data-input"));
  asset.native_slot="Anlage_Wf1";asset.name="Foreign slot";asset.physical_owner="foreign";
  assert.ok(!p.functionalInventory(true).includes("Foreign slot"));
  asset.native_function={type:"Funktionsblock"};asset.physical_owner="controller";asset.renamed=true;
  assert.ok(p.functionalInventory(true).includes("Foreign slot"));
  assert.ok(!p.engineeringDiscovery(true).includes("data-input"));
});


test("approved Engineering page separates function and assignment evidence from native operations",()=>{
  const p=model(true,true);p._hass.language="en";p.tab="engineering";
  const asset=p.current().objects[0];
  asset.relations=[{kind:"sensor_reference",parameter:"Wmz1_Sensor1_Nr",number:4,resolution:"native_reference_only"}];
  p.report={configuration_discovery:{parameters:{Mode:{status:"read"}}}};
  const html=p.engineeringPage();
  for(const heading of ["Hardware inventory","Functional inventory","Input &amp; output mapping","Native parameter catalogue","Configuration capture &amp; comparison"])assert.ok(html.includes(heading),heading);
  assert.ok(!html.includes("Wmz1_Sensor1_Nr"));
  assert.ok(p.mappingInventory(true).includes("Wmz1_Sensor1_Nr"));
  asset.relations.push({kind:"relay_assignment",parameter:"Relay",number:15,source_object:asset.id,source_output_number:1,resolution:"linked"});
  const mapping=p.mappingInventory(true);assert.ok(mapping.includes("Verified link"));assert.ok(mapping.includes("R1"));
  assert.ok(!html.includes("data-device-card"));
  assert.ok(!html.includes("data-input"));
  assert.ok(!html.includes("data-export"));
  assert.ok(p.diagnosticsView().includes('data-disclosure="advanced-protocol"'));
});


test("Diagnostics retains failure and recovery evidence once, apart from transport metrics",()=>{
  const p=model(true,true);p._hass.language="en";p.tab="diagnostics";
  p.current().objects[0].capabilities.push({entity_id:"sensor.bus",kind:"sensor",depth:"diagnostics",role:"vbus_communication"});
  p._hass.states["sensor.bus"]={state:"connected",attributes:{last_failure:{error:"independent failure evidence",phase:"receive"},post_write_recovery:{status:"renewed"}}};
  const html=p.diagnosticsView();assert.ok(html.includes("Errors &amp; recovery"));
  assert.equal(html.split("independent failure evidence").length,2);
  assert.ok(html.includes("Post-write recovery"));
});


test("stored native references are evidence without source navigation or editors",()=>{
  const p=model(true,true);p._hass.language="en";p.tab="engineering";
  const asset=p.current().objects[0];
  asset.relations=[{kind:"actor_reference",parameter:"Anlage_Wf1_Aktor1_Nr",number:3,resolution:"stored_reference"},{kind:"weekly_reference",parameter:"Anlage_Wf1_SchaltuhrNr",number:0,resolution:"unassigned"}];
  const html=p.relationView(asset,asset.relations,false,false);
  assert.ok(html.includes("Stored reference; applicability not confirmed"));
  assert.ok(html.includes("Native actor ID"));
  assert.ok(html.includes("Unassigned"));
  assert.ok(!html.includes("data-source-object"));
  assert.ok(!html.includes("data-input"));
});


test("device view groups physical, logical and technical sources independently of registry order",()=>{
  const p=model(true,true);
  const original=p.current().objects[0];
  const logical={id:"function",category:"logical",physical_owner:"device",network_status:"active",capabilities:[]};
  const source={id:"source",category:"source",network_status:"active",capabilities:[]};
  p.current().objects=[logical,source,original];
  const html=p.devicesView();
  assert.ok(html.indexOf('data-object-group="physical"')<html.indexOf('data-object-group="logical"'));
  assert.ok(html.indexOf('data-object-group="logical"')<html.indexOf('data-object-group="source"'));
  assert.ok(!p.overviewView().includes('data-network-object="source"'));
  p.objectCategory="physical";
  assert.ok(!p.devicesView().includes('data-device-card="function"'));
  assert.ok(!p.devicesView().includes('data-device-card="source"'));
});


test("each verified function input role shows its shared native measurement, without an extra editor",()=>{
  const p=model(true,true);p._hass.language="en";p.tab="devices";
  const fn={id:"wf6",name:"Function block 3",category:"logical",physical_owner:"device",network_status:"active",capabilities:[],relations:[]};
  const source={id:"em1",name:"EM1",category:"physical",capabilities:[{entity_id:"sensor.shared_input",name:"EM1 S1",kind:"sensor",depth:"status",section:"overview"}]};
  p.current().objects.push(fn,source);p.object=fn.id;
  p._hass.states["sensor.shared_input"]={state:"51.8",attributes:{unit_of_measurement:"°C"}};
  const input={kind:"sensor_reference",number:22,source_object:source.id,source_entity:"sensor.shared_input",resolution:"linked"};
  fn.relations=[{...input,parameter:"Anlage_Wf6_Sensor1_Nr"},{...input,parameter:"Anlage_Wf6_Sensor4_Nr"}];
  const html=p.objectDetail(fn);
  assert.equal(html.split("51.8 °C").length-1,2);
  assert.ok(!html.includes(p.t("unconfirmed")));
  assert.ok(!html.includes('data-input="sensor.shared_input"'));
  fn.relations[1].resolution="last_known";
  assert.equal(p.objectDetail(fn).split("51.8 °C").length-1,1);
  fn.relations[0].resolution="ambiguous";
  assert.ok(p.objectDetail(fn).includes(p.t("unconfirmed")));
  assert.ok(!p.objectDetail(fn).includes("51.8 °C"));
});

test("free native slots stay out of both operational views even when inactive objects are shown",()=>{
  const p=model(true,true);p._hass.language="en";
  const free={id:"free",name:"Free slot",category:"logical",network_status:"inactive",native_function:{type:"Frei",slot:8,status:"unused"},capabilities:[]};
  const disabled={id:"disabled",name:"Disabled function",category:"logical",network_status:"inactive",native_function:{type:"Funktionsblock",slot:7,number:4,status:"configured",activity_mode:"disabled"},capabilities:[]};
  p.current().objects.push(free,disabled);p.showInactive=true;
  assert.ok(!p.overviewView().includes('data-network-object="free"'));
  assert.ok(p.overviewView().includes('data-network-object="disabled"'));
  p.tab="devices";
  assert.ok(!p.devicesView().includes('data-device-card="free"'));
  assert.ok(p.devicesView().includes('data-device-card="disabled"'));
  p.showInactive=false;
  assert.ok(!p.devicesView().includes('data-device-card="disabled"'));
});


test("registry cleanup previews and applies only selected same-entry reviewed visibility",async()=>{
  const p=model(true,true);p.tab="engineering";p._hass.language="en";p.render=()=>{};
  const calls=[];
  const rows=[{entity_id:"sensor.command",unique_id:"command",name:"Command",action:"hide",reason:"transport_only"},{entity_id:"sensor.protected",unique_id:"protected",name:"Protected",action:null,reason:"protected"}];
  p._hass.callWS=async request=>{calls.push(request);return {candidates:rows};};
  await p.reviewRegistryCleanup("hide");assert.equal(calls.length,0);
  await p.reviewRegistryCleanup("preview");assert.equal(calls.length,1);
  assert.ok(p.registryCleanupView().includes("sensor.command"));
  assert.ok(p.registryCleanupView().includes("sensor.protected"));
  assert.equal(p.registryCleanup.selected.size,0);
  assert.ok(p.registryCleanupView().includes('data-cleanup-select="all"'));
  p.selectRegistryCleanup(true);
  assert.deepEqual([...p.registryCleanup.selected],["sensor.command"]);
  assert.ok(p.registryCleanupView().includes('data-cleanup-select="all" disabled'));
  assert.equal(calls.length,1);
  p.selectRegistryCleanup(false);
  assert.equal(p.registryCleanup.selected.size,0);
  p.selectRegistryCleanup(true);
  p.current().engineering=false;
  p.selectRegistryCleanup(false);
  assert.deepEqual([...p.registryCleanup.selected],["sensor.command"]);
  p.current().engineering=true;
  p.registryCleanup.selected.add("sensor.protected");
  await p.reviewRegistryCleanup("hide");assert.equal(calls.length,2);
  assert.equal(JSON.stringify(calls[1].selection),JSON.stringify({"sensor.command":"command"}));
  assert.equal(p.registryCleanup.selected.size,0);
  p.current().engineering=false;
  await p.reviewRegistryCleanup("preview");assert.equal(calls.length,2);
  assert.equal(p.registryCleanupView(),"");
});


test("registry cleanup discards reviewed selections and late responses after reconnect",async()=>{
  const p=model(true,true);p.tab="engineering";p.render=()=>{};p.isConnected=true;
  p._hass.connection={};
  p.connectProjection=()=>{};p.loadNativeLabels=()=>{};p.loadBrand=()=>{};
  let resolveOld;
  p._hass.callWS=()=>new Promise(resolve=>{resolveOld=resolve;});
  const old=p.reviewRegistryCleanup("preview");
  p.hass={...p._hass,connected:false};
  assert.equal(p.registryCleanup,null);
  assert.ok(p.registryCleanupView().includes('data-registry-cleanup="preview" disabled'));
  p.hass={...p._hass,connected:true,connection:{}};
  p.applyProjection(p.installations);
  const calls=[];
  const row={entity_id:"sensor.current",unique_id:"current",name:"Current",action:"hide",reason:"transport_only"};
  p._hass.callWS=async request=>{calls.push(request);return {candidates:[row]};};
  await p.reviewRegistryCleanup("hide");assert.equal(calls.length,0);
  await p.reviewRegistryCleanup("preview");
  resolveOld({candidates:[{entity_id:"sensor.old"}]});await old;
  assert.equal(p.registryCleanup.rows[0].entity_id,"sensor.current");
  p.registryCleanup.selected.add(row.entity_id);
  p.selectTab("overview");
  assert.equal(p.registryCleanup,null);
  p.selectTab("engineering");
  await p.reviewRegistryCleanup("hide");assert.equal(calls.length,1);
});

test("native function groups co-locate each sensor role and its settings without duplicating controls",()=>{
  const p=model(true,true);p._hass.language="en";p.tab="devices";
  const asset={id:"wf6",name:"Function block 3",category:"logical",physical_owner:"device",network_status:"active",capabilities:[],relations:[]};
  const setting={entity_id:"number.thermostat",name:"Switch-on threshold",kind:"number",depth:"settings",section:"overview",control:true,function_group:"function_thermostat_a"};
  asset.capabilities.push(setting);p._hass.states[setting.entity_id]={state:"55",attributes:{unit_of_measurement:"°C",min:0,max:100,step:1}};
  const source={id:"em1",name:"EM1",category:"physical",capabilities:[{entity_id:"sensor.shared_input",name:"EM1 S1",kind:"sensor",depth:"status",section:"overview"}]};
  p.current().objects.push(asset,source);p.object=asset.id;
  p._hass.states["sensor.shared_input"]={state:"51.8",attributes:{unit_of_measurement:"°C"}};
  const input={kind:"sensor_reference",number:22,source_object:source.id,source_entity:"sensor.shared_input",resolution:"linked"};
  asset.relations=[{...input,function_group:"function_thermostat_a",function_role:"function_thermostat_sensor"},{...input,function_group:"function_differential",function_role:"function_differential_sink"},{kind:"actor_reference",number:null,resolution:"unresolved",function_role:"function_assigned_output",function_applicable:true}];
  const html=p.objectDetail(asset);
  assert.equal(html.split("<h4>Thermostat a</h4>").length-1,1);
  const thermostat=html.split("<h4>Thermostat a</h4>")[1].split("</section>")[0];
  assert.ok(thermostat.includes("51.8 °C"));
  assert.ok(thermostat.includes('data-input="number.thermostat"'));
  assert.ok(html.includes("Assigned output"));
  assert.ok(html.includes("<h4>Differential temperature</h4>"));
  assert.equal(html.split("51.8 °C").length-1,2);
  assert.ok(html.includes("Thermostat sensor · EM1 S1"));
  assert.ok(html.includes("Differential sink · EM1 S1"));
  assert.equal(html.split('data-input="number.thermostat"').length-1,1);
  assert.ok(!html.includes(p.t("unconfirmed")));
});


test("room thermostat instances group exact inputs and existing controls separately",()=>{
  const p=model(true,true);p._hass.language="en";p.tab="devices";
  const asset={id:"hc7",name:"Heating circuit 7",category:"logical",physical_owner:"device",network_status:"active",capabilities:[],relations:[]};
  const source={id:"em1",name:"EM1",category:"physical",capabilities:[{entity_id:"sensor.room",name:"Room temperature",kind:"sensor",depth:"status",section:"overview"}]};
  p.current().objects.push(asset,source);p.object=asset.id;
  p._hass.states["sensor.room"]={state:"21.8",attributes:{unit_of_measurement:"°C"}};
  for(const n of [3,5]){
    const id="number.room"+n;
    asset.capabilities.push({entity_id:id,name:"Room "+n+" setpoint",kind:"number",depth:"settings",section:"overview",control:true,function_group:"function_thermostat_"+n});
    p._hass.states[id]={state:"22",attributes:{unit_of_measurement:"°C",min:10,max:30,step:1}};
    asset.relations.push({kind:"sensor_reference",number:22,source_object:source.id,source_entity:"sensor.room",resolution:"linked",function_group:"function_thermostat_"+n,function_role:"function_sensor_1",function_applicable:true});
  }
  asset.relations.push({kind:"sensor_reference",number:23,resolution:"unresolved",function_group:"function_thermostat_4",function_role:"function_thermostat_switch",function_applicable:false});
  const html=p.objectDetail(asset),operational=html.split("Native assignments")[0];
  const third=operational.split("<h4>Thermostat 3</h4>")[1]?.split("</section>")[0]||"";
  const fifth=operational.split("<h4>Thermostat 5</h4>")[1]?.split("</section>")[0]||"";
  for(const [section,n] of [[third,3],[fifth,5]]){
    assert.ok(section.includes("21.8 °C"));
    assert.ok(section.includes('data-input="number.room'+n+'"'));
    assert.equal(html.split('data-input="number.room'+n+'"').length-1,1);
  }
  assert.ok(!operational.includes("<h4>Thermostat 4</h4>"));
  assert.ok(html.includes("Thermostat switch"));
});

test("consumed relay reference does not take the physical output editor",()=>{
  const p=model(true,true);p._hass.language="en";p.tab="devices";
  const physical=p.current().objects[0];
  const relay={entity_id:"select.relay",kind:"select",depth:"outputs",section:"outputs",role:"relay_mode",output_number:1,control:true};
  physical.capabilities.push(relay);
  p._hass.states[relay.entity_id]={state:"Auto",attributes:{options:["Auto","Off","On"]}};
  const reference={kind:"output_reference",number:257,source_object:physical.id,source_output_number:1,resolution:"linked"};
  const asset={id:"consumer",category:"logical",capabilities:[],relations:[reference]};
  p.current().objects.push(asset);p.object=asset.id;
  const html=p.objectDetail(asset);
  assert.ok(html.includes('data-inspect="select.relay"'));
  assert.ok(!html.includes('data-input="select.relay"'));
  assert.ok(p.objectDetail(physical,asset).includes('data-input="select.relay"'));
  asset.relations.push({...reference,kind:"relay_assignment",number:1});
  assert.equal(p.objectDetail(asset).split('data-input="select.relay"').length-1,1);
  assert.ok(!p.objectDetail(physical,asset).includes('data-input="select.relay"'));
});

test("read-only native controls explain the exact reason without an editor",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  p._hass.language="en";
  const item={value:7,quality:"read",applicability:"applicable",control_review:{contract:"bound",reason:"read_refused"}};
  const html=p.readOnlySettings(asset,[["NativeOption",item]],false);
  assert.ok(html.includes(p.t("read_refused")));
  assert.ok(!html.includes("data-input"));
  item.control_review={contract:"rejected",reason:"layout_mismatch",binding_reasons:["bad <index>"]};
  const technical=p.readOnlySettings(asset,[["NativeOption",item]],true);
  assert.ok(technical.includes("bad &lt;index&gt;"));
  assert.ok(!technical.includes("data-input"));
  item.control_review={contract:"not_bound",reason:"commissioning_or_control_scheme"};
  const reason=p.t("commissioning_or_control_scheme");
  assert.ok(!p.readOnlySettings(asset,[["NativeOption",item]],false).includes(reason));
  assert.ok(p.readOnlySettings(asset,[["NativeOption",item]],true).includes(reason));
});

test("observation timestamp changes do not rebuild structural numeric metadata",()=>{
  const p=model(true,true),row=p.rows()[0],before=p.state(row);
  before.attributes={...before.attributes,observed_at:"2026-12-17T08:00:00Z",packet_at:"2026-12-17T07:59:59Z",source:"http",freshness:"current"};
  const after={state:"43",attributes:{...before.attributes,observed_at:"2026-12-17T08:01:00Z",packet_at:"2026-12-17T08:00:59Z"}};
  p._hass.states[row.entity_id]=after;
  assert.ok(p.numericObservationOnly(row,before));
  for(const attrs of [
    {...after.attributes,observed_at:null},
    {...after.attributes,source:"vbus"},
    {...after.attributes,freshness:"cached"},
    {...after.attributes,extra:true},
    Object.fromEntries(Object.entries(after.attributes).filter(([key])=>key!=="packet_at"))
  ]){
    p._hass.states[row.entity_id]={...after,attributes:attrs};
    assert.ok(!p.numericObservationOnly(row,before));
  }
});

test("ordinary navigation only uses the current authorized projection",()=>{
  const p=model(true,true);p.isConnected=true;p.loaded=true;p.render=()=>{};
  p.shadowRoot={querySelectorAll:()=>[]};
  const calls=[];p._hass.callWS=request=>{calls.push(request.type);throw Error("unexpected request");};
  for(const tab of ["devices","settings","engineering","overview"]){
    p.selectTab(tab);
    assert.equal(p.tab,tab);
  }
  p.openObject("device");
  assert.equal(p.object,"device");
  assert.equal(p.tab,"devices");
  p.selectTab("overview");
  assert.deepEqual(calls,[]);
});

test("numeric observation fast path requires identical structural metadata",()=>{
  const p=model(true,true),row=p.rows()[0],before=p.state(row);
  p._hass.states[row.entity_id]={state:"43",attributes:{...before.attributes}};
  assert.ok(p.numericObservationOnly(row,before));
  p._hass.states[row.entity_id]={state:"43",attributes:{...before.attributes,source:"vbus"}};
  assert.ok(!p.numericObservationOnly(row,before));
  p._hass.states[row.entity_id]={state:"unavailable",attributes:before.attributes};
  assert.ok(!p.numericObservationOnly(row,before));
  p._hass.states[row.entity_id]={state:"43",attributes:before.attributes};
  assert.ok(!p.numericObservationOnly({...row,role:"function_inventory"},before));
});

test("optional reference positions stay in native assignments when a reference is linked",()=>{
  const p=model(true,true);p._hass.language="en";p.tab="devices";
  const role={kind:"output_reference",function_group:"function_reference_logic",function_role:"function_reference_relay",function_applicable:true};
  const linked={...role,resolution:"linked",number:1};
  const empty={...role,resolution:"unassigned",number:0};
  const unresolved={...role,resolution:"unresolved",number:2};
  const asset={id:"wf2",category:"logical",capabilities:[],relations:[linked,empty,unresolved]};
  assert.deepEqual(p.operationalRelations(asset),[linked,unresolved]);
  assert.ok(asset.relations.includes(empty));
  asset.relations=[empty,unresolved];
  assert.deepEqual(p.operationalRelations(asset),[empty,unresolved]);
  const unknown={...empty,function_applicable:undefined};
  asset.relations=[unknown,unresolved];
  assert.deepEqual(p.operationalRelations(asset),[unresolved]);
  assert.ok(asset.relations.includes(unknown));
});

test("operational RPT view keeps inactive and raw candidates in technical assignments",()=>{
  const p=model(true,true);p._hass.language="en";p.tab="devices";
  const asset={id:"wf1",name:"Solid fuel",category:"logical",capabilities:[],relations:[
    {kind:"sensor_reference",function_group:"function_differential",function_role:"function_heat_source",resolution:"unresolved",function_applicable:true},
    {kind:"sensor_reference",function_group:"function_target",function_role:"function_target_sensor",resolution:"unresolved",function_applicable:false},
    {kind:"actor_reference",resolution:"unresolved"},
    {kind:"sensor_reference",function_group:"function_conditions",function_role:"function_sensor_4",resolution:"unresolved",function_technical_only:true},
    {kind:"sensor_reference",number:63,resolution:"stored_reference"},
    {kind:"output_reference",function_group:"function_reference_logic",function_applicable:true,resolution:"unresolved"}
  ]};
  p.current().objects.push(asset);p.object=asset.id;
  const html=p.objectDetail(asset),operational=html.split('Native assignments')[0];
  assert.ok(operational.includes("Heat source"));
  assert.ok(!operational.includes("Target sensor"));
  assert.ok(!operational.includes("Native actor ID"));
  assert.ok(!operational.includes("Sensor 4"));
  assert.ok(!operational.includes("63"));
  assert.ok(operational.includes("Reference relay logic"));
  assert.ok(html.includes("63"));
  assert.ok(html.includes("Target sensor"));
  assert.ok(html.includes("Native actor ID"));
  assert.ok(html.includes("Sensor 4"));
  // A stored or otherwise admitted assignment must not override a positive
  // profile decision that the role is inactive or purely technical.
  const source={id:"em1",name:"EM1",category:"physical",capabilities:[{entity_id:"sensor.inactive_input",name:"Inactive source",kind:"sensor",depth:"status",section:"overview"}]};
  p.current().objects.push(source);
  p._hass.states["sensor.inactive_input"]={state:"51.8",attributes:{unit_of_measurement:"°C"}};
  const link={resolution:"linked",source_object:source.id,source_entity:"sensor.inactive_input",number:22};
  Object.assign(asset.relations[1],link);
  Object.assign(asset.relations[3],link);
  const linkedHtml=p.objectDetail(asset),linkedOperational=linkedHtml.split('Native assignments')[0];
  assert.ok(!linkedOperational.includes("Target sensor"));
  assert.ok(!linkedOperational.includes("Sensor 4"));
  assert.ok(!linkedOperational.includes("51.8"));
  assert.ok(linkedHtml.includes("Target sensor"));
  assert.ok(linkedHtml.includes("Sensor 4"));
  asset.relations[0].resolution="ambiguous";
  asset.relations[1].resolution="ambiguous";
  const conflictHtml=p.objectDetail(asset).split('Native assignments')[0];
  assert.ok(conflictHtml.includes("Heat source"));
  assert.ok(!conflictHtml.includes("Target sensor"));
});

test("native function groups share output readback without moving the existing editor",()=>{
  const p=model(true,true);p._hass.language="en";p.tab="devices";
  const source={id:"em1",name:"EM1",category:"physical",capabilities:[
    {entity_id:"select.shared_output",name:"R1 mode",kind:"select",depth:"outputs",section:"outputs",role:"relay_mode",output_number:1,control:true},
    {entity_id:"sensor.shared_speed",name:"R1 speed",kind:"sensor",depth:"status",section:"outputs",role:"actual_speed",output_number:1}
  ]};
  const asset={id:"wf6",name:"Function block",category:"logical",capabilities:[],relations:[]};
  const rel={kind:"relay_assignment",number:15,source_object:source.id,source_entity:"sensor.shared_speed",source_output_number:1,resolution:"linked"};
  asset.relations=[{...rel,function_group:"function_thermostat_a"},{...rel,function_group:"function_differential"},rel];
  p.current().objects.push(asset,source);p.object=asset.id;
  p._hass.states["select.shared_output"]={state:"Auto",attributes:{options:["Auto","On","Off"]}};
  p._hass.states["sensor.shared_speed"]={state:"75",attributes:{unit_of_measurement:"%"}};
  let html=p.objectDetail(asset);
  assert.equal(html.split('data-input="select.shared_output"').length-1,1);
  assert.equal(html.split('data-inspect="sensor.shared_speed"').length-1,1);
  assert.ok(!p.objectDetail(source,asset).includes('data-input="select.shared_output"'));
  asset.relations.pop();
  html=p.objectDetail(asset);
  assert.ok(!html.includes('data-input="select.shared_output"'));
  assert.equal(html.split('data-inspect="sensor.shared_speed"').length-1,1);
  assert.ok(p.objectDetail(source,asset).includes('data-input="select.shared_output"'));
});

test("linked actuator shows exact readback even without a relay mode entity",()=>{
  const p=model(true,true);p._hass.language="en";p.tab="devices";
  const source={id:"em1",name:"EM1",category:"physical",capabilities:[{entity_id:"sensor.actual_output",name:"R1 speed",kind:"sensor",depth:"status",section:"outputs",role:"actual_speed",output_number:1}]};
  const asset={id:"wf6",name:"Function block",category:"logical",capabilities:[],relations:[{kind:"relay_assignment",number:15,source_object:source.id,source_entity:"sensor.actual_output",resolution:"linked"}]};
  p.current().objects.push(asset,source);p.object=asset.id;
  p._hass.states["sensor.actual_output"]={state:"73",attributes:{unit_of_measurement:"%"}};
  const html=p.relationView(asset,asset.relations,false);
  assert.ok(html.includes("73 %"));
  assert.ok(html.includes("R1"));
  assert.ok(!html.includes("data-input="));
});

test("projection scope comparison preserves control, permissions and native row ordering",()=>{
  const p=model(true,true),before=p.current();
  const copy=()=>JSON.parse(JSON.stringify(before));
  assert.equal(p.projectionScopeChanged(before,before),false);
  assert.equal(p.projectionScopeChanged(before,copy()),false);
  const reordered=copy();reordered.objects.reverse();
  assert.equal(p.projectionScopeChanged(before,reordered),false);
  for(const [key,value] of [["control",false],["depth","diagnostics"],["return_auto_only",true],["entity_id","foreign.control"]]){
    const next=copy(),row=next.objects.flatMap(a=>a.capabilities).find(r=>r.control);
    row[key]=value;
    assert.equal(p.projectionScopeChanged(before,next),true,key);
  }
  const removed=copy();removed.objects[0].capabilities.pop();
  assert.equal(p.projectionScopeChanged(before,removed),true);
  const duplicate=copy();duplicate.objects.push(duplicate.objects[0]);
  assert.equal(p.projectionScopeChanged(before,duplicate),true);
});
test("ordinary native read-only properties use the descriptive title while technical view retains the identity",()=>{
  const p=model(true,true),asset=p.current().objects[0];
  const item={label:"Temperature sensor",value:7,quality:"read",applicability:"applicable"};
  const name="Sensor_Regler_S1_Typ";
  assert.ok(p.readOnlySettings(asset,[[name,item]],false).includes("Temperature sensor"));
  assert.ok(!p.readOnlySettings(asset,[[name,item]],false).includes(name));
  assert.ok(p.readOnlySettings(asset,[[name,item]],true).includes(name));
});
