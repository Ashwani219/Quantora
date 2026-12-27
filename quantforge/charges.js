"use strict";
const $ = id => document.getElementById(id);
const node = (tag, text) => {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  return el;
};
const fmt = new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR",maximumFractionDigits:2,minimumFractionDigits:2});
const known = v => v !== null && v !== undefined;
const rupees = v => known(v) ? fmt.format(Number(v)) : "Unavailable";
const labels = {
  nse_equity_intraday:"NSE Equity Intraday",nse_equity_delivery:"NSE Equity Delivery",
  nse_futures:"NSE Futures",nse_options:"NSE Options",mcx_futures:"MCX Commodity Futures",mcx_options:"MCX Commodity Options",
  nse_options_exercise:"NSE Options Exercise",mcx_options_exercise:"MCX Options Exercise",
  gross_pnl:"Gross P&L",net_pnl:"Net P&L",expenses:"Total expenses",known_expenses:"Known expenses",
  cost_pct:"Profit consumed by costs",gst:"GST",sebi:"SEBI fees",stt:"STT",ctt:"CTT",ipft:"IPFT",dp:"DP charges",
  exchange:"Exchange charges",stamp:"Stamp duty",cumulative_charges:"Cumulative known charges",
};
const segments = Object.keys(labels).slice(0,8), fees = ["brokerage","stt","ctt","exchange","sebi","stamp","ipft","dp","gst","slippage"];
const assignment = {nse_options_assignment:"NSE Options Assignment",mcx_options_assignment:"MCX Options Assignment"};
Object.assign(labels, assignment);
const names = ["Zerodha","Angel One","Upstox","Groww","Dhan","Zero brokerage"];
const colors = ["#57e5ca","#f4bf6b","#88aaf9","#fa83aa","#8cd776","#c5a0f4","#e5d153","#81d9fb","#ed9371","#cdf58a"];
const pretty = k => labels[k] || k.replaceAll("_"," ").replace(/^./, c => c.toUpperCase());
const option = (value, label = value) => Object.assign(node("option",label), {value});
const planInput = Object.fromEntries(names.map(name => {
  const label = node("label"), input = Object.assign(node("input"),{type:"checkbox",value:name});
  label.className = "check"; label.append(input,document.createTextNode(" " + name));
  $("charge-brokers").append(label);
  return [name,input];
}));
planInput.Zerodha.checked = true;
const custom = Object.fromEntries(segments.concat(Object.keys(assignment)).map(segment => {
  const detail = node("details"), fields = node("div");
  detail.append(node("summary",labels[segment]),fields);fields.className = "charge-grid";
  const inputs = Object.fromEntries([
    ["fixed","Fixed per order (₹)"],["rate","Turnover rate (%, e.g. 0.1)"],
    ["cap","Maximum per order (₹)"],["minimum","Minimum per order (₹)"],
  ].map(([key,label]) => {
    const wrap = node("label",label), el = Object.assign(node("input"),{type:"number",min:"0",step:"any"});
    el.id = "custom-" + segment + "-" + key; wrap.append(el); fields.append(wrap);
    return [key,el];
  }));
  $("charge-custom-segments").append(detail);
  return [segment,inputs];
}));
$("charge-custom").onchange = () => {
  $("charge-custom-fields").hidden = !$("charge-custom").checked;
};
const model = $("charge-slip-model"), amount = $("charge-slip-value"), slipLabel = $("charge-slip-label");
function syncSlip() {
  amount.disabled = ["zero","spread"].includes(model.value);
  slipLabel.hidden = amount.disabled;
  amount.step = model.value === "ticks" ? "1" : "any";
  slipLabel.firstElementChild.textContent = ({
    percentage:"Adverse percentage (0.05 = 0.05%)",fixed:"Adverse points per execution",ticks:"Adverse ticks per execution",
  })[model.value] || "Slippage amount";
}
model.onchange = syncSlip;
syncSlip();
let imported = null, sampleCSV = null, analysis = null;
const source = $("charge-source"), status = $("charge-status");
function readTransfer() {
  try {
    const v = sessionStorage.getItem("quantora-charges-transfer");
    sessionStorage.removeItem("quantora-charges-transfer");
    if (v) imported = JSON.parse(v);
  } catch {
    status.textContent = "Imported fill data could not be loaded.";
  }
  if (imported?.options_result) {
    source.textContent = "Imported Options Lab fills: " + imported.options_result.trades.length + " closed legs.";
  } else if (imported?.backtest_result) {
    const raw = imported.backtest_result;
    source.textContent = "Imported Indian Backtest Lab fills: " + raw.charge_executions.length + " executions.";
    const allowed = raw.charge_exchange === "MCX" ? ["mcx_futures"] : ["nse_equity_intraday","nse_equity_delivery","nse_futures"];
    $("charge-segment").replaceChildren(option("", "Select execution segment"), ...allowed.map(k => option(k,labels[k])));
    if (allowed.length === 1) $("charge-segment").value = allowed[0];
    $("charge-symbol").value = raw.charge_symbol; $("charge-symbol").readOnly = true;
    $("charge-import-spec").hidden = false;
  }
}
readTransfer();
$("charge-file").onchange = () => {
  if (!$("charge-file").files.length) return;
  imported = null; sampleCSV = null; $("charge-import-spec").hidden = true;
  source.textContent = "Uploaded execution CSV. Verify plan dates and rate sources before relying on results.";
  $("charge-results").hidden = true;
};
// Shift a human percentage input to an exact decimal-fraction string.
function fraction(value) {
  if (!/^\d*\.?\d+$/.test(value)) throw new Error("Enter percentages in decimal notation without an exponent.");
  const [a,b=""] = value.split(".");
  return (a.length > 2 ? a.slice(0,-2) : "0") + "." + a.slice(-2).padStart(2,"0") + b;
}
function readPlans() {
  const plans = [];
  for (const [name, input] of Object.entries(planInput)) if (input.checked) {
    plans.push(name === "Zero brokerage" ? {
      name, brokerage:Object.fromEntries(segments.concat(Object.keys(assignment)).map(seg => [seg,{fixed:"0",rate:"0"}])),
      source:"User selected a zero-brokerage assumption; statutory fees and delivery DP still apply",
    } : name);
  }
  if ($("charge-custom").checked) {
    const name = $("charge-custom-name").value.trim(), brokerage = {};
    if (!name) throw new Error("Enter a custom plan name.");
    for (const [segment, fields] of Object.entries(custom)) {
      const values = Object.fromEntries(Object.entries(fields).filter(([,el]) => el.value !== "")
        .map(([k,el]) => [k,k === "rate" ? fraction(el.value) : el.value]));
      if (Object.keys(values).length) brokerage[segment] = values;
    }
    if (!Object.keys(brokerage).length) throw new Error("Add rates for at least one custom-plan segment (use 0 for zero).");
    const dp = $("charge-custom-dp").value;
    plans.push({name,brokerage,...(dp ? {dp_fixed:dp} : {}),
      source:sampleCSV !== null && name === "Illustrative ₹20 per order" ?
        "Illustrative only: synthetic fixture, not an actual rate" : "User-entered brokerage assumption"});
  }
  if (!plans.length) throw new Error("Select at least one broker or configure a custom plan.");
  return plans;
}
async function local(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("Illustrative files are unavailable.");
  return response;
}
$("charge-sample").onclick = async () => {
  $("charge-sample").disabled = true;
  try {
    const [f, s] = await Promise.all([local("/api/charges/sample/fills"),local("/api/charges/sample/settings")]);
    const [csv, config] = await Promise.all([f.text(),s.json()]);
    sampleCSV = csv; imported = null; $("charge-file").value = "";
    $("charge-import-spec").hidden = true;
    Object.values(planInput).forEach(input => { input.checked = false; });
    $("charge-what-if").checked = false;
    $("charge-custom").checked = true; $("charge-custom").onchange();
    $("charge-custom-name").value = config.plans[0].name;
    $("charge-custom-dp").value = "";
    for (const [seg, fields] of Object.entries(custom)) for (const [k,el] of Object.entries(fields)) {
      const v = config.plans[0].brokerage[seg]?.[k];
      el.value = !known(v) ? "" : k === "rate" ? Number(v)*100 : v;
    }
    custom.nse_options.fixed.closest("details").open = true;
    model.value = config.slippage.model; amount.value = config.slippage.value ?? ""; syncSlip();
    $("charge-overrides").value = JSON.stringify(config.rate_overrides,null,2);
    source.textContent = "Illustrative NIFTY straddle, eight synthetic fills. Example rates are not historical rates.";
    status.textContent = "Illustrative sample loaded. Select Calculate and compare.";
    $("charge-results").hidden = true;
  } catch(error) { status.textContent = error.message; }
  finally { $("charge-sample").disabled = false; }
};
function filterValues(value, key) {
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (key === "cost_pct") return known(value) ? value + "%" : "Unavailable";
  if ([...fees,"gross_pnl","net_pnl","expenses","known_expenses","price","effective_price","turnover"].includes(key)) return rupees(value);
  if (value && typeof value === "object") return Object.entries(value).map(([k,v]) => pretty(k) + ": " + (v || "unavailable")).join("; ");
  return known(value) ? String(value) : "Unavailable";
}
function table(title, rows) {
  const block = node("section"); block.append(node("h3",title));
  if (!rows?.length) { block.append(node("p","No records.")); return block; }
  const wrap = node("div"), t = node("table"), heading = node("thead"), head = node("tr"), body = node("tbody");
  const keys = Object.keys(rows[0]); wrap.className = "charge-scroll";
  keys.forEach(key => head.append(node("th",pretty(key))));
  heading.append(head); t.append(heading,body); wrap.append(t);block.append(wrap);
  rows.slice(0,100).forEach(item => {
    const tr = node("tr");
    keys.forEach(key => {
      const td = node("td");
      if (key === "sources") {
        const detail = node("details");
        detail.append(node("summary","Rate sources"),node("p",filterValues(item[key],key))); td.append(detail);
      } else td.textContent = filterValues(item[key],key);
      tr.append(td);
    });
    body.append(tr);
  });
  if (rows.length > 100) block.append(node("p","Showing the first 100 of " + rows.length + " rows. Download the full CSV."));
  return block;
}
function svgElement(tag, attrs = {}) {
  const el = document.createElementNS("http://www.w3.org/2000/svg",tag);
  Object.entries(attrs).forEach(([k,v])=>el.setAttribute(k,v));
  return el;
}
function shell(title) {
  const box = node("figure"), svg = svgElement("svg", {viewBox:"0 0 480 185",role:"group","aria-label":title});
  const probe = node("figcaption","Focus or hover a data mark for values.");
  box.className = "charge-chart";
  box.append(node("h3",title),svg,probe);
  return {box,svg,probe};
}
function dataMark(svg, probe, mark, info) {
  mark.setAttribute("tabindex", "0");
  mark.setAttribute("aria-label",info);
  const title = svgElement("title"); title.textContent=info;mark.append(title);
  for(const event of ["focus","mouseenter"]) mark.addEventListener(event,()=>{probe.textContent = info;});
  svg.append(mark);
}
function graph(title, rows, keys, rowLabel, bars=false) {
  const {box,svg,probe} = shell(title);
  const available = rows.flatMap(row=>keys.filter(k=>known(row[k])).map(k=>Number(row[k])));
  if (!available.length) { svg.hidden = true; probe.textContent="No complete values available."; return box; }
  const lo = available.reduce((a,b)=>Math.min(a,b),0), hi = available.reduce((a,b)=>Math.max(a,b),0);
  const y = value=>166-146*(value-lo)/(hi-lo || 1);
  const x = i=> rows.length > 1 ? 16 + i*448/(rows.length-1) : 240;
  svg.append(svgElement("line",{x1:12,y1:y(0),x2:468,y2:y(0),stroke:"#789","stroke-width":1}));
  const step = Math.max(1,Math.ceil(rows.length/90));
  const rendered = rows.map((row,i)=>[row,i]).filter(([,i])=>i%step===0||i===rows.length-1);
  keys.forEach((k,j)=>{
    let d = "",pen = false;
    // Preserve gaps even where downsampling might skip a missing observation.
    rows.forEach((row,i)=>{
      if (!known(row[k])) { pen=false; return; }
      if (i%step===0||i===rows.length-1) {d+=(pen?" L":" M")+x(i)+" "+y(row[k]);pen=true;}
    });
    if (!bars) svg.append(svgElement("path",{d,fill:"none",stroke:colors[j],"stroke-width":2}));
    rendered.forEach(([row,i])=>{
      if (!known(row[k])) return;
      const value=Number(row[k]), width = Math.min(50,420/rows.length);
      const mark = bars ? svgElement("rect", {x:x(i)-width/2,y:Math.min(y(value),y(0)),
        width,height:Math.max(1,Math.abs(y(value)-y(0))),fill:colors[j]}) :
        svgElement("circle",{cx:x(i),cy:y(value),r:3.4,fill:colors[j]});
      dataMark(svg,probe,mark,rowLabel(row) + " · " + pretty(k) + ": " + rupees(value));
    });
  });
  probe.textContent = keys.map(pretty).join(" · ") + ". Focus or hover a point for values.";
  return box;
}
function donut(totals) {
  const {box,svg,probe} = shell("Trading cost breakdown");
  const items=fees.flatMap((key,i)=>known(totals[key])&&Number(totals[key])>0?[[key,Number(totals[key]),colors[i]]]:[]);
  const total=items.reduce((sum,[,v])=>sum+v,0);
  if (!total) { svg.hidden=true;probe.textContent="No positive known cost categories.";return box; }
  const circumference=2*Math.PI*58;
  let used=0;
  items.forEach(([key,value,color])=>{
    const run=value/total*circumference;
    const arc=svgElement("circle",{cx:240,cy:92,r:58,fill:"none",stroke:color,"stroke-width":25,
      "stroke-dasharray":run+" "+(circumference-run),"stroke-dashoffset":-used,transform:"rotate(-90 240 92)"});
    used+=run;
    dataMark(svg,probe,arc,pretty(key)+": "+rupees(value));
  });
  probe.textContent=known(totals.expenses)?"All applicable positive charges.":"Known categories only; the full cost is unavailable.";
  return box;
}
function downloads(plan) {
  const payloads = [
    ["Detailed fills CSV","trade-wise",plan.reports.executions_csv],
    ["Daily expenses CSV","daily",plan.reports.daily_csv],
    ["Monthly expenses CSV","monthly",plan.reports.monthly_csv],
    ["Broker comparison CSV","broker-comparison",analysis.comparison_csv],
    ["Gross / net summary CSV","pnl-summary",plan.reports.summary_csv],
    ["Simulated cost statement","simulated-cost-statement",plan.reports.contract_note,"txt"],
  ];
  $("charge-downloads").replaceChildren(...payloads.map(([label,name,payload,ext="csv"])=>{
    const b=Object.assign(node("button",label),{type:"button",className:"secondary"});
    b.onclick=()=>{
      const url=URL.createObjectURL(new Blob([payload],{type:ext==="csv"?"text/csv;charset=utf-8":"text/plain;charset=utf-8"}));
      Object.assign(node("a"),{href:url,download:"quantora-"+name+"."+ext}).click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    };
    return b;
  }));
}
function viewPlan() {
  const plan=analysis.plans[Number($("charge-plan").value)], t=plan.totals;
  $("charge-plan-warnings").textContent=[
    !plan.complete?"Incomplete rate coverage. Total expenses and net P&L are unavailable.":"",
    plan.complete&&!known(t.net_pnl)?"Gross P&L was not supplied for every execution, so net P&L is unavailable.":"",
    ...plan.warnings,
  ].filter(Boolean).join("\n");
  $("charge-metrics").replaceChildren(...["gross_pnl","brokerage","stt","ctt","exchange","gst","sebi","stamp",
    "ipft","dp","slippage","known_expenses","expenses","net_pnl","cost_pct"].map(key=>{
    const block=node("div");block.append(node("dt",pretty(key)),node("dd",filterValues(t[key],key)));return block;
  }));
  $("charge-charts").replaceChildren(
    graph("Gross vs net equity",plan.equity,["gross_pnl","net_pnl"],r=>r.timestamp),
    donut(t),
    graph("Monthly expenses",plan.monthly,["expenses"],r=>r.period,true),
    graph("Cumulative known charges",plan.equity,["cumulative_charges"],r=>r.timestamp));
  $("charge-tables").replaceChildren(table("Daily expenses",plan.daily),table("Monthly expenses",plan.monthly),table("Per-execution charges",plan.executions));
  downloads(plan);
}
$("charge-plan").onchange=viewPlan;
$("charge-form").onsubmit=async event=>{
  event.preventDefault(); const run=$("charge-run");
  run.disabled=true; $("charge-results").hidden=true; status.textContent="Calculating charges…";
  try {
    const rate_overrides=JSON.parse($("charge-overrides").value.trim()||"[]");
    if (!Array.isArray(rate_overrides)) throw new Error("Rate overrides must be a JSON array.");
    const slippage = {model:model.value,...(!amount.disabled?{value:amount.value || "0"}:{})};
    const args={plans:readPlans(),slippage,rate_overrides,
      ...($("charge-what-if").checked ? {broker_snapshot_date:"2026-12-27"} : {})};
    let endpoint="/api/charges";
    if(imported?.options_result){endpoint="/api/options/charges";Object.assign(args,imported);}
    else if (imported?.backtest_result){
      const segment=$("charge-segment").value;
      if (!segment) throw new Error("Select the segment that matches the imported executions.");
      endpoint="/api/backtest/charges";Object.assign(args,imported,{segment,symbol:$("charge-symbol").value});
    } else {
      const file=$("charge-file").files[0];
      if(sampleCSV===null&&!file) throw new Error("Upload executions, import a Lab run, or load the sample.");
      if(file?.size>16*1024*1024) throw new Error("CSV is larger than the 16 MiB request limit.");
      args.execution_csv=sampleCSV??await file.text();
    }
    const encoded=JSON.stringify(args);
    if(new Blob([encoded]).size>16*1024*1024) throw new Error("Executions and settings must fit within 16 MiB.");
    const response=await fetch(endpoint,{method:"POST",headers:{"Content-Type":"application/json"},body:encoded});
    const data=await response.json();
    if(!response.ok) throw new Error(data.error||"Calculation failed.");
    analysis=data;
    $("charge-warnings").textContent=[
      sampleCSV!==null?"Illustrative sample only. Not a historical broker quote.":"",
      ...(analysis.warnings||[]),
    ].filter(Boolean).join("\n");
    $("charge-plan").replaceChildren(...analysis.plans.map((plan,i)=>option(i,plan.name)));
    $("charge-comparison").replaceChildren(table("Broker comparison",analysis.comparison));
    $("charge-comparison-chart").replaceChildren(graph("Broker comparison: total expenses",analysis.comparison,["expenses"],r=>r.name,true));
    viewPlan(); $("charge-results").hidden=false;
    status.textContent=analysis.plans.some(p=>!p.complete)?"Calculated with missing rates. See plan warnings.":"Charge estimates ready.";
  } catch(error) {status.textContent=error.message;} finally {run.disabled=false;}
};
