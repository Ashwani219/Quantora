"use strict";
const $ = (id) => document.getElementById(id);
const e = (tag, text) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
};
const maxRequest = 16 * 1024 * 1024;
const preset = {
  short_straddle: [["CE", "sell"], ["PE", "sell"]],
  long_straddle: [["CE", "buy"], ["PE", "buy"]],
  short_strangle: [["CE", "sell", "OTM", 1], ["PE", "sell", "OTM", 1]],
  long_strangle: [["CE", "buy", "OTM", 1], ["PE", "buy", "OTM", 1]],
  iron_condor: [["CE", "sell", "OTM", 1], ["PE", "sell", "OTM", 1],
    ["CE", "buy", "OTM", 2], ["PE", "buy", "OTM", 2]],
  iron_butterfly: [["CE", "sell"], ["PE", "sell"], ["CE", "buy", "OTM", 1], ["PE", "buy", "OTM", 1]],
  bull_call_spread: [["CE", "buy"], ["CE", "sell", "OTM", 1]],
  bear_put_spread: [["PE", "buy"], ["PE", "sell", "OTM", 1]],
  custom: [["CE", "buy"]],
};
function title(key) {
  return key.split("_").map(s => s[0].toUpperCase() + s.slice(1)).join(" ");
}
function control(parent, key, label, kind, value, min, step) {
  const wrap = e("label", label), node = e(Array.isArray(kind) ? "select" : "input");
  node.name = key;
  if (Array.isArray(kind)) {
    kind.forEach((choice) => {
      const o = e("option", Array.isArray(choice) ? choice[1] : choice);
      o.value = Array.isArray(choice) ? choice[0] : choice;
      node.append(o);
    });
  } else {
    node.type = kind;
    if (min !== undefined) node.min = min;
    if (step !== undefined) node.step = step;
  }
  if (value !== undefined) node.value = value;
  wrap.append(node);
  parent.append(wrap);
  return node;
}
const c = $("opt-contracts"), r = $("opt-risk");
const symbol = control(c, "symbol", "Index", ["NIFTY","BANKNIFTY","FINNIFTY","MIDCPNIFTY"]);
control(c, "reference", "Underlying reference", [["spot","Spot"],["futures","Futures"]]);
control(c, "underlying_timezone", "Underlying CSV timezone (if absent)", ["IST","UTC"]);
control(c, "options_timezone", "Premium CSV timezone (if absent)", ["IST","UTC"]);
const interval = control(c, "interval", "Strike interval (points)", "number", 50, 1, 1);
interval.required = true;
const intervals = { NIFTY:50, BANKNIFTY:100, FINNIFTY:50, MIDCPNIFTY:25 };
symbol.addEventListener("change", () => { interval.value = intervals[symbol.value]; });
control(c, "lot_size", "Historical units per lot", "number", 1, 1, 1);
control(c, "expiry_mode", "Expiry selection",
  ["current_weekly","next_weekly","current_monthly","next_monthly","custom"].map(k => [k,title(k)]));
