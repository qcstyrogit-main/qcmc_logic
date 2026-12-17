(() => {
"use strict";
if(!["http:","https:"].includes(location.protocol)||window.__qcmcSmartLoginLoaded)return;
if(!["/login","/forgot_password","/app","/desk"].some(p=>location.pathname===p||location.pathname.startsWith(p+"/")))return;
window.__qcmcSmartLoginLoaded=true;
const K="qcmc.smart-login.profiles.v1", P="qcmc.smart-login.pending.v1", MAX=12, TTL=90*86400000;
const clean=(s,n=160)=>String(s||"").trim().slice(0,n), norm=s=>clean(s).toLowerCase();
const avatar=s=>{try{const u=new URL(s,location.origin);return u.origin===location.origin&&u.pathname.startsWith("/files/")&&!u.search&&!u.hash?u.pathname:"";}catch{return "";}};
const read=()=>{try{const a=JSON.parse(localStorage.getItem(K)||"[]");return Array.isArray(a)?a.filter(p=>p&&typeof p.id==="string"&&typeof p.name==="string"&&Number.isFinite(p.at)&&p.at>Date.now()-TTL&&p.at<=Date.now()).slice(0,MAX).map(p=>({id:clean(p.id),name:clean(p.name),image:avatar(p.image),at:p.at})):[];}catch{return [];}};
const write=a=>{try{if(a.length)localStorage.setItem(K,JSON.stringify(a.slice(0,MAX)));else localStorage.removeItem(K);return true;}catch{return false;}};
const clear=()=>{try{sessionStorage.removeItem(P);}catch{}};
const pending=()=>{try{return JSON.parse(sessionStorage.getItem(P)||"null");}catch{return null;}};
function el(tag,cls,txt){const e=document.createElement(tag);if(cls)e.className=cls;if(txt)e.textContent=txt;return e;}
function btn(cls,txt){const e=el("button",cls,txt);e.type="button";return e;}
function displayName(p){const name=clean(p.name);return name&&norm(name)!==norm(p.id)&&!name.includes("@")?name:clean(p.id).split("@")[0]||"Account";}
function face(p){const f=el("span","sl-avatar",displayName(p).split(" ").filter(Boolean).slice(0,2).map(s=>s[0]).join("").toUpperCase()||"?");if(p.image){const im=el("img");im.alt="";im.referrerPolicy="no-referrer";im.addEventListener("error",()=>im.remove());im.src=p.image;f.append(im);}return f;}
async function desk(){
let intent=pending();
if(!intent||!Number.isFinite(intent.at)||Date.now()-intent.at>900000||intent.at>Date.now()){clear();intent=null;}
if(!intent&&!read().length)return;
for(let attempt=0;attempt<8;attempt++){
try{
const res=await fetch("/api/method/qcmc_logic.api.smart_login.current_profile",{credentials:"same-origin",cache:"no-store",headers:{"Accept":"application/json"}});
if(res.ok){
const data=(await res.json()).message,id=clean(data?.id);
if(!id||id==="Guest"){clear();return;}
const aliases=[id,...(Array.isArray(data.aliases)?data.aliases:[])].map(norm).filter(Boolean);
const saved=read(),existing=saved.find(p=>aliases.includes(norm(p.id)));
const optedIn=!!intent&&aliases.includes(norm(intent.id));
if(!optedIn&&!existing){clear();return;}
const profile={id,name:clean(data.name||id),image:avatar(data.image),at:optedIn?Date.now():existing.at};
const updated=optedIn?[profile,...saved.filter(p=>!aliases.includes(norm(p.id)))]:saved.map(p=>p===existing?profile:p).filter(p=>p===profile||!aliases.includes(norm(p.id)));
if(write(updated))clear();
return;}
if(res.status===401||res.status===403){clear();return;}
}catch{}
await new Promise(r=>setTimeout(r,500));
}
}
function login(){
clear();
const form=document.getElementById("login-form"),usr=document.getElementById("usr"),pwd=document.getElementById("pwd"),right=document.querySelector(".login-right"),shell=document.querySelector(".custom-login-page"),brand=document.querySelector(".brand");
if(!form||!usr||!pwd||!right||!shell||!brand||document.querySelector(".sl-panel"))return;
const userRow=usr.closest(".form-row"),actions=form.querySelector(".form-actions");if(!userRow||!actions)return;
const panel=el("aside","sl-panel"),logos=brand.querySelector(".brand-logos");if(logos)panel.append(logos.cloneNode(true));
panel.append(el("div","sl-kicker","QCMC / ENTERPRISE SYSTEM"));
const hero=el("div","sl-hero");hero.append(el("div","sl-eyebrow","ONE CONNECTED WORKSPACE"),el("h2","","Move business forward."),el("p","","Connect people, processes and operations in one secure enterprise platform."));panel.append(hero,el("div","sl-panel-foot","QC Styropackaging & Multiplast Corporation"));shell.prepend(panel);
const intro=el("div","sl-intro"),heading=el("h2","sl-title","Welcome back"),sub=el("p","sl-subtitle","Sign in with your company account.");intro.append(el("p","sl-eyebrow","EMPLOYEE ACCESS"),heading,sub);right.insertBefore(intro,form);
const section=el("div","sl-profile-section"),list=el("div","sl-grid"),back=btn("sl-back","← Back to recent logins"),selectedBox=el("div","sl-selected");
const toolbar=el("div","sl-profile-toolbar"),counter=el("span","sl-profile-count"),search=el("input","sl-search"),empty=el("p","sl-empty","No matching profiles."),add=btn("sl-add","");toolbar.append(el("h3","","Recent logins"),counter);search.type="search";search.placeholder="Search saved profiles";search.setAttribute("aria-label","Search saved profiles");search.autocomplete="off";counter.setAttribute("role","status");empty.setAttribute("role","status");list.setAttribute("aria-label","Saved profiles");const plus=document.createElementNS("http://www.w3.org/2000/svg","svg");plus.setAttribute("class","sl-add-symbol");plus.setAttribute("viewBox","0 0 16 16");plus.setAttribute("width","16");plus.setAttribute("height","16");plus.setAttribute("aria-hidden","true");plus.setAttribute("focusable","false");const path=document.createElementNS("http://www.w3.org/2000/svg","path");path.setAttribute("d","M8 3v10M3 8h10");path.setAttribute("fill","none");path.setAttribute("stroke","currentColor");path.setAttribute("stroke-width","1.6");path.setAttribute("stroke-linecap","round");plus.append(path);add.append(plus,el("span","sl-add-label","Add account"));section.append(toolbar,search,list,empty,add,el("p","sl-profile-note","Saved on this browser only. Select a profile and enter your password."));right.insertBefore(section,form);right.insertBefore(back,form);right.insertBefore(selectedBox,form);
const rememberLabel=el("label","sl-remember"),remember=el("input");remember.type="checkbox";remember.autocomplete="off";rememberLabel.append(remember,el("span","","Remember my profile on this device"));const note=el("p","sl-note","For personal devices only. Your password is not saved by QCMC.");const status=el("p","sl-status");status.setAttribute("role","status");form.insertBefore(rememberLabel,actions);form.insertBefore(note,actions);form.insertBefore(status,actions);
usr.autocomplete="username";pwd.autocomplete="current-password";
let selected=null;
function render(){
const saved=read();counter.textContent=saved.length+" / "+MAX+" saved";
search.hidden=saved.length<=6;if(search.hidden)search.value="";
const query=norm(search.value),visible=saved.filter(p=>!query||norm(displayName(p)+" "+p.id).includes(query));
list.replaceChildren();list.hidden=!visible.length;empty.hidden=!!visible.length||!query;
for(const p of visible){
const card=el("div","sl-card"),choose=btn("sl-choose",""),remove=btn("sl-remove","×");
choose.setAttribute("aria-label","Sign in as "+displayName(p)+", "+p.id);remove.setAttribute("aria-label","Remove saved profile "+displayName(p));choose.title=p.id;
const name=el("span","sl-card-name",displayName(p)),id=el("span","sl-card-id",p.id);name.title=displayName(p);choose.append(face(p),name,id);
choose.addEventListener("click",()=>{selected=p;mode("selected");});
remove.addEventListener("click",()=>{if(write(read().filter(x=>norm(x.id)!==norm(p.id)))){if(!read().length)mode("manual");else{render();if(!search.hidden)search.focus();else(list.querySelector("button")||add).focus();}}else remove.textContent="!";});
card.append(choose,remove);list.append(card);}
return saved.length;
}
search.addEventListener("input",()=>{list.scrollTop=0;render();});
add.addEventListener("click",()=>{selected=null;mode("manual");});
function mode(next){search.value="";list.scrollTop=0;const count=render();if(!count&&next==="profiles")next="manual";const picking=next==="profiles",chosen=next==="selected"&&selected;section.hidden=!picking;back.hidden=picking||!count;selectedBox.hidden=!chosen;form.hidden=picking;userRow.hidden=!!chosen;pwd.value="";remember.checked=!!chosen;status.textContent="";
if(chosen){usr.value=selected.id;const identity=el("div","sl-identity"),name=el("div","sl-selected-name",displayName(selected)),email=el("div","sl-selected-id",selected.id);Object.assign(identity.style,{display:"flex",flexDirection:"column",alignItems:"flex-start",gap:"5px",flex:"1",minWidth:"0",textAlign:"left"});Object.assign(name.style,{display:"block",fontSize:"14px",fontWeight:"700",lineHeight:"1.4",overflowWrap:"anywhere",whiteSpace:"normal"});Object.assign(email.style,{display:"block",fontSize:"12px",fontWeight:"400",lineHeight:"1.4",color:"#64748b",overflowWrap:"anywhere",whiteSpace:"normal"});identity.append(name,email);selectedBox.replaceChildren(face(selected),identity);heading.textContent="Welcome back";sub.textContent="Enter your password to continue.";pwd.focus();}
else if(picking){usr.value="";heading.textContent="Welcome back";sub.textContent="Choose your saved profile to continue.";}
else{usr.value="";heading.textContent="Sign in";sub.textContent="Sign in with your company account.";usr.focus();}}
back.addEventListener("click",()=>{selected=null;mode("profiles");(list.querySelector("button")||add).focus();});
function captureIntent(){
clear();
if(remember.checked&&clean(usr.value)){
try{sessionStorage.setItem(P,JSON.stringify({id:clean(usr.value),at:Date.now()}));}
catch{status.textContent="Profile storage unavailable. You can still sign in.";}
}else if(selected&&!remember.checked)write(read().filter(p=>norm(p.id)!==norm(selected.id)));
}
document.addEventListener("submit",e=>{if(e.target===form)captureIntent();},true);
document.addEventListener("click",e=>{const b=e.target.closest?.("button,input[type=submit]");if(b&&form.contains(b)&&(b.type==="submit"||b.closest(".form-actions")&&b.tagName==="BUTTON"))captureIntent();},true);
document.addEventListener("keydown",e=>{if(e.key==="Enter"&&form.contains(e.target)&&(e.target===usr||e.target===pwd))captureIntent();},true);
const footer=document.querySelector(".custom-footer");if(footer)footer.textContent="Copyright © "+new Date().getFullYear()+" QC Styropackaging & Multiplast Corporation | Powered by QCMC MIS";
document.body.classList.add("sl-active");mode(read().length?"profiles":"manual");
}
function forgot(){
const form=document.getElementById("reset-form"),email=document.getElementById("email"),right=document.querySelector(".forgot-right"),shell=document.querySelector(".custom-forgot-page"),brand=right?.querySelector(".brand");
if(!form||!email||!right||!shell||!brand||shell.querySelector(".sl-panel"))return;
const panel=el("aside","sl-panel"),logos=brand.querySelector(".brand-logos");if(logos)panel.append(logos.cloneNode(true));
panel.append(el("div","sl-kicker","QCMC / ENTERPRISE SYSTEM"));
const hero=el("div","sl-hero");hero.append(el("div","sl-eyebrow","ACCOUNT RECOVERY"),el("h2","","Get back to work."),el("p","","Recover access to your company account and return to your connected workspace."));panel.append(hero,el("div","sl-panel-foot","QC Styropackaging & Multiplast Corporation"));shell.prepend(panel);
const intro=el("div","sl-intro"),heading=el("h1","sl-title","Reset your password");
intro.append(el("p","sl-eyebrow","EMPLOYEE ACCESS"),heading,el("p","sl-subtitle","Enter your company email address to request a password reset link."));right.insertBefore(intro,brand);
brand.hidden=true;email.autocomplete="email";
const actions=form.querySelector(".form-actions"),note=el("p","sl-recovery-note","If you need help accessing your company email, contact your MIS team.");
if(actions)form.insertBefore(note,actions);
const footer=document.querySelector(".custom-footer");if(footer)footer.textContent="Copyright © "+new Date().getFullYear()+" QC Styropackaging & Multiplast Corporation | Powered by QCMC MIS";
document.body.classList.add("sl-active","sl-recovery");
}
const run=()=>{const route=location.pathname.endsWith("/")?location.pathname.slice(0,-1):location.pathname;if(route==="/login")login();else if(route==="/forgot_password")forgot();else desk();};
const authRoute=location.pathname.endsWith("/")?location.pathname.slice(0,-1):location.pathname;
const authReady=authRoute==="/login"?document.querySelector(".custom-login-page #login-form"):authRoute==="/forgot_password"?document.querySelector(".custom-forgot-page #reset-form"):null;
function start(){
    if(authReady||document.readyState!=="loading")run();
    else document.addEventListener("DOMContentLoaded",run,{once:true});
}
async function activate(){
    if(document.querySelector('meta[name="qcmc-smart-login"][content="enabled"]')){start();return;}
    try{
        const res=await fetch("/api/method/qcmc_logic.api.smart_login.feature_status",{credentials:"same-origin",cache:"no-store",headers:{"Accept":"application/json"}});
        if(res.ok&&(await res.json()).message===true)start();
    }catch{}
}
activate();
})();