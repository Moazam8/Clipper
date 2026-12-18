"use strict";
const $ = (id) => document.getElementById(id);
const video = $("video"), source = $("source"), edits = ["start","end","shape","focus","markIn","markOut","playClip"];
const state = { id:null, phase:"idle", duration:0, playEnd:null, picked:false };
let timer;
const storedProject = {
  read() { try { return sessionStorage.getItem("clipper-job"); } catch { return null; } },
  write(id) { try { if (id) sessionStorage.setItem("clipper-job",id); else sessionStorage.removeItem("clipper-job"); } catch {} }
};
const route = (suffix="") => "/api/jobs/" + state.id + suffix;
const fmt = (s) => Math.floor(s/60) + ":" + (s%60).toFixed(1).padStart(4,"0");
const txt = (id,value) => { $(id).textContent = value; };
const visible = (id,yes) => { $(id).hidden = !yes; };
function status(note,error=false) {
  txt("status",note); $("status").classList.toggle("error",error);
}
async function request(path,init) {
  const res = await fetch(path,init);
  if (!res.ok) {
    const result = await res.json().catch(() => ({}));
    const error=Error(result.error || (res.status===401 ? "Sign in to continue." : "Request failed ("+res.status+")."));
    error.httpStatus=res.status; throw error;
  }
  return res.json();
}
function boundaries() {
  return [Number($("start").value),Number($("end").value)];
}
function updateCut() {
  const [a,b] = boundaries(), d = b-a;
  const valid = a>=0 && b<=state.duration+.001 && d>=.25 && d<=180;
  txt("selection", d>=0 ? d.toFixed(1)+" s" : "Check range");
  $("export").disabled = state.phase!=="ready" || !valid;
  $("playClip").disabled = state.phase!=="ready" || !valid;
}
function controls(info={}) {
  const ready = state.phase==="ready";
  const busy = ["uploading","processing","rendering"].includes(state.phase);
  source.disabled=busy || !!state.id;
  $("ai").disabled=busy || !!state.id;
  $("upload").disabled=busy || !source.files.length || !!state.id;
  edits.forEach((key) => { $(key).disabled=!ready; });
  $("captions").disabled=!ready || !info.hasCaptions;
  visible("remove",!!state.id && !busy);
  updateCut();
}
function showSuggestions(items) {
  const container = $("suggestions");
  container.replaceChildren();
  for (const clip of items) {
    const button=document.createElement("button");
    button.type="button";
    button.textContent=clip.label;
    const info=document.createElement("small");
    info.textContent=fmt(clip.start)+" – "+fmt(clip.end)+" · "+clip.reason;
    button.append(info);
    button.addEventListener("click",() => {
      if (state.phase!=="ready") return;
      $("start").value=clip.start; $("end").value=clip.end; state.playEnd=null;
      if (video.readyState>=1) video.currentTime=clip.start;
      updateCut();
    });
    container.append(button);
  }
}
async function poll() {
  const id = state.id;
  try {
    const info=await request(route());
    if (id!==state.id) return;
    state.phase=info.state;
    status(info.note,info.state==="error" || /failed|unavailable/i.test(info.note));
    if (info.state==="ready" && !state.picked) {
      state.picked=true;
      state.duration=info.duration;
      txt("duration",fmt(info.duration));
      video.src=route("/preview");
      visible("video",true); visible("empty",false); visible("timeline",true);
      $("start").value=info.suggestions[0]?.start ?? 0;
      $("end").value=info.suggestions[0]?.end ?? Math.min(35,info.duration);
      $("start").max=info.duration; $("end").max=info.duration;
      $("captions").checked=info.hasCaptions;
      showSuggestions(info.suggestions);
    }
    if (info.exported) {
      $("download").href=route("/clip");
      $("srt").href=route("/captions");
    }
    visible("download",info.exported);
    visible("srt",info.exported && info.exported_captions);
    controls(info);
    if (["processing","rendering","uploading"].includes(info.state)) timer=setTimeout(poll,1000);
  } catch (e) {
    if (id!==state.id) return;
    if (e.httpStatus===404) {
      storedProject.write(null);
      Object.assign(state,{id:null,phase:"idle",duration:0,picked:false,playEnd:null});
      controls(); status("That project is no longer available. Choose a video to start again."); return;
    }
    status(e.message+" Reconnecting…",true);
    timer=setTimeout(poll,2500);
  }
}
source.addEventListener("change",() => {
  txt("filename",source.files[0]?.name ?? "MP4, MOV, WebM and more · 512 MiB max");
  controls();
});
$("upload").addEventListener("click",() => {
  const file=source.files[0];
  if (!file || state.phase!=="idle") return;
  if (file.size>512*1024*1024) { status("Choose a video up to 512 MiB.",true); return; }
  state.phase="uploading"; controls();
  const xhr=new XMLHttpRequest();
  xhr.open("POST","/api/jobs?ai="+($("ai").checked?"1":"0"));
  xhr.upload.addEventListener("progress",(e) => status(e.lengthComputable ? "Uploading "+Math.round(e.loaded/e.total*100)+"%…" : "Uploading…"));
  const fail=(message) => { state.phase="idle"; controls(); status(message,true); };
  xhr.addEventListener("error",() => fail("Upload failed. Check your connection and retry."));
  xhr.addEventListener("load",() => {
    const result=xhr.response || {};
    if (xhr.status!==202) { fail(result.error || "Upload failed."); return; }
    state.id=result.id; storedProject.write(state.id); poll();
  });
  xhr.responseType="json";
  // responseType=json parses HTTP and proxy responses without injecting any HTML.
  xhr.send(file);
});
for (const key of ["start","end"]) $(key).addEventListener("input",updateCut);
for (const [id,target] of [["markIn","start"],["markOut","end"]]) $(id).addEventListener("click",() => {
  $(target).value=Math.min(state.duration,video.currentTime).toFixed(3); updateCut();
});
$("playClip").addEventListener("click",() => {
  const [start,end]=boundaries();
  state.playEnd=end; video.currentTime=start;
  video.play().catch(() => status("Couldn’t play the preview.",true));
});
video.addEventListener("timeupdate",() => {
  if (state.playEnd!==null && video.currentTime>=state.playEnd) { video.pause(); state.playEnd=null; }
});
$("export").addEventListener("click",async () => {
  if (state.phase!=="ready") return;
  const [start,end]=boundaries();
  const oldCaptions=!$("captions").disabled;
  state.phase="rendering"; controls();
  visible("download",false); visible("srt",false); status("Rendering the MP4…");
  try {
    await request(route("/render"),{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({start,end,shape:$("shape").value,focus:Number($("focus").value)/100,captions:$("captions").checked})});
    poll();
  } catch (e) {
    state.phase="ready"; controls({hasCaptions:oldCaptions}); status(e.message,true);
  }
});
$("remove").addEventListener("click",async () => {
  try {
    await request(route(),{method:"DELETE"}); clearTimeout(timer); storedProject.write(null);
    Object.assign(state,{id:null,phase:"idle",duration:0,picked:false,playEnd:null});
    video.pause(); video.removeAttribute("src"); video.load();
    for (const id of ["video","timeline","download","srt"]) visible(id,false);
    visible("empty",true); txt("duration","NO VIDEO");
    $("suggestions").replaceChildren();
    const p=document.createElement("p"); p.className="hint"; p.textContent="Suggestions appear after your video is processed.";
    $("suggestions").append(p); source.value=""; txt("filename","MP4, MOV, WebM and more · 512 MiB max");
    controls(); status("Video removed. Ready for another.");
  } catch (e) { status(e.message,true); }
});

const savedProject=storedProject.read();
if (savedProject && /^[a-f0-9]{32}$/.test(savedProject)) {
  state.id=savedProject; state.phase="processing"; controls(); poll();
}