const expiry = control(c, "expiry", "Custom expiry (required for Custom)", "date");
const expiryMode = c.querySelector('[name="expiry_mode"]');
function expiryControl() {
  expiry.disabled = expiryMode.value !== "custom";
  expiry.required = !expiry.disabled;
}
expiryMode.addEventListener("change", expiryControl);
expiryControl();
control(c, "min_dte", "Minimum days to expiry", "number", undefined, 0, 1);
control(c, "max_dte", "Maximum days to expiry", "number", undefined, 0, 1);
control(c, "entry", "Entry (IST)", "time", "09:30").required = true;
control(c, "exit", "Square-off (IST)", "time", "15:20").required = true;
[
  ["offset_points","Re-entry move (underlying points)"],
  ["max_reentries","Maximum re-entries",0,1],
  ["premium_stop","Combined stop (premium points)"],
  ["premium_target","Combined target (premium points)"],
  ["profit_limit","Strategy profit limit (₹)"],
  ["loss_limit","Strategy loss limit (₹)"],
  ["trailing_stop","Trailing stop (₹)"],
  ["breakeven","Move to breakeven after gain (₹)"],
].forEach(([key,label,min=0.01,step="any"]) => control(r,key,label,"number",undefined,min,step));
const templates = $("opt-template");
Object.keys(preset).forEach(k => {
  const option = e("option", title(k)); option.value = k; templates.append(option);
});
function numberLegs() {
  $("opt-add").disabled = $("opt-legs").children.length >= 16;
  Array.from($("opt-legs").children).forEach((leg, i) => {
    leg.firstChild.textContent = "Leg " + (i + 1);
    leg.lastChild.disabled = $("opt-legs").children.length === 1;
  });
}
function addLeg([right, side, selection="ATM", steps=1] = ["CE","buy"]) {
  const row = e("fieldset"), fields = e("div"), remove = e("button","Remove leg");
  row.append(e("legend"), fields, remove);
  fields.className = "option-grid";
  remove.type = "button"; remove.className = "secondary";
  remove.onclick = () => { row.remove(); numberLegs(); };
  control(fields,"right","Option right",["CE","PE"],right);
  control(fields,"side","Direction",["buy","sell"],side);
  const strikeKind = control(fields,"selection","Strike selection",["ATM","ITM","OTM","PREMIUM","FIXED"],selection);
  const dynamic = [
    [control(fields,"steps","Strike steps","number",steps,1,1), ["ITM","OTM"]],
    [control(fields,"premium","Nearest premium (₹)","number",undefined,0.01,"any"), ["PREMIUM"]],
    [control(fields,"strike","Fixed strike","number",undefined,0.01,"any"), ["FIXED"]],
  ];
  const update = () => dynamic.forEach(([node, types]) => {
    node.disabled = !types.includes(strikeKind.value);
    node.parentElement.hidden = node.disabled;
    node.required = !node.disabled;
  });
  strikeKind.addEventListener("change",update); update();
  control(fields,"quantity","Quantity (lots)","number",1,1,1).required = true;
  control(fields,"stop","Stop (premium points)","number",undefined,0.01,"any");
  control(fields,"target","Target (premium points)","number",undefined,0.01,"any");
  $("opt-legs").append(row); numberLegs();
}
function setTemplate() {
  $("opt-legs").replaceChildren();
  preset[templates.value].forEach(addLeg);
}
templates.onchange = setTemplate;
$("opt-add").onclick = () => addLeg();
setTemplate();
let sample = false, result = null;
for (const input of [$("opt-underlying"), $("opt-premiums")]) {
  input.addEventListener("change", () => {
    sample = false;
    $("opt-status").textContent = "Custom CSV selection.";
    $("opt-results").hidden = true;
  });
}
$("opt-demo").onclick = () => {
  $("options-form").reset();
  expiryControl();
  $("opt-underlying").value = ""; $("opt-premiums").value = "";
  c.querySelector('[name="interval"]').value = 50;
  c.querySelector('[name="lot_size"]').value = 25;
  c.querySelector('[name="entry"]').value = "09:30";
  c.querySelector('[name="exit"]').value = "15:20";
  r.querySelector('[name="offset_points"]').value = 75;
  templates.value = "short_straddle"; setTemplate(); sample = true;
  $("opt-status").textContent = "Synthetic straddle ready. Select Run options backtest.";
  $("opt-results").hidden = true;
};
function settings(scope) {
  return Object.fromEntries(Array.from(scope.querySelectorAll("[name]"))
    .filter(node => !node.disabled && node.value !== "")
    .map(node => [node.name, node.type === "number" ? node.valueAsNumber : node.value]));
}
const labels = { pnl: "P&L (₹)", net_pnl: "Net P&L (₹)", max_drawdown: "Maximum drawdown (₹)",
  win_rate: "Win rate", profit_factor: "Profit factor", total_trades: "Strategy trades",
  complete: "All positions closed" };
