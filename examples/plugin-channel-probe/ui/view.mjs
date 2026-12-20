import {createElement as h,useState} from "react";
import {Button,SettingsGroup,SettingsRow} from "@kaleido/design-system";

export default function Channels({configuration,revision,readOnly,state,lastDecision,submitEvent,saveSettings}) {
  const [draft,setDraft]=useState(null);
  const [message,setMessage]=useState("");
  const [busy,setBusy]=useState(false);
  const current=draft??{values:configuration,revision};
  async function run(action) {
    setBusy(true);
    try { setMessage(await action()); }
    catch (error) { setMessage(error.message); }
    finally { setBusy(false); }
  }
  return h(SettingsGroup,{title:"Kanalprüfung",description:"Nur für simulierte Kanäle."},
    h(SettingsRow,{label:"Letzte Entscheidung",description:lastDecision?.reasons[0]?.message??"Noch keine Entscheidung"},
      h(Button,{disabled:readOnly||busy||state!=="active",onClick:()=>run(async()=>{
        const id=crypto.randomUUID();
        await submitEvent("toggle",{},id);
        return "Bedienung angenommen.";
      })},"Test umschalten")),
    ...current.values.levels.map((level,index)=>h(SettingsRow,{key:index,label:"Testwert "+(index+1)},
      h("input",{type:"number",min:1,max:255,value:level,"aria-label":"Testwert "+(index+1),disabled:busy||readOnly,
        onChange:e=>setDraft({...current,values:{...current.values,levels:current.values.levels.map((v,i)=>i===index?Number(e.target.value):v)}})}))),
    h(Button,{disabled:readOnly||busy||!draft,onClick:()=>run(async()=>{
      await saveSettings(current.values,current.revision); setDraft(null); return "Testwerte gespeichert.";
    })},"Testwerte speichern"),
    h(Button,{disabled:busy||!draft,onClick:()=>{setDraft(null);setMessage("");}},"Entwurf verwerfen"),
    h("p",{role:"status"},message));
}
