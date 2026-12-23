"use strict";

const elem = id => document.getElementById(id);
const chart = elem("chart");
const select = elem("chart-mode");
const number = new Intl.NumberFormat("en-US");
const money = new Intl.NumberFormat("en-US", {style:"currency", currency:"USD"});
const names = {orders:"Orders",units:"Units",revenue_cents:"Revenue"};
const numeric = (metric, value) => metric === "revenue_cents" ? money.format(value/100) : number.format(value);
let previous = null;
let pending = false;
const NS = "http://www.w3.org/2000/svg";

function node(tag, attrs, content, parent=chart) {
  const e = document.createElementNS(NS, tag);
  for(const [key,value] of Object.entries(attrs)) e.setAttribute(key,String(value));
  if(content !== undefined) e.textContent = content;
  parent.append(e);
  return e;
}
function plotted(tag, attrs, text) {
  const point = node(tag, attrs);
  node("title",{},text,point);
}
function legend(x, y, text) {
  node("text",{x,y},text);
}
function axes() {
  node("path",{d:"M64 28 V226 H671",class:"axis"});
  for(const y of [58,100,142,184]) node("line",{x1:64,x2:671,y1:y,y2:y,class:"gridline"});
}

function renderChart(data) {
  chart.replaceChildren();
  node("title",{id:"chart-description"},data ? `Chart of ${names[data.view.metric]}` : "No data yet.");
  if(!data || Object.keys(data.daily).length===0) {
    legend(75,78,"No data matches this view.");
    return;
  }
  const metric=data.view.metric;
  const dates=Object.entries(data.daily).sort();
  const groups=Object.entries(data.groups).sort();
  if(select.value==="pie") {
    const sum=groups.reduce((acc,[,value])=>acc+value[metric],0);
    node("circle",{cx:234,cy:137,r:77,class:"pie-track"});
    let start=0;
    groups.forEach(([key,unit],i)=>{
      const span=sum ? 100*unit[metric]/sum : 0;
      if(span>0) plotted("circle",{cx:234,cy:137,r:77,pathLength:100,class:`pie${i}`,
                                    transform:"rotate(-90 234 137)","stroke-dasharray":`${span} ${100-span}`,
                                    "stroke-dashoffset":-start},`${key}: ${numeric(metric,unit[metric])}`);
      start+=span;
      node("rect",{x:389,y:95+i*32,width:16,height:16,class:`v${i}`});
      legend(415,108+i*32,`${key}: ${numeric(metric,unit[metric])}`);
    });
    return;
  }
  axes();
  if(select.value==="bar") {
    const max=Math.max(1,...groups.map(([,v])=>v[metric]));
    groups.forEach(([name,v],i)=>{
      const x=110+i*175, height=170*v[metric]/max;
      plotted("rect",{x,y:226-height,width:96,height,class:`v${i}`},`${name}: ${numeric(metric,v[metric])}`);
      legend(x,248,name);
      legend(x,Math.max(22,220-height),numeric(metric,v[metric]));
    });
    return;
  }
  if(select.value==="scatter") {
    const scaleX=Math.max(1,...dates.map(([,v])=>v.units));
    const scaleY=Math.max(1,...dates.map(([,v])=>v.revenue_cents));
    for(const [day,v] of dates) {
      plotted("circle",{cx:67+592*v.units/scaleX,cy:224-174*v.revenue_cents/scaleY,r:6,class:"dot"},
              `${day}: ${number.format(v.units)} units, ${money.format(v.revenue_cents/100)} revenue`);
    }
    legend(65,254,"Units →");
    legend(75,25,"Revenue ↑");
    return;
  }
  const max=Math.max(1,...dates.map(([,v])=>v[metric]));
  const points=dates.map(([,v],i)=>[82+(dates.length===1?290:562*i/(dates.length-1)),224-172*v[metric]/max]);
  node("polyline",{points:points.map(p=>p.join(",")).join(" "),class:"trace"});
  dates.forEach(([day,v],i)=>{
    const [cx,cy]=points[i];
    plotted("circle",{cx,cy,r:5,class:"dot"},`${day}: ${numeric(metric,v[metric])}`);
    if(i===0 || i===dates.length-1 || dates.length<=4) legend(cx-37,251,day);
  });
}

function status(kind,label) {
  const box=elem("status");
  if(box.dataset.state!==kind || box.textContent!==label) {
    box.dataset.state=kind;
    box.textContent=label;
  }
}
function render(data) {
  elem("dashboard-title").textContent=data.view.title;
  if(data.status==="empty") {
    previous=null;
    for(const k of ["orders","units","revenue"]) elem(k).textContent="—";
    elem("daily").replaceChildren();
    elem("dimensions").textContent="Waiting for the first approved dataset.";
    status("empty","No approved dataset");
    renderChart(null);
    return;
  }
  const same=previous && previous.revision===data.revision &&
    previous.view.title===data.view.title && previous.view.metric===data.view.metric &&
    previous.view.category===data.view.category;
  previous=data;
  status("ready",`Live local · revision ${data.revision}`);
  if(same) return;
  elem("orders").textContent=numeric("orders",data.total.orders);
  elem("units").textContent=numeric("units",data.total.units);
  elem("revenue").textContent=numeric("revenue_cents",data.total.revenue_cents);
  elem("dimensions").textContent=`Metric: ${names[data.view.metric]} · Category: ${data.view.category}`;
  const table=elem("daily");
  table.replaceChildren();
  for(const [day,row] of Object.entries(data.daily).sort()) {
    const tr=document.createElement("tr");
    for(const value of [day,numeric("orders",row.orders),numeric("units",row.units),numeric("revenue_cents",row.revenue_cents)]) {
      const cell=document.createElement("td");
      cell.textContent=value;
      tr.append(cell);
    }
    table.append(tr);
  }
  renderChart(data);
}

select.addEventListener("change",()=>renderChart(previous));
async function tick() {
  if(pending) return;
  pending=true;
  try {
    const response=await fetch("/api/view",{cache:"no-store",signal:AbortSignal.timeout(2000)});
    if(!response.ok) throw new Error("unavailable");
    render(await response.json());
  } catch(_) {
    if(previous) status("stale",`Stale · showing revision ${previous.revision}`);
    else status("unavailable","Local data unavailable");
  } finally {
    pending=false;
  }
}
tick();
setInterval(tick,750);