function format(k,v) {
  if (v === null || v === undefined) return "—";
  if (k === "win_rate" && typeof v === "number") return new Intl.NumberFormat("en-IN",{style:"percent",maximumFractionDigits:2}).format(v/100);
  if (typeof v === "number") return new Intl.NumberFormat("en-IN",{maximumFractionDigits:4}).format(v);
  if (typeof v === "boolean") return v ? "Yes" : "No";
  return String(v);
}
function chart(equity) {
  const svg = $("opt-equity");
  svg.replaceChildren();
  const values = equity.map(row => row.pnl);
  if (!values.length) return;
  const lo = values.reduce((a,b) => Math.min(a,b), 0), hi = values.reduce((a,b) => Math.max(a,b),0);
  const y = v => 145 - 130 * (v - lo) / (hi - lo || 1);
  function line(points, width, opacity) {
    const p = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
    p.setAttribute("points",points); p.setAttribute("fill","none");
    p.setAttribute("stroke","currentColor"); p.setAttribute("stroke-width",width);
    p.setAttribute("opacity",opacity); svg.append(p);
  }
  line("15," + y(0) + " 625," + y(0), 1, .4);
  line(values.length === 1 ? "15," + y(values[0]) + " 625," + y(values[0]) :
    values.map((v,i) => (15 + 610*i/(values.length-1)) + "," + y(v)).join(" "), 2, 1);
  svg.append(document.createElementNS("http://www.w3.org/2000/svg","title"));
  svg.lastChild.textContent = "Net marked P&L, ₹" + format("pnl",lo) + " to ₹" + format("pnl",hi);
}
function table(name, rows) {
  const section = e("section"); section.append(e("h3", name));
  if (!rows.length) { section.append(e("p", "No records.")); return section; }
  const wrap = e("div"), t = e("table"), header = e("thead"), head = e("tr"), body = e("tbody");
  const keys = Object.keys(rows[0]);
  keys.forEach(k => head.append(e("th",labels[k] || title(k))));
  header.append(head);
  rows.slice(0,200).forEach(row => {
    const tr = e("tr");
    keys.forEach(k => tr.append(e("td",format(k,row[k]))));
    body.append(tr);
  });
  wrap.className = "opt-scroll"; t.append(header,body); wrap.append(t); section.append(wrap);
  if (rows.length > 200) section.append(e("p","Showing first 200 of " + rows.length + " rows."));
  return section;
}
function display(data) {
  const metrics = $("opt-metrics");
  metrics.replaceChildren();
  Object.entries(data.metrics).forEach(([k,v]) => {
    const row = e("div");
    row.append(e("dt",labels[k] || title(k)), e("dd",format(k,v)));
    metrics.append(row);
  });
  $("opt-warnings").textContent = [data.metrics.complete ? "" :
    "Partial results: open legs are excluded from closed-trade performance.", ...data.warnings].filter(Boolean).join(" ");
  chart(data.equity);
  $("opt-tables").replaceChildren(...[
    ["Leg trades",data.trades], ["Strategy cycles",data.cycles],
    ["Closed trades by leg",data.by_leg], ["Daily performance",data.daily], ["Monthly performance",data.monthly],
    ["Adjustment history",data.adjustments], ["Unresolved open legs",data.open_legs],
  ].map(([name,rows]) => table(name,rows)));
  $("opt-download").disabled = !data.trades.length;
  $("opt-charges").disabled = !data.trades.length || !data.metrics.complete;
  $("opt-results").hidden = false;
}
async function sampleText(which) {
  const response = await fetch("/api/options/sample/" + which);
  if (!response.ok) throw new Error("Synthetic dataset is unavailable.");
  return response.text();
}
$("options-form").onsubmit = async event => {
  event.preventDefault();
  $("opt-run").disabled = true; $("opt-results").hidden = true; result = null;
  $("opt-status").textContent = "Running options backtest…";
  try {
    const files = [$("opt-underlying").files[0], $("opt-premiums").files[0]];
    if (!sample && files.some(file => !file)) throw new Error("Select both CSV files.");
    if (!sample && files.reduce((total,file) => total + file.size,0) > maxRequest)
      throw new Error("Both CSVs must fit within the 16 MiB request limit.");
    const [underlying_csv,options_csv] = await Promise.all(sample ?
      ["underlying","premiums"].map(sampleText) : files.map(file => file.text()));
    const config = {...settings(c), ...settings(r), template:templates.value,
      legs:Array.from($("opt-legs").children).map(settings)};
    const encoded = JSON.stringify({underlying_csv, options_csv, config});
    if (new Blob([encoded]).size > maxRequest) throw new Error("Combined CSVs and settings must fit within 16 MiB.");
    const response = await fetch("/api/options/backtest", {method:"POST",
      headers:{"Content-Type":"application/json"},body:encoded});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Backtest failed.");
    display(data); result = data;
    $("opt-status").textContent = data.metrics.complete ? "Backtest complete." : "Backtest has unresolved positions. See warnings.";
  } catch (error) {
    $("opt-status").textContent = error.message;
  } finally {
    $("opt-run").disabled = false;
  }
};
$("opt-download").onclick = () => {
  if (!result || !result.trade_csv) return;
  const url = URL.createObjectURL(new Blob([result.trade_csv], {type:"text/csv;charset=utf-8"}));
  const link = e("a");
  link.href = url; link.download = "quantora-options-trades.csv"; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};

$("opt-charges").onclick = () => {
  if (!result?.metrics.complete || !result.trades.length) return;
  try {
    const {trades} = result;
    sessionStorage.setItem("quantora-charges-transfer",JSON.stringify({
      options_result:{metrics:{complete:true}, trades},
    }));
    location.assign("/charges");
  } catch {
    $("opt-status").textContent = "This result is too large to transfer. Use a smaller date range.";
  }
};
