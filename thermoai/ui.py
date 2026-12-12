"""Local browser GUI for Solar PV Thermography Detection App v2.1.10.44."""
from __future__ import annotations


def render_ui_html() -> str:
    return r"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Solar PV Thermography Detection App</title>
<meta name="application-name" content="Solar PV Thermography AI" />
<style>
:root,[data-theme=dark]{color-scheme:dark;--bg:#1a1a2e;--panel:#16213e;--card:#0f3460;--elev:#1e2a47;--deep:#0d0d1a;--viewer:#000;--input:#101a33;
--text:#eeeeee;--muted:#a0a4b8;--faint:#8190b3;--line:#2d3748;--line2:#334455;
--accent:#00adb5;--accent-h:#00d4dd;--on-accent:#04141a;--green:#00d9a3;--orange:#ffa41b;--red:#ff5722;--blue:#3498db;--purple:#8b5cf6;--amber:#f59e0b;--pink:#ec4899;
--btn:#0f3460;--btn-h:#17427a;--sel:#00adb524;--shadow:0 10px 30px #0009}
[data-theme=light]{color-scheme:light;--bg:#f0f4f8;--panel:#e2e8f0;--card:#cbd5e0;--elev:#ffffff;--deep:#d5dde8;--viewer:#0b0f1a;--input:#ffffff;
--text:#1a202c;--muted:#4a5568;--faint:#5d6879;--line:#b6c1d0;--line2:#a3afc0;
--accent:#0077a8;--accent-h:#005f86;--on-accent:#ffffff;--green:#1b7f57;--orange:#b45309;--red:#c53030;--blue:#2563a8;--purple:#6d3fd1;--amber:#b45309;--pink:#be185d;
--btn:#cbd5e0;--btn-h:#b8c4d3;--sel:#0077a81f;--shadow:0 10px 30px #1a202c33}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;font:14px/1.4 "Segoe UI",system-ui,-apple-system,Roboto,sans-serif;background:var(--bg);color:var(--text);display:grid;grid-template-rows:48px minmax(0,1fr) 26px;overflow:hidden}
button,input,select,textarea{font:inherit;color:inherit}
:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.mono,kbd,code,.infobar,.statusbar{font-family:Consolas,"SF Mono",ui-monospace,Menlo,monospace}
[hidden]{display:none!important}
.ic{width:16px;height:16px;flex:none;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.ic.lg{width:22px;height:22px}

/* ---------- title bar + notebook tabs (FLIR: notebook tabs, cyan active) ---------- */
.titlebar{display:flex;align-items:stretch;background:var(--panel);border-bottom:1px solid var(--line);padding:0 12px;gap:18px;min-width:0}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;white-space:nowrap}
.brand svg{width:26px;height:26px}
.brand small{font-weight:600;font-size:11px;color:var(--orange);border:1px solid color-mix(in srgb,var(--orange) 45%,transparent);border-radius:99px;padding:1px 8px}
.excluded-row{opacity:.62}.excluded-row td:nth-child(5){text-decoration:line-through}
.tabs{display:flex;align-items:stretch;gap:2px;min-width:0;overflow-x:auto;scrollbar-width:none}
.tab{display:flex;align-items:center;gap:8px;padding:0 16px;background:transparent;border:0;border-bottom:3px solid transparent;color:var(--muted);cursor:pointer;font-weight:600;white-space:nowrap}
.tab:hover{color:var(--text);background:color-mix(in srgb,var(--card) 45%,transparent)}
.tab[aria-selected=true]{color:var(--accent);background:var(--card);border-bottom-color:var(--accent)}
[data-theme=light] .tab[aria-selected=true]{background:var(--bg)}
.tab .no{display:inline-grid;place-items:center;width:18px;height:18px;border-radius:50%;background:var(--line);color:var(--text);font-size:11px}
.tab[aria-selected=true] .no{background:var(--accent);color:var(--on-accent)}
.badge{font-size:11px;font-family:Consolas,monospace;background:var(--line);color:var(--text);border-radius:99px;padding:0 7px;min-width:20px;text-align:center}
.badge:empty{display:none}
.hdr-right{margin-left:auto;display:flex;align-items:center;gap:8px;color:var(--muted);font-size:12px;white-space:nowrap}
.dot{width:9px;height:9px;border-radius:50%;background:var(--faint)}
.dot.ok{background:var(--green);box-shadow:0 0 8px var(--green)}.dot.bad{background:var(--red);box-shadow:0 0 8px var(--red)}

/* ---------- buttons ---------- */
.btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;height:30px;padding:0 11px;border-radius:6px;border:1px solid transparent;background:var(--btn);color:var(--text);cursor:pointer;font-size:13px;font-weight:600;white-space:nowrap}
.btn:hover:not(:disabled){background:var(--btn-h)}
.btn:disabled{opacity:.45;cursor:not-allowed}
.btn.icon{width:30px;padding:0}
.btn.primary{background:var(--accent);color:var(--on-accent)}.btn.primary:hover:not(:disabled){background:var(--accent-h)}
.btn.success{background:color-mix(in srgb,var(--green) 22%,var(--btn));border-color:color-mix(in srgb,var(--green) 55%,transparent);color:var(--text)}
.btn.success:hover:not(:disabled){background:color-mix(in srgb,var(--green) 38%,var(--btn))}
.btn.danger{background:color-mix(in srgb,var(--red) 20%,var(--btn));border-color:color-mix(in srgb,var(--red) 50%,transparent)}
.btn.danger:hover:not(:disabled){background:color-mix(in srgb,var(--red) 36%,var(--btn))}
.btn.warn{background:color-mix(in srgb,var(--orange) 20%,var(--btn));border-color:color-mix(in srgb,var(--orange) 50%,transparent)}
.btn.ghost{background:transparent;border-color:var(--line2);color:var(--muted)}.btn.ghost:hover:not(:disabled){color:var(--text);background:var(--btn)}
.btn.sm{height:24px;padding:0 8px;font-size:12px}
.btn.lg{height:38px;padding:0 18px;font-size:14px}
.btn.block{width:100%}
.btn[aria-pressed=true]{background:var(--sel);border-color:var(--accent);color:var(--accent)}
.btn.link{background:none;border:0;color:var(--accent);padding:0 2px;height:auto;font-weight:500}
.spin{display:inline-block;width:12px;height:12px;border:2px solid #fff6;border-top-color:currentColor;border-radius:50%;animation:sp .7s linear infinite}
@keyframes sp{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){.spin{animation-duration:2.4s}*{scroll-behavior:auto!important}}

/* ---------- toolbar / infobar / statusbar (FLIR QC viewer pattern) ---------- */
.toolbar{display:flex;align-items:center;gap:6px 4px;flex-wrap:wrap;padding:6px 10px;background:var(--panel);border-bottom:1px solid var(--line)}
.grp{display:flex;align-items:center;gap:3px}
.sep{width:1px;align-self:stretch;min-height:20px;background:var(--line2);margin:0 7px}
.grow{flex:1}
.infobar{display:flex;align-items:center;gap:6px;min-height:30px;padding:3px 10px;background:var(--deep);font-size:12px;color:var(--muted);overflow:hidden}
.infobar .chips{display:flex;gap:6px;align-items:center;overflow-x:auto;scrollbar-width:none;flex:1;min-width:0}
.infobar .right{margin-left:auto;color:var(--green);font-weight:700;white-space:nowrap}
.chip{display:inline-flex;align-items:center;gap:6px;font-size:12px;background:var(--panel);border:1px solid var(--line);border-radius:99px;padding:1px 9px;color:var(--text);white-space:nowrap}
.chip.warn{border-color:color-mix(in srgb,var(--orange) 60%,transparent);color:var(--orange)}
.chip.good{border-color:color-mix(in srgb,var(--green) 60%,transparent);color:var(--green)}
.chip.bad{border-color:color-mix(in srgb,var(--red) 60%,transparent);color:var(--red)}
.chip b{font-weight:700}
.statusbar{display:flex;align-items:center;gap:18px;padding:0 12px;background:var(--panel);border-top:1px solid var(--line);font-size:11.5px;color:var(--faint);white-space:nowrap;overflow:hidden}
.statusbar #sbHint{flex:1;overflow:hidden;text-overflow:ellipsis}
.statusbar #sbL{color:#ffcc00}
[data-theme=light] .statusbar #sbL{color:var(--orange)}
.statusbar #sbR{color:var(--text)}

/* ---------- workspace shell ---------- */
#stage{min-height:0;position:relative}
.ws{display:none;height:100%;min-height:0;flex-direction:column}
.ws.active{display:flex}
.layout{flex:1;min-height:0;display:grid;grid-template-columns:var(--lw,264px) minmax(0,1fr) var(--rw,322px)}
.layout.hide-l{--lw:0px}.layout.hide-r{--rw:0px}
.layout.hide-l>.dock.l,.layout.hide-r>.dock.r{display:none}
.dock{background:var(--panel);overflow-y:auto;overflow-x:hidden;min-height:0;display:flex;flex-direction:column}
.dock.l{border-right:1px solid var(--line)}.dock.r{border-left:1px solid var(--line)}
.pn{border-bottom:1px solid var(--line)}
.pn>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:8px;padding:9px 12px;font-size:11px;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:var(--accent);user-select:none}
.pn>summary::-webkit-details-marker{display:none}
.pn>summary::after{content:"";margin-left:auto;width:7px;height:7px;border-right:2px solid var(--faint);border-bottom:2px solid var(--faint);transform:rotate(-45deg);transition:transform .15s}
.pn[open]>summary::after{transform:rotate(45deg)}
.pn>summary .sub{margin-left:6px;color:var(--faint);font-weight:500;letter-spacing:0;text-transform:none;font-size:11.5px}
.pn-b{padding:2px 12px 12px}
.pn.grow-pn{display:flex;flex-direction:column;min-height:0;flex:1}.pn.grow-pn[open]>.pn-b{flex:1;min-height:0;overflow:auto}
.viewer-col{display:flex;flex-direction:column;min-width:0;min-height:0}
.viewer{position:relative;flex:1;min-height:0;background:var(--viewer);overflow:hidden;touch-action:none}
.viewer canvas{position:absolute;left:0;top:0;transform-origin:0 0;cursor:crosshair;display:block;max-width:none}
.viewer.hand canvas{cursor:grab}.viewer.panning canvas,.viewer.panning{cursor:grabbing}
canvas.enh{filter:contrast(1.35) brightness(1.06) saturate(1.15)}
.hud{position:absolute;z-index:3;display:flex;gap:6px;align-items:center;pointer-events:none;font-size:12px}
.hud.tl{left:10px;top:10px;flex-wrap:wrap;max-width:calc(100% - 20px)}.hud.tr{right:10px;top:10px;pointer-events:auto}.hud.br{right:10px;bottom:10px}.hud.bl{left:10px;bottom:10px}
.hud .chip{background:#0d0d1acc;border-color:#ffffff30;color:#eee;backdrop-filter:blur(3px)}
.hud .chip.prompt{border-color:var(--accent);color:#7ff3f8}
.overlay{position:absolute;inset:0;z-index:4;display:grid;place-items:center;padding:20px;text-align:center}
.overlay.busy{background:#000c;color:#ddd}
.empty-card{max-width:440px;color:#cfd3e4}
.empty-card h2{margin:10px 0 6px;font-size:18px;color:#fff}
.empty-card p{margin:0 0 16px;color:#9aa3bd}
.empty-card .ic.lg{width:44px;height:44px;color:var(--accent)}
.empty-card .steps{display:flex;gap:6px;justify-content:center;flex-wrap:wrap;margin-top:14px;font-size:12px;color:#8d97b3}

/* ---------- forms ---------- */
label,.lab{display:block;font-size:12px;color:var(--muted);margin:10px 0 4px;font-weight:600}
.pn-b>label:first-child,.pn-b>.lab:first-child{margin-top:4px}
.hint{font-size:12px;color:var(--faint);margin-top:5px;line-height:1.4}
input,select,textarea{width:100%;height:32px;padding:0 9px;border-radius:6px;border:1px solid var(--line2);background:var(--input);color:var(--text);font-size:13px}
textarea{height:auto;padding:7px 9px}
input::placeholder{color:var(--faint)}
input[type=range]{padding:0;height:22px;accent-color:var(--accent);background:transparent;border:0}
input[type=checkbox]{width:auto;height:auto}
input:disabled{opacity:.5}
input[readonly]{opacity:.8}
.row{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.in-row{display:flex;gap:6px}.in-row>input{min-width:0}
.two-col{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.module-dim-card{padding:9px;border:1px solid var(--line2);border-radius:8px;background:var(--panel2,transparent)}
.module-dim-toggle{display:flex;align-items:center;gap:8px;margin:4px 0;color:var(--text);font-weight:600}
.module-dim-toggle input{flex:0 0 auto;width:16px;height:16px;accent-color:var(--accent)}
.module-dimension-rows{display:grid;gap:8px;margin-top:8px}
.module-dimension-row{display:grid;grid-template-columns:minmax(90px,1fr) minmax(80px,1fr) minmax(80px,1fr) auto;gap:6px;align-items:end;padding:8px;border:1px solid var(--line);border-radius:7px}
.module-dimension-row label{margin:0 0 4px;font-size:11px}
.module-dimension-row input{min-width:0}
@media(max-width:520px){.module-dimension-row{grid-template-columns:1fr 1fr}.module-dimension-row>div:first-child{grid-column:1/-1}}
.seg{display:flex;border:1px solid var(--line2);border-radius:7px;overflow:hidden}
.seg button{flex:1;height:30px;border:0;background:transparent;color:var(--muted);cursor:pointer;font-size:12.5px;font-weight:600;border-right:1px solid var(--line2);padding:0 6px}
.seg button:last-child{border-right:0}
.seg button:hover{background:var(--btn);color:var(--text)}
.seg button[aria-checked=true]{background:var(--accent);color:var(--on-accent)}
.seg.st button[data-v=confirmed][aria-checked=true]{background:var(--green);color:#03150f}
.seg.st button[data-v=rejected][aria-checked=true]{background:var(--red);color:#fff}
.seg.st button[data-v=needs_review][aria-checked=true]{background:var(--amber);color:#1b1200}
kbd{font-size:11px;background:var(--deep);border:1px solid var(--line2);border-bottom-width:2px;border-radius:4px;padding:0 5px;color:var(--muted)}
.btn kbd{margin-left:2px;opacity:.85;background:#0003;border-color:#fff2;color:inherit}

/* ---------- tables / lists / pills ---------- */
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:middle}
th{color:var(--faint);font-weight:700;font-size:11px;text-transform:uppercase;letter-spacing:.05em;position:sticky;top:0;background:var(--panel);z-index:1}
tr.clickable{cursor:pointer}tr.clickable:hover td{background:color-mix(in srgb,var(--card) 50%,transparent)}
tr.selected td{background:var(--sel);box-shadow:inset 2px 0 0 var(--accent)}
tr.selected td:not(:first-child){box-shadow:none}
.scroll{overflow:auto;min-height:0}
.empty{color:var(--faint);text-align:center;padding:16px 8px;font-size:13px}
.pill{display:inline-block;padding:1px 8px;border-radius:99px;font-size:11px;font-weight:700;white-space:nowrap}
.s-ok,.s-confirmed{background:color-mix(in srgb,var(--green) 18%,transparent);color:var(--green);border:1px solid color-mix(in srgb,var(--green) 45%,transparent)}
.s-warn,.s-needs_review,.s-unclassified{background:color-mix(in srgb,var(--amber) 18%,transparent);color:var(--amber);border:1px solid color-mix(in srgb,var(--amber) 45%,transparent)}
.s-err,.s-rejected{background:color-mix(in srgb,var(--red) 18%,transparent);color:var(--red);border:1px solid color-mix(in srgb,var(--red) 45%,transparent)}
.banner{margin-top:10px;padding:9px 12px;border-radius:8px;background:var(--deep);border:1px solid var(--line);font-size:13px;line-height:1.45}
.banner.warn{border-color:color-mix(in srgb,var(--orange) 55%,transparent);background:color-mix(in srgb,var(--orange) 10%,var(--deep))}
.banner.info{border-color:color-mix(in srgb,var(--blue) 55%,transparent);background:color-mix(in srgb,var(--blue) 10%,var(--deep))}
.sw{width:13px;height:13px;border-radius:4px;flex:none;border:1px solid #ffffff55;display:inline-block}
.lbl-chip{display:inline-flex;align-items:center;gap:6px}
.cls-h{font-size:11px;text-transform:uppercase;letter-spacing:.07em;color:var(--faint);padding:9px 4px 3px;font-weight:700}
.cls{display:flex;align-items:center;gap:9px;background:transparent;border:1px solid transparent;color:var(--text);padding:5px 7px;border-radius:7px;cursor:pointer;text-align:left;width:100%}
.cls:hover{background:color-mix(in srgb,var(--card) 55%,transparent)}
.cls.active{background:var(--sel);border-color:var(--accent)}
.cls-main{display:flex;flex-direction:column;min-width:0;flex:1}.cls-main b{font-weight:600;font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.cls-main small{color:var(--faint);font-size:11px}
.active-cls{display:flex;align-items:center;gap:10px;padding:9px 10px;border:1px solid var(--accent);background:var(--sel);border-radius:8px;margin-bottom:8px}
.active-cls .sw{width:20px;height:20px;border-radius:6px}
.active-cls small{display:block;color:var(--faint);font-size:11px;line-height:1.1}
.mini{display:block;width:100%;border:1px solid var(--line2);border-radius:6px;cursor:pointer;background:#000}
.legend{display:flex;gap:12px;flex-wrap:wrap;font-size:11.5px;color:var(--muted);margin-top:6px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:-1px}

/* ---------- training sub-tabs and metrics ---------- */
.subtabs{display:flex;gap:6px;border-bottom:1px solid var(--line);margin:0 0 14px;padding-bottom:8px}
.subtab{border:1px solid var(--line);border-radius:6px;background:var(--panel);color:var(--muted);padding:6px 12px;cursor:pointer;font-weight:600}
.subtab[aria-selected=true]{background:var(--sel);border-color:var(--accent);color:var(--accent)}
.metric-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.metric-canvas{width:100%;height:230px;display:block;background:var(--deep);border:1px solid var(--line);border-radius:8px}
.dataset-summary{max-height:220px;overflow:auto}
@media(max-width:780px){.metric-grid{grid-template-columns:1fr}}

/* ---------- pages (projects / training) ---------- */
.page{overflow:auto}
.page-in{max-width:1180px;width:100%;margin:0 auto;padding:22px 22px 40px}
.page h1{margin:0 0 4px;font-size:22px}
.page .lead{margin:0 0 18px;color:var(--muted);max-width:760px}
.cardx{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin-bottom:14px}
.cardx h2{margin:0 0 10px;font-size:13px;letter-spacing:.06em;text-transform:uppercase;color:var(--accent);display:flex;align-items:center;gap:8px}
.cardx h2 .sp{margin-left:auto;text-transform:none;letter-spacing:0;font-weight:500;color:var(--faint);font-size:12px}
.pipeline{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin-bottom:14px;position:relative}
.step-card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px;display:flex;flex-direction:column;gap:8px;position:relative}
.step-card:hover{border-color:var(--accent)}
.step-card .num{width:28px;height:28px;border-radius:50%;background:var(--accent);color:var(--on-accent);display:grid;place-items:center;font-weight:800}
.step-card h3{margin:2px 0 0;font-size:16px;display:flex;align-items:center;gap:8px}
.step-card p{margin:0;color:var(--muted);font-size:13px;flex:1}
.step-card .meta{font-family:Consolas,monospace;font-size:12px;color:var(--faint);min-height:18px}
.split-page{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,1fr);gap:14px;align-items:start}
.console{background:#05070f;border:1px solid var(--line);border-radius:8px;height:280px;overflow:auto;padding:8px 10px;font:12px/1.55 Consolas,monospace;color:#cbd2e6}
.console .ln{display:flex;gap:10px}.console time{color:#5f6b8a;flex:none}
.console .ln.ok span{color:var(--green)}.console .ln.err span{color:#ff7a59}.console .ln.warn span{color:var(--orange)}
.bar{height:6px;border-radius:99px;background:var(--deep);overflow:hidden;margin:10px 0}
.bar>i{display:block;height:100%;width:0;background:var(--accent);transition:width .2s}
.bar.indet>i{width:35%;animation:ind 1.3s ease-in-out infinite}
@keyframes ind{0%{margin-left:-35%}100%{margin-left:100%}}
.tree{font:12px/1.6 Consolas,monospace;color:var(--muted);background:var(--deep);border:1px solid var(--line);border-radius:8px;padding:10px 12px;white-space:pre;overflow:auto}
.tree b{color:var(--accent);font-weight:600}
.statline{display:flex;gap:8px;flex-wrap:wrap}
.stat{flex:1;min-width:84px;background:var(--deep);border:1px solid var(--line);border-radius:8px;padding:6px 10px}
.stat b{display:block;font-size:18px}.stat span{font-size:11px;color:var(--faint);text-transform:uppercase;letter-spacing:.05em}

/* ---------- toasts / dialogs ---------- */
#toasts{position:fixed;right:14px;bottom:38px;display:flex;flex-direction:column;gap:8px;z-index:60;max-width:420px;pointer-events:none}
.toast{background:var(--elev);border:1px solid var(--line2);border-left:4px solid var(--blue);padding:9px 13px;border-radius:8px;box-shadow:var(--shadow);font-size:13px}
.toast.ok{border-left-color:var(--green)}.toast.warn{border-left-color:var(--orange)}.toast.err{border-left-color:var(--red)}
dialog{background:var(--elev);color:var(--text);border:1px solid var(--line2);border-radius:12px;padding:0;max-width:640px;width:94vw;box-shadow:var(--shadow)}
dialog::backdrop{background:#000a}
.dlg-h{display:flex;align-items:center;gap:8px;padding:14px 18px;border-bottom:1px solid var(--line);font-weight:700;font-size:15px}
.dlg-h .btn{margin-left:auto}
.dlg-b{padding:6px 18px 14px}.dlg-f{padding:12px 18px;border-top:1px solid var(--line);display:flex;gap:8px;justify-content:flex-end}
.keys{display:grid;grid-template-columns:1fr 1fr;gap:0 26px}
.keys h4{grid-column:1/-1;margin:14px 0 4px;color:var(--accent);font-size:12px;letter-spacing:.07em;text-transform:uppercase}
.keys div{display:flex;justify-content:space-between;gap:10px;padding:3px 0;border-bottom:1px dashed var(--line);font-size:13px}


/* ---------- settings rows / inspector (v1.2) ---------- */
.prm{display:grid;grid-template-columns:minmax(150px,210px) minmax(130px,220px) minmax(0,1fr);gap:4px 14px;align-items:center;padding:5px 0;border-bottom:1px dashed var(--line)}
.prm:last-child{border-bottom:0}
.prm>label{margin:0;color:var(--text);font-weight:600}
.prm .h{font-size:12px;color:var(--faint)}
.prm input[type=checkbox]{justify-self:start;width:17px;height:17px;accent-color:var(--accent)}
.prm input[type=color]{padding:2px;height:30px;width:70px;cursor:pointer}
.tag{display:inline-block;font-size:10px;font-weight:600;padding:0 6px;border-radius:99px;border:1px solid var(--line2);color:var(--faint);margin-left:6px;letter-spacing:.02em;vertical-align:1px}
.tag.nw{border-color:color-mix(in srgb,var(--orange) 55%,transparent);color:var(--orange)}
.presets{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:6px}
.cardx>details.pn{border:1px solid var(--line);border-radius:8px;margin-bottom:8px;background:color-mix(in srgb,var(--deep) 45%,transparent)}
.cardx>details.pn:last-child{margin-bottom:0}
.layout.two{grid-template-columns:minmax(0,1fr) var(--rw,380px)}
.layout.two.hide-r{--rw:0px}
tr.selected{background:var(--sel)}
.itbl tbody tr{cursor:pointer}
.itbl td.n{font-family:Consolas,monospace;color:var(--faint)}
textarea.lbl{height:170px;font:12.5px/1.5 Consolas,monospace;resize:vertical;white-space:pre}
.lblerr{color:var(--red);font-size:12px;margin-top:6px;white-space:pre-wrap}
.viewer.draw canvas{cursor:crosshair}.viewer.sel canvas{cursor:default}
@media (max-width:900px){.prm{grid-template-columns:1fr}}

/* ---------- responsive ---------- */
@media (max-width:1180px){.layout{--lw:230px;--rw:290px}.pipeline{grid-template-columns:1fr}.split-page{grid-template-columns:1fr}}
@media (max-width:900px){
 body{overflow:auto;grid-template-rows:auto minmax(0,1fr) 26px}
 .titlebar{flex-wrap:wrap;padding:6px 10px;gap:6px}.hdr-right .hide-s{display:none}.tab{padding:8px 11px}
 .ws.active{overflow:auto}
 .layout{display:flex;flex-direction:column}
 .viewer-col{order:-1;height:62vh;flex:none}
 .dock{border:0!important;overflow:visible}.layout.hide-l>.dock.l,.layout.hide-r>.dock.r{display:none}
}

.native-tile-dialog{width:min(96vw,1800px);height:min(94vh,1100px);max-width:none;max-height:none;padding:0;border:1px solid var(--line);border-radius:12px;background:var(--panel);color:var(--text);box-shadow:var(--shadow)}
.native-tile-dialog::backdrop{background:#050914dd;backdrop-filter:blur(3px)}
.native-tile-shell{height:100%;display:grid;grid-template-rows:auto minmax(0,1fr)}
.native-tile-header{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 14px;border-bottom:1px solid var(--line);background:var(--panel)}
.native-tile-stage{position:relative;min-height:0;background:#080b12;overflow:hidden}
#nativeTileCanvas{display:block;width:100%;height:100%;touch-action:none;cursor:grab}
#nativeTileCanvas.dragging{cursor:grabbing}
.native-tile-help{position:absolute;left:12px;bottom:10px;max-width:calc(100% - 24px);padding:5px 9px;border-radius:6px;background:#101827dd;color:#fff;font-size:12px;pointer-events:none}
@media(max-width:700px){.native-tile-header{align-items:flex-start;flex-direction:column}.native-tile-dialog{width:100vw;height:100vh;border-radius:0}}
</style>
</head>
<body>
<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
<symbol id="i-home" viewBox="0 0 24 24"><path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/></symbol>
<symbol id="i-tag" viewBox="0 0 24 24"><path d="M20.6 13.4l-7.2 7.2a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z"/><circle cx="7.5" cy="7.5" r="1.3"/></symbol>
<symbol id="i-cpu" viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="1.5"/><rect x="9.5" y="9.5" width="5" height="5"/><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/></symbol>
<symbol id="i-scan" viewBox="0 0 24 24"><path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2"/><circle cx="12" cy="12" r="3.2"/></symbol>
<symbol id="i-folder" viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></symbol>
<symbol id="i-prev" viewBox="0 0 24 24"><path d="M15 6l-6 6 6 6"/></symbol>
<symbol id="i-next" viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></symbol>
<symbol id="i-skip" viewBox="0 0 24 24"><path d="M5 5l7 7-7 7"/><path d="M13 5l7 7-7 7"/></symbol>
<symbol id="i-check" viewBox="0 0 24 24"><path d="M5 12l4.5 4.5L19 7"/></symbol>
<symbol id="i-x" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></symbol>
<symbol id="i-help" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7M12 17h.01"/></symbol>
<symbol id="i-undo" viewBox="0 0 24 24"><path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/></symbol>
<symbol id="i-trash" viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></symbol>
<symbol id="i-paste" viewBox="0 0 24 24"><rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V3h6v1"/><path d="M9 12h6M9 16h6"/></symbol>
<symbol id="i-copy" viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/></symbol>
<symbol id="i-save" viewBox="0 0 24 24"><path d="M5 3h11l3 3v15H5z"/><path d="M8 3v6h8V3M8 21v-7h8v7"/></symbol>
<symbol id="i-download" viewBox="0 0 24 24"><path d="M12 4v11M7 11l5 5 5-5M5 20h14"/></symbol>
<symbol id="i-upload" viewBox="0 0 24 24"><path d="M12 16V5M7 9l5-5 5 5M5 20h14"/></symbol>
<symbol id="i-move" viewBox="0 0 24 24"><path d="M12 3v18M3 12h18M12 3l-3 3M12 3l3 3M12 21l-3-3M12 21l3-3M3 12l3-3M3 12l3 3M21 12l-3-3M21 12l-3 3"/></symbol>
<symbol id="i-zin" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M8 11h6M11 8v6"/></symbol>
<symbol id="i-zout" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M8 11h6"/></symbol>
<symbol id="i-fit" viewBox="0 0 24 24"><path d="M4 9V5h4M20 9V5h-4M4 15v4h4M20 15v4h-4"/></symbol>
<symbol id="i-eye" viewBox="0 0 24 24"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></symbol>
<symbol id="i-contrast" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor"/></symbol>
<symbol id="i-box" viewBox="0 0 24 24"><path d="M12 3l9 9-9 9-9-9z"/></symbol>
<symbol id="i-sun" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></symbol>
<symbol id="i-moon" viewBox="0 0 24 24"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></symbol>
<symbol id="i-kbd" viewBox="0 0 24 24"><rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/></symbol>
<symbol id="i-play" viewBox="0 0 24 24"><path d="M7 4l13 8-13 8z"/></symbol>
<symbol id="i-pl" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></symbol>
<symbol id="i-pr" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16"/></symbol>
<symbol id="i-refresh" viewBox="0 0 24 24"><path d="M20 11a8 8 0 0 0-14.5-4M4 4v4h4M4 13a8 8 0 0 0 14.5 4M20 20v-4h-4"/></symbol>
<symbol id="i-gear" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3h0a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5h0a1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8v0a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></symbol>
<symbol id="i-rect" viewBox="0 0 24 24"><rect x="4" y="6" width="16" height="12" rx="1"/></symbol>
<symbol id="i-cursor" viewBox="0 0 24 24"><path d="M5 3l14 8-6 2-2 6z"/></symbol>
<symbol id="i-search" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/></symbol>
<symbol id="i-flag" viewBox="0 0 24 24"><path d="M5 21V4M5 4h11l-2 4 2 4H5"/></symbol>
<symbol id="i-target" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/></symbol>
<symbol id="i-file" viewBox="0 0 24 24"><path d="M6 3h8l5 5v13H6z"/><path d="M14 3v5h5"/></symbol>
</defs></svg>
<header class="titlebar">
  <div class="brand"><svg viewBox="0 0 32 32" aria-hidden="true"><defs><linearGradient id="lg" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="#00adb5"/><stop offset=".55" stop-color="#ffa41b"/><stop offset="1" stop-color="#ff5722"/></linearGradient></defs><rect x="2" y="2" width="28" height="28" rx="6" fill="url(#lg)"/><path d="M2 12h28M2 21h28M11 2v28M21 2v28" stroke="#0d0d1a" stroke-opacity=".45" stroke-width="1.4"/></svg><span>Solar PV Thermography Detection App</span><small class="hide-s">YOLO26-OBB · local</small></div>
  <nav class="tabs" role="tablist" aria-label="Workspaces">
    <button class="tab" role="tab" data-tab="projects"><svg class="ic"><use href="#i-home"/></svg>Projects</button>
    <button class="tab" role="tab" data-tab="annotate"><svg class="ic"><use href="#i-tag"/></svg>Annotate<span class="badge" id="bAnnot"></span></button>
    <button class="tab" role="tab" data-tab="dataset"><svg class="ic"><use href="#i-layers"/></svg>Make Dataset</button>
    <button class="tab" role="tab" data-tab="training"><svg class="ic"><use href="#i-cpu"/></svg>Train</button>
    <button class="tab" role="tab" data-tab="detection"><svg class="ic"><use href="#i-scan"/></svg>Detect &amp; Review<span class="badge" id="bDet"></span></button>
    <button class="tab" role="tab" data-tab="inspector"><svg class="ic"><use href="#i-search"/></svg>Label Inspector</button>
    <button class="tab" role="tab" data-tab="settings"><svg class="ic"><use href="#i-gear"/></svg>Settings</button>
  </nav>
  <div class="hdr-right">
    <span class="dot" id="healthDot"></span><span id="healthTxt" class="hide-s">Connecting…</span>
    <button class="btn icon ghost" id="btnSettingsQuick" onclick="showTab('settings')" title="Open Global Settings" aria-label="Open Global Settings"><svg class="ic"><use href="#i-gear"/></svg></button>
    <button class="btn icon ghost" id="btnTheme" onclick="toggleTheme()" title="Switch dark / light theme" aria-label="Switch theme"><svg class="ic"><use href="#i-sun"/></svg></button>
    <button class="btn ghost" onclick="$('help').showModal()" title="Keyboard shortcuts (? or F1)"><svg class="ic"><use href="#i-kbd"/></svg><span class="hide-s">Shortcuts</span></button>
  </div>
</header>

<div id="stage">

<!-- ================= PROJECTS ================= -->
<section id="tab-projects" class="ws page" role="tabpanel">
 <div class="page-in">
  <h1>Projects</h1>
  <p class="lead">Annotate drone thermal imagery, train a selectable YOLO26-OBB detector, then review every detection. Work left to right; everything runs locally on this computer.</p>
  <div class="pipeline">
    <article class="step-card"><span class="num">1</span><h3><svg class="ic lg"><use href="#i-tag"/></svg>Annotate</h3>
      <p>Cut an orthomosaic into the same overlapping tiles the detector uses, then draw oriented boxes at native resolution.</p>
      <div class="meta" id="pipeAnnot">No source loaded</div>
      <button class="btn primary" onclick="showTab('annotate')">Open annotation workspace</button></article>
    <article class="step-card"><span class="num">2</span><h3><svg class="ic lg"><use href="#i-cpu"/></svg>Train</h3>
      <p>Fine-tune YOLO26-OBB on the dataset you exported. Pick the model, tile profile, epochs and batch size.</p>
      <div class="meta" id="pipeTrain">No dataset selected</div>
      <button class="btn primary" onclick="showTab('training')">Open training workspace</button></article>
    <article class="step-card"><span class="num">3</span><h3><svg class="ic lg"><use href="#i-scan"/></svg>Detect &amp; Review</h3>
      <p>Run the detector on an asset, then confirm, reject or grade every finding. Nothing is final until you review it.</p>
      <div class="meta" id="pipeDet">No detections yet</div>
      <button class="btn primary" onclick="showTab('detection')">Open review workspace</button></article>
  </div>
  <div class="split-page">
    <div class="cardx"><h2>New project</h2>
      <label for="projName" style="margin-top:0">Project name</label>
      <div class="in-row"><input id="projName" placeholder="e.g. Site_Alpha_PV_2026" maxlength="160" /><button class="btn primary" id="btnCreateProj" onclick="createProject()">Create</button></div>
      <div class="hint">Projects keep runs and settings in the local database.</div></div>
    <div class="cardx"><h2>Your projects <span class="sp"><button class="btn sm ghost" onclick="loadProjects()"><svg class="ic"><use href="#i-refresh"/></svg>Refresh</button></span></h2>
      <div class="scroll" style="max-height:340px"><table><thead><tr><th>Name</th><th>Profile</th><th>Created</th><th>ID</th></tr></thead>
      <tbody id="projectsTable"><tr><td colspan="4" class="empty">Loading…</td></tr></tbody></table></div></div>
  </div>
 </div>
</section>

<!-- ================= ANNOTATE ================= -->
<section id="tab-annotate" class="ws" role="tabpanel">
  <div class="toolbar" role="toolbar" aria-label="Annotation tools">
    <div class="grp"><button class="btn" onclick="openSource()" title="Open an orthomosaic or thermal image"><svg class="ic"><use href="#i-folder"/></svg>Open source…</button></div>
    <i class="sep"></i>
    <div class="grp" aria-label="Navigate tiles">
      <button class="btn icon" onclick="stepTile(-1)" title="Previous tile (←)" aria-label="Previous tile"><svg class="ic"><use href="#i-prev"/></svg></button>
      <button class="btn icon" onclick="stepTile(1)" title="Next tile (→)" aria-label="Next tile"><svg class="ic"><use href="#i-next"/></svg></button>
      <button class="btn" onclick="nextUnreviewed()" title="Jump to next unreviewed tile (N)"><svg class="ic"><use href="#i-skip"/></svg>Next unreviewed</button>
      <button class="btn success" onclick="markReviewed()" title="Mark this tile reviewed and go to the next (Enter)"><svg class="ic"><use href="#i-check"/></svg>Mark reviewed</button>
    </div>
    <i class="sep"></i>
    <div class="grp" aria-label="Edit labels">
      <button class="btn icon" onclick="undoA()" title="Undo point / last label (Ctrl+Z)" aria-label="Undo"><svg class="ic"><use href="#i-undo"/></svg></button>
      <button class="btn icon" onclick="EA.copy()" title="Copy selected label (Ctrl+C)" aria-label="Copy label"><svg class="ic"><use href="#i-copy"/></svg></button>
      <button class="btn icon" onclick="EA.paste()" title="Paste label at the cursor (Ctrl+V)" aria-label="Paste label"><svg class="ic"><use href="#i-paste"/></svg></button>
      <button class="btn" style="padding:0 8px" onclick="dupLabel()" title="Duplicate selected label (D)" aria-label="Duplicate label">Dup</button>
      <button class="btn icon" id="tgPolyA" aria-pressed="false" onclick="toggleA('poly')" title="Oriented 4-corner mode (O): click four corners instead of dragging a box" aria-label="Oriented 4-corner mode"><svg class="ic"><use href="#i-rect"/></svg></button>
      <button class="btn icon" onclick="delSelected()" title="Delete selected label (Del)" aria-label="Delete label"><svg class="ic"><use href="#i-trash"/></svg></button>
      <button class="btn icon danger" onclick="clearAllAnnots()" title="Clear all labels" aria-label="Clear all labels"><svg class="ic"><use href="#i-x"/></svg></button>
    </div>
    <i class="sep"></i>
    <div class="grp" aria-label="View">
      <button class="btn icon" onclick="VA.fit()" title="Fit to window (0)" aria-label="Fit"><svg class="ic"><use href="#i-fit"/></svg></button>
      <button class="btn" style="padding:0 7px" onclick="VA.actual()" title="Actual pixels (1:1)">1:1</button>
      <button class="btn icon" onclick="VA.zoomBy(0.8)" title="Zoom out (−)" aria-label="Zoom out"><svg class="ic"><use href="#i-zout"/></svg></button>
      <button class="btn icon" onclick="VA.zoomBy(1.25)" title="Zoom in (+)" aria-label="Zoom in"><svg class="ic"><use href="#i-zin"/></svg></button>
      <button class="btn icon" id="handA" aria-pressed="false" onclick="toggleHand('A')" title="Pan tool (H). Middle or right mouse drag also pans." aria-label="Pan tool"><svg class="ic"><use href="#i-move"/></svg></button>
    </div>
    <i class="sep"></i>
    <div class="grp" aria-label="Overlays">
      <button class="btn icon" id="tgBoxesA" aria-pressed="true" onclick="toggleA('boxes')" title="Show label boxes (B)" aria-label="Show label boxes"><svg class="ic"><use href="#i-box"/></svg></button>
      <button class="btn icon" id="tgNamesA" aria-pressed="true" onclick="toggleA('names')" title="Show label names (L)" aria-label="Show label names"><svg class="ic"><use href="#i-tag"/></svg></button>
      <button class="btn icon" id="tgEnhA" aria-pressed="false" onclick="toggleA('enh')" title="Enhance contrast — display only, labels and exports are unaffected (C)" aria-label="Enhance contrast"><svg class="ic"><use href="#i-contrast"/></svg></button>
    </div>
    <span class="grow"></span>
    <div class="grp">
      <button class="btn icon ghost" onclick="toggleDock('annot','l')" title="Show / hide class panel" aria-label="Toggle class panel"><svg class="ic"><use href="#i-pl"/></svg></button>
      <button class="btn icon ghost" onclick="toggleDock('annot','r')" title="Show / hide tile map and labels" aria-label="Toggle labels panel"><svg class="ic"><use href="#i-pr"/></svg></button>
      <i class="sep"></i>
      <button class="btn icon" onclick="saveSession()" title="Save annotation session (JSON)" aria-label="Save session"><svg class="ic"><use href="#i-save"/></svg></button>
      <button class="btn icon" onclick="$('sessionFile').click()" title="Open a saved session" aria-label="Open session"><svg class="ic"><use href="#i-upload"/></svg></button>
      <input id="sessionFile" type="file" accept="application/json,.json" style="display:none" onchange="openSession(this)" />
      <button class="btn primary" id="btnExport" onclick="exportDataset()" title="Export YOLO-OBB dataset"><svg class="ic"><use href="#i-download"/></svg>Export dataset</button>
    </div>
  </div>
  <div class="infobar"><div class="chips" id="assetInfo"><span style="color:var(--faint)">No source loaded</span></div><span class="right" id="annotStatus"></span></div>
  <div class="layout" id="lay-annot">
    <aside class="dock l" aria-label="Pattern classes">
      <details class="pn grow-pn" open><summary>Pattern class<span class="sub" id="taxInfo"></span></summary>
        <div class="pn-b">
          <div class="active-cls" id="activeCls"></div>
          <input id="classSearch" placeholder="Search class name or ID…" oninput="renderClasses()" aria-label="Search classes" />
          <div id="classList" style="margin-top:6px"></div>
        </div></details>
    </aside>
    <div class="viewer-col">
      <div class="viewer" id="annotWrap">
        <canvas id="annotCanvas" width="640" height="512"></canvas>
        <div class="hud tl"><span class="chip" id="tileId">—</span><span class="chip prompt" id="annotHint">Open a source to begin</span></div>
        <div class="hud br"><span class="chip" id="zoomA">100%</span></div>
        <div class="overlay" id="annotEmpty"><div class="empty-card"><svg class="ic lg"><use href="#i-tag"/></svg><h2>Open an orthomosaic or thermal image</h2>
          <p>It is cut into overlapping tiles identical to what the detector sees. Pick a class, drag a box around each object, mark each tile reviewed.</p>
          <button class="btn primary lg" onclick="openSource()"><svg class="ic"><use href="#i-folder"/></svg>Open source…</button>
          <div class="steps"><span>① Open</span><span>② Pick class</span><span>③ Drag boxes</span><span>④ Mark reviewed</span><span>⑤ Export</span></div></div></div>
        <div class="overlay busy" id="annotBusy" hidden><span class="spin"></span>&nbsp; Loading tile…</div>
      </div>
    </div>
    <aside class="dock r" aria-label="Tile map and labels">
      <details class="pn" open><summary>Tile map<span class="sub" id="miniInfo"></span></summary><div class="pn-b">
        <canvas class="mini" id="mini" width="300" height="160" aria-label="Tile map. Click to jump to a tile."></canvas>
        <div class="legend"><span><i style="background:#f97316"></i>labelled</span><span><i style="background:#10b981"></i>reviewed</span><span><i style="background:#fff"></i>current</span></div></div></details>
      <details class="pn grow-pn" open><summary>Labels <span class="badge" id="annotCount">0</span></summary><div class="pn-b">
        <div class="row" id="classTally" style="margin-bottom:6px"></div>
        <div class="scroll" style="max-height:34vh"><table><tbody id="annotTable"><tr><td class="empty">No labels yet.</td></tr></tbody></table></div></div></details>
      <details class="pn"><summary>Export result</summary><div class="pn-b">
        <div class="hint" style="margin-top:0">Dataset = per-tile images + labels, <code>data.yaml</code>, class-ID mapping and a provenance manifest. Empty tiles become negatives only if marked reviewed.</div>
        <div id="exportOut"></div></div></details>
    </aside>
  </div>
</section>

<!-- ================= MAKE DATASET ================= -->
<section id="tab-dataset" class="ws page" role="tabpanel">
 <div class="page-in">
  <h1>Make Dataset</h1>
  <p class="lead">Create YOLO-OBB training tiles from a georeferenced orthomosaic and an issue GeoJSON. Each issue feature is kept as its own label instance, including neighbouring features.</p>
  <div class="split-page">
   <div class="cardx">
    <h2><span class="num pill s-ok">1</span>Input data</h2>
    <label for="mdInputMode" style="margin-top:0">Dataset creation mode</label>
    <select id="mdInputMode" onchange="datasetInputMode()"><option value="single" selected>One orthomosaic + one issue GeoJSON</option><option value="folder">Selected folder containing multiple subfolders</option></select>
    <label for="mdModuleType">PV module technology</label>
    <select id="mdModuleType" required>
     <option value="">Auto-detect from poly / thin_film folder names</option>
     <option value="crystalline_silicon">Poly / crystalline silicon</option>
     <option value="thin_film">Thin-film</option>
     <option value="other">Other / unknown</option>
    </select>
    <div class="hint">For a mixed-technology source tree, keep each site under its own <code>poly</code> or <code>thin_film</code> subfolder. When folder names do not identify the technology, choose a default here. Output datasets are always separated under <code>Datasets\\poly</code>, <code>Datasets\\thin_film</code> or <code>Datasets\\other</code>; mixed datasets are never created.</div>
    <div id="mdSingleInputs">
     <label for="mdRaster">Orthomosaic GeoTIFF</label>
     <div class="in-row"><input id="mdRaster" placeholder="Select georeferenced .tif / .tiff…" /><button class="btn" onclick="browseInto('mdRaster','file','Select Orthomosaic GeoTIFF')"><svg class="ic"><use href="#i-folder"/></svg>Browse…</button></div>
     <label for="mdGeojson">Issues GeoJSON</label>
     <div class="in-row"><input id="mdGeojson" placeholder="Select issue polygons .json / .geojson…" /><button class="btn" onclick="browseInto('mdGeojson','file','Select Issues GeoJSON')"><svg class="ic"><use href="#i-folder"/></svg>Browse…</button></div>
    </div>
    <div id="mdFolderInputs" hidden>
     <label for="mdSourceRoot">Parent folder containing orthomosaic / JSON subfolders</label>
     <div class="in-row"><input id="mdSourceRoot" placeholder="Select the parent folder containing the site folders…" /><button class="btn" onclick="browseInto('mdSourceRoot','dir','Select Source Parent Folder')"><svg class="ic"><use href="#i-folder"/></svg>Browse…</button></div>
     <div class="hint">The app searches this folder recursively. Each source folder must contain a GeoTIFF and an issue JSON/GeoJSON FeatureCollection. A unique pair is matched automatically; ambiguous folders are reported and never guessed.</div>
    </div>
    <label for="mdGeojsonCrs">Issue GeoJSON source CRS (optional)</label><input id="mdGeojsonCrs" placeholder="Auto-detect / EPSG:4326 by default" />
    <div class="hint">Issue geometry is transformed into the orthomosaic's native CRS before pixel conversion. The output PNG tiles receive matching .pgw and .prj sidecars.</div>
    <label for="mdOut">Output parent folder</label>
    <div class="in-row"><input id="mdOut" placeholder="Choose where the dataset folder(s) will be created…" /><button class="btn" onclick="browseInto('mdOut','dir','Select Dataset Output Folder')"><svg class="ic"><use href="#i-folder"/></svg>Browse…</button></div>
   </div>
   <div class="cardx">
    <h2><span class="num pill s-ok">2</span>Tile settings</h2>
    <label for="mdTileProfile" style="margin-top:0">Tile profile</label>
    <select id="mdTileProfile"><option value="1024x1024" selected>1024 × 1024 (default; YOLO26-OBB)</option><option value="640x512">640 × 512 (H20T native profile)</option><option value="1280x1024">1280 × 1024 (H30T native)</option></select>
    <label for="mdOverlap">Tile overlap (%)</label><input id="mdOverlap" type="number" min="0" max="80" step="5" value="20" />
    <label class="check" style="margin-top:12px"><input id="mdMapHotspot" type="checkbox" /> Map selected source classes to Hotspot</label>
    <div class="hint">Optional label consolidation only; image pixels, geometry, GSD and tile dimensions are unchanged. Maps Suspected Soiling, Dirt, Vegetation, Single Cell Hotspot, Multicell Hotspot, Shadow, Suspected Hotspot, Cracked Modules, Shade Induced Hotspot and Junction Box Hot to the existing Hotspot class. Coldspot is not included.
    </div>
    <p class="hint">Only tiles with fully in-bounds issue labels are exported. Add background images explicitly under Train → Negative Samples.</p>
    <div class="hint">Each feature must use a configured class_name/class_id. All 41 classes are written to data.yaml in stable class-ID order, even when some are absent. Adjacent issues remain separate classified instances. Background negatives are optional to control dataset size.</div>
    <button class="btn primary lg block" id="btnMakeDataset" onclick="makeDataset()" style="margin-top:16px"><svg class="ic"><use href="#i-play"/></svg>Build dataset</button>
   </div>
  </div>
  <div class="cardx"><h2>Build result</h2><div id="mdResult" class="hint">No dataset has been created in this session.</div></div>
 </div>
</section>

<!-- ================= TRAIN ================= -->
<section id="tab-training" class="ws page" role="tabpanel">
 <div class="page-in">
  <h1>Model training</h1>
  <p class="lead">Select one parent folder containing one or more dataset folders. Before creating the train/validation split, the app automatically removes OBB labels extending outside image boundaries. Original label files and any images left without valid boxes are backed up under each dataset's _label_backups folder.</p>
  <div class="subtabs" role="tablist" aria-label="Training views">
   <button class="subtab" id="trainSubTab" aria-selected="true" onclick="showTrainSubtab('train')">Training</button>
   <button class="subtab" id="negativeSamplesSubTab" aria-selected="false" onclick="showTrainSubtab('negative')">Negative Samples</button>
   <button class="subtab" id="metricsSubTab" aria-selected="false" onclick="showTrainSubtab('metrics')">Metrics</button>
  </div>
  <div id="trainingView">
   <div class="split-page">
    <div>
     <div class="cardx"><h2><span class="num pill s-ok">1</span>Dataset parent folder</h2>
      <label for="datasetParent" style="margin-top:0">Parent folder containing dataset folders</label>
      <div class="in-row"><input id="datasetParent" placeholder="Select the parent folder…" /><button class="btn" onclick="browseInto('datasetParent','dir','Select Dataset Parent Folder')"><svg class="ic"><use href="#i-folder"/></svg>Browse…</button></div>
      <div class="hint">Select the original <b>Training Data\Datasets</b> folder or a specific site dataset folder. Do not select <code>Files\cache\datasets\virtual_merge_...</code>; those folders are temporary and are rebuilt automatically for each training run.</div>
      <div class="row" style="margin-top:10px;align-items:end"><div style="min-width:130px"><label for="valFraction" style="margin:0">Validation fraction</label><select id="valFraction" style="max-width:130px"><option value="0.2" selected>20% validation</option><option value="0.15">15% validation</option><option value="0.1">10% validation</option></select></div><div style="min-width:220px;flex:1"><label for="splitStrategy" style="margin:0">Virtual split strategy</label><select id="splitStrategy"><option value="image" selected>Image-level (within folders)</option><option value="source_folder">Source-folder holdout</option></select></div><button class="btn" id="btnScanDatasets" onclick="prepareTrainingDataset()">Scan &amp; prepare</button></div>
      <label class="check" style="margin-top:10px"><input id="includeReviewedMissedIssues" type="checkbox" /> Include Reviewed Missed Issues in training (training-only; never validation)</label>
      <div class="hint">This opt-in adds reviewer-drawn missed issues from Detect &amp; Review using the existing annotation exporter and dataset builder. Changing it requires a new Scan &amp; prepare so the virtual split is rebuilt.</div>
      <div class="hint">Choose separately for each run. <b>Image-level:</b> each source folder contributes images to both train and validation; useful when you have only one source folder, but overlapping tiles can leak spatial context. <b>Source-folder holdout:</b> entire dataset folders go to either train or validation; stronger separation, but requires at least two eligible folders. The app keeps any folder with an active class not represented in another folder in training. Folder-level class masks are still derived automatically and work with either split. Mosaic/MixUp/CutMix only mix sources with matching masks.</div>
      <div id="datasetScan" class="dataset-summary hint">Select a parent folder and scan it to inspect the datasets.</div>
      <button class="btn link" id="useLastExport" style="display:none;margin-top:6px" onclick="useLastExport()">Use the dataset I just exported</button>
     </div>
     <div class="cardx"><h2><span class="num pill s-ok">2</span>Tile size &amp; run</h2>
      <label for="tileProfile" style="margin-top:0">Native tile profile</label><select id="tileProfile"><option value="512x640" selected>640×512 (default; H20T profile)</option><option value="1024x1024">1024×1024 (square profile)</option><option value="1024x1280">1280×1024 (H30T native)</option></select>
      <div class="hint" id="trainSummary">Training settings are loaded from Training Parameters below and auto-saved.</div></div>
     <button class="btn primary lg block" id="btnTrain" onclick="startTraining()"><svg class="ic"><use href="#i-play"/></svg>Start training</button>
     <button class="btn block" id="btnCancelTraining" onclick="cancelTraining()" disabled style="margin-top:7px">Cancel training safely</button>
    </div>
    <div>
     <div class="cardx"><h2><span class="num pill s-ok">3</span>Run console <span class="sp"><span id="trainElapsed" class="mono"></span> <span class="pill s-ok" id="trainState">Idle</span></span></h2>
      <div class="bar" id="trainBar"><i></i></div><div class="console" id="trainLog" role="log" aria-live="polite"></div></div>
     <div class="banner">Training metrics refresh live from the active run's results.csv. The Run Console reports when training starts and when it ends. Runs, checkpoints, best models and logs are saved under the permanent Files folder. PyTorch and Ultralytics are installed separately with Install_Training_Components.bat.</div>
    </div>
   </div>
   <div class="cardx" id="paramsCard">
    <h2><svg class="ic"><use href="#i-gear"/></svg>Training parameters <span class="sp">Changes are auto-saved · applied on the next run</span></h2>
    <div class="presets" id="trainPresets"><span class="lab" style="margin:0;align-self:center">Quick presets</span>
      <button class="btn warn" onclick="loadPreset('rgb_cpu')">RGB CPU</button><button class="btn success" onclick="loadPreset('rgb_gpu')">RGB GPU</button>
      <button class="btn warn" onclick="loadPreset('ir_cpu')">IR CPU</button><button class="btn success" onclick="loadPreset('ir_gpu')">IR GPU</button>
      <span class="sp" style="margin-left:auto"><button class="btn ghost sm" onclick="resetSection('TRAINING')">Reset to defaults</button></span></div>
    <div class="hint" style="margin:0 0 10px">Presets change Epochs, Batch, Workers, lr0, Mosaic, Rotation and Flip L/R only. Fields marked <span class="tag nw">legacy</span> are sent to Ultralytics only when changed from their default.</div>
    <div id="trainParams"></div>
   </div>
  <div class="cardx" id="onnxExportCard">
    <h2><svg class="ic"><use href="#i-download"/></svg>Export trained model to ONNX</h2>
    <p class="hint">Select a trained 41-class YOLO26-OBB .pt checkpoint and an existing output folder. The app exports FP32 ONNX using the checkpoint's recorded training input size and writes a JSON metadata sidecar with the OBB task, class map, input dimensions and SHA-256 checksums.</p>
    <div class="grid2">
      <div><label for="onnxWeightsPath">Trained checkpoint (.pt)</label><div class="in-row"><input id="onnxWeightsPath" placeholder="Select trained best.pt / last.pt…" /><button class="btn icon" onclick="browseInto('onnxWeightsPath','file','Select trained YOLO26-OBB checkpoint')" title="Select trained checkpoint"><svg class="ic"><use href="#i-folder"/></svg></button></div></div>
      <div><label for="onnxOutputFolder">ONNX output folder</label><div class="in-row"><input id="onnxOutputFolder" placeholder="Select an existing output folder…" /><button class="btn icon" onclick="browseInto('onnxOutputFolder','dir','Select ONNX output folder')" title="Select output folder"><svg class="ic"><use href="#i-folder"/></svg></button></div></div>
    </div>
    <div class="row" style="margin-top:10px;flex-wrap:wrap"><label for="onnxOpset" style="margin:0">ONNX opset</label><select id="onnxOpset" style="max-width:120px"><option value="17" selected>17 (recommended)</option><option value="18">18</option><option value="19">19</option></select><label class="check" style="margin-left:10px"><input type="checkbox" id="onnxDynamic" /> Dynamic input dimensions</label><button class="btn primary" id="btnExportOnnx" onclick="exportOnnxModel()">Export ONNX</button></div>
    <div class="hint" id="onnxExportOut" aria-live="polite">The ONNX file will be named after the checkpoint. Existing files are never overwritten.</div>
    <div class="banner">Validated 41-class YOLO26-OBB ONNX exports can also be selected directly in Detect &amp; Review. The ONNX Runtime backend uses CUDA when available and falls back to CPU; exported-model compatibility is checked before inference.</div>
  </div>
  </div>
  <div id="metricsView" hidden>
   <div class="cardx"><div class="row"><h2 style="margin:0">Training runs &amp; metrics</h2><span class="sp"></span><select id="metricsRunSelect" aria-label="Training run" style="max-width:360px" onchange="loadSelectedMetrics()"></select><button class="btn ghost" onclick="loadTrainingRuns()">Refresh</button></div>
    <div id="metricsRunInfo" class="hint" style="margin-top:10px">No training run selected.</div>
   </div>
   <div class="metric-grid">
    <div class="cardx"><h2>Training / validation loss</h2><canvas id="lossChart" class="metric-canvas" width="900" height="360"></canvas></div>
    <div class="cardx"><h2>Validation quality</h2><canvas id="qualityChart" class="metric-canvas" width="900" height="360"></canvas></div>
   </div>
   <div class="cardx"><h2>Epoch metrics · live updates</h2><div class="scroll" style="max-height:440px"><table><thead id="metricsTableHead"><tr><th>Epoch</th><th class="empty">Waiting for the first recorded epoch…</th></tr></thead><tbody id="metricsTableBody"><tr><td colspan="2" class="empty">No metrics loaded.</td></tr></tbody></table></div></div>
  </div>
  <div id="negativeView" hidden>
   <div class="cardx"><h2>Clip clean regions from any image or orthomosaic</h2>
    <p class="hint">Choose any supported source image, load its preview, then drag a rectangle around a clean/background region. Only the selected region is saved as a new negative sample; the original image and its defect annotations are never changed.</p>
    <label for="negativeCropSource">Source image / orthomosaic</label>
    <div class="in-row"><input id="negativeCropSource" placeholder="Select any JPG, PNG, BMP, TIFF or GeoTIFF…"><button class="btn" onclick="browseInto('negativeCropSource','file','Select source image or orthomosaic')">Browse…</button><button class="btn primary" id="loadNegativeCropPreviewBtn" onclick="loadNegativeCropPreview()">Load preview</button></div>
    <div class="grid2" style="margin-top:10px">
     <div><label for="negativeCategory" style="margin-top:0">Background category</label><select id="negativeCategory"><option value="ground">Ground</option><option value="sky">Sky</option><option value="vegetation">Vegetation</option><option value="reflections_glare">Reflections / glare</option><option value="tracker_structure">Tracker / mounting structures</option><option value="normal_pv">Normal PV / non-defect surface</option><option value="other">Other background</option></select></div>
     <div><label style="margin-top:0">Region tiling</label><label class="check" style="margin-top:8px"><input type="checkbox" id="negativeCropTile" /> Tile this selected region</label><div class="hint">Georeferenced orthomosaics are tiled automatically. Default tile size is 1024 × 1024 with 10% overlap; ordinary images save as one crop unless tiling is enabled.</div></div>
    </div>
    <div class="grid3" style="margin-top:8px">
     <div><label for="negativeTileWidth">Tile width</label><input id="negativeTileWidth" type="number" min="64" max="8192" step="32" value="1024"></div>
     <div><label for="negativeTileHeight">Tile height</label><input id="negativeTileHeight" type="number" min="64" max="8192" step="32" value="1024"></div>
     <div><label for="negativeTileOverlap">Overlap (%)</label><input id="negativeTileOverlap" type="number" min="0" max="49" step="1" value="10"></div>
    </div>
    <div id="negativeCropInfo" class="hint" style="margin-top:8px">No source image loaded. After loading, drag over the preview to select a clean region.</div>
    <div id="negativeCropCanvasWrap" style="display:none;margin-top:10px;position:relative;max-width:100%;overflow:auto;background:#111;border:1px solid var(--line);border-radius:10px;padding:8px">
      <canvas id="negativeCropCanvas" style="display:block;max-width:100%;max-height:520px;width:auto;height:auto;cursor:crosshair;touch-action:none;margin:auto"></canvas>
    </div>
    <div class="row" style="margin-top:10px;flex-wrap:wrap;align-items:center"><span id="negativeCropSelection" class="chip">No region selected</span><span class="sp"></span><button class="btn ghost" onclick="clearNegativeCropSelection()">Clear selection</button><button class="btn primary" id="saveNegativeCropBtn" onclick="saveNegativeCrop()" disabled>Save selected region to Negative Samples</button></div>
    <div id="negativeCropResult" class="hint" style="margin-top:8px" aria-live="polite"></div>
   </div>
   <div class="cardx"><h2>Optional: register a complete background-only folder</h2>
    <p class="hint">Use this only when every image in the folder is entirely free of target defects. Mixed folders should not be registered here; clip only the clean regions you need using the crop tool above.</p>
    <label for="negativeFolder">Background-only image folder</label>
    <div class="in-row"><input id="negativeFolder" placeholder="Select a folder containing only clean images…"><button class="btn" onclick="browseInto('negativeFolder','dir','Select Negative Sample Folder')">Browse…</button></div>
    <div class="row" style="margin-top:10px;flex-wrap:wrap"><button class="btn primary" id="addNegativeFolderBtn" onclick="addNegativeSampleFolder()">Add complete background folder</button></div>
   </div>
   <div class="cardx"><div class="row"><h2 style="margin:0">Registered negative samples</h2><span class="sp"></span><span class="chip" id="negativePoolCount">0 images</span><button class="btn ghost" onclick="loadNegativeSamples()">Refresh</button></div>
    <div class="scroll"><table><thead><tr><th>Category</th><th>Source folder</th><th>Images / tiles</th><th>Action</th></tr></thead><tbody id="negativeSourcesBody"><tr><td colspan="4" class="empty">No negative samples registered.</td></tr></tbody></table></div>
    <div class="hint">The app stores clipped crops/tiles in its permanent Negative Samples folder and registers them automatically. During training preparation, it copies those images into the temporary training cache and creates empty OBB label files, activating all 41 classes as verified negatives. Original source images are never modified.</div>
   </div>
  </div>
 </div>
</section>

<!-- ================= DETECT & REVIEW ================= -->
<section id="tab-detection" class="ws" role="tabpanel">
  <div class="toolbar" role="toolbar" aria-label="Detection tools">
    <div class="grp"><button class="btn primary" id="btnDetect" onclick="runDetection()" title="Run the detector on the selected asset"><svg class="ic"><use href="#i-play"/></svg>Run detection</button><button class="btn danger" id="btnCancelDetection" onclick="cancelDetection()" disabled title="Request a safe stop between inference batches">Cancel detection safely</button></div>
    <i class="sep"></i>
    <div class="grp" aria-label="Navigate detections">
      <button class="btn icon" onclick="stepDet(-1)" title="Previous detection (K / ↑)" aria-label="Previous detection"><svg class="ic"><use href="#i-prev"/></svg></button>
      <button class="btn icon" onclick="stepDet(1)" title="Next detection (J / ↓)" aria-label="Next detection"><svg class="ic"><use href="#i-next"/></svg></button>
      <button class="btn icon" onclick="zoomToSel()" title="Zoom to selected detection (Z)" aria-label="Zoom to selection"><svg class="ic"><use href="#i-target"/></svg></button>
    </div>
    <i class="sep"></i>
    <div class="grp" aria-label="Review decision">
      <button class="btn success" onclick="quickStatus('confirmed')" title="Confirm (C)"><svg class="ic"><use href="#i-check"/></svg>Confirm</button>
      <button class="btn danger" onclick="quickStatus('rejected')" title="Reject (X)"><svg class="ic"><use href="#i-x"/></svg>Reject</button>
      <button class="btn warn" onclick="quickStatus('needs_review')" title="Needs review (N)"><svg class="ic"><use href="#i-help"/></svg>Needs review</button>
      <button class="btn danger" id="btnExcludeDetection" onclick="excludeSelectedDetection()" title="Exclude this false detection from downstream exports"><svg class="ic"><use href="#i-eye"/></svg>Exclude</button>
      <button class="btn" id="btnUndoReviewAction" onclick="undoSelectedDetectionAction()" title="Undo the latest saved review, exclusion, class or OBB action"><svg class="ic"><use href="#i-undo"/></svg>Undo action</button>
      <button class="btn" id="btnSaveDetectionEdits" onclick="saveDetectionEdits()" title="Persist all class and OBB edits on the current image"><svg class="ic"><use href="#i-save"/></svg>Save edits</button>
      <button class="btn primary" onclick="submitReview(true)" title="Save edits and review decision, then go to next (Enter)"><svg class="ic"><use href="#i-save"/></svg>Save &amp; next</button>
    </div>
    <i class="sep"></i>
    <div class="grp" aria-label="Edit boxes">
      <button class="btn icon" onclick="ED.undo()" title="Undo box edit (Ctrl+Z)" aria-label="Undo"><svg class="ic"><use href="#i-undo"/></svg></button>
      <button class="btn icon" onclick="ED.copy()" title="Copy selected box (Ctrl+C)" aria-label="Copy box"><svg class="ic"><use href="#i-copy"/></svg></button>
      <button class="btn icon" onclick="ED.paste()" title="Paste box at the cursor (Ctrl+V)" aria-label="Paste box"><svg class="ic"><use href="#i-paste"/></svg></button>
      <button class="btn icon" onclick="ED.remove()" title="Delete selected box (Del)" aria-label="Delete box"><svg class="ic"><use href="#i-trash"/></svg></button>
      <select id="detClass" style="width:150px" title="Class for new boxes / the selected box" aria-label="Box class" onchange="detSetClass()"></select>
    </div>
    <i class="sep"></i>
    <div class="grp" aria-label="View">
      <button class="btn icon" onclick="VD.fit()" title="Fit to window (0)" aria-label="Fit"><svg class="ic"><use href="#i-fit"/></svg></button>
      <button class="btn" style="padding:0 7px" onclick="VD.actual()" title="Actual pixels (1:1)">1:1</button>
      <button class="btn icon" onclick="VD.zoomBy(0.8)" title="Zoom out (−)" aria-label="Zoom out"><svg class="ic"><use href="#i-zout"/></svg></button>
      <button class="btn icon" onclick="VD.zoomBy(1.25)" title="Zoom in (+)" aria-label="Zoom in"><svg class="ic"><use href="#i-zin"/></svg></button>
      <button class="btn icon" id="handD" aria-pressed="false" onclick="toggleHand('D')" title="Pan tool (H). Middle or right mouse drag also pans." aria-label="Pan tool"><svg class="ic"><use href="#i-move"/></svg></button>
    </div>
    <i class="sep"></i>
    <div class="grp" aria-label="Overlays">
      <button class="btn icon" id="tgRejD" aria-pressed="true" onclick="toggleD('rej')" title="Show rejected boxes (R)" aria-label="Show rejected"><svg class="ic"><use href="#i-eye"/></svg></button>
      <button class="btn icon" id="tgNamesD" aria-pressed="true" onclick="toggleD('names')" title="Show class names (L)" aria-label="Show class names"><svg class="ic"><use href="#i-tag"/></svg></button>
      <button class="btn icon" id="tgEnhD" aria-pressed="false" onclick="toggleD('enh')" title="Enhance contrast — display only (C is Confirm here; use this button)" aria-label="Enhance contrast"><svg class="ic"><use href="#i-contrast"/></svg></button>
    </div>
    <span class="grow"></span>
    <div class="grp">
      <button class="btn icon ghost" onclick="toggleDock('det','l')" title="Show / hide run settings" aria-label="Toggle settings panel"><svg class="ic"><use href="#i-pl"/></svg></button>
      <button class="btn icon ghost" onclick="toggleDock('det','r')" title="Show / hide detections panel" aria-label="Toggle detections panel"><svg class="ic"><use href="#i-pr"/></svg></button>
      <i class="sep"></i>
      <button class="btn" onclick="exportReview('csv')" title="Export review as CSV"><svg class="ic"><use href="#i-download"/></svg>CSV</button>
      <button class="btn" onclick="exportReview('json')" title="Export review as JSON"><svg class="ic"><use href="#i-download"/></svg>JSON</button>
      <button class="btn" id="btnRefreshReviewedZip" onclick="refreshReviewedImageZip()" title="Regenerate the annotated Images ZIP from the latest saved review state" hidden><svg class="ic"><use href="#i-refresh"/></svg>Refresh Images ZIP</button>
      <button class="btn" id="btnImageDetectionZip" onclick="downloadImageDetectionZip()" title="Download untouched originals plus OBB-annotated image copies, pixel-space annotations and metadata inventories" hidden><svg class="ic"><use href="#i-download"/></svg>Images ZIP <span id="imageDetectionZipCount"></span></button>
      <button class="btn primary" onclick="exportGeoJSON()" title="Export georeferenced detections as WGS84 GeoJSON"><svg class="ic"><use href="#i-download"/></svg>GeoJSON</button>
    </div>
  </div>
  <div class="infobar"><div class="chips" id="detStats"></div><span class="right" id="detectOut"></span></div>
  <div class="layout" id="lay-det">
    <aside class="dock l" aria-label="Run settings">
      <details class="pn" open><summary>Run settings</summary><div class="pn-b">
        <label for="moduleType" style="margin-top:0">PV module technology <span class="pill s-warn">Required</span></label>
        <select id="moduleType" required onchange="moduleTypeHint()"><option value="">Select module technology…</option><option value="crystalline_silicon">Poly / crystalline silicon</option><option value="thin_film">Thin-film</option><option value="mixed">Mixed site (poly + thin-film)</option><option value="other">Other / unknown</option></select>
        <div class="hint" id="moduleTypeHint">Choose the PV module technology before starting inference. Thin-film mode suppresses Hotspot and Bypass Diode Active predictions.</div>
        <label for="inferMode">Inference workflow</label>
        <select id="inferMode" onchange="modeHint()"><option value="orthomosaic_only">1. Orthomosaic only</option><option value="orthomosaic_with_raw_fallback">2. Raw images primary + orthomosaic gap-fill</option><option value="standalone_thermal_batch">3. Standalone raw-image batch</option></select>
        <div class="banner" id="modeHint" style="margin-top:8px"></div>
        <div id="orthoInputGroup">
          <label for="assetPath">Orthomosaic GeoTIFF file</label>
          <div class="in-row"><input id="assetPath" placeholder="Select one .tif / .tiff orthomosaic file…" /><button class="btn icon" onclick="browseInto('assetPath','file','Select Orthomosaic GeoTIFF')" title="Browse for orthomosaic file" aria-label="Browse for orthomosaic"><svg class="ic"><use href="#i-folder"/></svg></button></div>
          <div class="hint">Select one georeferenced GeoTIFF. The app reads it window-by-window; it does not load the full orthomosaic into RAM.</div>
        </div>
        <div id="rawInputGroup" hidden>
          <label for="rawFolderPath">Raw thermal images folder</label>
          <div class="in-row"><input id="rawFolderPath" placeholder="Select a folder containing raw thermal images…" /><button class="btn icon" onclick="browseInto('rawFolderPath','dir','Select Raw Thermal Images Folder')" title="Browse for image folder" aria-label="Browse for raw image folder"><svg class="ic"><use href="#i-folder"/></svg></button></div>
          <div class="hint">The folder is scanned recursively for TIFF, JPG, JPEG, PNG, BMP and WEBP images. Every original image is processed once as a complete frame—no tile creation or slicing. Images with detections are copied to the sibling “images detected with anomaly” folder.</div>
          <div id="calibrationInputGroup" class="cardx" style="margin-top:10px;padding:10px" hidden>
            <label for="calibrationPath">Camera calibration / photo-position exports (optional)</label>
            <div class="in-row"><input id="calibrationPath" placeholder="Select the folder or file exported by the photogrammetry software…" /><button class="btn icon" onclick="browseInto('calibrationPath','dir','Select Camera Calibration / POS Export Folder')" title="Browse for calibration folder" aria-label="Browse for calibration folder"><svg class="ic"><use href="#i-folder"/></svg></button><button class="btn icon" onclick="browseInto('calibrationPath','file','Select Camera Calibration / POS Export File')" title="Browse for one calibration/POS file" aria-label="Browse for calibration file"><svg class="ic"><use href="#i-file"/></svg></button></div>
            <label for="calibrationCrs" style="margin-top:8px">Coordinate system for projected X/Y exports (optional)</label>
            <input id="calibrationCrs" placeholder="Auto-detect, or enter e.g. EPSG:32616" />
            <div class="hint">Recognised position sources include DJI Terra POS CSV/TXT, PIX4D calibrated external camera parameters, OpenDroneMap geo.txt, Metashape XML reference positions and XMP GPS sidecars. WGS84 latitude/longitude is auto-detected; use the CRS field only when an export has projected X/Y values without a CRS declaration. These positions narrow the search; image-feature matching must still pass validation before detections are mapped.</div>
          </div>
        </div>
        <div id="fallbackInfo" class="hint" hidden>Option 2 always runs raw images and the orthomosaic. Raw-image detections are the primary map vectors when registration is reliable; orthomosaic detections are added only as gap-fill when no matching image-derived issue exists. If registration fails, raw detections remain in image pixels and are not assigned false map coordinates.</div>
        <div id="moduleAssociationPanel" class="cardx" style="margin-top:10px;padding:10px">
          <label for="moduleFootprintsPath">Automatic PV module association (optional)</label>
          <div class="in-row"><input id="moduleFootprintsPath" placeholder="Select module polygon GeoJSON / GPKG / Shapefile…" /><button class="btn icon" onclick="browseInto('moduleFootprintsPath','file','Select PV Module Footprints Vector')" title="Browse for module polygons" aria-label="Browse for PV module footprints"><svg class="ic"><use href="#i-folder"/></svg></button><button class="btn" type="button" onclick="inspectModuleFootprints()">Validate layer</button></div>
          <div class="hint" id="moduleFootprintsStatus" aria-live="polite">Select a georeferenced vector layer with one polygon per physical PV module. Validation runs before inference and does not modify the source layer.</div>
          <div class="hint">A unique module_id attribute or stable feature ID is recommended. The layer is transformed into the orthomosaic CRS and detections are associated by spatial overlap. Missing, unmatched or ambiguous associations remain explicit; detector OBB geometry is never altered. Raw-image detections inherit an association only when they have a reliable registered counterpart in the map layer.</div>
          <div class="hint">GeoJSON is supported by the base installation. Shapefile and GeoPackage support requires the optional Fiona reader; close the app and run Install_Module_Vector_Components.bat once to enable those formats.</div>
        </div>
        <div id="detAssetNav" hidden style="margin-top:10px"><label for="detAssetSelect">Result image / asset</label><select id="detAssetSelect" onchange="selectDetectionAsset(Number(this.value))"></select><div class="hint" id="detAssetInfo"></div></div>
        <label for="weightsPath">YOLO26-OBB model (.pt or validated .onnx) <span class="pill s-warn">Required</span></label>
        <div class="in-row"><input id="weightsPath" placeholder="Select a trained .pt checkpoint or validated .onnx export…" /><button class="btn icon" onclick="browseInto('weightsPath','file','Select YOLO26-OBB Model')" title="Browse for model weights" aria-label="Browse for model weights"><svg class="ic"><use href="#i-folder"/></svg></button></div>
        <div class="hint">The app will not run an untrained model architecture. Select the checkpoint produced by your training run.</div>
        <div class="module-dim-card" style="margin-top:12px">
          <label class="module-dim-toggle" for="useModuleDimensions"><input type="checkbox" id="useModuleDimensions" onchange="toggleModuleDimensions()"><span>Use module dimensions (optional for this release)</span></label>
          <div id="moduleDimensionsPanel" hidden>
            <div class="hint">Enter the physical module width and height in metres. Defaults are 2.3 m wide × 1.1 m high; values are saved with the inference run and its exports as reference metadata.</div>
            <label class="module-dim-toggle" for="multipleModuleDimensions" style="margin-top:10px"><input type="checkbox" id="multipleModuleDimensions" onchange="toggleMultipleModuleDimensions()"><span>Multiple module dimension sets</span></label>
            <div id="moduleDimensionRows" class="module-dimension-rows"></div>
            <button type="button" class="btn" id="addModuleDimensionButton" onclick="addModuleDimensionRow(); saveModuleDimensionPreferences()" hidden style="margin-top:8px">Add another module size</button>
            <div class="hint">These dimensions are reference metadata only. Actual module identities are assigned only from the separate georeferenced footprint layer above; dimensions never create pixel-scale geometry.</div>
          </div>
        </div>
        <label for="confThresh">Confidence threshold: <b id="confVal" class="mono">0.25</b></label>
        <input id="confThresh" type="range" min="0.05" max="0.95" step="0.05" value="0.25" oninput="$('confVal').textContent=Number(this.value).toFixed(2)" />
        <button class="btn primary block" style="margin-top:12px" onclick="runDetection()"><svg class="ic"><use href="#i-play"/></svg>Run detection</button>
        <div class="hint">The preview shows the full image extent. Orthomosaic inference runs on overlapping 640×512 (or configured profile) windows. Review coordinates are restored to source pixels.</div>
      </div></details>
      <details class="pn" open><summary>Review decision <span class="sub" id="revPos"></span></summary><div class="pn-b">
        <label style="margin-top:4px">Selected</label><input id="detId" readonly placeholder="Click a box or a row" /><div class="hint" id="detModuleInfo">Module association: —</div>
        <div class="hint" id="defectGuidance" style="margin-top:8px">Select a detection to view technology-specific field guidance from the reference PDF.</div>
        <label>Status</label>
        <div class="seg st" id="segStatus" role="radiogroup" aria-label="Status">
          <button data-v="confirmed" role="radio" aria-checked="false" onclick="quickStatus('confirmed')">Confirmed</button>
          <button data-v="needs_review" role="radio" aria-checked="false" onclick="quickStatus('needs_review')">Review</button>
          <button data-v="rejected" role="radio" aria-checked="false" onclick="quickStatus('rejected')">Rejected</button></div>
        <input type="hidden" id="status" value="needs_review" />
        <label for="reviewNotes">Inspector notes</label><input id="reviewNotes" placeholder="Notes…" maxlength="1000" />
        <div class="row" style="margin-top:12px"><button class="btn primary" style="flex:1" onclick="submitReview(true)">Save &amp; next <kbd>↵</kbd></button><button class="btn" onclick="submitReview(false)">Save</button></div>
        <button class="btn block" id="btnSaveMissedIssue" style="margin-top:8px" onclick="saveMissedIssueToTraining()" disabled>Add existing drawn box to Reviewed Missed Issues</button>
        <div id="reviewOut" class="hint">Use the existing Draw Box tool, choose its class, then add that manual box to the separate training-only feedback dataset. No second drawing tool is created.</div>
      </div></details>
    </aside>
    <div class="viewer-col">
      <div class="viewer" id="detWrap">
        <canvas id="detectCanvas" width="640" height="360"></canvas>
        <div class="hud tl"><span class="chip prompt" id="detHint">Choose an asset and run detection</span></div>
        <div class="hud tr"><button class="btn" id="btnNativeTileViewer" onclick="openNativeTileViewer()" disabled>Native resolution</button></div>
        <div class="hud br"><span class="chip" id="zoomD">100%</span></div>
        <div class="hud bl" id="detLegend"></div>
        <div class="overlay" id="detEmpty"><div class="empty-card"><svg class="ic lg"><use href="#i-scan"/></svg><h2>No detections yet</h2>
          <p>Select a GeoTIFF or thermal image in <b>Run settings</b>, then press <b>Run detection</b>.</p>
          <button class="btn primary lg" onclick="runDetection()"><svg class="ic"><use href="#i-play"/></svg>Run detection</button></div></div>
        <div class="overlay busy" id="detBusy" hidden><div><span class="spin"></span>&nbsp; Running isolated inference worker… <span id="detElapsed" class="mono"></span><div class="hint">Cancellation is cooperative and stops at a safe batch/tile boundary.</div><button class="btn danger" id="btnCancelDetectionOverlay" onclick="cancelDetection()" style="margin-top:10px">Cancel detection safely</button></div></div>
      </div>
    </div>
    <aside class="dock r" aria-label="Detections">
      <details class="pn grow-pn" open><summary>Detections</summary><div class="pn-b" style="display:flex;flex-direction:column;min-height:0">
        <div class="row" style="margin-bottom:6px">
          <label class="chip" style="display:flex;align-items:center;gap:5px;white-space:nowrap"><input id="showExcluded" type="checkbox" onchange="changeDetectionFilter()" style="width:auto">Show excluded</label>
          <select id="fStatus" onchange="changeDetectionFilter()" style="flex:1;min-width:90px" aria-label="Filter by status"><option value="">All statuses</option><option value="needs_review">needs_review</option><option value="confirmed">confirmed</option><option value="rejected">rejected</option><option value="unclassified">unclassified</option></select>
          <select id="fClass" onchange="changeDetectionFilter()" style="flex:1;min-width:90px" aria-label="Filter by class"><option value="">All classes</option></select>
          <select id="fSort" onchange="renderDetectTable(true)" style="flex:1;min-width:90px" aria-label="Sort"><option value="id">Sort: ID</option></select>
        </div>
        <div class="scroll" style="flex:1;min-height:120px"><table><thead><tr><th>ID</th><th>Class</th><th>Module</th><th>Source</th><th>Conf</th><th>Status</th></tr></thead>
        <tbody id="detectTable"><tr><td colspan="6" class="empty">No detections loaded.</td></tr></tbody></table></div>
        <div class="row" id="detectPager" style="justify-content:space-between;align-items:center;margin-top:7px">
          <span class="hint" id="detectPageInfo" aria-live="polite">0 detections</span>
          <span class="row" style="gap:5px"><button class="btn" id="detectPrevPage" onclick="changeDetectionPage(-1)" disabled>Previous</button><button class="btn" id="detectNextPage" onclick="changeDetectionPage(1)" disabled>Next</button></span>
        </div>
      </div></details>
    </aside>
  </div>
</section>


<!-- ================= LABEL INSPECTOR ================= -->
<section id="tab-inspector" class="ws" role="tabpanel">
  <div class="toolbar" role="toolbar" aria-label="Label inspector tools">
    <div class="grp" style="min-width:min(420px,40vw);flex:1;max-width:560px"><div class="in-row" style="flex:1"><input id="inspRoot" placeholder="Dataset root folder (contains images/ and labels/)…" aria-label="Dataset root" />
      <button class="btn icon" onclick="browseInto('inspRoot','dir','Select dataset root')" title="Browse…" aria-label="Browse"><svg class="ic"><use href="#i-folder"/></svg></button>
      <button class="btn primary" onclick="openInspector()"><svg class="ic"><use href="#i-folder"/></svg>Open</button></div></div>
    <i class="sep"></i>
    <div class="grp" aria-label="Navigate">
      <button class="btn icon" onclick="inspStep(-1)" title="Previous (←)" aria-label="Previous"><svg class="ic"><use href="#i-prev"/></svg></button>
      <button class="btn icon" onclick="inspStep(1)" title="Next (→)" aria-label="Next"><svg class="ic"><use href="#i-next"/></svg></button>
      <span class="chip mono" id="inspPos">0 / 0</span>
    </div>
    <i class="sep"></i>
    <div class="grp" aria-label="Tools">
      <button class="btn icon" id="toolSel" aria-pressed="true" onclick="inspTool('select')" title="Select / move box (V)" aria-label="Select tool"><svg class="ic"><use href="#i-cursor"/></svg></button>
      <button class="btn icon" id="toolDraw" aria-pressed="false" onclick="inspTool('draw')" title="Draw rectangle (R): drag corner to corner" aria-label="Draw rectangle"><svg class="ic"><use href="#i-rect"/></svg></button>
      <button class="btn icon" onclick="inspDelete()" title="Delete selected box (Del)" aria-label="Delete box"><svg class="ic"><use href="#i-trash"/></svg></button>
      <button class="btn icon" onclick="EI.undo()" title="Undo box edit (Ctrl+Z)" aria-label="Undo"><svg class="ic"><use href="#i-undo"/></svg></button>
      <button class="btn icon" onclick="EI.copy()" title="Copy selected box (Ctrl+C)" aria-label="Copy box"><svg class="ic"><use href="#i-copy"/></svg></button>
      <button class="btn icon" onclick="EI.paste()" title="Paste box at the cursor (Ctrl+V)" aria-label="Paste box"><svg class="ic"><use href="#i-paste"/></svg></button>
      <select id="inspClass" style="width:150px" title="Class for new boxes / the selected box" aria-label="Class" onchange="inspSetClass()"></select>
    </div>
    <i class="sep"></i>
    <div class="grp" aria-label="View">
      <button class="btn icon" onclick="VI.fit()" title="Fit to window (0)" aria-label="Fit"><svg class="ic"><use href="#i-fit"/></svg></button>
      <button class="btn" style="padding:0 7px" onclick="VI.actual()" title="Actual pixels (1:1)">1:1</button>
      <button class="btn icon" onclick="VI.zoomBy(0.8)" title="Zoom out (−)" aria-label="Zoom out"><svg class="ic"><use href="#i-zout"/></svg></button>
      <button class="btn icon" onclick="VI.zoomBy(1.25)" title="Zoom in (+)" aria-label="Zoom in"><svg class="ic"><use href="#i-zin"/></svg></button>
      <button class="btn icon" id="handI" aria-pressed="false" onclick="toggleHand('I')" title="Pan tool (H). Middle or right drag also pans." aria-label="Pan tool"><svg class="ic"><use href="#i-move"/></svg></button>
      <button class="btn icon" id="tgBoxI" aria-pressed="true" onclick="toggleI('boxes')" title="Show boxes (B)" aria-label="Show boxes"><svg class="ic"><use href="#i-eye"/></svg></button>
      <button class="btn icon" id="tgNamesI" aria-pressed="true" onclick="toggleI('names')" title="Show class names (L)" aria-label="Show class names"><svg class="ic"><use href="#i-tag"/></svg></button>
    </div>
    <span class="grow"></span>
    <div class="grp">
      <button class="btn" onclick="inspRevert()" title="Discard unsaved edits to this file">Revert</button>
      <button class="btn primary" id="btnInspSave" onclick="inspSave()" title="Save label file (Enter / Ctrl+S). The original is backed up first."><svg class="ic"><use href="#i-save"/></svg>Save label</button>
    </div>
  </div>
  <div class="infobar"><div class="chips" id="inspChips"></div><span class="right" id="inspOut"></span></div>
  <div class="layout two" id="lay-insp">
    <div class="viewer-col"><div class="viewer sel" id="inspWrap"><canvas id="inspCanvas" width="2" height="2"></canvas>
      <div class="hud tl"><span class="chip" id="zoomI">100%</span></div>
      <div class="overlay" id="inspEmpty"><div class="empty-card"><svg class="ic lg"><use href="#i-search"/></svg><h2>Browse and fix YOLO-OBB labels</h2><p>Open a dataset root (the folder with <b>images/</b> and <b>labels/</b>). Step through tiles, draw rectangles, move boxes or edit the label text. Originals are backed up on first save.</p></div></div>
    </div></div>
    <aside class="dock r" aria-label="Label files and editor">
      <details class="pn" open><summary>Files <span class="sub" id="inspCount"></span></summary><div class="pn-b">
        <select id="inspFilter" onchange="inspFilter()" aria-label="Filter files"><option value="">All files</option><option value="labelled">With labels</option><option value="empty">No labels (negatives)</option><option value="invalid">Invalid label file</option></select>
        <div class="scroll" style="max-height:26vh;margin-top:8px"><table class="itbl"><thead><tr><th>#</th><th>Image</th><th>Boxes</th></tr></thead><tbody id="inspTable"><tr><td colspan="3" class="empty">No dataset open.</td></tr></tbody></table></div>
      </div></details>
      <details class="pn grow-pn" open><summary>Label file (.txt) <span class="sub" id="inspLblName"></span></summary><div class="pn-b">
        <div class="hint" style="margin:0 0 6px">Raw YOLO format: numeric class index + 4 corner points (0–1, normalised). Class names are shown in the selector and image overlays.</div>
        <textarea class="lbl" id="inspText" spellcheck="false" oninput="inspTextChanged()" aria-label="Label text"></textarea>
        <div class="lblerr" id="inspErr"></div>
      </div></details>
    </aside>
  </div>
</section>

<!-- ================= SETTINGS ================= -->
<section id="tab-settings" class="ws page" role="tabpanel">
 <div class="page-in">
  <h1>Settings</h1>
  <p class="lead">Global settings. Changes are validated and auto-saved when you leave a field. Items marked <span class="tag nw">not yet applied</span> are stored for upcoming engine work and do not change results yet.</p>
  <div class="cardx"><h2><svg class="ic"><use href="#i-cpu"/></svg>Training parameters</h2>
    <div class="row"><span class="hint" style="margin:0">Model, optimizer, augmentation, loss weights and run options live on the Train workspace.</span><button class="btn primary" style="margin-left:auto" onclick="showTab('training')">Open training parameters</button></div></div>
  <div class="cardx" id="backupPanel">
    <h2><svg class="ic"><use href="#i-folder"/></svg>Application backup and restore</h2>
    <p class="hint">Backs up the application database, global settings and saved UI preferences. Original thermal imagery, datasets, model weights and generated exports remain in their existing folders and must be backed up separately.</p>
    <div class="row" style="gap:10px;flex-wrap:wrap">
      <button class="btn primary" type="button" onclick="downloadApplicationBackup()">Download application backup</button>
      <button class="btn" type="button" onclick="document.getElementById('restoreBackupFile').click()">Restore from backup…</button>
      <button class="btn" type="button" onclick="downloadSupportBundle()">Download support bundle</button>
      <input id="restoreBackupFile" type="file" accept=".zip,application/zip" hidden onchange="restoreApplicationBackup(this.files && this.files[0])">
    </div>
    <div class="h">Restore replaces the current database and settings. It is disabled while jobs are running and automatically creates a pre-restore safety backup. The support bundle contains redacted application logs and runtime/database health metadata only; it excludes the database, imagery, datasets, model weights and user settings.</div>
  </div>
  <div id="settingsRoot"><div class="hint">Loading settings…</div></div>
 </div>
</section>

</div>

<footer class="statusbar"><span id="sbL"></span><span id="sbHint"></span><span id="sbR"></span></footer>
<div id="toasts" role="status" aria-live="polite"></div>

<dialog id="srcDlg"><div class="dlg-h"><svg class="ic"><use href="#i-folder"/></svg>Open source &amp; tiling<button class="btn icon ghost" onclick="$('srcDlg').close()" aria-label="Close"><svg class="ic"><use href="#i-x"/></svg></button></div>
  <div class="dlg-b">
    <label for="annotPath">Orthomosaic / thermal image</label>
    <div class="in-row"><input id="annotPath" placeholder="Select a GeoTIFF or image…" /><button class="btn" onclick="browseInto('annotPath','file','Select orthomosaic or thermal image')"><svg class="ic"><use href="#i-folder"/></svg>Browse…</button></div>
    <div class="two-col">
      <div><label for="tileProfileA">Tile profile</label><select id="tileProfileA" onchange="onProfile()"><option value="1024x1024" selected>1024 × 1024 (default; YOLO26-OBB)</option><option value="640x512">640 × 512 (H20T native profile)</option><option value="1280x1024">1280 × 1024 (H30T native)</option><option value="custom">Custom…</option></select></div>
      <div><label for="overlapPct">Tile overlap (%)</label><input id="overlapPct" type="number" min="0" max="50" step="5" value="20" /></div>
    </div>
    <div id="customTile" style="display:none"><label>Custom W × H (px)</label><div class="two-col"><input id="ctW" type="number" min="64" max="4096" value="1024" aria-label="Tile width" /><input id="ctH" type="number" min="64" max="4096" value="1024" aria-label="Tile height" /></div></div>
    <div class="hint">Default is 1024×1024 to match YOLO26-OBB; keep the same profile for dataset generation, training and inference. H20T/H30T profiles remain available.</div>
  </div>
  <div class="dlg-f"><button class="btn" onclick="$('srcDlg').close()">Cancel</button><button class="btn primary" id="btnLoadAsset" onclick="loadAsset()">Load &amp; tile</button></div></dialog>

<dialog id="help"><div class="dlg-h"><svg class="ic"><use href="#i-kbd"/></svg>Keyboard shortcuts<button class="btn icon ghost" onclick="$('help').close()" aria-label="Close"><svg class="ic"><use href="#i-x"/></svg></button></div>
<div class="dlg-b keys">
<h4>Everywhere</h4>
<div><span>Switch workspace</span><span><kbd>Alt</kbd>+<kbd>1</kbd>…<kbd>7</kbd></span></div><div><span>This help</span><span><kbd>?</kbd> / <kbd>F1</kbd></span></div>
<div><span>Zoom in / out / fit</span><span><kbd>+</kbd> <kbd>−</kbd> <kbd>0</kbd></span></div><div><span>Wheel / middle-drag</span><span>zoom at cursor / pan</span></div>
<div><span>Pan tool</span><span><kbd>H</kbd></span></div><div><span>Right-drag</span><span>pan</span></div>
<h4>Annotate</h4>
<div><span>Common class</span><span><kbd>1</kbd>–<kbd>9</kbd></span></div><div><span>Move between tiles</span><span><kbd>←</kbd><kbd>→</kbd><kbd>↑</kbd><kbd>↓</kbd></span></div>
<div><span>Next unreviewed</span><span><kbd>N</kbd></span></div><div><span>Mark reviewed &amp; next</span><span><kbd>Enter</kbd></span></div>
<div><span>Draw box / select &amp; move</span><span>drag empty area / click or drag a box</span></div><div><span>Resize (corner handle)</span><span>drag a corner of the selected box</span></div>
<div><span>Force a new box over an existing one</span><span><kbd>Shift</kbd>+drag</span></div>
<div><span>Copy / cut / paste at cursor</span><span><kbd>Ctrl</kbd>+<kbd>C</kbd> <kbd>X</kbd> <kbd>V</kbd></span></div>
<div><span>Nudge 1 px / 10 px</span><span><kbd>Shift</kbd>+<kbd>←↑↓→</kbd> / <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+arrows</span></div>
<div><span>Undo (box edits)</span><span><kbd>Ctrl</kbd>+<kbd>Z</kbd></span></div><div><span>Cancel drag / deselect</span><span><kbd>Esc</kbd></span></div>
<div><span>Mark reviewed &amp; next</span><span><kbd>Space</kbd> / <kbd>Enter</kbd></span></div><div><span>Oriented 4-corner mode</span><span><kbd>O</kbd></span></div>
<div><span>Duplicate / delete selected</span><span><kbd>D</kbd> / <kbd>Del</kbd></span></div><div><span>Boxes / names / enhance</span><span><kbd>B</kbd> <kbd>L</kbd> <kbd>C</kbd></span></div>
<h4>Label inspector</h4>
<div><span>Previous / next file</span><span><kbd>←</kbd> <kbd>→</kbd></span></div><div><span>Draw rectangle / select</span><span><kbd>R</kbd> / <kbd>V</kbd></span></div>
<div><span>Delete / duplicate box</span><span><kbd>Del</kbd> / <kbd>D</kbd></span></div><div><span>Copy / cut / paste, undo, nudge</span><span><kbd>Ctrl</kbd>+<kbd>C X V Z</kbd>, <kbd>Shift</kbd>+arrows</span></div>
<div><span>Save label</span><span><kbd>Enter</kbd> / <kbd>Ctrl</kbd>+<kbd>S</kbd></span></div><div><span>Save &amp; next file</span><span><kbd>Space</kbd></span></div>
<h4>Detect &amp; review</h4>
<div><span>Next / previous detection</span><span><kbd>J</kbd>/<kbd>↓</kbd> <kbd>K</kbd>/<kbd>↑</kbd></span></div><div><span>Zoom to selection</span><span><kbd>Z</kbd></span></div>
<div><span>Confirm / reject / needs review</span><span><kbd>C</kbd> <kbd>X</kbd> <kbd>N</kbd></span></div><div><span>Save &amp; next</span><span><kbd>Enter</kbd></span></div>
<div><span>Rejected / names</span><span><kbd>R</kbd> <kbd>L</kbd></span></div>
<div><span>Draw box / move / resize</span><span>drag empty area / drag box / drag corner</span></div>
<div><span>Copy / cut / paste, duplicate, delete</span><span><kbd>Ctrl</kbd>+<kbd>C X V</kbd>, <kbd>D</kbd>, <kbd>Del</kbd></span></div>
<div><span>Undo / nudge / save &amp; next</span><span><kbd>Ctrl</kbd>+<kbd>Z</kbd> / <kbd>Shift</kbd>+arrows / <kbd>Space</kbd></span></div>
</div><div class="dlg-f"><button class="btn" onclick="$('help').close()">Close</button></div></dialog>
<dialog id="nativeTileDialog" class="native-tile-dialog" aria-labelledby="nativeTileTitle">
  <div class="native-tile-shell">
    <header class="native-tile-header">
      <div><strong id="nativeTileTitle">Native-resolution orthomosaic</strong><div class="hint" id="nativeTileStatus">Loading raster metadata…</div></div>
      <div class="row" style="gap:6px"><button class="btn" type="button" onclick="loadNextNativeOverlayPage()" id="btnNativeOverlayNext" disabled>Next detection page</button><button class="btn" type="button" onclick="closeNativeTileViewer()">Close</button></div>
    </header>
    <div class="native-tile-stage"><canvas id="nativeTileCanvas" aria-label="Native-resolution orthomosaic with editable detection overlays"></canvas><div class="native-tile-help">Wheel: zoom · Drag empty map: pan · Drag an OBB: move it · Use Detect &amp; Review for resize/class editing</div></div>
  </div>
</dialog>

<script>
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pad4 = n => String(n).padStart(4, '0');
let UI_STATE_READY = false;
let UI_STATE_CACHE = Object.create(null);
let UI_STATE_SAVE_TIMER = 0;
function scheduleUIStateSave() {
  if (!UI_STATE_READY) return;
  clearTimeout(UI_STATE_SAVE_TIMER);
  UI_STATE_SAVE_TIMER = setTimeout(async () => {
    try { await api('/api/v1/ui-state', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({values: UI_STATE_CACHE})}); }
    catch (e) { console.warn('UI preferences remain in browser storage; server sync failed:', e.message); }
  }, 300);
}
function store(k, v) {
  if (v === undefined) {
    // Read from the permanent application-folder cache first; browser storage is only a fallback.
    if (Object.prototype.hasOwnProperty.call(UI_STATE_CACHE, k)) return UI_STATE_CACHE[k];
    try { return localStorage.getItem('tpai.' + k); } catch (e) { return null; }
  }
  const value = String(v);
  // The permanent Files-folder store is authoritative; browser quota errors must not block it.
  UI_STATE_CACHE[k] = value;
  scheduleUIStateSave();
  try { localStorage.setItem('tpai.' + k, value); }
  catch (e) { console.warn('Browser storage unavailable; preference is being saved to the application folder:', e); }
  return value;
}
async function restorePersistentUIState() {
  const local = Object.create(null);
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key && key.startsWith('tpai.')) local[key.slice(5)] = localStorage.getItem(key) ?? '';
    }
  } catch (e) { console.warn('Browser storage is unavailable:', e); }
  try {
    const response = await api('/api/v1/ui-state');
    const remote = response && response.values && typeof response.values === 'object' ? response.values : {};
    // Saved Files-folder values win; browser-only values are migrated to the permanent store.
    UI_STATE_CACHE = Object.assign(Object.create(null), local, remote);
    for (const [key, value] of Object.entries(UI_STATE_CACHE)) {
      try { localStorage.setItem('tpai.' + key, String(value)); } catch (e) {}
    }
    UI_STATE_READY = true;
    if (Object.keys(local).some(key => !(key in remote))) scheduleUIStateSave();
  } catch (e) {
    // Keep the local browser copy usable if the API cannot be reached during bootstrap.
    UI_STATE_CACHE = local;
    UI_STATE_READY = true;
    console.warn('Persistent UI-state restore unavailable; using browser fallback:', e.message);
  }
  // Reapply saved browse paths because the input elements were populated before the API restore.
  for (const id of ['annotPath', 'assetPath', 'rawFolderPath', 'calibrationPath', 'calibrationCrs', 'moduleFootprintsPath', 'weightsPath', 'datasetParent', 'mdRaster', 'mdGeojson', 'mdOut', 'inspRoot']) {
    const value = UI_STATE_CACHE['p.' + id];
    if (value && $(id)) $(id).value = value;
  }
}
window.addEventListener('pagehide', () => {
  if (!UI_STATE_READY || !Object.keys(UI_STATE_CACHE).length || !navigator.sendBeacon) return;
  try {
    const body = new Blob([JSON.stringify({values: UI_STATE_CACHE})], {type: 'application/json'});
    navigator.sendBeacon('/api/v1/ui-state', body);
  } catch (e) {}
});
function fmtDetail(d) { if (!d) return ''; if (typeof d === 'string') return d; if (Array.isArray(d)) return d.map(x => (x.loc ? x.loc.slice(1).join('.') + ': ' : '') + x.msg).join('; '); return JSON.stringify(d); }
async function api(path, opts) {
  let r;
  try { r = await fetch(path, opts); } catch (e) { throw new Error('Cannot reach the local server. Is the app still running?'); }
  const ct = r.headers.get('content-type') || '';
  const body = ct.includes('json') ? await r.json().catch(() => null) : null;
  if (!r.ok) throw new Error(fmtDetail(body && body.detail) || 'Request failed (' + r.status + ')');
  return body;
}
function waitForJobEvents(jobId, onUpdate) {
  // Prefer durable server-sent events; callers retain the existing status-poll fallback.
  return new Promise((resolve, reject) => {
    if (!window.EventSource) { reject(new Error('This browser does not support EventSource.')); return; }
    const source = new EventSource('/api/v1/jobs/' + encodeURIComponent(jobId) + '/events/stream');
    let watchdog = null, settled = false;
    const terminal = new Set(['completed', 'failed', 'cancelled', 'interrupted']);
    const finish = (error, result) => {
      if (settled) return;
      settled = true;
      if (watchdog) clearTimeout(watchdog);
      source.close();
      error ? reject(error) : resolve(result);
    };
    const armWatchdog = () => {
      if (watchdog) clearTimeout(watchdog);
      watchdog = setTimeout(() => finish(new Error('No job events received; falling back to status polling.')), 45000);
    };
    const handle = (item) => {
      armWatchdog();
      try { if (onUpdate) onUpdate(item); } catch (error) { console.debug('Job event UI update:', error.message); }
      if (terminal.has(String(item.status || '').toLowerCase())) finish(null, item);
    };
    armWatchdog();
    source.onopen = armWatchdog;
    source.addEventListener('snapshot', event => {
      try { handle(JSON.parse(event.data)); }
      catch (error) { finish(new Error('Invalid job snapshot from the local server: ' + error.message)); }
    });
    source.addEventListener('job', event => {
      try {
        const record = JSON.parse(event.data);
        handle({job_id: jobId, status: record.status, phase: record.phase, message: record.message,
          progress: record.payload && record.payload.progress ? record.payload.progress : {},
          error: record.payload && record.payload.error ? record.payload.error : null});
      } catch (error) { finish(new Error('Invalid job event from the local server: ' + error.message)); }
    });
    source.addEventListener('heartbeat', armWatchdog);
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) finish(new Error('The job event stream is unavailable.'));
      // While CONNECTING, leave the watchdog running; it triggers the polling fallback if reconnect stalls.
    };
  });
}
const post = (p, b) => api(p, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)});
function toast(msg, kind, ms) {
  const t = document.createElement('div'); t.className = 'toast ' + (kind || ''); t.textContent = msg;
  $('toasts').appendChild(t); setTimeout(() => t.remove(), ms || (kind === 'err' ? 7000 : 3800));
}
async function withBusy(btn, label, fn) {
  const old = btn.innerHTML; btn.disabled = true; btn.innerHTML = '<span class="spin"></span>' + label;
  try { return await fn(); } finally { btn.disabled = false; btn.innerHTML = old; }
}
const typing = e => /^(INPUT|SELECT|TEXTAREA)$/.test((e.target.tagName || '')) || e.target.isContentEditable;
const download = (name, text, type) => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], {type})); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000); };
const qs = o => Object.entries(o).map(([k, v]) => k + '=' + encodeURIComponent(v)).join('&');

/* ---------- theme ---------- */
function setTheme(t) {
  document.documentElement.dataset.theme = t; store('theme', t);
  $('btnTheme').innerHTML = '<svg class="ic"><use href="#i-' + (t === 'dark' ? 'sun' : 'moon') + '"/></svg>';
}
function toggleTheme() { const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'; setTheme(t); applyColors(); if (SET.UI) { SET.UI.Theme = t; saveSetting('UI', 'Theme', t).catch(() => {}); const c = $('f_UI_Theme'); if (c) c.value = t; } }

/* ---------- status bar ---------- */
const HINTS = {
  projects: 'Work left to right: Annotate → Train → Detect & Review.   ? = shortcuts',
  annotate: 'Drag = draw box · click/drag box = select/move · Ctrl+C/V copy/paste · 1–9 class · Space = reviewed & next · ? = shortcuts',
  dataset: 'Create YOLO-OBB tiles from a georeferenced orthomosaic and issue GeoJSON.',
  training: 'Select a dataset parent folder, prepare the stratified split, then train and review metrics.',
  detection: 'Click a box to select · J/K = next/prev · C confirm · X reject · N needs review · Enter = save & next',
  inspector: 'R draw · V select/move · Ctrl+C/V copy/paste · D duplicate · Del delete · ←/→ file · Space save & next · Ctrl+S save (original is backed up)',
  settings: 'Changes are validated and saved when you leave a field.'
};
function sb(l, r) { if (l !== undefined) $('sbL').textContent = l; if (r !== undefined) $('sbR').textContent = r; }

/* ---------- tabs ---------- */
const TABS = ['projects', 'annotate', 'dataset', 'training', 'detection', 'inspector', 'settings'];
function showTab(name) {
  if (!TABS.includes(name)) name = 'projects';
  document.querySelectorAll('.ws').forEach(p => p.classList.toggle('active', p.id === 'tab-' + name));
  document.querySelectorAll('.tab').forEach(b => { const on = b.dataset.tab === name; b.setAttribute('aria-selected', on); b.tabIndex = on ? 0 : -1; });
  if (location.hash !== '#' + name) history.replaceState(null, '', '#' + name);
  store('tab', name); $('sbHint').textContent = HINTS[name]; sb('', '');
  requestAnimationFrame(() => {
    if (name === 'annotate') { VA.refresh(); drawAnnot(); drawMini(); updateStatus(); }
    if (name === 'detection') { VD.refresh(); drawDetect(); renderStats(); }
    if (name === 'inspector') { VI.refresh(); drawInsp(); }
    if (name === 'projects') updatePipeline();
    if (name === 'training') loadTrainingRuns();
  });
}
const curTab = () => (TABS.find(t => $('tab-' + t).classList.contains('active')) || 'projects');
document.querySelectorAll('.tab').forEach(b => b.addEventListener('click', () => showTab(b.dataset.tab)));
window.addEventListener('hashchange', () => showTab(location.hash.slice(1)));
function toggleDock(ws, side) {
  const el = $(ws === 'annot' ? 'lay-annot' : 'lay-det'), c = 'hide-' + side; el.classList.toggle(c); store('dock.' + ws + side, el.classList.contains(c) ? '1' : '0');
  (ws === 'annot' ? VA : VD).refresh(true); if (ws === 'annot') drawMini();
}
function updatePipeline() {
  $('pipeAnnot').textContent = A.info ? A.labels.length + ' label(s) · ' + A.reviewed.size + '/' + tileTotal() + ' tiles reviewed' : 'No source loaded';
  $('pipeTrain').textContent = $('datasetParent').value ? 'Parent: ' + $('datasetParent').value.split(/[\\/]/).slice(-2).join('/') : 'No dataset parent selected';
  const n = s => D.list.filter(d => d.review_status === s).length;
  $('pipeDet').textContent = D.list.length ? D.list.length + ' detections · ' + n('needs_review') + ' need review' : 'No detections yet';
}

const BROWSE_START = {mdSourceRoot: 'DetectInputFolder', negativeCropSource: 'DetectInputFolder', negativeFolder: 'TrainingInputFolder', rawFolderPath: 'DetectInputFolder', calibrationPath: 'DetectInputFolder', moduleFootprintsPath: 'DetectInputFolder', datasetParent: 'TrainingInputFolder', mdRaster: 'DetectInputFolder', mdGeojson: 'DetectInputFolder', mdOut: 'ExportDatasetFolder', assetPath: 'DetectInputFolder', annotPath: 'DetectInputFolder', weightsPath: 'WeightsFolder', inspRoot: 'ExportDatasetFolder', onnxWeightsPath: 'WeightsFolder', onnxOutputFolder: 'WeightsFolder'};
const browseStart = id => ((typeof SET !== 'undefined' && SET.PATHS) ? SET.PATHS[BROWSE_START[id]] : '') || '';
async function browseInto(inputId, kind, title) {
  try { const res = await post('/api/v1/browse', {kind, title, initial_dir: browseStart(inputId)}); if (res.path) { $(inputId).value = res.path; store('p.' + inputId, res.path); updatePipeline(); $(inputId).dispatchEvent(new Event('change')); } }
  catch (e) { toast('File dialog unavailable: ' + e.message + ' — paste the path instead.', 'warn'); }
}
['annotPath', 'assetPath', 'rawFolderPath', 'calibrationPath', 'calibrationCrs', 'moduleFootprintsPath', 'weightsPath', 'datasetParent', 'mdRaster', 'mdGeojson', 'mdSourceRoot', 'mdOut', 'onnxWeightsPath', 'onnxOutputFolder'].forEach(id => { const v = store('p.' + id); if (v && $(id)) $(id).value = v; $(id).addEventListener('change', () => { store('p.' + id, $(id).value); if (id === 'weightsPath') loadDetClasses($(id).value.trim()); if (id === 'moduleFootprintsPath' && $('moduleFootprintsStatus')) $('moduleFootprintsStatus').textContent = 'Path changed. Validate the selected module-footprint layer again.'; if (id === 'datasetParent') { preparedDataset = null; $('datasetScan').textContent = 'Dataset folder changed. Scan again before training.'; } updatePipeline(); }); });
const savedModuleType = store('p.moduleType');
if (savedModuleType && $('moduleType') && [...$('moduleType').options].some(option => option.value === savedModuleType)) $('moduleType').value = savedModuleType;
if ($('moduleType')) $('moduleType').addEventListener('change', () => { store('p.moduleType', $('moduleType').value); moduleTypeHint(); });
if ($('moduleType')) moduleTypeHint();
if ($('mdInputMode')) datasetInputMode();
async function pollHealth() {
  try { await api('/api/v1/health'); $('healthDot').className = 'dot ok'; $('healthTxt').textContent = 'Engine online'; }
  catch (e) { $('healthDot').className = 'dot bad'; $('healthTxt').textContent = 'Engine offline'; }
}

/* ---------- pan / zoom viewport (wheel zooms at cursor; middle/right-drag or hand tool pans) ---------- */
class View {
  constructor(wrap, canvas, onChange) {
    this.wrap = wrap; this.c = canvas; this.onChange = onChange || (() => {});
    this.s = 1; this.x = 0; this.y = 0; this.mode = 'fit'; this.hand = false; this.drag = null;
    wrap.addEventListener('wheel', e => {
      if (!this.ready()) return; e.preventDefault(); const r = wrap.getBoundingClientRect();
      this.zoomBy(Math.min(1.25, Math.max(0.8, Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015)))), e.clientX - r.left, e.clientY - r.top);
    }, {passive: false});
    wrap.addEventListener('mousedown', e => {
      if (!this.ready()) return;
      if (e.button === 1 || e.button === 2 || (e.button === 0 && this.hand)) {
        e.preventDefault(); e.stopPropagation(); this.drag = {x: e.clientX, y: e.clientY, ox: this.x, oy: this.y}; wrap.classList.add('panning');
      }
    }, true);
    window.addEventListener('mousemove', e => { if (!this.drag) return; this.mode = 'free'; this.x = this.drag.ox + e.clientX - this.drag.x; this.y = this.drag.oy + e.clientY - this.drag.y; this.apply(); });
    window.addEventListener('mouseup', () => { if (this.drag) { this.drag = null; wrap.classList.remove('panning'); } });
    wrap.addEventListener('contextmenu', e => e.preventDefault());
    new ResizeObserver(() => { if (this.mode === 'fit') this.fit(); }).observe(wrap);
  }
  size() { const r = this.wrap.getBoundingClientRect(); return [r.width, r.height]; }
  ready() { const [w, h] = this.size(); return w > 10 && h > 10 && this.c.width > 0; }
  fitScale() { const [w, h] = this.size(); return Math.min(w / this.c.width, h / this.c.height) * 0.97; }
  fit() { if (!this.ready()) return; const [w, h] = this.size(), s = this.fitScale(); this.s = s; this.x = (w - this.c.width * s) / 2; this.y = (h - this.c.height * s) / 2; this.mode = 'fit'; this.apply(); }
  refresh(force) { if (this.mode === 'fit' || force) { if (this.mode === 'fit') this.fit(); else this.apply(); } else this.apply(); }
  contentChanged() { if (this.mode === 'fit') this.fit(); else this.apply(); }
  setScale(ns, cx, cy) {
    if (!this.ready()) return; const lo = this.fitScale() * 0.4; ns = Math.min(40, Math.max(lo, ns));
    const ix = (cx - this.x) / this.s, iy = (cy - this.y) / this.s; this.x = cx - ix * ns; this.y = cy - iy * ns; this.s = ns; this.mode = 'free'; this.apply();
  }
  zoomBy(f, cx, cy) { const [w, h] = this.size(); this.setScale(this.s * f, cx ?? w / 2, cy ?? h / 2); }
  actual() { const [w, h] = this.size(); this.setScale(1, w / 2, h / 2); }
  centerOn(px, py) { const [w, h] = this.size(); this.x = w / 2 - px * this.s; this.y = h / 2 - py * this.s; this.mode = 'free'; this.apply(); }
  zoomBox(b, maxS) {
    if (!this.ready()) return; const [w, h] = this.size(), bw = Math.max(b.x1 - b.x0, 8), bh = Math.max(b.y1 - b.y0, 8);
    this.s = Math.min(maxS || 8, Math.min(w / (bw * 2.2), h / (bh * 2.2))); this.centerOn((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2);
  }
  visible(b) { const [w, h] = this.size(), x0 = this.x + b.x0 * this.s, x1 = this.x + b.x1 * this.s, y0 = this.y + b.y0 * this.s, y1 = this.y + b.y1 * this.s; return x1 > 0 && y1 > 0 && x0 < w && y0 < h; }
  apply() { this.c.style.transform = 'translate(' + this.x + 'px,' + this.y + 'px) scale(' + this.s + ')'; this.c.style.imageRendering = this.s >= 2.5 ? 'pixelated' : 'auto'; this.onChange(this); }
  setHand(on) { this.hand = on; this.wrap.classList.toggle('hand', on); }
}
const ovScale = v => Math.max(0.04, 1 / v.s);
/* ================= SHARED BOX EDITOR (draw / select / move / resize / copy / paste / undo) ================= */
const clampV = (v, lo, hi) => lo > hi ? v : Math.min(hi, Math.max(lo, v));
const rectPts = (x0, y0, x1, y1) => { const l = Math.min(x0, x1), r = Math.max(x0, x1), t = Math.min(y0, y1), b = Math.max(y0, y1); return [[l, t], [r, t], [r, b], [l, b]]; };
function isRectPts(p) {
  if (p.length !== 4) return false; const e = (a, b) => Math.abs(a - b) < 0.01;
  return (e(p[0][1], p[1][1]) && e(p[1][0], p[2][0]) && e(p[2][1], p[3][1]) && e(p[3][0], p[0][0])) || (e(p[0][0], p[1][0]) && e(p[1][1], p[2][1]) && e(p[2][0], p[3][0]) && e(p[3][1], p[0][1]));
}
class BoxEditor {
  constructor(a) {
    this.a = a; this.stack = []; this.clip = null; this.drag = null; this.mouse = null; this.pasteAt = null; this.pasteN = 0; this.lastNudge = 0;
    a.canvas.addEventListener('mousedown', e => this.down(e));
    a.canvas.addEventListener('mousemove', e => { this.mouse = this.pt(e); });
    a.canvas.addEventListener('mouseleave', () => { this.mouse = null; });
    window.addEventListener('mousemove', e => this.move(e));
    window.addEventListener('mouseup', () => this.up());
  }
  on() { return !!this.a.ready(); }
  pt(e) { const c = this.a.canvas, r = c.getBoundingClientRect(); return [(e.clientX - r.left) * c.width / r.width, (e.clientY - r.top) * c.height / r.height]; }
  reset() { this.stack = []; this.drag = null; }
  push() { this.stack.push(this.a.snapshot()); if (this.stack.length > 100) this.stack.shift(); }
  undo() { if (!this.on()) return; if (!this.stack.length) { toast('Nothing to undo.', 'info'); return; } this.a.restore(this.stack.pop()); this.drag = null; this.a.commit(); }
  select(it) { if (this.a.getSel() !== it) { this.a.setSel(it); this.a.selChanged(); } }
  handleAt(p, it) { const r = 9 * ovScale(this.a.view); let best = -1, bd = r; this.a.pts(it).forEach((q, i) => { const d = Math.hypot(q[0] - p[0], q[1] - p[1]); if (d <= bd) { bd = d; best = i; } }); return best; }
  hitAt(p) { let hit = null, best = Infinity; this.a.items().forEach(it => { const q = this.a.pts(it); if (inPoly(p, q)) { const ar = polyArea(q); if (ar < best) { best = ar; hit = it; } } }); return hit; }
  down(e) {
    const a = this.a; if (e.button !== 0 || a.view.hand || !this.on()) return; e.preventDefault();
    if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
    const p = this.pt(e), sel = a.getSel(), force = e.shiftKey || (a.forceDraw && a.forceDraw());
    if (!force && sel && a.items().includes(sel)) {
      const h = this.handleAt(p, sel);
      if (h >= 0) { const o = a.pts(sel).map(q => q.slice()); this.push(); this.drag = {kind: 'resize', it: sel, orig: o, i: h, rect: isRectPts(o), moved: false}; return; }
    }
    const hit = force ? null : this.hitAt(p);
    if (hit) { this.select(hit); this.push(); this.drag = {kind: 'move', it: hit, orig: a.pts(hit).map(q => q.slice()), p0: p, moved: false}; return; }
    if (force || a.drawOnEmpty()) { const dl = a.drawLimits(); if (p[0] < dl.x0 || p[1] < dl.y0 || p[0] > dl.x1 || p[1] > dl.y1) { toast('A label must start inside the image. Partial out-of-image labels are not allowed.', 'warn'); return; } this.drag = {kind: 'draw', p0: p, p1: p, hadSel: !!sel}; return; }
    if (sel) { a.setSel(null); a.selChanged(); a.redraw(); }
  }
  move(e) {
    const d = this.drag, a = this.a; if (!d) return; const p = this.pt(e), lim = a.limits();
    if (d.kind === 'draw') { const dl = a.drawLimits(); d.invalid = !Number.isFinite(p[0]) || !Number.isFinite(p[1]) || p[0] < dl.x0 || p[1] < dl.y0 || p[0] > dl.x1 || p[1] > dl.y1; d.p1 = p; a.redraw(); return; }
    if (d.kind === 'move') {
      let dx = p[0] - d.p0[0], dy = p[1] - d.p0[1];
      if (!d.moved && Math.hypot(dx, dy) < 2 * ovScale(a.view)) return;
      const b = bbox(d.orig); dx = clampV(dx, lim.x0 - b.x0, lim.x1 - b.x1); dy = clampV(dy, lim.y0 - b.y0, lim.y1 - b.y1);
      d.moved = true; a.setPts(d.it, d.orig.map(q => [q[0] + dx, q[1] + dy])); a.redraw(); return;
    }
    const c = [p[0], p[1]]; // Keep the true dragged corner; commit rejects the entire OBB if it leaves the image.
    if (d.rect) {
      const opp = d.orig[(d.i + 2) % 4], r = rectPts(opp[0], opp[1], c[0], c[1]), b = bbox(d.orig), l = r[0][0], rr = r[1][0], t = r[0][1], bt = r[2][1];
      a.setPts(d.it, d.orig.map(v => [Math.abs(v[0] - b.x0) <= Math.abs(v[0] - b.x1) ? l : rr, Math.abs(v[1] - b.y0) <= Math.abs(v[1] - b.y1) ? t : bt]));
    } else { const q = d.orig.map(v => v.slice()); q[d.i] = c; a.setPts(d.it, q); }
    d.moved = true; a.redraw();
  }
  up() {
    const d = this.drag, a = this.a; if (!d) return; this.drag = null;
    if (d.kind === 'draw') {
      if (d.invalid) { toast('Annotation discarded: all four corners must remain inside the image. No partial issue box was saved.', 'warn', 6000); a.redraw(); return; }
      if (Math.abs(d.p1[0] - d.p0[0]) >= 3 && Math.abs(d.p1[1] - d.p0[1]) >= 3) { this.push(); const it = a.build(null, rectPts(d.p0[0], d.p0[1], d.p1[0], d.p1[1])); a.setSel(it); a.commit(); a.selChanged(); }
      else { if (d.hadSel) { a.setSel(null); a.selChanged(); } a.redraw(); }
      return;
    }
    if (d.moved) a.commit(); else { this.stack.pop(); a.redraw(); }
  }
  cancel() {
    const d = this.drag, a = this.a; if (!d) return false; this.drag = null;
    if (d.kind !== 'draw') { a.setPts(d.it, d.orig); this.stack.pop(); } a.redraw(); return true;
  }
  escape() { if (this.cancel()) return; if (this.a.getSel()) { this.a.setSel(null); this.a.selChanged(); this.a.redraw(); } }
  needSel() { const s = this.a.getSel(); if (!s) toast('Select a box first.', 'info'); return s; }
  copy(quiet) {
    const a = this.a, s = this.needSel(); if (!s) return false; const q = a.pts(s), b = bbox(q);
    this.clip = {rel: q.map(p => [p[0] - b.x0, p[1] - b.y0]), w: b.x1 - b.x0, h: b.y1 - b.y0, data: a.dataOf(s)}; this.pasteAt = null; this.pasteN = 0;
    if (!quiet) toast('Box copied. Ctrl+V pastes at the cursor.', 'ok', 1500); return true;
  }
  cut() { if (this.copy(true)) { this.remove(); toast('Box cut. Ctrl+V pastes it.', 'ok', 1500); } }
  place(clip, cx, cy) {
    const lim = this.a.limits(); const x0 = cx - clip.w / 2, y0 = cy - clip.h / 2;
    const dx = clampV(x0, lim.x0, lim.x1 - clip.w) - x0, dy = clampV(y0, lim.y0, lim.y1 - clip.h) - y0;
    return clip.rel.map(p => [p[0] + x0 + dx, p[1] + y0 + dy]);
  }
  paste() {
    const a = this.a; if (!this.on()) return; if (!this.clip) { toast('Nothing copied yet. Select a box and press Ctrl+C.', 'info'); return; }
    const dl = a.drawLimits(); let cx, cy;
    if (this.mouse && this.mouse[0] >= dl.x0 && this.mouse[0] <= dl.x1 && this.mouse[1] >= dl.y0 && this.mouse[1] <= dl.y1) { cx = this.mouse[0]; cy = this.mouse[1]; } else { cx = (dl.x0 + dl.x1) / 2; cy = (dl.y0 + dl.y1) / 2; }
    if (this.pasteAt && Math.hypot(this.pasteAt[0] - cx, this.pasteAt[1] - cy) < 1) { this.pasteN++; } else { this.pasteN = 0; this.pasteAt = [cx, cy]; }
    const k = 12 * this.pasteN * ovScale(a.view) * Math.max(1, a.view.s);
    this.push(); const it = a.build(this.clip.data, this.place(this.clip, cx + k, cy + k)); a.setSel(it); a.commit(); a.selChanged();
  }
  duplicate() {
    const a = this.a, s = this.needSel(); if (!s) return; const q = a.pts(s), b = bbox(q), lim = a.limits();
    const clip = {rel: q.map(p => [p[0] - b.x0, p[1] - b.y0]), w: b.x1 - b.x0, h: b.y1 - b.y0, data: a.dataOf(s)};
    const dx = b.x1 + 12 <= lim.x1 ? 12 : -12, dy = b.y1 + 12 <= lim.y1 ? 12 : -12;
    this.push(); const it = a.build(clip.data, this.place(clip, (b.x0 + b.x1) / 2 + dx, (b.y0 + b.y1) / 2 + dy)); a.setSel(it); a.commit(); a.selChanged();
  }
  remove() { const a = this.a, s = this.needSel(); if (!s) return; this.push(); a.remove(s); a.setSel(null); a.commit(); a.selChanged(); }
  nudge(dx, dy) {
    const a = this.a, s = a.getSel(); if (!s) { toast('Select a box first.', 'info'); return; }
    const q = a.pts(s), b = bbox(q), lim = a.limits(); dx = clampV(dx, lim.x0 - b.x0, lim.x1 - b.x1); dy = clampV(dy, lim.y0 - b.y0, lim.y1 - b.y1); if (!dx && !dy) return;
    const now = Date.now(); if (now - this.lastNudge > 700) this.push(); this.lastNudge = now;
    a.setPts(s, q.map(p => [p[0] + dx, p[1] + dy])); a.commit();
  }
  drawPreview(ctx, sc, color) {
    const d = this.drag; if (!d || d.kind !== 'draw') return;
    ctx.save(); ctx.setLineDash([6 * sc, 4 * sc]); ctx.strokeStyle = color; ctx.lineWidth = 2 * sc; ctx.strokeRect(Math.min(d.p0[0], d.p1[0]), Math.min(d.p0[1], d.p1[1]), Math.abs(d.p1[0] - d.p0[0]), Math.abs(d.p1[1] - d.p0[1])); ctx.restore();
  }
  drawHandles(ctx, pts, sc) { ctx.save(); pts.forEach(p => { ctx.fillStyle = '#fff'; ctx.strokeStyle = '#000'; ctx.lineWidth = 1 * sc; ctx.fillRect(p[0] - 4 * sc, p[1] - 4 * sc, 8 * sc, 8 * sc); ctx.strokeRect(p[0] - 4 * sc, p[1] - 4 * sc, 8 * sc, 8 * sc); }); ctx.restore(); }
}
function toggleHand(w) { const v = w === 'A' ? VA : w === 'I' ? VI : VD, on = !v.hand; v.setHand(on); $('hand' + w).setAttribute('aria-pressed', on); }

/* ================= PROJECTS ================= */
async function loadProjects() {
  const tb = $('projectsTable');
  try {
    const rows = await api('/api/v1/projects');
    tb.innerHTML = rows.length ? rows.map(p => '<tr><td><strong>' + esc(p.name) + '</strong></td><td>' + esc(p.profile) + '</td><td>' + esc(String(p.created_at).slice(0, 19).replace('T', ' ')) + '</td><td class="mono" style="color:var(--faint)">' + esc(String(p.id).slice(0, 8)) + ' <button class="btn sm ghost" onclick="navigator.clipboard&&navigator.clipboard.writeText(\'' + esc(p.id) + '\').then(()=>toast(\'ID copied\',\'ok\'))">copy</button></td></tr>').join('')
      : '<tr><td colspan="4" class="empty">No projects yet — create your first one.</td></tr>';
  } catch (e) { tb.innerHTML = '<tr><td colspan="4" class="empty">' + esc(e.message) + '</td></tr>'; }
}
async function createProject() {
  const name = $('projName').value.trim();
  if (!name) { toast('Enter a project name first.', 'warn'); $('projName').focus(); return; }
  try { await withBusy($('btnCreateProj'), 'Creating…', () => post('/api/v1/projects', {name, settings: {}})); $('projName').value = ''; toast('Project created', 'ok'); loadProjects(); }
  catch (e) { toast(e.message, 'err'); }
}
$('projName').addEventListener('keydown', e => { if (e.key === 'Enter') createProject(); });

/* ================= ANNOTATE ================= */
const A = {classes: [], byId: {}, tax: null, showAll: true, active: null, info: null, tw: 1024, th: 1024, ov: 0.2, idx: -1, img: null,
  labels: [], history: [], reviewed: new Set(), pts: [], hover: -1, sel: null, mouse: null, overview: null, dirty: false, uid: 1, token: 0, lastExport: null, hot: [],
  boxes: true, names: true, enh: false, exporting: false, poly: false};
const aC = $('annotCanvas'), aX = aC.getContext('2d'), mini = $('mini'), mX = mini.getContext('2d');
const VA = new View($('annotWrap'), aC, v => { $('zoomA').textContent = Math.round(v.s * 100) + '%'; drawAnnot(); });
const r2 = v => Math.round(v * 100) / 100;
function annotationPointsInsideSource(points) {
  if (!A.info || !Array.isArray(points) || points.length !== 4) return false;
  return points.every(point => Array.isArray(point) && point.length === 2 &&
    Number.isFinite(Number(point[0])) && Number.isFinite(Number(point[1])) &&
    Number(point[0]) >= 0 && Number(point[1]) >= 0 &&
    Number(point[0]) <= A.info.width && Number(point[1]) <= A.info.height);
}
function removeOutOfImageAnnotations() {
  if (!A.info) return 0;
  const before = A.labels.length;
  const kept = A.labels.filter(label => annotationPointsInsideSource(label.pts));
  const removed = before - kept.length;
  if (removed) {
    const validIds = new Set(kept.map(label => label.uid));
    A.labels = kept;
    A.history = A.history.filter(uid => validIds.has(uid));
    if (A.sel && !validIds.has(A.sel)) A.sel = null;
    toast(removed + ' annotation(s) removed: all four corners must be inside the source image.', 'warn', 6000);
  }
  return removed;
}
const EA = new BoxEditor({
  canvas: aC, view: VA, ready: () => !!(A.img && A.info && A.idx >= 0 && !A.poly),
  items: () => A.boxes ? A.labels : [],
  pts: l => { const w = curWin(); return l.pts.map(p => [p[0] - w.x, p[1] - w.y]); },
  setPts: (l, q) => { const w = curWin(); l.pts = q.map(p => [r2(p[0] + w.x), r2(p[1] + w.y)]); A.dirty = true; },
  getSel: () => A.labels.find(l => l.uid === A.sel) || null,
  setSel: l => { A.sel = l ? l.uid : null; },
  selChanged: () => { renderLabels(); drawAnnot(); },
  limits: () => { const w = curWin(), i = A.info; return {x0: -w.x, y0: -w.y, x1: i.width - w.x, y1: i.height - w.y}; },
  drawLimits: () => { const w = curWin(); return {x0: 0, y0: 0, x1: w.w, y1: w.h}; },
  drawOnEmpty: () => true,
  dataOf: l => ({class_id: l.class_id}),
  build: (d, q) => { const n = {uid: A.uid++, class_id: d ? d.class_id : A.active, pts: []}; EA.a.setPts(n, q); A.labels.push(n); A.history.push(n.uid); return n; },
  remove: l => { A.labels = A.labels.filter(x => x !== l); A.history = A.history.filter(h => h !== l.uid); },
  snapshot: () => JSON.stringify({labels: A.labels, sel: A.sel}),
  restore: s => { const o = JSON.parse(s); A.labels = o.labels; A.sel = o.sel; },
  redraw: () => drawAnnot(),
  commit: () => { removeOutOfImageAnnotations(); A.dirty = true; renderLabels(); drawAnnot(); drawMini(); autosave(); },
});

function toggleA(k) {
  A[k] = !A[k]; const id = {boxes: 'tgBoxesA', names: 'tgNamesA', enh: 'tgEnhA', poly: 'tgPolyA'}[k]; $(id).setAttribute('aria-pressed', A[k]);
  if (k === 'poly') A.pts = [];
  if (k === 'enh') { aC.classList.toggle('enh', A.enh); store('enhA', A.enh ? '1' : '0'); } drawAnnot();
}
async function loadClasses() {
  try {
    const t = await api('/api/v1/annotation/classes');
    A.tax = t; A.classes = t.classes; A.byId = Object.fromEntries(t.classes.map(c => [c.class_id, c]));
    A.hot = t.classes.filter(c => c.default).slice(0, 9).map(c => c.class_id);
    const saved = Number(store('cls'));
    A.active = A.byId[saved] ? saved : (A.hot[0] || t.classes[0].class_id);
    $('taxInfo').textContent = t.name + ' · ' + t.classes.length;
    renderClasses();
  } catch (e) { $('classList').innerHTML = '<div class="empty">' + esc(e.message) + '</div>'; toast('Class list failed: ' + e.message, 'err'); }
}
function renderClasses() {
  const q = $('classSearch').value.trim().toLowerCase();
  const ok = c => !q || c.name.includes(q) || c.display_name.toLowerCase().includes(q) || String(c.class_id).includes(q);
  const item = c => { const h = A.hot.indexOf(c.class_id);
    return '<button class="cls' + (c.class_id === A.active ? ' active' : '') + '" onclick="setClass(' + c.class_id + ')"><span class="sw" style="background:' + c.color + '"></span><span class="cls-main"><b>' + esc(c.display_name) + '</b><small>Class ID ' + c.class_id + '</small></span>' + (h >= 0 ? '<kbd>' + (h + 1) + '</kbd>' : '') + '</button>'; };
  const sec = (title, arr) => arr.length ? '<div class="cls-h">' + esc(title) + '</div>' + arr.map(item).join('') : '';
  let html = sec('Common', A.classes.filter(c => c.default && ok(c)));
  const rest = A.classes.filter(c => !c.default && ok(c));
  if (A.showAll || q) { [...new Set(rest.map(c => c.group))].forEach(g => { html += sec(g, rest.filter(c => c.group === g)); }); }
  else if (rest.length) html += '<button class="btn link" style="margin-top:8px" onclick="A.showAll=true;renderClasses()">Show all ' + A.classes.length + ' classes</button>';
  if (!html) html = '<div class="empty">No matching class.</div>';
  $('classList').innerHTML = html;
  const c = A.byId[A.active];
  $('activeCls').innerHTML = c ? '<span class="sw" style="background:' + c.color + '"></span><div><b>' + esc(c.display_name) + '</b><small>Drawing with this class</small></div>' : '';
}
function setClass(id) { A.active = id; store('cls', id); renderClasses(); drawAnnot(); }

function onProfile() { $('customTile').style.display = $('tileProfileA').value === 'custom' ? '' : 'none'; }
function openSource() { onProfile(); $('srcDlg').showModal(); setTimeout(() => $('annotPath').focus(), 30); }
function tileParams() {
  let w, h; const v = $('tileProfileA').value;
  if (v === 'custom') { w = Number($('ctW').value); h = Number($('ctH').value); } else [w, h] = v.split('x').map(Number);
  const ov = Number($('overlapPct').value) / 100;
  if (!(w >= 64 && w <= 4096 && h >= 64 && h <= 4096)) throw new Error('Tile size must be between 64 and 4096 px.');
  if (!(ov >= 0 && ov <= 0.5)) throw new Error('Overlap must be between 0 and 50%.');
  return {w, h, ov};
}
function winAt(idx) {
  const i = A.info, cols = i.x_starts.length, r = Math.floor(idx / cols), c = idx % cols, x = i.x_starts[c], y = i.y_starts[r];
  return {idx, r, c, x, y, w: Math.min(A.tw, i.width - x), h: Math.min(A.th, i.height - y), id: 'r' + pad4(r) + '_c' + pad4(c)};
}
const curWin = () => (A.info && A.idx >= 0 ? winAt(A.idx) : null);
const tileTotal = () => A.info ? A.info.x_starts.length * A.info.y_starts.length : 0;
function parseTile(id) { const m = /^r(\d+)_c(\d+)$/.exec(id); if (!m || !A.info) return -1; const r = +m[1], c = +m[2]; return (r < A.info.y_starts.length && c < A.info.x_starts.length) ? r * A.info.x_starts.length + c : -1; }
function axisHits(starts, size, total, lo, hi) { const out = []; starts.forEach((s, i) => { if (s <= lo && s + Math.min(size, total - s) >= hi) out.push(i); }); return out; }
function bbox(pts) { const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]); return {x0: Math.min(...xs), x1: Math.max(...xs), y0: Math.min(...ys), y1: Math.max(...ys)}; }
function tileForLabel(l) {
  if (!A.info) return -1; const b = bbox(l.pts), i = A.info, cols = i.x_starts.length;
  const cx = axisHits(i.x_starts, A.tw, i.width, b.x0, b.x1), cy = axisHits(i.y_starts, A.th, i.height, b.y0, b.y1);
  let best = -1, bd = Infinity; const mx = (b.x0 + b.x1) / 2, my = (b.y0 + b.y1) / 2;
  cy.forEach(r => cx.forEach(c => { const d = Math.hypot(i.x_starts[c] + A.tw / 2 - mx, i.y_starts[r] + A.th / 2 - my); if (d < bd) { bd = d; best = r * cols + c; } }));
  return best;
}

async function loadAsset(restore) {
  const path = $('annotPath').value.trim();
  if (!path) { toast('Choose an orthomosaic or image first.', 'warn'); return; }
  let p; try { p = tileParams(); } catch (e) { toast(e.message, 'warn'); return; }
  const changed = !A.info || A.info.path !== path || A.tw !== p.w || A.th !== p.h || A.ov !== p.ov;
  if (changed && A.labels.length && !restore && !confirm('Loading a different source or tiling discards the ' + A.labels.length + ' current label(s). Save the session first if you need them. Continue?')) return;
  store('p.annotPath', path);
  try {
    await withBusy($('btnLoadAsset'), 'Inspecting…', async () => {
      const info = await api('/api/v1/annotation/asset?' + qs({path, tile_width: p.w, tile_height: p.h, overlap: p.ov}));
      if (changed && !restore) { A.labels = []; A.history = []; A.reviewed = new Set(); A.pts = []; A.sel = null; }
      EA.reset(); A.info = info; A.tw = p.w; A.th = p.h; A.ov = p.ov; A.overview = null;
      $('srcDlg').close(); $('annotEmpty').hidden = true; VA.mode = 'fit';
      renderInfo(); loadOverview(path);
      if (changed && !restore) tryAutosave();
      renderLabels(); goTile(0); updatePipeline();
    });
  } catch (e) { toast(e.message, 'err'); }
}
function renderInfo() {
  const i = A.info, c = [];
  c.push('<span class="chip"><b>' + esc(i.path.split(/[\\/]/).pop()) + '</b></span>');
  c.push(i.width.toLocaleString() + ' × ' + i.height.toLocaleString() + ' px', i.band_count + ' band(s) · ' + i.dtypes.join('/'), i.georeferenced ? 'CRS ' + i.crs : 'No CRS', i.rows + ' × ' + i.cols + ' = ' + i.tile_count.toLocaleString() + ' tiles @ ' + A.tw + '×' + A.th, 'display render · no temperature values');
  $('assetInfo').innerHTML = c.map((t, k) => k === 0 ? t : '<span class="chip">' + esc(t) + '</span>').join('') + i.warnings.map(w => '<span class="chip warn" title="' + esc(w) + '">⚠ ' + esc(w.length > 70 ? w.slice(0, 67) + '…' : w) + '</span>').join('');
}
function loadOverview(path) {
  const img = new Image(); img.onload = () => { A.overview = img; drawMini(); }; img.onerror = () => { A.overview = null; drawMini(); };
  img.src = '/api/v1/annotation/overview?' + qs({path, max_side: 768});
}
function goTile(idx) {
  if (!A.info) return; const n = tileTotal(); if (idx < 0 || idx >= n) return;
  A.pts = []; A.idx = idx; const w = winAt(idx), token = ++A.token;
  $('annotBusy').hidden = false; $('tileId').textContent = w.id; updateStatus();
  const img = new Image();
  img.onload = () => { if (token !== A.token) return; A.img = img; const sizeChanged = aC.width !== img.naturalWidth || aC.height !== img.naturalHeight; aC.width = img.naturalWidth; aC.height = img.naturalHeight; $('annotBusy').hidden = true; if (sizeChanged || VA.mode === 'fit') VA.fit(); else VA.apply(); drawAnnot(); drawMini(); };
  img.onerror = () => { if (token !== A.token) return; $('annotBusy').hidden = true; toast('Could not load tile ' + w.id, 'err'); };
  img.src = '/api/v1/annotation/tile?' + qs({path: A.info.path, tile_id: w.id, tile_width: A.tw, tile_height: A.th, overlap: A.ov});
  drawMini();
}
function stepTile(d) { if (A.info) goTile(Math.min(tileTotal() - 1, Math.max(0, A.idx + d))); }
function moveRow(d) { if (A.info) { const cols = A.info.x_starts.length, n = A.idx + d * cols; if (n >= 0 && n < tileTotal()) goTile(n); } }
function nextUnreviewed() {
  if (!A.info) { toast('Open a source first.', 'warn'); return; } const n = tileTotal();
  for (let k = 1; k <= n; k++) { const i = (A.idx + k) % n; if (!A.reviewed.has(i)) { goTile(i); return; } }
  toast('Every tile is reviewed', 'ok');
}
function markReviewed() { if (!A.info) { toast('Open a source first.', 'warn'); return; } A.reviewed.add(A.idx); A.dirty = true; autosave(); updatePipeline(); if (A.reviewed.size < tileTotal()) nextUnreviewed(); else { updateStatus(); drawMini(); } }
function updateStatus() {
  if (!A.info) { $('annotStatus').textContent = ''; sb('No source loaded'); return; }
  const w = winAt(A.idx), t = 'Tile ' + (A.idx + 1).toLocaleString() + ' / ' + tileTotal().toLocaleString();
  $('annotStatus').textContent = t + (A.reviewed.has(A.idx) ? ' ✓ reviewed' : '') + ' · ' + A.reviewed.size.toLocaleString() + ' reviewed';
  if (curTab() === 'annotate') sb(t + ' · origin (' + w.x + ', ' + w.y + ') · ' + A.labels.length + ' label(s)');
  $('miniInfo').textContent = A.info.rows + '×' + A.info.cols;
}

function drawAnnot() {
  const w = curWin();
  if (!A.img || !w) { aX.clearRect(0, 0, aC.width, aC.height); return; }
  const s = ovScale(VA);
  aX.clearRect(0, 0, aC.width, aC.height); aX.drawImage(A.img, 0, 0);
  aX.fillStyle = 'rgba(0,0,0,.5)';
  if (w.w < A.tw) aX.fillRect(w.w, 0, A.tw - w.w, A.th);
  if (w.h < A.th) aX.fillRect(0, w.h, A.tw, A.th - w.h);
  aX.font = '600 ' + (12 * s) + 'px sans-serif';
  if (A.boxes) A.labels.forEach((l, i) => {
    const pts = l.pts.map(p => [p[0] - w.x, p[1] - w.y]), b = bbox(pts);
    if (b.x1 < 0 || b.y1 < 0 || b.x0 > w.w || b.y0 > w.h) return;
    const inside = b.x0 >= 0 && b.y0 >= 0 && b.x1 <= w.w && b.y1 <= w.h, col = (A.byId[l.class_id] || {}).color || '#fff', hv = i === A.hover, sel = l.uid === A.sel;
    aX.beginPath(); pts.forEach((p, k) => k ? aX.lineTo(p[0], p[1]) : aX.moveTo(p[0], p[1])); aX.closePath();
    if (sel) { aX.strokeStyle = '#fff'; aX.lineWidth = 5 * s; aX.setLineDash([]); aX.stroke(); }
    aX.strokeStyle = col; aX.lineWidth = (hv || sel ? 3 : 2) * s; aX.setLineDash(inside ? [] : [6 * s, 4 * s]);
    if (hv || sel) { aX.fillStyle = col + '44'; aX.fill(); } aX.stroke(); aX.setLineDash([]);
    if (sel) pts.forEach(p => { aX.fillStyle = '#fff'; aX.fillRect(p[0] - 3 * s, p[1] - 3 * s, 6 * s, 6 * s); });
    if (A.names) { const txt = '#' + (i + 1) + ' ' + ((A.byId[l.class_id] || {}).display_name || ('Invalid class ID (' + l.class_id + ')')); aX.lineWidth = 3 * s; aX.strokeStyle = '#000c'; aX.strokeText(txt, pts[0][0], Math.max(12 * s, pts[0][1] - 4 * s)); aX.fillStyle = col; aX.fillText(txt, pts[0][0], Math.max(12 * s, pts[0][1] - 4 * s)); }
  });
  const col = (A.byId[A.active] || {}).color || '#38bdf8';
  if (A.pts.length) {
    aX.strokeStyle = col; aX.lineWidth = 2 * s; aX.beginPath(); A.pts.forEach((p, k) => k ? aX.lineTo(p[0], p[1]) : aX.moveTo(p[0], p[1]));
    if (A.mouse) aX.lineTo(A.mouse[0], A.mouse[1]); aX.stroke();
    A.pts.forEach(p => { aX.fillStyle = col; aX.beginPath(); aX.arc(p[0], p[1], 4 * s, 0, 7); aX.fill(); });
  }
  EA.drawPreview(aX, s, col);
  const c = A.byId[A.active];
  $('annotHint').textContent = A.poly ? (A.pts.length ? 'Corner ' + (A.pts.length + 1) + ' of 4 · Esc to cancel' : (c ? 'Click 4 corners · ' + c.display_name : 'Click 4 corners to draw an oriented box')) : ((c ? 'Drag to draw · ' + c.display_name : 'Drag to draw a box') + ' · click = select/move');
}
function toTile(e) { const r = aC.getBoundingClientRect(); return [(e.clientX - r.left) * aC.width / r.width, (e.clientY - r.top) * aC.height / r.height]; }
let raf = 0;
aC.addEventListener('mousemove', e => {
  if (!A.img) return; A.mouse = toTile(e); const w = curWin();
  if (w) sb(undefined, 'x ' + Math.round(w.x + A.mouse[0]) + '  y ' + Math.round(w.y + A.mouse[1]));
  if (A.pts.length && !raf) raf = requestAnimationFrame(() => { raf = 0; drawAnnot(); });
});
aC.addEventListener('mouseleave', () => { A.mouse = null; sb(undefined, ''); if (A.pts.length) drawAnnot(); });
aC.addEventListener('click', e => {
  if (VA.hand || !A.poly) return;
  if (!A.img) { toast('Open a source first.', 'warn'); return; } const w = curWin(), [x, y] = toTile(e);
  if (!Number.isFinite(x) || !Number.isFinite(y) || x < 0 || y < 0 || x > w.w || y > w.h) { toast('That point is outside the image. The complete issue label is discarded; partial boxes are not allowed.', 'warn'); A.pts = []; drawAnnot(); return; }
  A.pts.push([x, y]);
  if (A.pts.length === 4) {
    const points = A.pts.map(p => [Math.round((p[0] + w.x) * 100) / 100, Math.round((p[1] + w.y) * 100) / 100]);
    if (!annotationPointsInsideSource(points)) { A.pts = []; toast('Annotation discarded: all four corners must be inside the original image.', 'warn'); drawAnnot(); return; }
    const l = {uid: A.uid++, class_id: A.active, pts: points};
    EA.push(); A.labels.push(l); A.history.push(l.uid); A.sel = l.uid; A.pts = []; A.dirty = true; renderLabels(); autosave();
  }
  drawAnnot();
});
function undoA() { if (A.pts.length) { A.pts.pop(); drawAnnot(); return; } EA.undo(); }
function clearAllAnnots() { if (!A.labels.length || !confirm('Delete all ' + A.labels.length + ' labels?')) return; EA.push(); A.labels = []; A.history = []; A.pts = []; A.sel = null; renderLabels(); drawAnnot(); drawMini(); autosave(); }
function deleteLabel(i) { EA.push(); const u = A.labels[i].uid; A.labels.splice(i, 1); A.history = A.history.filter(h => h !== u); if (A.sel === u) A.sel = null; renderLabels(); drawAnnot(); drawMini(); autosave(); }
function delSelected() { const i = A.labels.findIndex(l => l.uid === A.sel); if (i < 0) { toast('Select a label in the list first.', 'warn'); return; } deleteLabel(i); }
function dupLabel() { if (!A.info) { toast('Open a source first.', 'warn'); return; } EA.duplicate(); }
function selectLabel(i) { A.sel = A.labels[i].uid; const t = tileForLabel(A.labels[i]); renderLabels(); if (t >= 0 && t !== A.idx) goTile(t); else drawAnnot(); }
function hoverLabel(i) { A.hover = i; drawAnnot(); }
function renderLabels() {
  $('annotCount').textContent = A.labels.length; $('bAnnot').textContent = A.labels.length || '';
  const tally = {}; A.labels.forEach(l => { tally[l.class_id] = (tally[l.class_id] || 0) + 1; });
  $('classTally').innerHTML = Object.entries(tally).map(([id, n]) => { const c = A.byId[id] || {}; return '<span class="chip lbl-chip"><span class="sw" style="background:' + (c.color || '#fff') + '"></span>' + esc(c.display_name || ('Invalid class ID (' + id + ')')) + ' <b>' + n + '</b></span>'; }).join('');
  $('annotTable').innerHTML = A.labels.length ? A.labels.map((l, i) => { const c = A.byId[l.class_id] || {}, t = tileForLabel(l);
    return '<tr class="clickable' + (l.uid === A.sel ? ' selected' : '') + '" onmouseenter="hoverLabel(' + i + ')" onmouseleave="hoverLabel(-1)" onclick="selectLabel(' + i + ')"><td>' + (i + 1) + '</td><td><span class="lbl-chip"><span class="sw" style="background:' + (c.color || '#fff') + '"></span>' + esc(c.display_name || ('Invalid class ID (' + l.class_id + ')')) + '</span></td><td class="mono" style="color:var(--faint)">' + (t >= 0 ? winAt(t).id : '—') + '</td><td><button class="btn sm ghost" onclick="event.stopPropagation();deleteLabel(' + i + ')" aria-label="Delete label ' + (i + 1) + '">✕</button></td></tr>'; }).join('')
    : '<tr><td class="empty">No labels yet. Pick a class and drag a box on the image.</td></tr>';
  drawMini(); if (curTab() === 'annotate') updateStatus(); updatePipeline();
}
function drawMini() {
  if (!A.info) { mX.clearRect(0, 0, mini.width, mini.height); return; }
  const i = A.info, wrapW = Math.max(120, mini.parentElement.clientWidth - 2), sc = Math.min(wrapW / i.width, 260 / i.height);
  mini.width = Math.max(1, Math.round(i.width * sc)); mini.height = Math.max(1, Math.round(i.height * sc)); mini.style.width = mini.width + 'px';
  A.msc = sc; mX.fillStyle = '#020617'; mX.fillRect(0, 0, mini.width, mini.height);
  if (A.overview) mX.drawImage(A.overview, 0, 0, mini.width, mini.height);
  const rect = (idx, fill, stroke) => { const w = winAt(idx); if (fill) { mX.fillStyle = fill; mX.fillRect(w.x * sc, w.y * sc, w.w * sc, w.h * sc); } if (stroke) { mX.strokeStyle = stroke; mX.lineWidth = 2; mX.strokeRect(w.x * sc, w.y * sc, w.w * sc, w.h * sc); } };
  if ((A.tw * (1 - A.ov)) * sc >= 6) { mX.strokeStyle = 'rgba(255,255,255,.16)'; mX.lineWidth = 1; mX.beginPath(); i.x_starts.forEach(x => { mX.moveTo(x * sc, 0); mX.lineTo(x * sc, mini.height); }); i.y_starts.forEach(y => { mX.moveTo(0, y * sc); mX.lineTo(mini.width, y * sc); }); mX.stroke(); }
  A.reviewed.forEach(idx => rect(idx, 'rgba(16,185,129,.28)'));
  const lt = new Set(); A.labels.forEach(l => { const t = tileForLabel(l); if (t >= 0) lt.add(t); }); lt.forEach(idx => rect(idx, 'rgba(249,115,22,.5)'));
  if (A.idx >= 0) rect(A.idx, null, '#fff');
}
mini.addEventListener('click', e => {
  if (!A.info) return; const r = mini.getBoundingClientRect(), x = (e.clientX - r.left) / A.msc * (mini.width / r.width), y = (e.clientY - r.top) / A.msc * (mini.height / r.height), i = A.info;
  const near = (arr, size, v) => arr.reduce((b, s, k) => Math.abs(s + size / 2 - v) < Math.abs(arr[b] + size / 2 - v) ? k : b, 0);
  goTile(near(i.y_starts, A.th, y) * i.x_starts.length + near(i.x_starts, A.tw, x));
});
window.addEventListener('resize', () => { drawMini(); });

/* export / session */
async function exportDataset() {
  if (A.exporting) return;
  if (!A.info) { toast('Open a source first.', 'warn'); return; }
  if (!A.labels.length && !A.reviewed.size) { toast('Nothing to export — add labels or mark tiles reviewed.', 'warn'); return; }
  const dir = await post('/api/v1/browse', {kind: 'dir', title: 'Choose export folder', initial_dir: (SET.PATHS && SET.PATHS.ExportDatasetFolder) || ''}).then(r => r.path).catch(e => { toast('Folder dialog unavailable: ' + e.message, 'err'); return ''; });
  if (!dir) return;
  A.exporting = true;
  try {
    const res = await withBusy($('btnExport'), 'Exporting…', () => post('/api/v1/annotation/export-dataset', {asset_path: A.info.path, out_dir: dir, tile_width: A.tw, tile_height: A.th, overlap: A.ov,
      labels: A.labels.map(l => ({class_id: l.class_id, points: l.pts})), reviewed_tile_ids: [...A.reviewed].map(i => winAt(i).id)}));
    A.lastExport = res; $('useLastExport').style.display = '';
    $('exportOut').innerHTML = '<div class="banner"><span class="pill s-ok">Exported</span> ' + res.tiles_written + ' tiles (' + res.labelled_tiles + ' labelled, ' + res.negative_tiles + ' negative) · ' + res.label_instances_written + ' label instances · ' + res.classes.length + ' class(es)<br><span style="color:var(--faint);word-break:break-all">' + esc(res.dataset_dir) + '</span>'
      + (res.unassigned_count ? '<br><span class="pill s-warn">' + res.unassigned_count + ' label(s) not exported</span> ' + esc(res.unassigned.map(u => '#' + u.label_number + ' ' + u.reason).join('; ')) : '') + '<div style="margin-top:8px"><button class="btn sm primary" onclick="useLastExport();showTab(\'training\')">Train on this dataset →</button></div></div>';
    $('exportOut').closest('details').open = true;
    toast('Dataset exported', 'ok'); A.dirty = false;
  } catch (e) { toast(e.message, 'err'); $('exportOut').innerHTML = '<div class="banner warn">' + esc(e.message) + '</div>'; $('exportOut').closest('details').open = true; }
  finally { A.exporting = false; }
}
function useLastExport() { if (A.lastExport) { $('datasetParent').value = A.lastExport.dataset_dir; store('p.datasetParent', A.lastExport.dataset_dir); updatePipeline(); showTab('training'); prepareTrainingDataset(); toast('Dataset folder selected', 'ok'); } }
function sessionPayload() { return {version: 1, asset_path: A.info ? A.info.path : $('annotPath').value, tile_width: A.tw, tile_height: A.th, overlap: A.ov, taxonomy_hash: A.tax && A.tax.hash, labels: A.labels.map(l => ({class_id: l.class_id, points: l.pts})), reviewed_tile_ids: A.info ? [...A.reviewed].map(i => winAt(i).id) : []}; }
function saveSession() { if (!A.info) { toast('Open a source first.', 'warn'); return; } download('annotation_session.json', JSON.stringify(sessionPayload(), null, 1), 'application/json'); A.dirty = false; toast('Session saved', 'ok'); }
async function openSession(inp) {
  const f = inp.files[0]; inp.value = ''; if (!f) return;
  try {
    const s = JSON.parse(await f.text()); if (s.version !== 1 || !Array.isArray(s.labels)) throw new Error('Not a valid annotation session file.');
    if (A.tax && s.taxonomy_hash && s.taxonomy_hash !== A.tax.hash) toast('Class taxonomy differs from when this session was saved — verify class names.', 'warn', 7000);
    EA.reset(); $('annotPath').value = s.asset_path; const prof = s.tile_width + 'x' + s.tile_height, sel = $('tileProfileA');
    if ([...sel.options].some(o => o.value === prof)) sel.value = prof; else { sel.value = 'custom'; $('ctW').value = s.tile_width; $('ctH').value = s.tile_height; } onProfile();
    $('overlapPct').value = Math.round(s.overlap * 100);
    A.info = null; A.labels = []; A.reviewed = new Set(); await loadAsset(true); if (!A.info) return;
    const restored = s.labels.filter(l => A.byId[l.class_id] && Array.isArray(l.points) && annotationPointsInsideSource(l.points));
    const invalidCount = s.labels.length - restored.length;
    A.labels = restored.map(l => ({uid: A.uid++, class_id: l.class_id, pts: l.points}));
    A.history = A.labels.map(l => l.uid);
    if (invalidCount) toast(invalidCount + ' saved annotation(s) discarded because an OBB corner was outside the source image.', 'warn', 6000); A.reviewed = new Set((s.reviewed_tile_ids || []).map(parseTile).filter(i => i >= 0));
    renderLabels(); updateStatus(); drawAnnot(); toast('Restored ' + A.labels.length + ' label(s)', 'ok');
  } catch (e) { toast(e.message, 'err'); }
}
let asT = 0;
const asKey = () => A.info ? 'as.' + A.info.path + '|' + A.tw + 'x' + A.th + '@' + A.ov : null;
function autosave() { clearTimeout(asT); asT = setTimeout(() => { const k = asKey(); if (!k) return; const s = JSON.stringify(sessionPayload()); if (s.length < 2e6) store(k, s); }, 700); }
function tryAutosave() {
  const k = asKey(), raw = k && store(k); if (!raw) return;
  try { const s = JSON.parse(raw); if (s.labels && s.labels.length && confirm('Found an autosaved session for this source with ' + s.labels.length + ' label(s). Restore it?')) {
    const restored = s.labels.filter(l => A.byId[l.class_id] && annotationPointsInsideSource(l.points));
    const invalidCount = s.labels.length - restored.length;
    A.labels = restored.map(l => ({uid: A.uid++, class_id: l.class_id, pts: l.points})); A.history = A.labels.map(l => l.uid);
    if (invalidCount) toast(invalidCount + ' autosaved annotation(s) discarded because an OBB corner was outside the source image.', 'warn', 6000);
    A.reviewed = new Set((s.reviewed_tile_ids || []).map(parseTile).filter(i => i >= 0)); } } catch (e) {}
}

/* ================= MAKE DATASET + TRAINING ================= */
let preparedDataset = null;
function mdTileSize() { return $('mdTileProfile').value.split('x').map(Number); }
function datasetInputMode() {
  const batch = $('mdInputMode').value === 'folder';
  $('mdSingleInputs').hidden = batch;
  $('mdFolderInputs').hidden = !batch;
  $('btnMakeDataset').innerHTML = batch ? '<svg class="ic"><use href="#i-play"/></svg>Build all datasets' : '<svg class="ic"><use href="#i-play"/></svg>Build dataset';
}
function moduleTypeHint() {
  const type = $('moduleType').value;
  const hint = type === 'thin_film'
    ? 'Thin-film selected: Hotspot, Bypass Diode Active, Suspected Soiling, Shade-Induced Module Short Circuit, Substring Short Circuit, Single/Multicell Hotspot and Junction Box Hot classes are suppressed at prediction time.'
    : type === 'crystalline_silicon'
      ? 'Poly / crystalline silicon selected: Cell Failure and the Full/Partial Interior/Edge Cell Hot classes are suppressed at prediction time.'
      : type === 'mixed'
        ? 'Mixed site selected: no technology-specific classes are suppressed. Detections may vary by module technology; review every finding against the module type.'
      : type === 'other'
        ? 'Other / unknown selected: the full configured QC taxonomy is enabled. Review predictions carefully for technology-specific applicability.'
        : 'Choose the PV module technology before starting inference.';
  $('moduleTypeHint').textContent = hint;
}
async function makeDataset() {
  const batchMode = $('mdInputMode').value === 'folder';
  const tif_path = $('mdRaster').value.trim(), geojson_path = $('mdGeojson').value.trim();
  const source_root = $('mdSourceRoot').value.trim(), out_dir = $('mdOut').value.trim();
  const geojson_crs = $('mdGeojsonCrs').value.trim() || null;
  const map_selected_classes_to_hotspot = $('mdMapHotspot').checked;
  const selectedModuleType = $('mdModuleType').value || null;
  if ((batchMode ? !source_root : (!tif_path || !geojson_path)) || !out_dir) {
    toast(batchMode ? 'Choose the source parent folder and output folder.' : 'Choose the orthomosaic, issue GeoJSON and output folder.', 'warn');
    return;
  }
  if (!batchMode && !selectedModuleType) {
    toast('Select the module technology before creating a single-site dataset.', 'warn');
    $('mdModuleType').focus();
    return;
  }
  const [tile_width, tile_height] = mdTileSize(), overlap = Number($('mdOverlap').value) / 100;
  if (!Number.isFinite(overlap) || overlap < 0 || overlap > 0.8) { toast('Overlap must be between 0 and 80%.', 'warn'); return; }
  $('mdResult').textContent = batchMode ? 'Discovering orthomosaic / issue-JSON pairs and building datasets…' : 'Building dataset…';
  try {
    const res = await withBusy($('btnMakeDataset'), 'Building…', () => batchMode
      ? post('/api/v1/dataset/make-folder', {source_root, out_dir, tile_width, tile_height, overlap, geojson_crs, map_selected_classes_to_hotspot, module_type: selectedModuleType})
      : post('/api/v1/dataset/make', {tif_path, geojson_path, out_dir, tile_width, tile_height, overlap, geojson_crs, map_selected_classes_to_hotspot, module_type: selectedModuleType}));
    if (batchMode) {
      const built = (res.datasets || []).filter(item => item.status === 'completed');
      const failed = (res.datasets || []).filter(item => item.status !== 'completed');
      const builtList = built.map(item => '<li><b>' + esc(item.source_folder.split(/[\\/]/).pop()) + '</b>: ' + Number(item.tiles_written || 0) + ' tiles, ' + Number(item.label_instances_written || 0) + ' labels<br><span class="mono">' + esc(item.dataset_dir) + '</span></li>').join('');
      const failedList = failed.map(item => '<li>' + esc(item.source_folder || 'Source folder') + ': ' + esc(item.error || 'Build failed') + '</li>').join('');
      const skippedList = (res.skipped_folders || []).map(item => '<li>' + esc(item.relative_folder) + ': ' + esc(item.reason) + '</li>').join('');
      $('mdResult').innerHTML = '<div class="banner"><span class="pill ' + (failed.length || (res.skipped_folders || []).length ? 's-warn' : 's-ok') + '">' + (built.length ? 'Batch build finished' : 'No datasets built') + '</span> ' + built.length + ' dataset(s) created from ' + res.discovered_count + ' discovered pair(s); ' + failed.length + ' failed; ' + (res.skipped_folders || []).length + ' folder(s) skipped.<br>Total: ' + Number(res.tiles_written || 0) + ' tiles · ' + Number(res.label_instances_written || 0) + ' OBB labels.<ul>' + builtList + failedList + skippedList + '</ul>' + (built.length ? '<div style="margin-top:8px"><button class="btn primary sm" id="useMadeDatasetBtn">Use all created datasets in Train →</button></div>' : '') + '</div>';
      if (built.length) $('useMadeDatasetBtn').addEventListener('click', () => useMadeDataset(res.out_dir), {once: true});
      $('mdOut').dispatchEvent(new Event('change'));
      toast(built.length + ' dataset(s) created', built.length && !failed.length ? 'ok' : 'warn');
      return;
    }
    const missingFeatures = res.features_without_any_complete_tile || [];
    const skippedTiles = Number(res.tiles_omitted_due_to_partial_issues || 0);
    $('mdResult').innerHTML = '<div class="banner"><span class="pill s-ok">Dataset created</span> ' + res.tiles_written + ' / ' + (res.tiles_considered || res.tiles_written) + ' candidate tiles written · ' + res.label_instances_written + ' OBB labels · ' + (res.classes_used || []).length + ' class(es) present · labelled tiles only · no automatic negatives<br>Tiles omitted to avoid cropped issues: ' + skippedTiles + '<br>Features without a complete tile: ' + missingFeatures.length + (missingFeatures.length ? ' <span class="warn">— inspect export_manifest.json before training.</span>' : '') + '<br>Native CRS: ' + esc(res.orthomosaic_crs || 'not reported') + '<br>GSD: ' + (res.orthomosaic_gsd && res.orthomosaic_gsd.mean_m_per_px ? Number(res.orthomosaic_gsd.mean_m_per_px).toFixed(4) + ' m/px (native; not normalized)' : 'not calculated') + '<br>Hotspot remap: ' + (res.hotspot_remap_enabled ? 'enabled' : 'off') + '<br><span class="mono" style="word-break:break-all">' + esc(res.dataset_dir) + '</span><div style="margin-top:8px"><button class="btn primary sm" id="useMadeDatasetBtn">Use this dataset in Train →</button></div></div>';
    $('useMadeDatasetBtn').addEventListener('click', () => useMadeDataset(res.dataset_dir), {once: true});
    $('mdOut').dispatchEvent(new Event('change'));
    toast('Dataset created', 'ok');
  } catch (e) { $('mdResult').innerHTML = '<div class="banner warn">' + esc(e.message) + '</div>'; toast('Dataset build failed: ' + e.message, 'err'); }
}
function useMadeDataset(path) { $('datasetParent').value = path; store('p.datasetParent', path); updatePipeline(); showTab('training'); prepareTrainingDataset(); }
function tlog(msg, kind) { const el = $('trainLog'); el.insertAdjacentHTML('beforeend', '<div class="ln ' + (kind || '') + '"><time>' + new Date().toLocaleTimeString() + '</time><span>' + esc(msg) + '</span></div>'); el.scrollTop = el.scrollHeight; }
function trainState(txt, cls) { const state = $('trainState'); state.textContent = txt; state.className = 'pill ' + cls; }
let trainBusy = false;
let activeTrainingJobId = null;
async function cancelTraining() {
  if (!activeTrainingJobId) { toast('No active training job is available to cancel.', 'warn'); return; }
  const btn = $('btnCancelTraining'); btn.disabled = true; btn.textContent = 'Requesting safe stop…';
  try {
    const result = await post('/api/v1/jobs/' + encodeURIComponent(activeTrainingJobId) + '/cancel', {});
    tlog(result.message || 'Cancellation requested. Waiting for a safe training boundary.', 'warn');
    trainState('Cancelling', 's-warn');
  } catch (error) {
    tlog('Cancellation request failed: ' + error.message, 'err');
    toast('Could not cancel training: ' + error.message, 'err');
    btn.disabled = false; btn.textContent = 'Cancel training safely';
  }
}
function showTrainSubtab(view) {
  const metrics = view === 'metrics', negative = view === 'negative';
  $('trainingView').hidden = metrics || negative; $('metricsView').hidden = !metrics; $('negativeView').hidden = !negative;
  $('trainSubTab').setAttribute('aria-selected', String(!metrics && !negative));
  $('metricsSubTab').setAttribute('aria-selected', String(metrics));
  $('negativeSamplesSubTab').setAttribute('aria-selected', String(negative));
  if (metrics) loadTrainingRuns();
  if (negative) loadNegativeSamples();
}
$('includeReviewedMissedIssues').addEventListener('change', () => {
  preparedDataset = null;
  $('datasetScan').textContent = 'Reviewed Missed Issues selection changed. Click Scan & prepare to rebuild the training-only virtual split.';
});

async function prepareTrainingDataset() {
  const parent_dir = $('datasetParent').value.trim();
  if (!parent_dir) { toast('Select a dataset parent folder first.', 'warn'); return; }
  const T = SET.TRAINING || {}, seed = Math.max(0, Number(T.Seed) || 42), validation_fraction = Number($('valFraction').value) || 0.2;
  const split_strategy = $('splitStrategy').value || 'image';
  const include_reviewed_missed_issues = $('includeReviewedMissedIssues').checked;
  preparedDataset = null; $('datasetScan').textContent = 'Scanning dataset folders and preparing the selected virtual split…';
  try {
    const res = await withBusy($('btnScanDatasets'), 'Scanning…', () => post('/api/v1/train/prepare', {parent_dir, validation_fraction, seed, split_strategy, include_reviewed_missed_issues}));
    preparedDataset = res;
    // Keep the durable source folder in the visible field. The generated
    // virtual_merge cache is only a disposable preview and is never the training source.
    if (res.source_parent) $('datasetParent').value = res.source_parent;
    const boundary = res.boundary_cleanup || {};
    $('datasetScan').innerHTML = '<div class="row" style="flex-wrap:wrap"><span class="chip good">' + res.sources.length + ' source dataset(s)</span><span class="chip">' + res.train_images + ' train images</span><span class="chip">' + res.val_images + ' validation images</span><span class="chip">' + res.classes.length + ' classes</span></div>'
      + '<div class="scroll" style="margin-top:8px"><table><thead><tr><th>Source dataset</th><th>Split</th><th>Images</th><th>Train</th><th>Val</th><th>Active classes (folder-level)</th><th>Verified absent</th></tr></thead><tbody>'
      + res.sources.map(src => '<tr><td>' + esc(src.dataset.split(/[\\/]/).slice(-1)[0]) + '</td><td>' + esc(src.split || '—') + '</td><td>' + src.images + '</td><td>' + src.train_images + '</td><td>' + src.val_images + '</td><td>' + esc((src.active_classes || []).join(', ')) + '</td><td>' + esc((src.known_absent_classes || []).join(', ') || '—') + '</td></tr>').join('') + '</tbody></table></div>'
      + '<div class="hint">Split strategy: <b>' + esc(res.split_strategy_label || res.split_strategy) + '</b> · Folder-level supervision groups: ' + ((res.folder_level_supervision && res.folder_level_supervision.group_count) || 0) + '. Active classes are derived from each folder’s labelled-class union; no per-image mask entry is required. Boundary cleanup: ' + (boundary.rows_removed || 0) + ' rows removed · ' + (boundary.label_files_modified || 0) + ' label files modified · ' + (boundary.images_removed || 0) + ' images removed and backed up. Explicit negative samples: ' + (res.negative_images || 0) + ' (' + (res.negative_train_images || 0) + ' train / ' + (res.negative_val_images || 0) + ' validation). Reviewed Missed Issues: ' + (res.reviewed_missed_issues_images || 0) + ' training-only image(s); never used for validation. Split seed: ' + res.seed + ' · validation target: ' + Math.round(res.validation_fraction * 100) + '%.</div>'
      + (res.validation_warning ? '<div class="banner warn">' + esc(res.validation_warning) + '</div>' : '')
      + (res.negative_split_warnings && res.negative_split_warnings.length ? '<div class="banner warn">' + esc(res.negative_split_warnings.join(' ')) + '</div>' : '');
    toast('Dataset split prepared', 'ok');
  } catch (e) { $('datasetScan').innerHTML = '<div class="banner warn">' + esc(e.message) + '</div>'; toast('Dataset scan failed: ' + e.message, 'err'); }
}
async function exportOnnxModel() {
  const weights_path = $('onnxWeightsPath').value.trim();
  const output_dir = $('onnxOutputFolder').value.trim();
  const opset = Number($('onnxOpset').value) || 17;
  const dynamic = $('onnxDynamic').checked;
  if (!weights_path) { toast('Select a trained .pt checkpoint first.', 'warn'); $('onnxWeightsPath').focus(); return; }
  if (!output_dir) { toast('Select an existing ONNX output folder.', 'warn'); $('onnxOutputFolder').focus(); return; }
  $('onnxExportOut').textContent = 'Exporting ONNX. Large checkpoints may take several minutes; keep the application open.';
  try {
    const result = await withBusy($('btnExportOnnx'), 'Exporting ONNX…', () => post('/api/v1/model/export-onnx', {weights_path, output_dir, opset, dynamic}));
    $('onnxExportOut').innerHTML = '<div class="banner"><b>ONNX export completed.</b><br>Model: ' + esc(result.onnx_path) + '<br>Metadata: ' + esc(result.metadata_path) + '<br>SHA-256: <span class="mono">' + esc(result.onnx_sha256) + '</span><br>Classes: ' + result.class_count + ' · input: ' + result.input_size_hw.join('×') + ' · opset ' + result.opset + (result.dynamic ? ' · dynamic' : ' · fixed input') + '</div>';
    toast('ONNX export completed', 'ok', 7000);
  } catch (error) {
    $('onnxExportOut').innerHTML = '<div class="banner warn">ONNX export failed: ' + esc(error.message) + '</div>';
    toast('ONNX export failed: ' + error.message, 'err', 9000);
  }
}

async function startTraining() {
  if (trainBusy) return;
  if (!preparedDataset || preparedDataset.data_yaml == null) { toast('Scan and prepare the selected dataset folder first.', 'warn'); return; }
  const selectedSplit = $('splitStrategy').value || 'image';
  const T = SET.TRAINING || {}, [h, w] = $('tileProfile').value.split('x').map(Number);
  const validation_fraction = Number($('valFraction').value) || 0.2;
  const split_seed = Math.max(0, Number(T.Seed) || 42);
  if ((preparedDataset.split_strategy || 'image') !== selectedSplit) { toast('The split strategy changed after the dataset was prepared. Click Scan & prepare again before training.', 'warn', 7000); return; }
  if (Boolean(preparedDataset.reviewed_missed_issues_included) !== $('includeReviewedMissedIssues').checked) { toast('The Reviewed Missed Issues selection changed after scanning. Click Scan & prepare again before training.', 'warn', 7000); return; }
  if (Math.abs(Number(preparedDataset.validation_fraction ?? 0.2) - validation_fraction) > 1e-9 || Number(preparedDataset.seed ?? 42) !== split_seed) {
    toast('The validation percentage or split seed changed after scanning. Click Scan & prepare again before training.', 'warn', 7000); return;
  }
  // Always send the durable source parent. The preview virtual_merge folder is disposable;
  // the worker creates a fresh, job-owned merge so retries cannot reuse an expired data.yaml.
  const dataset_parent = $('datasetParent').value.trim() || String(preparedDataset.source_parent || '').trim();
  if (!dataset_parent) { toast('Select the original Datasets parent folder, not a virtual_merge cache path.', 'warn'); return; }
  if (/(?:^|[\\/])cache[\\/]datasets[\\/]virtual_merge_/i.test(dataset_parent)) {
    toast('This is a temporary prepared cache, not the source dataset. Select the original Training Data\\Datasets folder and scan again.', 'warn', 8000);
    return;
  }
  const prepared_dataset_dir = preparedDataset.dataset_dir || null;
  const include_reviewed_missed_issues = $('includeReviewedMissedIssues').checked;
  trainBusy = true; activeTrainingJobId = null; $('btnCancelTraining').disabled = true; $('btnCancelTraining').textContent = 'Cancel training safely';
  $('trainLog').innerHTML = ''; const t0 = Date.now(), timer = setInterval(() => { $('trainElapsed').textContent = Math.floor((Date.now() - t0) / 1000) + ' s'; }, 1000);
  $('trainBar').classList.add('indet'); trainState('Preparing…', 's-warn'); $('trainElapsed').textContent = '0 s';
  let startMessageWritten = false, liveState = null, statusPollErrors = 0;
  let started;
  try {
    started = await post('/api/v1/train', {
    dataset_parent,
    prepared_dataset_dir,
    prepared_dataset_summary: {...preparedDataset, source_parent: preparedDataset.source_parent || dataset_parent},
    validation_fraction, split_seed, split_strategy: selectedSplit, include_reviewed_missed_issues,
    imgsz_h: h, imgsz_w: w
    });
  } catch (startError) {
    trainState('Error', 's-err');
    toast('Could not start training: ' + startError.message, 'err', 9000);
    clearInterval(timer); trainBusy = false; activeTrainingJobId = null;
    $('btnCancelTraining').disabled = true; $('trainBar').classList.remove('indet');
    return;
  }
  activeTrainingJobId = started.job_id;
  if (!activeTrainingJobId) {
    trainState('Error', 's-err'); toast('The training API did not return a persistent job ID.', 'err');
    clearInterval(timer); trainBusy = false; $('btnCancelTraining').disabled = true;
    $('trainBar').classList.remove('indet'); return;
  }
  $('btnCancelTraining').disabled = false;
  tlog('Training job queued · ' + activeTrainingJobId);
  try {
    let jobStatus = null;
    const refreshTrainingMetrics = async () => {
      try {
        liveState = await api('/api/v1/train/live-metrics');
        if (liveState.status === 'cancelling') {
          trainState('Cancelling', 's-warn');
          $('btnCancelTraining').disabled = true;
        }
        if (liveState.started_utc && !startMessageWritten) {
          tlog('Training started.'); startMessageWritten = true; trainState('Training', 's-warn');
        }
        if (liveState.run_name) {
          const select = $('metricsRunSelect');
          if (![...select.options].some(option => option.value === liveState.run_name)) {
            const option = document.createElement('option'); option.value = liveState.run_name;
            option.textContent = liveState.run_name + ' · live'; select.add(option);
          }
          select.value = liveState.run_name;
        }
        if (liveState.metrics) renderTrainingMetrics(liveState.metrics, liveState);
      } catch (pollError) { console.debug('Live metric refresh:', pollError.message); }
    };
    await refreshTrainingMetrics();
    let metricRefreshBusy = false;
    const metricTimer = setInterval(async () => {
      if (metricRefreshBusy) return;
      metricRefreshBusy = true;
      try { await refreshTrainingMetrics(); } finally { metricRefreshBusy = false; }
    }, 4000);
    try {
      jobStatus = await waitForJobEvents(activeTrainingJobId, update => {
        if (update.status === 'cancelling' || update.phase === 'cancelling') {
          trainState('Cancelling', 's-warn'); $('btnCancelTraining').disabled = true;
        } else if (update.status === 'running') {
          trainState('Training', 's-warn');
        }
      });
    } catch (streamError) {
      console.warn('Training SSE unavailable; using compatibility status polling:', streamError.message);
      while (true) {
        try {
          jobStatus = await api('/api/v1/jobs/' + encodeURIComponent(activeTrainingJobId) + '/status');
          statusPollErrors = 0;
        } catch (pollError) {
          statusPollErrors += 1;
          if (statusPollErrors >= 5) throw new Error('Could not reconnect to the training job after 5 attempts: ' + pollError.message);
          trainState('Reconnecting…', 's-warn');
          await new Promise(resolve => setTimeout(resolve, Math.min(4000, 700 * (2 ** (statusPollErrors - 1)))));
          continue;
        }
        if (['completed', 'cancelled', 'failed', 'interrupted'].includes(jobStatus.status)) break;
        if (jobStatus.status === 'cancelling' || jobStatus.phase === 'cancelling') {
          trainState('Cancelling', 's-warn'); $('btnCancelTraining').disabled = true;
        }
        await new Promise(resolve => setTimeout(resolve, 1500));
      }
    } finally { clearInterval(metricTimer); }
    const persisted = await api('/api/v1/jobs/' + encodeURIComponent(activeTrainingJobId));
    const res = {...(persisted.result || {}), status: persisted.status, job_id: persisted.job_id,
      run_id: persisted.run_id, project_id: persisted.project_id, error: persisted.error};
    if (res.status === 'failed') throw new Error((res.error && res.error.message) || persisted.message || 'Training failed.');
    if (!startMessageWritten && res.started_utc) { tlog('Training started.'); startMessageWritten = true; }
    if (res.status === 'cancelled') {
      tlog('Training cancelled safely. Partial checkpoint remains in the run folder; it was not promoted as a model release.', 'warn');
      trainState('Cancelled', 's-warn'); toast('Training cancelled safely', 'warn');
      if (res.partial_metrics) renderTrainingMetrics(res.partial_metrics, {status: 'cancelled', run_dir: res.run_dir});
      await loadTrainingRuns();
      return;
    }
    const final = (res.metrics && res.metrics.final) || {};
    const summary = formatFinalTrainingMetrics(final);
    tlog('Training ended successfully · ' + summary, 'ok');
    trainState('Completed', 's-ok'); toast('Training completed', 'ok');
    if (res.cache_cleanup && res.cache_cleanup.cleared) {
      preparedDataset = null;
      $('datasetScan').textContent = 'Temporary training dataset cache was cleared automatically. Scan the dataset again before the next run.';
    } else if (res.cache_cleanup && res.cache_cleanup.enabled && res.cache_cleanup.reason) {
      toast('Temporary dataset cache cleanup could not finish: ' + res.cache_cleanup.reason, 'warn', 9000);
    }
    if (res.metrics) renderTrainingMetrics(res.metrics, {status: 'completed', run_dir: res.run});
    await loadTrainingRuns();
  } catch (e) {
    let latestMetricsSummary = '';
    try {
      const last = await api('/api/v1/train/live-metrics');
      if (!startMessageWritten && last.started_utc) { tlog('Training started.'); startMessageWritten = true; }
      if (last.metrics) {
        renderTrainingMetrics(last.metrics, last);
        const latest = formatFinalTrainingMetrics(last.metrics.final || {});
        if (latest !== 'final validation metrics were not recorded') latestMetricsSummary = ' · latest recorded ' + latest;
      }
    } catch (_) {}
    tlog('Training ended with an error: ' + e.message + latestMetricsSummary, 'err');
    trainState('Error', 's-err'); toast('Training failed: ' + e.message, 'err');
    if (prepared_dataset_dir && SET.PATHS && SET.PATHS.AutoClearDatasetCacheAfterRun !== false) {
      preparedDataset = null;
      $('datasetScan').textContent = 'Temporary training dataset cache was cleared or cleanup was requested. Scan the dataset again before the next run.';
    }
    try { await loadTrainingRuns(); } catch (_) {}
  } finally {
    clearInterval(timer); trainBusy = false; activeTrainingJobId = null;
    $('btnCancelTraining').disabled = true; $('btnCancelTraining').textContent = 'Cancel training safely';
    $('trainBar').classList.remove('indet');
  }
}
let currentMetrics = null;
function formatMetricCell(value, key) {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'number') return /^epoch$/i.test(key) ? String(value) : value.toFixed(5).replace(/0+$/, '').replace(/\.$/, '');
  return String(value);
}
function formatFinalTrainingMetrics(final) {
  const wanted = [
    ['mAP50-95', /map50-95\(b\)/i], ['mAP50', /map50\(b\)/i],
    ['Precision', /precision\(b\)/i], ['Recall', /recall\(b\)/i]
  ];
  const parts = [];
  for (const [label, pattern] of wanted) {
    const key = Object.keys(final || {}).find(name => pattern.test(name));
    const value = key ? Number(final[key]) : NaN;
    if (Number.isFinite(value)) parts.push(label + ' ' + (value <= 1 ? (value * 100).toFixed(2) + '%' : value.toFixed(2)));
  }
  return parts.length ? parts.join(' · ') : 'final validation metrics were not recorded';
}
function renderTrainingMetrics(metrics, state = {}) {
  currentMetrics = metrics || null;
  const columns = currentMetrics.columns || [], rows = currentMetrics.rows || [], final = rows.length ? rows[rows.length - 1] : (currentMetrics.final || {});
  const loss = columns.filter(k => /loss/i.test(k) && !/^epoch$/i.test(k));
  const quality = columns.filter(k => /precision|recall|map50/i.test(k));
  drawMetricChart($('lossChart'), rows, loss, 'Loss');
  drawMetricChart($('qualityChart'), rows, quality, 'Validation metrics');
  const head = $('metricsTableHead'), body = $('metricsTableBody');
  if (!columns.length || !rows.length) {
    head.innerHTML = '<tr><th>Epoch</th><th>Metrics</th></tr>';
    body.innerHTML = '<tr><td colspan="2" class="empty">Waiting for the first completed epoch metrics…</td></tr>';
  } else {
    head.innerHTML = '<tr>' + columns.map(key => '<th>' + esc(key) + '</th>').join('') + '</tr>';
    const visibleRows = rows.slice(-100);
    body.innerHTML = visibleRows.map((row, index) => '<tr' + (index === visibleRows.length - 1 ? ' class="selected"' : '') + '>'
      + columns.map(key => '<td class="mono">' + esc(formatMetricCell(row[key], key)) + '</td>').join('') + '</tr>').join('');
  }
  const meta = currentMetrics.metadata || {};
  const epoch = final.epoch || rows.length || 0;
  const expected = meta.epochs_requested || state.epochs_requested || '';
  const status = state.status === 'running' ? ' · Training in progress' : state.status === 'completed' ? ' · Completed' : state.status === 'failed' ? ' · Failed' : '';
  $('metricsRunInfo').textContent = (currentMetrics.run_dir || state.run_dir || '') + (meta.variant || state.variant ? ' · ' + (meta.variant || state.variant) : '') + (epoch ? ' · Epoch ' + epoch + (expected ? ' / ' + expected : '') : '') + status;
}
async function refreshLiveTrainingMetrics() {
  const live = await api('/api/v1/train/live-metrics');
  if (!live.run_name || !live.metrics) return;
  const select = $('metricsRunSelect');
  if (![...select.options].some(option => option.value === live.run_name)) {
    const option = document.createElement('option'); option.value = live.run_name; option.textContent = live.run_name + ' · live'; select.add(option);
  }
  select.value = live.run_name;
  renderTrainingMetrics(live.metrics, live);
}
async function loadTrainingRuns() {
  try {
    const runs = await api('/api/v1/train/runs');
    let live = null; try { live = await api('/api/v1/train/live-metrics'); } catch (_) {}
    const select = $('metricsRunSelect'), old = select.value;
    const options = runs.slice();
    if (live && live.run_name && !options.some(run => run.run_name === live.run_name)) {
      options.unshift({run_name: live.run_name, epochs_recorded: live.metrics && live.metrics.rows ? live.metrics.rows.length : 0});
    }
    select.innerHTML = options.length ? options.map(run => '<option value="' + esc(run.run_name) + '">' + esc(run.run_name) + ' · ' + run.epochs_recorded + ' epochs</option>').join('') : '<option value="">No completed runs</option>';
    if (live && live.status === 'running' && live.run_name) select.value = live.run_name;
    else if (options.some(run => run.run_name === old)) select.value = old;
    if (live && live.run_name === select.value && live.metrics) renderTrainingMetrics(live.metrics, live);
    else if (options.length) await loadSelectedMetrics();
    else { currentMetrics = null; $('metricsRunInfo').textContent = 'No training runs with recorded metrics were found in the selected installation folder.'; $('metricsTableHead').innerHTML = '<tr><th>Epoch</th><th>Metrics</th></tr>'; $('metricsTableBody').innerHTML = '<tr><td colspan="2" class="empty">No metrics loaded.</td></tr>'; drawMetricChart($('lossChart'), [], [], 'No metrics'); drawMetricChart($('qualityChart'), [], [], 'No metrics'); }
  } catch (e) { $('metricsRunInfo').textContent = 'Could not load training runs: ' + e.message; }
}
async function loadSelectedMetrics() {
  const run_name = $('metricsRunSelect').value; if (!run_name) return;
  try {
    const live = await api('/api/v1/train/live-metrics');
    if (live.run_name === run_name && live.metrics) {
      currentMetrics = live.metrics; renderTrainingMetrics(currentMetrics, live); return;
    }
    currentMetrics = await api('/api/v1/train/metrics?run_name=' + encodeURIComponent(run_name));
    renderTrainingMetrics(currentMetrics, {status: 'completed'});
  } catch (e) { $('metricsRunInfo').textContent = 'Could not load metrics: ' + e.message; }
}

let negativeCropState = null;
function drawNegativeCropCanvas() {
  if (!negativeCropState) return;
  const canvas = $('negativeCropCanvas'), ctx = canvas.getContext('2d'), state = negativeCropState;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(state.previewImage, 0, 0, canvas.width, canvas.height);
  if (state.selection) {
    const r = state.selection;
    ctx.fillStyle = 'rgba(16,185,129,0.18)'; ctx.fillRect(r.x, r.y, r.w, r.h);
    ctx.strokeStyle = '#10b981'; ctx.lineWidth = Math.max(2, Math.min(canvas.width, canvas.height) / 500);
    ctx.setLineDash([10, 6]); ctx.strokeRect(r.x + 0.5, r.y + 0.5, r.w, r.h); ctx.setLineDash([]);
  }
}
function negativeCropPoint(event) {
  const canvas = $('negativeCropCanvas'), rect = canvas.getBoundingClientRect();
  return {x: Math.max(0, Math.min(canvas.width, (event.clientX - rect.left) * canvas.width / rect.width)),
          y: Math.max(0, Math.min(canvas.height, (event.clientY - rect.top) * canvas.height / rect.height))};
}
function clearNegativeCropSelection() {
  if (!negativeCropState) return;
  negativeCropState.selection = null; negativeCropState.sourceSelection = null; negativeCropState.dragStart = null;
  $('negativeCropSelection').textContent = 'No region selected'; $('saveNegativeCropBtn').disabled = true;
  drawNegativeCropCanvas();
}
async function loadNegativeCropPreview() {
  const path = $('negativeCropSource').value.trim();
  if (!path) { toast('Select an image or orthomosaic first.', 'warn'); return; }
  try {
    const response = await withBusy($('loadNegativeCropPreviewBtn'), 'Loading…', () => post('/api/v1/train/negative-samples/preview', {path}));
    const image = new Image();
    image.onload = () => {
      const canvas = $('negativeCropCanvas'); canvas.width = image.naturalWidth; canvas.height = image.naturalHeight;
      negativeCropState = {path, sourceWidth: response.width, sourceHeight: response.height,
        previewWidth: image.naturalWidth, previewHeight: image.naturalHeight, previewImage: image,
        isOrthomosaic: !!response.is_orthomosaic, selection: null, sourceSelection: null, dragStart: null};
      $('negativeCropCanvasWrap').style.display = 'block';
      $('negativeCropTile').checked = negativeCropState.isOrthomosaic;
      $('negativeCropTile').disabled = negativeCropState.isOrthomosaic;
      $('negativeCropInfo').textContent = 'Loaded ' + (response.is_orthomosaic ? 'georeferenced orthomosaic' : 'image') + ': ' + response.width.toLocaleString() + ' × ' + response.height.toLocaleString() + ' pixels. Drag over a clean region.';
      $('negativeCropResult').textContent = '';
      clearNegativeCropSelection(); drawNegativeCropCanvas();
    };
    image.onerror = () => { toast('Could not decode the crop preview image.', 'err'); };
    image.src = response.preview;
  } catch (error) { toast('Could not load source image: ' + error.message, 'err'); }
}
(function bindNegativeCropCanvas() {
  const canvas = $('negativeCropCanvas'); if (!canvas) return;
  canvas.addEventListener('pointerdown', event => {
    if (!negativeCropState) return;
    event.preventDefault(); canvas.setPointerCapture(event.pointerId);
    const point = negativeCropPoint(event); negativeCropState.dragStart = point;
    negativeCropState.selection = {x: point.x, y: point.y, w: 0, h: 0}; drawNegativeCropCanvas();
  });
  canvas.addEventListener('pointermove', event => {
    if (!negativeCropState || !negativeCropState.dragStart) return;
    const point = negativeCropPoint(event), start = negativeCropState.dragStart;
    negativeCropState.selection = {x: Math.min(start.x, point.x), y: Math.min(start.y, point.y),
      w: Math.abs(point.x - start.x), h: Math.abs(point.y - start.y)};
    drawNegativeCropCanvas();
  });
  const finish = event => {
    if (!negativeCropState || !negativeCropState.dragStart) return;
    negativeCropState.dragStart = null;
    const selected = negativeCropState.selection;
    if (!selected || selected.w < 8 || selected.h < 8) { clearNegativeCropSelection(); return; }
    const sx = negativeCropState.sourceWidth / negativeCropState.previewWidth;
    const sy = negativeCropState.sourceHeight / negativeCropState.previewHeight;
    const x = Math.floor(selected.x * sx), y = Math.floor(selected.y * sy);
    const right = Math.ceil((selected.x + selected.w) * sx), bottom = Math.ceil((selected.y + selected.h) * sy);
    negativeCropState.sourceSelection = {x, y, width: right - x, height: bottom - y};
    $('negativeCropSelection').textContent = 'Selected source pixels: x=' + x + ', y=' + y + ', ' + (right-x) + ' × ' + (bottom-y);
    $('saveNegativeCropBtn').disabled = false;
  };
  canvas.addEventListener('pointerup', finish); canvas.addEventListener('pointercancel', finish);
})();
async function saveNegativeCrop() {
  if (!negativeCropState || !negativeCropState.sourceSelection) { toast('Draw a clean region on the preview first.', 'warn'); return; }
  const rect = negativeCropState.sourceSelection;
  const payload = {source_path: negativeCropState.path, ...rect, category: $('negativeCategory').value,
    tile_orthomosaic: $('negativeCropTile').checked,
    tile_width: Number($('negativeTileWidth').value || 1024), tile_height: Number($('negativeTileHeight').value || 1024),
    overlap: Number($('negativeTileOverlap').value || 0) / 100};
  try {
    const result = await withBusy($('saveNegativeCropBtn'), 'Saving…', () => post('/api/v1/train/negative-samples/clip', payload));
    $('negativeCropResult').textContent = result.saved_count + ' standalone negative sample image(s) saved to ' + result.output_folder +
      (result.tiled ? '. The selected orthomosaic region was tiled.' : '. Only the selected crop was saved.');
    preparedDataset = null;
    $('datasetScan').textContent = 'The Negative Samples pool changed. Scan and prepare the dataset again to include the new clipped samples.';
    clearNegativeCropSelection(); await loadNegativeSamples();
    toast(result.saved_count + ' negative sample image(s) added.', 'ok');
  } catch (error) { toast('Could not save negative crop: ' + error.message, 'err'); }
}

async function loadNegativeSamples() {
  try {
    const result = await api('/api/v1/train/negative-samples');
    $('negativePoolCount').textContent = (result.image_count || 0) + ' images';
    const sources = result.sources || [];
    $('negativeSourcesBody').innerHTML = sources.length ? sources.map(source => '<tr><td>' + esc(source.category_label) + '</td><td class="mono" style="word-break:break-all">' + esc(source.path) + '</td><td>' + source.image_count + '</td><td><button class="btn danger sm" onclick="removeNegativeSampleFolder(\'' + esc(source.id) + '\')">Remove</button></td></tr>').join('') : '<tr><td colspan="4" class="empty">No negative-sample folders registered.</td></tr>';
  } catch (error) { $('negativeSourcesBody').innerHTML = '<tr><td colspan="4" class="empty">' + esc(error.message) + '</td></tr>'; }
}
async function addNegativeSampleFolder() {
  const path = $('negativeFolder').value.trim(), category = $('negativeCategory').value;
  if (!path) { toast('Choose a background-only image folder first.', 'warn'); return; }
  try {
    const result = await withBusy($('addNegativeFolderBtn'), 'Adding…', () => post('/api/v1/train/negative-samples', {path, category}));
    $('negativeFolder').value = '';
    preparedDataset = null;
    $('datasetScan').textContent = 'The shared negative-sample pool changed. Scan and prepare the dataset again to include it.';
    await loadNegativeSamples();
    toast((result.source.image_count || 0) + ' background images added to the shared pool.', 'ok');
  } catch (error) { toast('Could not add negative samples: ' + error.message, 'err'); }
}
async function removeNegativeSampleFolder(sourceId) {
  try {
    await api('/api/v1/train/negative-samples/' + encodeURIComponent(sourceId), {method: 'DELETE'});
    preparedDataset = null;
    $('datasetScan').textContent = 'The shared negative-sample pool changed. Scan and prepare the dataset again.';
    await loadNegativeSamples();
    toast('Negative-sample folder removed from the shared pool.', 'ok');
  } catch (error) { toast('Could not remove negative samples: ' + error.message, 'err'); }
}
function drawMetricChart(canvas, rows, keys, title) {
  const ctx = canvas.getContext('2d'), w = canvas.width, h = canvas.height, pad = {l:52, r:18, t:20, b:42};
  ctx.clearRect(0, 0, w, h); ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue('--deep').trim() || '#0d0d1a'; ctx.fillRect(0, 0, w, h);
  ctx.font = '15px Segoe UI'; ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue('--text').trim() || '#eeeeee';
  if (!rows.length || !keys.length) { ctx.fillText(rows.length ? 'No matching columns (' + title + ')' : title + ' not recorded', pad.l, 40); return; }
  const series = keys.map((key, i) => ({key, color: ['#00adb5','#f59e0b','#8b5cf6','#22c55e','#ef4444','#3b82f6'][i % 6], points: rows.map((row, idx) => ({x: Number(row.epoch ?? idx + 1), y: Number(row[key])})).filter(p => Number.isFinite(p.x) && Number.isFinite(p.y))})).filter(s => s.points.length);
  if (!series.length) { ctx.fillText('No numeric metrics to plot', pad.l, 40); return; }
  const all = series.flatMap(s => s.points.map(p => p.y)), min = Math.min(...all), max = Math.max(...all), span = max - min || 1;
  const maxX = Math.max(...series.flatMap(s => s.points.map(p => p.x))), minX = Math.min(...series.flatMap(s => s.points.map(p => p.x))), xSpan = maxX - minX || 1;
  const plotW = w - pad.l - pad.r, plotH = h - pad.t - pad.b;
  ctx.strokeStyle = '#66708555'; ctx.lineWidth = 1; ctx.fillStyle = '#a0a4b8'; ctx.font = '12px Segoe UI';
  for (let i = 0; i <= 4; i++) { const y = pad.t + plotH * i / 4; ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(w - pad.r, y); ctx.stroke(); ctx.fillText((max - (max - min) * i / 4).toFixed(2), 4, y + 4); }
  series.forEach(s => { ctx.strokeStyle = s.color; ctx.lineWidth = 2.5; ctx.beginPath(); s.points.forEach((p, i) => { const x = pad.l + (p.x - minX) / xSpan * plotW, y = pad.t + (max - p.y) / span * plotH; if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y); }); ctx.stroke(); });
  ctx.fillStyle = '#a0a4b8'; ctx.fillText('Epoch ' + minX, pad.l, h - 9); ctx.fillText(String(maxX), w - pad.r - 28, h - 9);
  let lx = pad.l; const ly = h - 23; ctx.font = '12px Segoe UI'; series.forEach(s => { ctx.fillStyle = s.color; ctx.fillRect(lx, ly - 8, 14, 3); ctx.fillStyle = '#cbd5e1'; ctx.fillText(s.key, lx + 19, ly); lx += ctx.measureText(s.key).width + 42; });
}

/* ================= DETECT & REVIEW ================= */
const CLASS_COLORS = ['#ef4444', '#f97316', '#eab308', '#38bdf8'];
const MODE_HINTS = {
  orthomosaic_only: 'Select one georeferenced orthomosaic file. The app creates overlapping tile windows, runs YOLO26-OBB on every tile, restores boxes to source raster pixels, and merges duplicates across overlaps.',
  orthomosaic_with_raw_fallback: 'Select one georeferenced orthomosaic and one raw-image folder. Both sources always run. Raw-image detections are primary; camera POS/calibration exports can guide registration, and a fast coarse-to-fine feature-matching fallback is attempted when they are absent. Only unmatched orthomosaic detections are added as gap-fill.',
  standalone_thermal_batch: 'Select one folder of raw thermal images only. Each original image is sent to YOLO once as a full frame—no tiles or slicing. Images with one or more detections are copied into a sibling folder named "images detected with anomaly"; originals remain untouched.'
};
function modeHint() {
  const mode = $('inferMode').value;
  $('modeHint').textContent = MODE_HINTS[mode] || '';
  $('orthoInputGroup').hidden = mode === 'standalone_thermal_batch';
  $('rawInputGroup').hidden = mode === 'orthomosaic_only';
  $('fallbackInfo').hidden = mode !== 'orthomosaic_with_raw_fallback';
  $('calibrationInputGroup').hidden = mode !== 'orthomosaic_with_raw_fallback';
  $('moduleAssociationPanel').hidden = mode === 'standalone_thermal_batch';
}
let moduleDimensionRowSequence = 0;
function addModuleDimensionRow(value = {}) {
  const rows = $('moduleDimensionRows');
  if (rows.children.length >= 20) { toast('A maximum of 20 module dimension sets is supported.', 'warn'); return null; }
  const row = document.createElement('div');
  const extra = rows.children.length > 0;
  moduleDimensionRowSequence += 1;
  const legacyWidth = Number(value.length_mm);
  const legacyHeight = Number(value.height_mm);
  const width = value.width_m != null ? value.width_m : (Number.isFinite(legacyWidth) && legacyWidth > 0 ? legacyWidth / 1000 : 2.3);
  const height = value.height_m != null ? value.height_m : (Number.isFinite(legacyHeight) && legacyHeight > 0 ? legacyHeight / 1000 : 1.1);
  row.className = 'module-dimension-row';
  row.dataset.extra = extra ? '1' : '0';
  row.innerHTML = '<div><label>Set name</label><input data-module-name maxlength="80" placeholder="Module set ' + moduleDimensionRowSequence + '" onchange="saveModuleDimensionPreferences()"></div>' +
    '<div><label>Width (m)</label><input data-module-width type="number" min="0.05" max="10" step="0.01" inputmode="decimal" placeholder="2.3" onchange="saveModuleDimensionPreferences()"></div>' +
    '<div><label>Height (m)</label><input data-module-height type="number" min="0.05" max="10" step="0.01" inputmode="decimal" placeholder="1.1" onchange="saveModuleDimensionPreferences()"></div>' +
    (extra ? '<button type="button" class="btn danger" title="Remove this module dimension set" aria-label="Remove module dimension set" onclick="removeModuleDimensionRow(this)">Remove</button>' : '<span></span>');
  row.querySelector('[data-module-name]').value = value.name || ('Module set ' + moduleDimensionRowSequence);
  row.querySelector('[data-module-width]').value = width;
  row.querySelector('[data-module-height]').value = height;
  rows.appendChild(row);
  return row;
}
function removeModuleDimensionRow(button) {
  const row = button.closest('.module-dimension-row');
  if (row && row.dataset.extra === '1') row.remove();
  saveModuleDimensionPreferences();
}
function toggleModuleDimensions() {
  const enabled = $('useModuleDimensions').checked;
  $('moduleDimensionsPanel').hidden = !enabled;
  if (enabled && !$('moduleDimensionRows').children.length) addModuleDimensionRow({width_m: 2.3, height_m: 1.1});
  if (!enabled) {
    $('multipleModuleDimensions').checked = false;
    toggleMultipleModuleDimensions();
  }
  saveModuleDimensionPreferences();
}
function toggleMultipleModuleDimensions() {
  const multiple = $('multipleModuleDimensions').checked;
  const rows = $('moduleDimensionRows');
  $('addModuleDimensionButton').hidden = !multiple;
  if (multiple && rows.querySelectorAll('.module-dimension-row[data-extra="1"]').length === 0) addModuleDimensionRow();
  rows.querySelectorAll('.module-dimension-row[data-extra="1"]').forEach(row => { row.hidden = !multiple; });
  saveModuleDimensionPreferences();
}
function collectModuleDimensionConfig() {
  const enabled = $('useModuleDimensions').checked;
  const multiple = enabled && $('multipleModuleDimensions').checked;
  if (!enabled) return {use_module_dimensions: false, multiple_module_dimensions: false, module_dimensions: []};
  const rows = Array.from($('moduleDimensionRows').querySelectorAll('.module-dimension-row'))
    .filter(row => !row.hidden && (multiple || row.dataset.extra !== '1'));
  const module_dimensions = rows.map((row, index) => ({
    name: row.querySelector('[data-module-name]').value.trim() || ('Module set ' + (index + 1)),
    width_m: Number(row.querySelector('[data-module-width]').value),
    height_m: Number(row.querySelector('[data-module-height]').value)
  }));
  if (!module_dimensions.length || module_dimensions.some(item =>
    !Number.isFinite(item.width_m) || !Number.isFinite(item.height_m) ||
    item.width_m < 0.05 || item.width_m > 10 || item.height_m < 0.05 || item.height_m > 10)) {
    throw new Error('Enter a valid module width and height between 0.05 and 10 m for every enabled dimension set.');
  }
  const names = module_dimensions.map(item => item.name.toLowerCase());
  if (new Set(names).size !== names.length) throw new Error('Give each module dimension set a unique name.');
  if (multiple && module_dimensions.length < 2) throw new Error('Add at least two module dimension sets or turn off the multiple-sets option.');
  return {use_module_dimensions: true, multiple_module_dimensions: multiple, module_dimensions};
}
function saveModuleDimensionPreferences() {
  try {
    const rows = Array.from($('moduleDimensionRows').querySelectorAll('.module-dimension-row')).map(row => ({
      name: row.querySelector('[data-module-name]').value,
      width_m: row.querySelector('[data-module-width]').value,
      height_m: row.querySelector('[data-module-height]').value
    }));
    store('detect.moduleDimensions', JSON.stringify({enabled: $('useModuleDimensions').checked,
      multiple: $('multipleModuleDimensions').checked, rows}));
  } catch (error) { console.warn('Could not save module dimension preferences:', error); }
}
function restoreModuleDimensionPreferences() {
  let value = null;
  try { value = JSON.parse(store('detect.moduleDimensions') || 'null'); } catch (error) { value = null; }
  if (!value || typeof value !== 'object') return;
  $('moduleDimensionRows').innerHTML = '';
  (Array.isArray(value.rows) ? value.rows.slice(0, 20) : []).forEach(item => addModuleDimensionRow(item || {}));
  $('useModuleDimensions').checked = value.enabled === true;
  $('multipleModuleDimensions').checked = value.multiple === true;
  $('moduleDimensionsPanel').hidden = !value.enabled;
  $('addModuleDimensionButton').hidden = !value.multiple;
  if (value.multiple === true && $('moduleDimensionRows').querySelectorAll('.module-dimension-row[data-extra="1"]').length === 0) addModuleDimensionRow();
  $('moduleDimensionRows').querySelectorAll('.module-dimension-row[data-extra="1"]').forEach(row => { row.hidden = value.multiple !== true; });
  if (value.enabled && !$('moduleDimensionRows').children.length) addModuleDimensionRow();
}
const D = {list: [], assets: [], assetIndex: -1, currentAssetPath: '', jobId: null, runId: null, imageDetectionZip: null, sourceWidth: 0, sourceHeight: 0, scaleX: 1, scaleY: 1, sel: null, tablePage: 0, pageSize: 100, pageCursors: [null], page: null, facets: null, pageBusy: false, img: null, dirty: false, running: false, rej: true, showExcluded: false, names: true, enh: false, classes: [], manSeq: 1, moduleDimensions: [], moduleType: null};
const dC = $('detectCanvas'), dX = dC.getContext('2d');
const VD = new View($('detWrap'), dC, v => { $('zoomD').textContent = Math.round(v.s * 100) + '%'; drawDetect(); });
async function loadDetClasses(weightsPath = '') {
  try {
    // Class metadata comes from the canonical taxonomy; do not load a full .pt merely to populate a dropdown.
    D.classes = (await api('/api/v1/detection/classes')).classes;
  } catch (e) {
    if (!D.classes.length) { $('detClass').innerHTML = '<option value="">Class list unavailable</option>'; toast('Could not load the configured QC class taxonomy: ' + e.message, 'err'); return; }
  }
  $('detClass').innerHTML = D.classes.map(c => '<option value="' + c.index + '">' + esc(c.display_name || c.name) + '</option>').join('');
}
const detClassSel = () => { const i = Number($('detClass').value) || 0, c = D.classes.find(x => x.index === i); if (!c) throw new Error('Selected class index is not in the canonical taxonomy: ' + i); return {class_index: i, class_name: c.name, class_display_name: c.display_name, class_id: c.class_id}; };
function detSetClass() { $('detClass').blur(); const d = selDet(); if (!d) return; ED.push(); Object.assign(d, detClassSel()); d.local_edited = true; ED.a.commit(); }
const ED = new BoxEditor({
  canvas: dC, view: VD, ready: () => !!D.img,
  items: () => visibleDets().filter(d => D.rej || d.review_status !== 'rejected'),
  pts: d => d.polygon,
  setPts: (d, q) => { d.polygon = q.map(p => [r2(p[0]), r2(p[1])]); d.local_edited = true; },
  getSel: () => selDet() || null,
  setSel: d => { D.sel = d ? d.id : null; if (d) $('detClass').value = String(d.class_index); },
  selChanged: () => { fillForm(); renderDetectTable(); const r = document.querySelector('#detectTable tr.selected'); if (r) r.scrollIntoView({block: 'nearest'}); },
  limits: () => ({x0: 0, y0: 0, x1: dC.width, y1: dC.height}),
  drawLimits: () => ({x0: 0, y0: 0, x1: dC.width, y1: dC.height}),
  drawOnEmpty: () => true,
  dataOf: d => ({class_index: d.class_index, class_name: d.class_name, class_display_name: d.class_display_name, class_id: d.class_id}),
  build: (data, q) => { const uid = (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : (Date.now().toString(36) + '-' + Math.random().toString(36).slice(2)); const d = {id: 'man-' + uid, ...(data || detClassSel()), confidence: 1, polygon: q.map(p => [r2(p[0]), r2(p[1])]), review_status: 'needs_review', notes: '', manual: true}; D.list.push(d); return d; },
  remove: d => { D.list = D.list.filter(x => x !== d); },
  snapshot: () => JSON.stringify({list: D.list, sel: D.sel}),
  restore: s => { const o = JSON.parse(s); D.list = o.list; D.sel = o.sel; },
  redraw: () => drawDetect(),
  commit: () => { D.dirty = true; fillForm(); renderDetectTable(); updatePipeline(); },
});
function toggleD(k) {
  D[k] = !D[k]; $({rej: 'tgRejD', names: 'tgNamesD', enh: 'tgEnhD'}[k]).setAttribute('aria-pressed', D[k]);
  if (k === 'enh') { dC.classList.toggle('enh', D.enh); store('enhD', D.enh ? '1' : '0'); } drawDetect();
}
const detCol = d => (D.classes.find(c => c.index === d.class_index) || {}).color || CLASS_COLORS[d.class_index % CLASS_COLORS.length] || '#f97316';
function loadImagePreview(path) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error('Could not generate a full-extent preview for ' + path));
    img.src = '/api/v1/image?path=' + encodeURIComponent(path) + '&max_edge=4096&t=' + Date.now();
  });
}
function snapshotActiveDetectionAsset() {
  // Keep the visible page only as a transient compatibility cache; the database
  // remains authoritative and exports stream all pages from the server.
  if (D.assetIndex < 0 || !D.assets[D.assetIndex]) return;
  D.assets[D.assetIndex].visible_page_detections = D.list.map(d => ({...d,
    polygon: d.polygon.map(p => [p[0] / (D.scaleX || 1), p[1] / (D.scaleY || 1)])}));
}
function hasPendingDetectionEdits() {
  return D.list.some(d => d.local_edited);
}
async function refreshDetectionPage(reset = true) {
  if (!D.runId || !D.currentAssetPath || !D.img || D.pageBusy) return;
  D.pageBusy = true;
  try {
    if (reset) {
      const previousClass = $('fClass').value;
      D.pageCursors = [null];
      D.tablePage = 0;
      D.facets = await api('/api/v1/runs/' + encodeURIComponent(D.runId) +
        '/detections/summary?' + qs({asset_path: D.currentAssetPath}));
      const countsByClass = new Map((D.facets.class_counts || []).map(row => [Number(row.model_index), Number(row.count)]));
      $('fClass').innerHTML = '<option value="">All classes</option>' + D.classes.map(klass => {
        const index = Number(klass.index), count = countsByClass.get(index) || 0;
        return '<option value="' + index + '">' + esc(klass.display_name || klass.name || ('Class ' + index)) + ' (' + count + ')</option>';
      }).join('');
      if ([...$('fClass').options].some(option => option.value === previousClass)) $('fClass').value = previousClass;
    }
    const query = {
      limit: D.pageSize,
      include_excluded: D.showExcluded,
      asset_path: D.currentAssetPath
    };
    if (D.pageCursors[D.tablePage]) query.cursor = D.pageCursors[D.tablePage];
    if ($('fClass').value !== '') query.model_index = Number($('fClass').value);
    if ($('fStatus').value) query.review_status = $('fStatus').value;
    const page = await api('/api/v1/runs/' + encodeURIComponent(D.runId) +
      '/detections/page?' + qs(query));
    D.page = page;
    D.list = (page.items || []).map(item => {
      const klass = D.classes.find(value => Number(value.index) === Number(item.model_index)) || {};
      const geometry = item.geometry || {};
      const sourcePolygon = geometry.polygon || [];
      return {...item,
        class_index: Number(item.model_index),
        class_name: item.class_name || klass.name || ('class_' + item.model_index),
        class_display_name: item.class_display_name || klass.display_name || ('Class ' + item.model_index),
        polygon: sourcePolygon.map(point => [Number(point[0]) * D.scaleX, Number(point[1]) * D.scaleY]),
        local_edited: false
      };
    });
    D.sel = D.list.find(item => !item.excluded)?.id || (D.list.length ? D.list[0].id : null);
    D.dirty = false;
    ED.reset();
    $('detLegend').innerHTML = [...new Set(D.list.map(item => item.class_index))].sort((a,b)=>a-b).map(index => {
      const item = D.list.find(value => value.class_index === index);
      return '<span class="chip"><span class="sw" style="background:' + detCol(item) + '"></span>' + esc(item.class_display_name) + '</span>';
    }).join('');
    renderDetectTable();
    fillForm();
    drawDetect();
    if (NT.open) ntQueueDraw();
    updatePipeline();
  } finally {
    D.pageBusy = false;
  }
}
async function changeDetectionFilter() {
  const saved = await saveDetectionEdits({quiet: true});
  if (!saved) { toast('Save pending edits and add any drawn box to Reviewed Missed Issues before changing filters.', 'warn', 6500); return; }
  D.showExcluded = $('showExcluded').checked;
  try { await refreshDetectionPage(true); }
  catch (error) { toast('Could not load filtered detections: ' + error.message, 'err', 7000); }
}
async function selectDetectionAsset(index, force = false) {
  if (!D.assets.length || index < 0 || index >= D.assets.length) return;
  if (!force && D.dirty && index !== D.assetIndex) {
    const saved = await saveDetectionEdits({quiet: true});
    if (!saved) {
      $('detAssetSelect').value = String(D.assetIndex);
      toast('Save pending edits and add drawn boxes to Reviewed Missed Issues before switching assets.', 'warn', 6500);
      return;
    }
  }
  D.assetIndex = index;
  const asset = D.assets[index];
  D.currentAssetPath = asset.asset_path;
  $('detAssetSelect').value = String(index);
  const processLabel = asset.processing_unit === 'full_image' ? 'full image · no tiling' : asset.tile_count + ' tiles';
  const moduleDimensionSummary = (asset.module_dimensions || []).map(item => item.name + ' ' + (item.width_m ?? Number(item.length_mm) / 1000) + '×' + (item.height_m ?? Number(item.height_mm) / 1000) + ' m').join('; ');
  $('detAssetInfo').textContent = (asset.label || asset.asset_name) + ' · ' + asset.width + '×' + asset.height + ' source px · ' + processLabel + ' · ' + asset.coordinate_space + (moduleDimensionSummary ? ' · module reference: ' + moduleDimensionSummary : '') + (asset.registration_status ? ' · registration: ' + asset.registration_status + (asset.registration_inliers ? ' (' + asset.registration_inliers + '/' + asset.registration_matches + ' inliers)' : '') : '') + (asset.detail_only ? ' · evidence preview only; the primary map layer carries these detections for export' : '') + (asset.registration_message ? ' · ' + asset.registration_message : '') + (asset.anomaly_copy_path ? ' · copied to anomaly folder' : '') + (asset.anomaly_copy_error ? ' · copy failed: ' + asset.anomaly_copy_error : '') + (asset.error ? ' · ' + asset.error : '');
  $('detectOut').textContent = asset.status + ' · ' + asset.detection_count + ' detections · ' + processLabel + ' · ' + asset.coordinate_space;
  D.sourceWidth = Number(asset.width) || 0; D.sourceHeight = Number(asset.height) || 0;
  $('btnNativeTileViewer').disabled = !D.runId || !D.sourceWidth || !D.sourceHeight || !!asset.detail_only;
  if (!D.sourceWidth || !D.sourceHeight) {
    D.img = null; D.list = []; D.sel = null; D.scaleX = 1; D.scaleY = 1;
    dC.width = 1200; dC.height = 700; dX.clearRect(0, 0, dC.width, dC.height);
    dX.fillStyle = '#ef4444'; dX.font = '16px sans-serif'; dX.fillText(asset.error || 'This image could not be decoded; see the asset result details.', 24, 40);
    $('fClass').innerHTML = '<option value="">All classes</option>'; $('detLegend').innerHTML = '';
    D.page = null; D.facets = null; ED.reset(); renderDetectTable(); fillForm(); return;
  }
  try {
    const img = await loadImagePreview(asset.asset_path);
    D.img = img; dC.width = img.naturalWidth; dC.height = img.naturalHeight;
    D.scaleX = dC.width / D.sourceWidth; D.scaleY = dC.height / D.sourceHeight;
    D.list = []; D.sel = null; D.dirty = false; D.page = null; D.facets = null;
    D.pageCursors = [null]; D.tablePage = 0;
    ED.reset(); D.manSeq = 1; VD.mode = 'fit'; VD.fit();
    await refreshDetectionPage(true);
    if (D.sel) { const selected = selDet(); if (selected) VD.zoomBox(polyBox(selected.polygon), 4); }
  } catch (error) {
    D.img = null; D.list = []; D.sel = null; dX.clearRect(0, 0, dC.width, dC.height);
    renderDetectTable(); throw error;
  }
}

async function cancelDetection() {
  if (!D.jobId || !D.running) { toast('No active inference job is available to cancel.', 'warn'); return; }
  const buttons = [$('btnCancelDetection'), $('btnCancelDetectionOverlay')].filter(Boolean);
  buttons.forEach(button => { button.disabled = true; button.textContent = 'Requesting safe stop…'; });
  try {
    const result = await post('/api/v1/jobs/' + encodeURIComponent(D.jobId) + '/cancel', {});
    $('detectOut').textContent = result.message || 'Cancellation requested; waiting for a safe inference boundary.';
    toast('Inference cancellation requested.', 'warn');
  } catch (error) {
    toast('Could not cancel inference: ' + error.message, 'err');
    buttons.forEach(button => { button.disabled = false; button.textContent = 'Cancel detection safely'; });
  }
}
async function inspectModuleFootprints() {
  const path = $('moduleFootprintsPath').value.trim();
  const status = $('moduleFootprintsStatus');
  if (!path) { toast('Select a module-footprint vector file first.', 'warn'); $('moduleFootprintsPath').focus(); return; }
  if (status) status.textContent = 'Validating vector file, polygons, unique identifiers and source CRS…';
  try {
    const result = await post('/api/v1/system/module-footprints/inspect', {path});
    const sources = result.identifier_sources || {};
    const generated = Number(sources.generated_feature_order || 0);
    const stable = Number(result.module_count || 0) - generated;
    const warning = generated ? ' Warning: ' + generated + ' ID(s) are generated from feature order; add a stable module_id field before long-term use.' : '';
    if (status) status.textContent = 'Valid: ' + Number(result.module_count || 0) + ' module polygon(s) · source CRS ' + (result.source_crs || 'unknown') + ' · stable property/feature IDs ' + stable + '.' + warning;
    toast('Module-footprint layer validated: ' + Number(result.module_count || 0) + ' module(s).', generated ? 'warn' : 'ok', 6500);
  } catch (error) {
    if (status) status.textContent = 'Invalid module-footprint layer: ' + error.message;
    toast('Module-footprint validation failed: ' + error.message, 'err', 7000);
  }
}

async function runDetection() {
  if (D.running) return;
  const mode = $('inferMode').value;
  const module_type = $('moduleType').value;
  if (!module_type) { toast('Select the PV module technology before starting inference.', 'warn'); $('moduleType').focus(); return; }
  const asset_path = $('assetPath').value.trim();
  const raw_folder_path = $('rawFolderPath').value.trim();
  const calibration_path = $('calibrationPath').value.trim();
  const calibration_crs = $('calibrationCrs').value.trim();
  const module_footprints_path = mode === 'standalone_thermal_batch' ? '' : $('moduleFootprintsPath').value.trim();
  const needsOrtho = mode !== 'standalone_thermal_batch';
  const needsRaw = mode !== 'orthomosaic_only';
  if (needsOrtho && !asset_path) { toast('Select one orthomosaic GeoTIFF file.', 'warn'); $('assetPath').focus(); return; }
  if (needsRaw && !raw_folder_path) { toast('Select a folder containing raw thermal images.', 'warn'); $('rawFolderPath').focus(); return; }
  if (D.dirty && !confirm('Re-running replaces the current detections and unsaved review decisions. Export them first if needed. Continue?')) return;
  if (needsOrtho) store('p.assetPath', asset_path);
  if (needsRaw) store('p.rawFolderPath', raw_folder_path);
  if (mode === 'orthomosaic_with_raw_fallback') { store('p.calibrationPath', calibration_path); store('p.calibrationCrs', calibration_crs); }
  if (module_footprints_path) store('p.moduleFootprintsPath', module_footprints_path);
  const weights_path = $('weightsPath').value.trim() || null, conf = Number($('confThresh').value) || 0.25;
  if (!weights_path) { toast('Select a YOLO26-OBB .pt checkpoint or validated .onnx model first.', 'warn'); $('weightsPath').focus(); return; }
  let moduleDimensionConfig;
  try { moduleDimensionConfig = collectModuleDimensionConfig(); }
  catch (error) { toast(error.message, 'warn'); $('useModuleDimensions').focus(); return; }
  saveModuleDimensionPreferences();
  const t0 = Date.now(); D.running = true; D.moduleType = module_type; D.jobId = null; D.imageDetectionZip = null; D.imageDetectionZipStale = false;
  D.showExcluded = false; if ($('showExcluded')) $('showExcluded').checked = false;
  $('btnImageDetectionZip').hidden = true; $('btnImageDetectionZip').disabled = false;
  $('btnRefreshReviewedZip').hidden = true; $('imageDetectionZipCount').textContent = '';
  $('btnDetect').disabled = true; $('btnCancelDetection').disabled = true; $('btnCancelDetection').textContent = 'Cancel detection safely';
  const timer = setInterval(() => { $('detElapsed').textContent = Math.floor((Date.now() - t0) / 1000) + ' s'; }, 1000);
  $('detElapsed').textContent = '0 s'; $('detBusy').hidden = false; $('detEmpty').hidden = true;
  $('detectOut').textContent = 'Preparing inference…'; $('detAssetNav').hidden = true;
  D.assets = []; D.list = []; D.img = null; D.sel = null; D.runId = null; D.page = null; D.facets = null; $('btnNativeTileViewer').disabled = true;
  try {
    const started = await post('/api/v1/detect', {mode, module_type, asset_path: needsOrtho ? asset_path : null,
      raw_folder_path: needsRaw ? raw_folder_path : null,
      calibration_path: mode === 'orthomosaic_with_raw_fallback' && calibration_path ? calibration_path : null,
      calibration_crs: mode === 'orthomosaic_with_raw_fallback' && calibration_crs ? calibration_crs : null,
      module_footprints_path: module_footprints_path || null,
      weights_path, ...moduleDimensionConfig, conf, iou: (SET.DETECTION && SET.DETECTION.NMS_IOU) || 0.45});
    D.jobId = started.job_id; $('btnCancelDetection').disabled = false;
    if (started.gsd_comparison && started.gsd_comparison.status === 'warning') {
      toast(started.gsd_comparison.warning, 'warn', 12000);
    }
    let job, pollErrors = 0;
    const renderInferenceProgress = update => {
      const progress = update.progress || {};
      const detail = progress.message || update.message || update.phase || update.status;
      const current = progress.tile_current, total = progress.tile_total;
      const imageCurrent = progress.asset_current, imageTotal = progress.asset_total;
      const countLabel = Number.isFinite(current) && Number.isFinite(total) && total
        ? ' · tile ' + current + '/' + total
        : (Number.isFinite(imageCurrent) && Number.isFinite(imageTotal) && imageTotal ? ' · image ' + imageCurrent + '/' + imageTotal : '');
      $('detectOut').textContent = detail + countLabel;
    };
    try {
      job = await waitForJobEvents(started.job_id, renderInferenceProgress);
    } catch (streamError) {
      console.warn('Inference SSE unavailable; using compatibility status polling:', streamError.message);
      while (true) {
        try {
          job = await api('/api/v1/detect/' + encodeURIComponent(started.job_id) + '/status');
          pollErrors = 0;
        } catch (pollError) {
          pollErrors += 1;
          if (pollErrors >= 5) throw new Error('Could not reconnect to the inference job after 5 attempts: ' + pollError.message);
          $('detectOut').textContent = 'Temporary connection interruption; reconnecting to the existing inference job (' + pollErrors + '/5)…';
          await new Promise(resolve => setTimeout(resolve, Math.min(4000, 700 * (2 ** (pollErrors - 1)))));
          continue;
        }
        renderInferenceProgress(job);
        if (['failed', 'cancelled', 'completed', 'interrupted'].includes(job.status)) break;
        await new Promise(resolve => setTimeout(resolve, 650));
      }
    }
    if (job.status === 'failed' || job.status === 'interrupted') throw new Error((job.error && job.error.message) || job.error || job.message || 'Inference failed without an error message.');
    if (job.status === 'cancelled') throw new Error(job.message || 'Inference was cancelled safely.');
    if (job.status !== 'completed') throw new Error(job.message || 'Inference ended without a completed status.');
    // Load the compact result bootstrap; detection geometry is fetched in bounded pages.
    job = await api('/api/v1/detect/' + encodeURIComponent(started.job_id) + '/summary');
    D.runId = job.run_id || started.run_id || null;
    const res = job.result;
    if (!res || !Array.isArray(res.assets) || !res.assets.length) throw new Error('Inference finished without returning any image results.');
    D.imageDetectionZip = res.image_detection_zip || null;
    D.imageDetectionZipStale = false;
    $('btnRefreshReviewedZip').hidden = true;
    if (D.imageDetectionZip && D.imageDetectionZip.download_url) {
      $('btnImageDetectionZip').hidden = false; $('btnImageDetectionZip').disabled = false;
      $('imageDetectionZipCount').textContent = '(' + Number(D.imageDetectionZip.image_count || 0) + ')';
      $('btnImageDetectionZip').title = 'Download ' + (D.imageDetectionZip.file_name || 'image detections ZIP') +
        '; ' + Number(D.imageDetectionZip.image_count || 0) + ' original image(s) + ' + Number(D.imageDetectionZip.annotated_image_count || 0) + ' annotated image(s), ' +
        Number(D.imageDetectionZip.detection_count || 0) + ' detection(s). Originals are byte-identical; annotated copies retain verified EXIF/GPS/ICC/XMP metadata.';
    }
    if (Array.isArray(res.classes) && res.classes.length) {
      D.classes = res.classes;
      $('detClass').innerHTML = D.classes.map(c => '<option value="' + c.index + '">' + esc(c.display_name || c.name) + '</option>').join('');
    }
    D.assets = res.assets;
    D.moduleDimensions = Array.isArray(res.module_dimensions) ? res.module_dimensions : [];
    D.assetIndex = -1;
    $('detAssetSelect').innerHTML = D.assets.map((a, i) => '<option value="' + i + '">' + esc(a.label || a.asset_name) + ' · ' + a.detection_count + ' detections' + (a.error ? ' · error' : '') + '</option>').join('');
    $('detAssetNav').hidden = D.assets.length <= 1;
    // Prefer the fused primary map when it contains detections; otherwise show
    // the first raw-only image result so unmapped detections remain reviewable.
    const firstDetected = D.assets.findIndex(a => a.detection_count > 0 && Number(a.width) > 0 && Number(a.height) > 0);
    const firstDisplayable = D.assets.findIndex(a => Number(a.width) > 0 && Number(a.height) > 0);
    const initialAsset = firstDetected >= 0 ? firstDetected : (firstDisplayable >= 0 ? firstDisplayable : 0);
    await selectDetectionAsset(initialAsset, true);
    const rawOnly = mode === 'standalone_thermal_batch';
    const rawAssetsProcessed = mode === 'orthomosaic_with_raw_fallback'
      ? Number(res.raw_image_count || 0)
      : new Set(D.assets.filter(a => a.processing_unit === 'full_image').map(a => a.asset_path)).size;
    const orthoTilesProcessed = D.assets.reduce((sum, a) => sum + Number(a.tile_count || 0), 0);
    const processingSummary = rawOnly
      ? rawAssetsProcessed + ' raw image(s) processed full-frame in GPU batches (no tiling)'
      : (mode === 'orthomosaic_with_raw_fallback'
          ? orthoTilesProcessed + ' orthomosaic tile(s) + ' + rawAssetsProcessed + ' full-frame raw image(s); ' + Number(res.mapped_raw_detection_count || 0) + ' mapped image detection(s), ' + Number(res.orthomosaic_gap_fill_count || 0) + ' orthomosaic gap-fill, ' + Number(res.unmapped_raw_detection_count || 0) + ' raw-only detection(s)'
          : orthoTilesProcessed + ' orthomosaic tile(s) processed');
    const registration = mode === 'orthomosaic_with_raw_fallback' ? (res.registration || {}) : {};
    const registrationSummary = mode === 'orthomosaic_with_raw_fallback'
      ? ' · ' + Number(registration.registered_image_count || 0) + ' image(s) mapped; ' + Number(registration.unregistered_image_count || 0) + ' image(s) retained in pixel coordinates'
      : '';
    const copySummary = res.anomaly_output_folder
      ? ' · ' + Number(res.anomaly_image_count || 0) + ' anomalous image(s) copied to ' + res.anomaly_output_folder
      : '';
    const copyWarnings = Number(res.anomaly_copy_errors || 0) ? ' · ' + res.anomaly_copy_errors + ' image copy error(s)' : '';
    const imageZipSummary = D.imageDetectionZip
      ? ' · Downloadable image ZIP: ' + D.imageDetectionZip.file_name + ' (' + D.imageDetectionZip.image_count + ' original + ' + (D.imageDetectionZip.annotated_image_count || 0) + ' annotated image(s), EXIF/GPS preserved)'
      : (res.image_detection_zip_error ? ' · Image ZIP could not be prepared: ' + res.image_detection_zip_error : '');
    const associationRows = Array.isArray(res.module_association) ? res.module_association : [];
    const associationTotals = associationRows.reduce((total, item) => ({
      matched: total.matched + Number(item.matched || 0),
      unmatched: total.unmatched + Number(item.unmatched || 0),
      ambiguous: total.ambiguous + Number(item.ambiguous || 0),
      errors: total.errors + Number(item.errors || 0)
    }), {matched: 0, unmatched: 0, ambiguous: 0, errors: 0});
    const footprintCount = associationRows.reduce((count, item) => Math.max(count, Number(item.module_count || 0)), 0);
    const associationWarning = associationRows.find(item => item.status === 'error' || item.status === 'skipped');
    const moduleAssociationSummary = associationRows.length && $('moduleFootprintsPath').value.trim()
      ? (associationWarning && !footprintCount
          ? ' · Module association: ' + (associationWarning.reason || associationWarning.status)
          : ' · PV module association: ' + footprintCount + ' footprint(s), ' + associationTotals.matched + ' matched, ' + associationTotals.unmatched + ' unmatched, ' + associationTotals.ambiguous + ' ambiguous' + (associationTotals.errors ? ', ' + associationTotals.errors + ' error(s)' : ''))
      : '';
    $('detectOut').textContent = res.detection_count + ' detections across ' + (mode === 'orthomosaic_with_raw_fallback' ? res.asset_count + ' result layer(s)' : res.asset_count + ' image(s)') + ' · ' + processingSummary + registrationSummary + moduleAssociationSummary + copySummary + copyWarnings + imageZipSummary + (res.error ? ' · ' + res.error : '');
    toast(res.detection_count + ' detection(s) found' + (D.imageDetectionZip ? '; original and annotated detected images are ready to download as ' + D.imageDetectionZip.file_name : '') + (res.anomaly_output_folder ? '; ' + (res.anomaly_image_count || 0) + ' anomalous image(s) copied' : ''), res.detection_count ? 'ok' : 'info');
    if (res.image_detection_zip_error) toast('Detected images were not packaged: ' + res.image_detection_zip_error, 'warn');
  } catch (e) {
    $('detectOut').textContent = 'Error: ' + e.message; toast('Detection failed: ' + e.message, 'err');
    if (!D.img) $('detEmpty').hidden = false;
  } finally { clearInterval(timer); D.running = false; $('detBusy').hidden = true; $('btnDetect').disabled = false; $('btnCancelDetection').disabled = true; $('btnCancelDetection').textContent = 'Cancel detection safely'; updatePipeline(); }
}

const selDet = () => D.list.find(d => d.id === D.sel);
const polyBox = p => bbox(p);
function visibleDets() {
  let values = D.list.filter(d => (D.showExcluded || !d.excluded) && (!$('fStatus').value || d.review_status === $('fStatus').value));
  if ($('fSort').value === 'conf') values = [...values].sort((a, b) => b.confidence - a.confidence);
  return values;
}
function renderStats() {
  const facets = D.facets || {}, active = Number(facets.active_count || 0), excluded = Number(facets.excluded_count || 0);
  const statuses = facets.status_counts || {};
  const needs = Number(statuses.needs_review || 0), confirmed = Number(statuses.confirmed || 0), rejected = Number(statuses.rejected || 0);
  const total = Number(facets.total_count || 0);
  $('detStats').innerHTML = total ? '<span class="chip">Active <b>' + active + '</b></span><span class="chip warn">Needs review <b>' + needs + '</b></span><span class="chip good">Confirmed <b>' + confirmed + '</b></span><span class="chip bad">Rejected <b>' + rejected + '</b></span>' + (excluded ? '<span class="chip">Excluded <b>' + excluded + '</b></span>' : '') : '<span style="color:var(--faint)">No detections loaded</span>';
  $('bDet').textContent = active ? needs + '/' + active : '';
  if (curTab() === 'detection') sb(total ? needs + ' of ' + active + ' active detections still need review' : '');
}
const DETECTION_TABLE_PAGE_SIZE = 100;
async function changeDetectionPage(delta) {
  if (D.pageBusy || !D.page) return;
  const saved = await saveDetectionEdits({quiet: true});
  if (!saved) { toast('Save pending edits and add drawn boxes to Reviewed Missed Issues before paging.', 'warn', 6500); return; }
  if (delta > 0) {
    if (!D.page.has_more || !D.page.next_cursor) return;
    D.pageCursors[D.tablePage + 1] = D.page.next_cursor;
    D.tablePage += 1;
  } else {
    if (D.tablePage <= 0) return;
    D.tablePage -= 1;
  }
  try { await refreshDetectionPage(false); }
  catch (error) { toast('Could not load detection page: ' + error.message, 'err', 7000); }
}
function renderDetectTable(resetPage = false) {
  renderStats();
  const v = visibleDets(), tb = $('detectTable');
  if (resetPage) D.tablePage = 0;
  const total = Number((D.page && D.page.total_count) || 0);
  const pageCount = Math.max(1, Math.ceil(total / DETECTION_TABLE_PAGE_SIZE));
  const start = D.tablePage * DETECTION_TABLE_PAGE_SIZE;
  const pageRows = v;
  tb.innerHTML = pageRows.length ? pageRows.map(d => {
    const source = d.detection_source === 'raw_image' ? 'Image primary'
      : d.detection_source === 'orthomosaic_gap_fill' ? 'Ortho gap-fill'
      : d.detection_source === 'orthomosaic' ? 'Orthomosaic' : 'Manual / other';
    const sourceClass = d.detection_source === 'raw_image' ? 's-ok'
      : d.detection_source === 'orthomosaic_gap_fill' ? 's-warn' : '';
    const association = d.module_association || {};
    const associationState = String(association.state || (d.module_id ? 'matched' : 'not_configured'));
    const moduleLabel = d.module_id || (associationState === 'ambiguous' ? 'Ambiguous' :
      associationState === 'error' ? 'Error' : associationState === 'unmatched' ? 'Unmatched' :
      associationState === 'not_configured' ? 'Not configured' : '—');
    const moduleClass = associationState === 'matched' ? 's-ok' :
      associationState === 'ambiguous' || associationState === 'error' ? 's-warn' : '';
    return '<tr data-detection-id="' + esc(d.id) + '" class="clickable ' + (d.id === D.sel ? 'selected' : '') + (d.excluded ? ' excluded-row' : '') + '" onclick="selectDetection(\'' + esc(d.id) + '\',true)"><td class="mono">' + esc(d.id.replace('det-', '')) + '</td><td><span class="lbl-chip"><span class="sw" style="background:' + detCol(d) + '"></span>' + esc(d.class_display_name) + '</span></td><td><span class="pill ' + moduleClass + '" title="' + esc(association.reason || association.state || '') + '">' + esc(moduleLabel) + '</span></td><td><span class="pill ' + sourceClass + '">' + source + '</span></td><td>' + (d.confidence * 100).toFixed(0) + '%</td><td><span class="pill s-' + esc(d.review_status) + '">' + esc(d.excluded ? 'excluded · ' + d.review_status.replace('_', ' ') : d.review_status.replace('_', ' ')) + '</span></td></tr>';
  }).join('') : '<tr><td colspan="6" class="empty">' + (D.list.length ? 'No detections match the filters.' : 'No detections loaded.') + '</td></tr>';
  const pos = v.findIndex(d => d.id === D.sel);
  $('revPos').textContent = total ? 'page ' + (D.tablePage + 1) + ' · ' + total + ' total' : '';
  $('detHint').textContent = total ? (D.sel ? 'Reviewing ' + D.sel + ' · C confirm · X reject · Enter save & next' : 'Click a box or a row to review') : 'Choose an asset and run detection';
  const pageInfo = $('detectPageInfo');
  pageInfo.textContent = total ? (start + 1) + '–' + Math.min(start + pageRows.length, total) + ' of ' + total + ' detections · page ' + (D.tablePage + 1) + (D.page && D.page.has_more ? '+' : '/' + pageCount) : '0 detections';
  $('detectPrevPage').disabled = D.tablePage <= 0;
  $('detectNextPage').disabled = !(D.page && D.page.has_more);
  drawDetect();
}
function setStatusUI(v) { $('status').value = v; document.querySelectorAll('#segStatus button').forEach(b => b.setAttribute('aria-checked', b.dataset.v === v)); }
let defectGuidanceRequest = 0;
async function refreshDefectGuidance(d) {
  const panel = $('defectGuidance'); if (!panel) return;
  const requestId = ++defectGuidanceRequest;
  if (!d) { panel.textContent = 'Select a detection to view technology-specific field guidance from the reference PDF.'; return; }
  const moduleType = D.moduleType || $('moduleType').value || 'other';
  panel.textContent = 'Loading advisory field guidance…';
  try {
    const guidanceParams = {module_type: moduleType, class_name: d.class_name || ''};
    const data = await api('/api/v1/defect-guidance?' + qs(guidanceParams));
    if (requestId !== defectGuidanceRequest) return;
    if (!data.available) { panel.textContent = 'No specific field guidance is defined for this technology/class combination. The detector classification is unchanged.'; return; }
    const priority = data.reference_priority ? ' Crystalline-silicon inspection priority: ' + data.reference_priority + ' (advisory, not model confidence).' : '';
    const impact = data.reference_impact_note ? ' Impact note: ' + data.reference_impact_note + ' ' : '';
    const subcategories = data.cell_hot_subcategory_guidance && data.cell_hot_subcategory_guidance.length
      ? ' Suggested field subcategories: ' + data.cell_hot_subcategory_guidance.map(item => item.category + ' / ' + item.name + ': ' + item.definition).join(' | ') + '. ' : '';
    const sourcePages = data.source_pages ? ' Reference PDF pages ' + data.source_pages + '. ' : '';
    const voltage = data.high_voltage_caution ? data.high_voltage_caution + ' ' : '';
    const disclaimer = data.source_disclaimer ? data.source_disclaimer + ' ' : '';
    panel.textContent = 'PDF field reference (advisory): ' + data.thermal_pattern + ' Recommended check: ' + data.recommended_check + priority + impact + voltage + subcategories + sourcePages + disclaimer + (data.diagnosis_warning || 'This is not an automated diagnosis or class remapping.');
  } catch (error) {
    if (requestId === defectGuidanceRequest) panel.textContent = 'Field guidance is unavailable: ' + error.message;
  }
}
function fillForm() { const d = selDet(); $('detId').value = d ? d.id : ''; if (d) { setStatusUI(d.review_status); $('reviewNotes').value = d.notes || ''; } else { setStatusUI(''); $('reviewNotes').value = ''; } refreshDefectGuidance(d); const association = d && d.module_association ? d.module_association : {}; const associationState = association.state || (d && d.module_id ? 'matched' : 'not_configured'); const associationLabel = associationState === 'not_configured' ? 'not configured' : (d && d.module_id ? d.module_id : associationState); $('detModuleInfo').textContent = d ? ('Module: ' + associationLabel + (association.overlap_ratio != null ? ' · overlap ' + (Number(association.overlap_ratio) * 100).toFixed(1) + '%' : '') + (association.reason ? ' · ' + association.reason : '')) : 'Module association: —'; const excludeButton = $('btnExcludeDetection'); if (excludeButton) { excludeButton.disabled = !d || !!d.excluded || !!d.manual; excludeButton.textContent = d && d.excluded ? 'Excluded' : 'Exclude'; } const undoButton = $('btnUndoReviewAction'); if (undoButton) undoButton.disabled = !d; const missed = $('btnSaveMissedIssue'); if (missed) { const eligible = !!(d && d.manual && String(d.id).startsWith('man-') && D.jobId && D.currentAssetPath && !d.saved_to_training); missed.disabled = !eligible; missed.textContent = d && d.saved_to_training ? 'Already added to Reviewed Missed Issues' : 'Add existing drawn box to Reviewed Missed Issues'; } }
function selectDetection(id, fromList) {
  // A selection is always a member of the currently loaded server page.
  const selected = D.list.find(item => item.id === id);
  if (!selected) return;
  D.sel = id; fillForm();
  const visibleRows = [...$('detectTable').querySelectorAll('tr[data-detection-id]')];
  const selectedRow = visibleRows.find(row => row.dataset.detectionId === id) || null;
  visibleRows.forEach(row => row.classList.toggle('selected', row === selectedRow));
  if (selectedRow) selectedRow.scrollIntoView({block: 'nearest'});
  const d = selDet(); if (d) { const b = polyBox(d.polygon); if (!VD.visible(b)) VD.centerOn((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2); }
  drawDetect();
}
function zoomToSel() { const d = selDet(); if (!d) { toast('Select a detection first.', 'warn'); return; } VD.zoomBox(polyBox(d.polygon), 8); }
async function stepDet(d) { const v = visibleDets(); if (!v.length) return; const i = v.findIndex(x => x.id === D.sel); const next = i + Number(d || 0); if (next >= 0 && next < v.length) { selectDetection(v[next].id); return; } if (next >= v.length && D.page && D.page.has_more) { await changeDetectionPage(1); const first = visibleDets()[0]; if (first) selectDetection(first.id); return; } if (next < 0 && D.tablePage > 0) { await changeDetectionPage(-1); const previous = visibleDets(); if (previous.length) selectDetection(previous[previous.length - 1].id); return; } toast('End of list', 'info'); }
function quickStatus(s) { if (!selDet()) { toast('Select a detection first.', 'warn'); return; } setStatusUI(s); }
async function saveDetectionEdits(options = {}) {
  const quiet = options.quiet === true;
  if (!D.jobId || D.assetIndex < 0 || !D.currentAssetPath) {
    if (!quiet) toast('Run inference and select a result image before saving detection edits.', 'warn');
    return false;
  }
  const pending = D.list.filter(item => item.local_edited && !item.manual);
  if (!pending.length) {
    const unsavedManual = D.list.some(item => item.manual && !item.saved_to_training && item.local_edited);
    if (unsavedManual && !quiet) toast('Drawn boxes are saved through “Add existing drawn box to Reviewed Missed Issues”.', 'info', 6000);
    else if (!quiet) toast('There are no unsaved class or OBB edits on this image.', 'info');
    return !unsavedManual;
  }
  const button = $('btnSaveDetectionEdits');
  if (button) { button.disabled = true; button.textContent = 'Saving edits…'; }
  try {
    for (const detection of pending) {
      const sourcePolygon = detection.polygon.map(point => [
        Number(point[0]) / (D.scaleX || 1), Number(point[1]) / (D.scaleY || 1)
      ]);
      const saved = await post('/api/v1/detect/' + encodeURIComponent(D.jobId) + '/detections/' +
        encodeURIComponent(detection.id) + '/edit', {
          asset_path: D.currentAssetPath,
          class_index: Number(detection.class_index),
          polygon: sourcePolygon
        });
      Object.assign(detection, {
        class_index: saved.class_index,
        class_id: saved.class_id,
        class_name: saved.class_name,
        class_display_name: saved.class_display_name,
        polygon: saved.polygon.map(point => [point[0] * D.scaleX, point[1] * D.scaleY]),
        edited: true,
        local_edited: false
      });
      if (Object.prototype.hasOwnProperty.call(saved, 'module_id')) detection.module_id = saved.module_id;
      if (Object.prototype.hasOwnProperty.call(saved, 'module_association')) detection.module_association = saved.module_association;
    }
    snapshotActiveDetectionAsset();
    D.dirty = hasPendingDetectionEdits();
    snapshotActiveDetectionAsset();
    markReviewedZipStale();
    renderDetectTable(); drawDetect();
    if (!quiet) {
      $('reviewOut').innerHTML = '<span class="pill s-ok">Saved</span> ' + pending.length +
        ' class / OBB edit(s) persisted to the inference run and review history.';
      toast('Detection edits saved.', 'ok');
    }
    return true;
  } catch (error) {
    D.dirty = true;
    if (!quiet) toast('Could not persist all detection edits: ' + error.message, 'err', 7000);
    return false;
  } finally {
    if (button) { button.disabled = false; button.innerHTML = '<svg class="ic"><use href="#i-save"/></svg>Save edits'; }
  }
}

function markReviewedZipStale() {
  if (!D.imageDetectionZip) return;
  D.imageDetectionZipStale = true;
  const downloadButton = $('btnImageDetectionZip');
  if (downloadButton) {
    downloadButton.hidden = false;
    downloadButton.disabled = true;
    downloadButton.title = 'Review data has changed. Refresh the annotated Images ZIP before downloading.';
  }
  const refreshButton = $('btnRefreshReviewedZip');
  if (refreshButton) refreshButton.hidden = false;
}

async function refreshReviewedImageZip() {
  if (!D.jobId || !D.imageDetectionZip) return true;
  const jobId = D.jobId;
  const refreshButton = $('btnRefreshReviewedZip');
  if (refreshButton) { refreshButton.disabled = true; refreshButton.textContent = 'Refreshing ZIP…'; }
  try {
    // This expensive rebuild is now user-initiated, never triggered by each review click.
    const queued = await post('/api/v1/detect/' + encodeURIComponent(jobId) + '/refresh-image-zip', {});
    const statusUrl = queued.status_url || ('/api/v1/detect/' + encodeURIComponent(jobId) + '/refresh-image-zip/status');
    let task, pollErrors = 0;
    const startedAt = Date.now();
    while (Date.now() - startedAt < 20 * 60 * 1000) {
      try {
        task = await api(statusUrl);
        pollErrors = 0;
      } catch (pollError) {
        pollErrors += 1;
        if (pollErrors >= 5) throw new Error('Could not reconnect to the reviewed ZIP task after 5 attempts: ' + pollError.message);
        await new Promise(resolve => setTimeout(resolve, Math.min(4000, 700 * (2 ** (pollErrors - 1)))));
        continue;
      }
      if (task.status === 'completed' && task.descriptor) {
        D.imageDetectionZip = task.descriptor;
        D.imageDetectionZipStale = false;
        const downloadButton = $('btnImageDetectionZip');
        if (downloadButton) {
          downloadButton.hidden = false; downloadButton.disabled = false;
          downloadButton.title = 'Download the latest review-aware annotated JPEG ZIP.';
          $('imageDetectionZipCount').textContent = task.descriptor.annotated_image_count + ' annotated';
        }
        if (refreshButton) refreshButton.hidden = true;
        toast('Reviewed Images ZIP refreshed.', 'ok');
        return true;
      }
      if (task.status === 'failed' || task.status === 'interrupted') {
        throw new Error(task.error || 'Reviewed ZIP generation failed.');
      }
      await new Promise(resolve => setTimeout(resolve, 700));
    }
    throw new Error('Reviewed ZIP generation did not finish within 20 minutes. The background task may still be active.');
  } catch (error) {
    const downloadButton = $('btnImageDetectionZip');
    if (downloadButton) downloadButton.disabled = true;
    toast('Review data is saved, but the Images ZIP is still stale: ' + error.message, 'warn', 9000);
    return false;
  } finally {
    if (refreshButton) { refreshButton.disabled = false; refreshButton.textContent = 'Refresh Images ZIP'; }
  }
}
async function excludeSelectedDetection() {
  const detection = selDet();
  if (!detection || detection.excluded || detection.manual) return;
  if (!confirm('Exclude this detection from downstream GeoJSON and annotated-image exports? The detection and its review history will be retained, and the action can be undone.')) return;
  try {
    const result = await post('/api/v1/detections/' + encodeURIComponent(detection.id) + '/exclude', {});
    detection.excluded = !!result.excluded; detection.excluded_at = result.excluded_at;
    D.showExcluded = true; $('showExcluded').checked = true;
    snapshotActiveDetectionAsset();
    markReviewedZipStale();
    await refreshDetectionPage(true);
    toast('Detection excluded from downstream exports. Original record retained. Refresh the Images ZIP when ready.', 'ok');
  } catch (error) { toast('Could not exclude detection: ' + error.message, 'err', 7000); }
}
async function undoSelectedDetectionAction() {
  const detection = selDet(); if (!detection) { toast('Select a detection first.', 'warn'); return; }
  try {
    const result = await post('/api/v1/detections/' + encodeURIComponent(detection.id) + '/undo', {});
    const restored = result.restored || {};
    if (restored.review_status !== undefined) detection.review_status = restored.review_status;
    if (restored.notes !== undefined) detection.notes = restored.notes;
    if (restored.excluded !== undefined) { detection.excluded = !!restored.excluded; detection.excluded_at = restored.excluded_at || null; }
    if (restored.class_index !== undefined) {
      const klass = D.classes.find(item => Number(item.index) === Number(restored.class_index)) || {};
      detection.class_index = Number(restored.class_index);
      detection.class_id = restored.class_id;
      detection.class_name = restored.class_name || klass.name || detection.class_name;
      detection.class_display_name = restored.class_display_name || klass.display_name || detection.class_display_name;
    }
    if (Array.isArray(restored.polygon)) detection.polygon = restored.polygon.map(point => [point[0] * D.scaleX, point[1] * D.scaleY]);
    if (Object.prototype.hasOwnProperty.call(result, 'module_id')) detection.module_id = result.module_id;
    if (Object.prototype.hasOwnProperty.call(result, 'module_association')) detection.module_association = result.module_association;
    detection.local_edited = false;
    snapshotActiveDetectionAsset();
    markReviewedZipStale();
    await refreshDetectionPage(true);
    toast('Undid the latest ' + String(result.undone_action || 'review') + ' action. Refresh the Images ZIP when ready.', 'ok');
  } catch (error) { toast('Could not undo the latest action: ' + error.message, 'err', 7000); }
}

async function submitReview(advance) {
  const d = selDet(); if (!d) { toast('Select a detection first.', 'warn'); return; }
  if (d.manual && !d.saved_to_training) {
    toast('Add this drawn box to Reviewed Missed Issues before saving its review decision.', 'warn', 6500);
    return;
  }
  const status = $('status').value, notes = $('reviewNotes').value;
  if (!status) { toast('Choose a status first.', 'warn'); return; }
  try {
    if (D.list.some(item => item.local_edited && !item.manual)) {
      const savedEdits = await saveDetectionEdits({quiet: true});
      if (!savedEdits) throw new Error('Save the pending class / OBB edits before saving the review decision.');
    }
    const reviewedId = d.id;
    const res = await post('/api/v1/detections/' + encodeURIComponent(d.id) + '/review', {status, notes});
    d.review_status = res.status; d.notes = res.notes; D.dirty = hasPendingDetectionEdits();
    snapshotActiveDetectionAsset();
    markReviewedZipStale();
    $('reviewOut').innerHTML = '<span class="pill s-ok">Saved</span> ' + esc(d.id) + ' → ' + esc(res.status);
    // Refresh the same server cursor: a changed review status may remove the row
    // from the active status filter, and the DB facets must stay authoritative.
    await refreshDetectionPage(false);
    updatePipeline();
    if (!advance && D.list.some(item => item.id === reviewedId)) selectDetection(reviewedId);
    else if (advance) {
      const next = visibleDets()[0];
      if (next) selectDetection(next.id);
      else if (D.page && D.page.has_more) await changeDetectionPage(1);
    }
  } catch (e) { toast(e.message, 'err'); }
}


async function saveMissedIssueToTraining() {
  const d = selDet();
  if (!d || !d.manual || !String(d.id).startsWith('man-')) {
    toast('Select a box created with the existing Draw Box tool.', 'warn'); return;
  }
  if (!D.jobId || !D.currentAssetPath) {
    toast('Run inference and select the source image before adding a missed issue.', 'warn'); return;
  }
  if (d.saved_to_training) {
    toast('This manual box has already been added to Reviewed Missed Issues.', 'info'); return;
  }
  const classInfo = D.classes.find(item => Number(item.index) === Number(d.class_index));
  if (!classInfo) { toast('The selected box class is not part of the 41-class taxonomy.', 'err'); return; }
  const polygon = (d.polygon || []).map(point => [
    Number(point[0]) / (D.scaleX || 1), Number(point[1]) / (D.scaleY || 1)
  ]);
  if (polygon.length !== 4 || polygon.some(point => !point.every(Number.isFinite))) {
    toast('The selected manual OBB has invalid source-image coordinates.', 'err'); return;
  }
  const button = $('btnSaveMissedIssue'); button.disabled = true; button.textContent = 'Saving reviewed missed issue…';
  try {
    const result = await post('/api/v1/detect/' + encodeURIComponent(D.jobId) + '/reviewed-missed-issues', {
      asset_path: D.currentAssetPath, annotation_id: d.id,
      class_index: Number(d.class_index), polygon, notes: $('reviewNotes').value || ''
    });
    d.saved_to_training = true; d.review_status = 'confirmed'; d.notes = $('reviewNotes').value || '';
    d.edited = true; d.local_edited = false;
    snapshotActiveDetectionAsset(); D.dirty = hasPendingDetectionEdits(); markReviewedZipStale();
    fillForm(); renderDetectTable(); updatePipeline();
    $('reviewOut').textContent = 'Saved once to Reviewed Missed Issues · ' + (result.sample_count || 1) + ' reviewed sample(s) · training-only · class ' + classInfo.index + ' · ' + (result.dataset_yaml || result.dataset_path || 'dataset registered');
    toast(result.created === false ? 'This missed issue was already saved; no duplicate sample was created.' : 'Missed issue added to the separate training-only dataset.', 'ok', 6500);
  } catch (error) {
    button.disabled = false; button.textContent = 'Add existing drawn box to Reviewed Missed Issues';
    toast('Could not add missed issue: ' + error.message, 'err', 7000);
  }
}

function downloadImageDetectionZip() {
  if (D.imageDetectionZipStale) {
    toast('The review has changed. Click Refresh Images ZIP before downloading.', 'warn');
    return;
  }
  if (!D.jobId || !D.imageDetectionZip || !D.imageDetectionZip.download_url) {
    toast('A downloadable detected-image ZIP is not available for this inference run.', 'warn');
    return;
  }
  // The server validates the job/project/export path and supplies a safe filename.
  const link = document.createElement('a');
  link.href = '/api/v1/detect/' + encodeURIComponent(D.jobId) + '/export-image-zip';
  link.download = D.imageDetectionZip.file_name || 'image_detections.zip';
  link.rel = 'noopener';
  document.body.appendChild(link);
  link.click();
  link.remove();
}

async function fetchAllRunDetectionsForAsset(asset, includeExcluded = true, includeManual = true) {
  if (!D.runId || !asset || !asset.asset_path) throw new Error('The active inference run or asset path is unavailable.');
  const results = [];
  const visited = new Set();
  let cursor = null;
  while (true) {
    const query = {limit: 2000, include_excluded: !!includeExcluded, asset_path: asset.asset_path};
    if (cursor) query.cursor = cursor;
    const page = await api('/api/v1/runs/' + encodeURIComponent(D.runId) + '/detections/page?' + qs(query));
    results.push(...(page.items || []).map(item => {
      const geometry = item.geometry || {};
      return {
        id: item.id, asset_path: item.asset_path || asset.asset_path,
        class_index: Number(item.model_index ?? item.class_index ?? 0), class_id: item.class_id,
        class_name: item.class_name, class_display_name: item.class_display_name,
        confidence: Number(item.confidence || 0), polygon: (geometry.polygon || []).map(point => [Number(point[0]), Number(point[1])]),
        review_status: item.review_status || 'needs_review', excluded: !!item.excluded,
        notes: item.notes || '', detection_source: item.detection_source || null,
        source_image: item.source_image || null, module_id: item.module_id || null,
        module_association: item.module_association || null, edited: !!item.edited, manual: false
      };
    }));
    if (!page.has_more) break;
    if (!page.next_cursor || visited.has(page.next_cursor)) throw new Error('The detection export cursor did not advance; refusing to export an incomplete result.');
    visited.add(page.next_cursor);
    cursor = page.next_cursor;
  }
  // Manual boxes are local until explicitly saved to the Reviewed Missed Issues workflow.
  if (includeManual && D.currentAssetPath === asset.asset_path) {
    for (const item of D.list.filter(value => value.manual)) {
      results.push({...item, asset_path: asset.asset_path,
        polygon: (item.polygon || []).map(point => [Number(point[0]) / (D.scaleX || 1), Number(point[1]) / (D.scaleY || 1)]),
        manual: true, detection_source: 'manual_review'});
    }
  }
  return results;
}

async function exportGeoJSON() {
  if (!D.jobId || !D.runId || !D.assets.length) { toast('Run inference before exporting GeoJSON.', 'warn'); return; }
  const saved = await saveDetectionEdits({quiet: true});
  if (!saved) { toast('Save pending edits and add drawn boxes to Reviewed Missed Issues before exporting.', 'warn', 6500); return; }
  // Raw frames are intentionally omitted because their polygons are image pixels, not lon/lat.
  const georeferenced = D.assets.filter(asset =>
    asset.coordinate_space === 'georeferenced' && asset.crs && Array.isArray(asset.transform) && asset.transform.length >= 6
  );
  if (!georeferenced.length) {
    toast('GeoJSON requires a georeferenced orthomosaic. Raw-image results remain available in CSV/JSON pixel exports.', 'warn');
    return;
  }
  try {
    const assets = [];
    for (const asset of georeferenced) {
      const detections = await fetchAllRunDetectionsForAsset(asset, true, false);
      assets.push({asset_id: asset.asset_id, detections: detections.map(detection => ({
        id: detection.id, class_index: Number(detection.class_index), confidence: Number(detection.confidence),
        polygon: (detection.polygon || []).map(point => [Number(point[0]), Number(point[1])]),
        review_status: detection.review_status || 'needs_review', detection_source: detection.detection_source || null,
        source_image: detection.source_image || null
      }))});
    }
    const geojson = await post('/api/v1/detect/' + encodeURIComponent(D.jobId) + '/export-geojson', {assets});
    if (!geojson || geojson.type !== 'FeatureCollection' || !Array.isArray(geojson.features))
      throw new Error('The server did not return a valid GeoJSON FeatureCollection.');
    if (!geojson.features.length) { toast('The selected georeferenced results contain no detections to export.', 'info'); return; }
    download('detections.geojson', JSON.stringify(geojson, null, 2), 'application/geo+json');
    toast('Exported ' + geojson.features.length + ' georeferenced detection(s) to detections.geojson.', 'ok');
  } catch (error) { toast('GeoJSON export failed: ' + error.message, 'err'); }
}

async function exportReview(fmt) {
  if (!D.runId || !D.assets.length) { toast('Run inference before exporting review data.', 'warn'); return; }
  const saved = await saveDetectionEdits({quiet: true});
  if (!saved) { toast('Save pending edits and add drawn boxes to Reviewed Missed Issues before exporting.', 'warn', 6500); return; }
  try {
    const assetRows = [];
    for (const asset of D.assets.filter(item => !item.detail_only)) {
      const detections = await fetchAllRunDetectionsForAsset(asset, true);
      for (const detection of detections) assetRows.push({
        id: detection.id, asset_path: asset.asset_path, coordinate_space: asset.coordinate_space || 'image_pixels',
        class: detection.class_display_name, class_display_name: detection.class_display_name,
        class_name: detection.class_name, class_id: detection.class_id ?? null, confidence: detection.confidence,
        status: detection.review_status, excluded: !!detection.excluded, notes: detection.notes || '',
        detection_source: detection.detection_source || asset.source_type || 'unknown',
        source_image: detection.source_image || (String(asset.source_type || '').startsWith('raw_image') ? asset.asset_name : null),
        module_id: detection.module_id || null, module_association: detection.module_association || null,
        polygon: detection.polygon || [], manual: !!detection.manual, edited: !!detection.edited,
        module_dimensions: D.moduleDimensions || []
      });
    }
    if (!assetRows.length) { toast('No detections to export.', 'warn'); return; }
    if (fmt === 'json') download('detections_review.json', JSON.stringify(assetRows, null, 1), 'application/json');
    else {
      const q = value => '"' + String(value ?? '').replace(/"/g, '""') + '"';
      const columns = 'id,asset_path,coordinate_space,class,class_display_name,class_name,class_id,confidence,status,excluded,notes,detection_source,source_image,module_id,module_association,polygon,manual,edited,module_dimensions';
      download('detections_review.csv', [columns].concat(assetRows.map(row => [row.id, row.asset_path, row.coordinate_space,
        row.class, row.class_display_name, row.class_name, row.class_id, row.confidence, row.status, row.excluded,
        row.notes, row.detection_source, row.source_image, row.module_id, JSON.stringify(row.module_association || {}),
        JSON.stringify(row.polygon), row.manual, row.edited, JSON.stringify(row.module_dimensions || [])].map(q).join(','))).join('\n'), 'text/csv');
    }
    D.dirty = false;
    toast('Exported ' + assetRows.length + ' detection record(s) across all pages.', 'ok');
  } catch (error) { toast('Review export failed: ' + error.message, 'err', 7000); }
}


const NT = {info: null, open: false, scale: 1, centerX: 0, centerY: 0, cache: new Map(), pointer: null, redrawQueued: false};
const ntCanvas = $('nativeTileCanvas'), ntContext = ntCanvas.getContext('2d');
function ntResize() {
  if (!NT.open) return;
  const bounds = ntCanvas.getBoundingClientRect(), ratio = Math.max(1, Math.min(2, window.devicePixelRatio || 1));
  const width = Math.max(1, Math.round(bounds.width * ratio)), height = Math.max(1, Math.round(bounds.height * ratio));
  if (ntCanvas.width !== width || ntCanvas.height !== height) { ntCanvas.width = width; ntCanvas.height = height; ntDraw(); }
}
function ntQueueDraw() { if (NT.redrawQueued) return; NT.redrawQueued = true; requestAnimationFrame(() => { NT.redrawQueued = false; ntDraw(); }); }
function ntScreenToSource(x, y) { return [NT.centerX + (x - ntCanvas.width / 2) / NT.scale, NT.centerY + (y - ntCanvas.height / 2) / NT.scale]; }
function ntSourceToScreen(point) { return [ntCanvas.width / 2 + (point[0] - NT.centerX) * NT.scale, ntCanvas.height / 2 + (point[1] - NT.centerY) * NT.scale]; }
function ntCurrentZoom() { return Math.max(0, Math.min(Number(NT.info.max_zoom || 0), Math.round(Number(NT.info.max_zoom || 0) + Math.log2(Math.max(NT.scale, 0.0001))))); }
function ntDraw() {
  if (!NT.open || !NT.info) return;
  const width = ntCanvas.width, height = ntCanvas.height, info = NT.info;
  ntContext.clearRect(0, 0, width, height); ntContext.fillStyle = '#080b12'; ntContext.fillRect(0, 0, width, height);
  const z = ntCurrentZoom(), span = 256 * (1 << (Number(info.max_zoom) - z));
  const left = Math.max(0, NT.centerX - width / (2 * NT.scale));
  const top = Math.max(0, NT.centerY - height / (2 * NT.scale));
  const right = Math.min(Number(info.width), NT.centerX + width / (2 * NT.scale));
  const bottom = Math.min(Number(info.height), NT.centerY + height / (2 * NT.scale));
  const x0 = Math.max(0, Math.floor(left / span)), y0 = Math.max(0, Math.floor(top / span));
  const x1 = Math.max(x0, Math.floor(Math.max(0, right - 0.001) / span));
  const y1 = Math.max(y0, Math.floor(Math.max(0, bottom - 0.001) / span));
  let queued = 0;
  for (let y = y0; y <= y1 && queued < 160; y += 1) for (let x = x0; x <= x1 && queued < 160; x += 1) {
    const key = [info.asset_id, z, x, y].join(':');
    const sx = ntCanvas.width / 2 + (x * span - NT.centerX) * NT.scale;
    const sy = ntCanvas.height / 2 + (y * span - NT.centerY) * NT.scale;
    const size = span * NT.scale, cached = NT.cache.get(key);
    if (cached && cached.image && cached.loaded) ntContext.drawImage(cached.image, sx, sy, size, size);
    else if (!cached) {
      const image = new Image(); NT.cache.set(key, {image, loaded: false});
      image.onload = () => { const item = NT.cache.get(key); if (item) item.loaded = true; ntQueueDraw(); };
      image.onerror = () => { NT.cache.set(key, {image: null, loaded: false, failed: true}); };
      image.src = '/api/v1/runs/' + encodeURIComponent(D.runId) + '/tiles/' + encodeURIComponent(info.asset_id) + '/' + z + '/' + x + '/' + y + '.png';
      queued += 1;
    }
  }
  // Draw all OBBs from the currently loaded database page in native source pixels.
  for (const detection of D.list) {
    const sourcePolygon = (detection.polygon || []).map(point => [point[0] / (D.scaleX || 1), point[1] / (D.scaleY || 1)]);
    if (sourcePolygon.length < 3) continue;
    const points = sourcePolygon.map(ntSourceToScreen);
    const selected = detection.id === D.sel;
    ntContext.beginPath(); points.forEach((point, index) => index ? ntContext.lineTo(point[0], point[1]) : ntContext.moveTo(point[0], point[1])); ntContext.closePath();
    ntContext.strokeStyle = selected ? '#ffffff' : (detection.review_status === 'confirmed' ? '#00d9a3' : detCol(detection));
    ntContext.lineWidth = selected ? 3 : 2; ntContext.setLineDash(detection.excluded ? [6, 4] : []); ntContext.stroke();
    if (selected) { ntContext.fillStyle = '#ffffff22'; ntContext.fill(); }
  }
  ntContext.setLineDash([]);
  $('nativeTileStatus').textContent = info.width + '×' + info.height + ' native pixels · zoom ' + z + '/' + info.max_zoom + ' · overlays ' + D.list.length + ' (current review page)';
  $('btnNativeOverlayNext').disabled = !(D.page && D.page.has_more) || D.pageBusy;
}
async function openNativeTileViewer() {
  if (!D.runId || !D.currentAssetPath || !D.sourceWidth || !D.sourceHeight) { toast('Select an orthomosaic result first.', 'warn'); return; }
  const saved = await saveDetectionEdits({quiet: true});
  if (!saved) { toast('Save pending edits and add drawn boxes to Reviewed Missed Issues before opening the native viewer.', 'warn', 6500); return; }
  try {
    const info = await api('/api/v1/runs/' + encodeURIComponent(D.runId) + '/tiles/info?' + qs({asset_path: D.currentAssetPath}));
    NT.info = info; NT.cache.clear(); NT.scale = 1; NT.centerX = Number(info.width) / 2; NT.centerY = Number(info.height) / 2; NT.open = true;
    $('nativeTileDialog').showModal();
    requestAnimationFrame(() => {
      ntResize();
      const fit = Math.min(ntCanvas.width / Math.max(1, info.width), ntCanvas.height / Math.max(1, info.height));
      NT.scale = Math.max(0.01, fit); NT.centerX = Number(info.width) / 2; NT.centerY = Number(info.height) / 2; ntDraw();
    });
  } catch (error) { NT.open = false; toast('Native-resolution viewer unavailable: ' + error.message, 'err', 7000); }
}
function closeNativeTileViewer() { NT.open = false; $('nativeTileDialog').close(); }
async function loadNextNativeOverlayPage() { await changeDetectionPage(1); ntQueueDraw(); }
ntCanvas.addEventListener('wheel', event => {
  if (!NT.open || !NT.info) return;
  event.preventDefault(); const rect = ntCanvas.getBoundingClientRect();
  const px = (event.clientX - rect.left) * ntCanvas.width / rect.width, py = (event.clientY - rect.top) * ntCanvas.height / rect.height;
  const anchor = ntScreenToSource(px, py), factor = event.deltaY < 0 ? 1.25 : 0.8;
  NT.scale = Math.max(0.005, Math.min(16, NT.scale * factor));
  NT.centerX = anchor[0] - (px - ntCanvas.width / 2) / NT.scale;
  NT.centerY = anchor[1] - (py - ntCanvas.height / 2) / NT.scale; ntQueueDraw();
}, {passive: false});
ntCanvas.addEventListener('pointerdown', event => {
  if (!NT.open || !NT.info) return;
  const rect = ntCanvas.getBoundingClientRect(), px = (event.clientX - rect.left) * ntCanvas.width / rect.width, py = (event.clientY - rect.top) * ntCanvas.height / rect.height;
  const source = ntScreenToSource(px, py);
  const target = [...D.list].reverse().find(item => !item.manual && inPoly(source, (item.polygon || []).map(point => [point[0] / (D.scaleX || 1), point[1] / (D.scaleY || 1)])));
  if (target) {
    selectDetection(target.id, true);
    NT.pointer = {type: 'detection', id: target.id, start: source, original: target.polygon.map(point => [...point]), moved: false};
  } else NT.pointer = {type: 'pan', x: px, y: py};
  ntCanvas.setPointerCapture(event.pointerId); ntCanvas.classList.add('dragging');
});
ntCanvas.addEventListener('pointermove', event => {
  if (!NT.open || !NT.pointer) return;
  const rect = ntCanvas.getBoundingClientRect(), px = (event.clientX - rect.left) * ntCanvas.width / rect.width, py = (event.clientY - rect.top) * ntCanvas.height / rect.height;
  if (NT.pointer.type === 'pan') {
    NT.centerX -= (px - NT.pointer.x) / NT.scale; NT.centerY -= (py - NT.pointer.y) / NT.scale;
    NT.pointer.x = px; NT.pointer.y = py;
  } else {
    const detection = D.list.find(item => item.id === NT.pointer.id);
    if (detection) {
      const source = ntScreenToSource(px, py), dx = (source[0] - NT.pointer.start[0]) * (D.scaleX || 1), dy = (source[1] - NT.pointer.start[1]) * (D.scaleY || 1);
      if (Math.abs(dx) + Math.abs(dy) > 1) NT.pointer.moved = true;
      detection.polygon = NT.pointer.original.map(point => [point[0] + dx, point[1] + dy]);
    }
  }
  ntQueueDraw();
});
async function ntEndPointer() {
  const pointer = NT.pointer; NT.pointer = null; ntCanvas.classList.remove('dragging');
  if (!pointer || pointer.type !== 'detection' || !pointer.moved) { ntQueueDraw(); return; }
  const detection = D.list.find(item => item.id === pointer.id); if (!detection) return;
  try {
    const polygon = detection.polygon.map(point => [point[0] / (D.scaleX || 1), point[1] / (D.scaleY || 1)]);
    const result = await post('/api/v1/detect/' + encodeURIComponent(D.jobId) + '/detections/' + encodeURIComponent(detection.id) + '/edit', {
      asset_path: D.currentAssetPath, class_index: Number(detection.class_index), polygon
    });
    detection.polygon = result.polygon.map(point => [point[0] * D.scaleX, point[1] * D.scaleY]);
    detection.edited = true; detection.local_edited = false; D.dirty = hasPendingDetectionEdits();
    snapshotActiveDetectionAsset(); markReviewedZipStale(); renderDetectTable(); drawDetect(); ntQueueDraw();
    toast('Detection OBB moved and saved in source-pixel coordinates.', 'ok');
  } catch (error) {
    detection.polygon = pointer.original; ntQueueDraw(); toast('Could not save moved OBB: ' + error.message, 'err', 7000);
  }
}
ntCanvas.addEventListener('pointerup', ntEndPointer);
ntCanvas.addEventListener('pointercancel', ntEndPointer);
$('nativeTileDialog').addEventListener('close', () => { NT.open = false; NT.pointer = null; });
window.addEventListener('resize', ntResize);

function drawDetect() {
  if (!D.img) { dX.clearRect(0, 0, dC.width, dC.height); return; } const s = ovScale(VD); dX.clearRect(0, 0, dC.width, dC.height); dX.drawImage(D.img, 0, 0); dX.font = '600 ' + (12 * s) + 'px sans-serif';
  const poly = d => { dX.beginPath(); d.polygon.forEach((p, k) => k ? dX.lineTo(p[0], p[1]) : dX.moveTo(p[0], p[1])); dX.closePath(); };
  const vis = visibleDets(), ids = new Set(vis.map(d => d.id)), many = vis.length > 200;
  D.list.forEach(d => {
    if (!ids.has(d.id) || d.id === D.sel) return; const rej = d.review_status === 'rejected'; if (rej && !D.rej) return;
    dX.strokeStyle = rej ? '#64748b' : (d.review_status === 'confirmed' ? '#00d9a3' : detCol(d)); dX.lineWidth = 2 * s; dX.setLineDash(rej ? [5 * s, 4 * s] : []); poly(d); dX.stroke();
    if (D.names && !many && !rej) { dX.fillStyle = dX.strokeStyle; dX.fillText(d.class_display_name, d.polygon[0][0], Math.max(12 * s, d.polygon[0][1] - 4 * s)); }
  });
  dX.setLineDash([]); const d = selDet();
  if (d) { poly(d); dX.fillStyle = '#ffffff22'; dX.fill(); dX.strokeStyle = '#000'; dX.lineWidth = 6 * s; dX.stroke(); dX.strokeStyle = '#fff'; dX.lineWidth = 3 * s; dX.stroke(); dX.fillStyle = '#fff'; dX.strokeStyle = '#000c'; dX.lineWidth = 3 * s; const t = (d.class_display_name) + ' ' + (d.confidence * 100).toFixed(0) + '%'; dX.strokeText(t, d.polygon[0][0], Math.max(12 * s, d.polygon[0][1] - 5 * s)); dX.fillText(t, d.polygon[0][0], Math.max(12 * s, d.polygon[0][1] - 5 * s)); ED.drawHandles(dX, d.polygon, s); }
  ED.drawPreview(dX, s, '#38bdf8');
}
function inPoly(p, poly) { let c = false; for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) { const a = poly[i], b = poly[j]; if ((a[1] > p[1]) !== (b[1] > p[1]) && p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]) c = !c; } return c; }
const polyArea = q => Math.abs(q.reduce((s, p, i) => s + p[0] * q[(i + 1) % q.length][1] - q[(i + 1) % q.length][0] * p[1], 0)) / 2;
const toDet = e => { const r = dC.getBoundingClientRect(); return [(e.clientX - r.left) * dC.width / r.width, (e.clientY - r.top) * dC.height / r.height]; };
dC.addEventListener('mousemove', e => { if (!D.img) return; const p = toDet(e); sb(undefined, 'x ' + Math.round(p[0]) + '  y ' + Math.round(p[1])); });
dC.addEventListener('mouseleave', () => sb(undefined, ''));


/* ================= SETTINGS (schema-driven) ================= */
let SET = {}, SCH = null;
let CURRENT_APP_FOLDER = "";
async function saveSetting(sec, key, val) {
  const res = await api('/api/v1/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({values: {[sec]: {[key]: val}}})});
  SET = res; return res;
}
function fieldRow(sec, f) {
  const id = 'f_' + sec + '_' + f.key, v = (SET[sec] || {})[f.key], d = 'data-sec="' + sec + '" data-key="' + f.key + '"';
  let ctl;
  if (f.type === 'bool') ctl = '<input type="checkbox" id="' + id + '" ' + d + (v ? ' checked' : '') + '>';
  else if (f.type === 'select') ctl = '<select id="' + id + '" ' + d + '>' + f.options.map(o => '<option' + (String(o) === String(v) ? ' selected' : '') + '>' + esc(o) + '</option>').join('') + '</select>';
  else if (f.type === 'color') ctl = '<input type="color" id="' + id + '" ' + d + ' value="' + esc(v) + '">';
  else if (f.type === 'path') ctl = '<div class="in-row"><input id="' + id + '" ' + d + ' value="' + esc(v) + '" placeholder="Not set"><button class="btn icon" data-browse="' + id + '" data-kind="' + f.pathkind + '" title="Browse…" aria-label="Browse"><svg class="ic"><use href="#i-folder"/></svg></button></div>';
  else ctl = '<input id="' + id + '" ' + d + ' type="' + (f.type === 'str' ? 'text' : 'number') + '" value="' + esc(v) + '"' + (f.min !== undefined ? ' min="' + f.min + '"' : '') + (f.max !== undefined ? ' max="' + f.max + '"' : '') + (f.type === 'float' ? ' step="any"' : f.type === 'int' ? ' step="1"' : '') + '>';
  const tag = f.wired === false ? ' <span class="tag nw" title="Saved, but the engine does not use this value yet">not yet applied</span>' : f.legacy ? ' <span class="tag nw" title="Only sent to Ultralytics when changed from the default">legacy</span>' : '';
  return '<div class="prm"><label for="' + id + '">' + esc(f.label) + tag + '</label>' + ctl + '<div class="h">' + esc(f.hint) + '</div></div>';
}
function renderGroups(sec, openN) {
  return sec.groups.map((g, i) => '<details class="pn"' + (i < openN ? ' open' : '') + '><summary>' + esc(g.title) + '</summary><div class="pn-b">' + g.fields.map(f => fieldRow(sec.id, f)).join('') + '</div></details>').join('');
}
function renderSettingsUI() {
  const tr = SCH.sections.find(x => x.id === 'TRAINING');
  const openIds = new Set([...document.querySelectorAll('#trainParams details[open] summary')].map(x => x.textContent));
  $('trainParams').innerHTML = renderGroups(tr, 0);
  $('trainParams').querySelectorAll('details').forEach(d => { if (openIds.size ? openIds.has(d.querySelector('summary').textContent) : ['Base model & run', 'Basic training parameters'].includes(d.querySelector('summary').textContent)) d.open = true; });
  $('settingsRoot').innerHTML = SCH.sections.filter(x => x.page === 'settings').map(sec => {
    const folderPanel = sec.id === 'PATHS' ? '<div class="pn" style="margin:12px 0"><div class="pn-b"><strong>Application data &amp; environment folder</strong><div class="h">Paste the permanent Files folder path here. This folder stores settings, datasets cache, models, runs, logs and the private Python environment. The saved path is used automatically on the next launch; there is no startup folder picker.</div><div class="in-row"><input id="appDataFolderValue" value="' + esc(CURRENT_APP_FOLDER) + '" placeholder="D:/SolarPV_Thermography_AI/Files"><button class="btn" type="button" onclick="changeApplicationFolder()">Save path</button></div><div class="h">A path change applies after restart. Existing data is not moved automatically; keep the old folder until you have copied anything you need.</div></div></div>' : '';
    const providerPanel = sec.id === 'DETECTION' ? '<div class="pn" style="margin:12px 0"><div class="pn-b"><strong>ONNX Runtime provider availability</strong><div class="h">This checks which execution providers are installed in the active Python environment. It does not claim the selected accelerator has passed numerical parity or site-accuracy testing.</div><div class="in-row"><button class="btn sm" type="button" onclick="refreshONNXProviderStatus()">Check installed providers</button></div><div id="onnxProviderStatus" class="h" aria-live="polite">Provider status has not been checked.</div><div class="h">For DirectML on supported Windows devices, close the application and run Install_ONNX_DirectML_Components.bat, then restart.</div></div></div>' : '';
    return '<div class="cardx"><h2 style="color:' + sec.accent + '">' + esc(sec.title) + '<span class="sp"><button class="btn ghost sm" onclick="resetSection(\'' + sec.id + '\')">Reset section</button></span></h2>' + folderPanel + providerPanel + renderGroups(sec, 9) + '</div>';
  }).join('');
  if (secExists('PATHS')) loadApplicationFolderPath();
}
async function refreshONNXProviderStatus() {
  const target = $('onnxProviderStatus');
  if (target) target.textContent = 'Checking installed ONNX Runtime providers…';
  try {
    const result = await api('/api/v1/system/onnx-providers');
    const names = (result.available_providers || []).join(', ') || 'none detected';
    const active = result.configured_provider || 'unknown';
    const readiness = result.configured_provider_available ? 'configured provider is installed' : 'configured provider is unavailable; CPU fallback will be used';
    const auto = (result.auto_provider_order || []).join(' → ') || 'not available';
    if (target) target.textContent = 'Runtime: ' + (result.runtime_version || (result.runtime_installed ? 'installed' : 'not installed')) + ' | Installed: ' + names + ' | Setting: ' + active + ' (' + readiness + ') | Auto order: ' + auto + '. ' + (result.note || '');
  } catch (error) { if (target) target.textContent = 'Provider check failed: ' + error.message; }
}
function secExists(id) { return !!(SCH && SCH.sections.some(section => section.id === id)); }
async function loadApplicationFolderPath() {
  try { const result = await api('/api/v1/system/folder-path'); CURRENT_APP_FOLDER = result.path || ''; const input = $('appDataFolderValue'); if (input) input.value = CURRENT_APP_FOLDER; }
  catch (error) { console.warn('Could not read application folder path:', error.message); }
}
async function changeApplicationFolder() {
  const input = $('appDataFolderValue');
  const path = input ? input.value.trim() : '';
  if (!path) { toast('Enter the full application folder path first.', 'warn'); if (input) input.focus(); return; }
  try {
    const result = await post('/api/v1/system/folder-path', {path});
    CURRENT_APP_FOLDER = result.path || path;
    if (input) input.value = CURRENT_APP_FOLDER;
    toast('Folder path saved. Restart the application to use it.', 'ok', 8000);
  } catch (error) { toast(error.message, 'err'); }
}
document.addEventListener('change', async e => {
  const t = e.target; if (!t.dataset || !t.dataset.sec) return;
  const sec = t.dataset.sec, key = t.dataset.key, val = t.type === 'checkbox' ? t.checked : t.value;
  try { await saveSetting(sec, key, val); applyDerived(sec); sb('Saved: ' + key, ''); setTimeout(() => sb('', ''), 1800); }
  catch (err) { toast(err.message, 'err'); const old = (SET[sec] || {})[key]; if (t.type === 'checkbox') t.checked = !!old; else t.value = old; }
});
document.addEventListener('click', async e => {
  const b = e.target.closest && e.target.closest('[data-browse]'); if (!b) return;
  const inp = $(b.dataset.browse); try { const r = await post('/api/v1/browse', {kind: b.dataset.kind, title: 'Select path', initial_dir: inp.value}); if (r.path) { inp.value = r.path; inp.dispatchEvent(new Event('change', {bubbles: true})); } }
  catch (err) { toast('File dialog unavailable: ' + err.message + ' — type the path instead.', 'warn'); }
});
async function loadPreset(name) {
  try { SET = await post('/api/v1/settings/preset/' + name, {}); renderSettingsUI(); toast(name.replace('_', ' ').toUpperCase() + ' preset applied', 'ok'); } catch (e) { toast(e.message, 'err'); }
}
async function resetSection(id) {
  if (!confirm('Reset this section to its defaults?')) return;
  try { SET = await post('/api/v1/settings/reset', {sections: [id]}); renderSettingsUI(); applyDerived(); toast('Section reset', 'ok'); } catch (e) { toast(e.message, 'err'); }
}
function applyColors() {
  const r = document.documentElement.style, U = SET.UI; if (!U) return;
  r.setProperty('--accent', U.AccentColor); r.setProperty('--accent-h', 'color-mix(in srgb, ' + U.AccentColor + ' 78%, white)');
  if (document.documentElement.dataset.theme === 'dark') r.setProperty('--bg', U.BGColor); else r.removeProperty('--bg');
}
function applyDerived(sec) {
  if (!SET.UI) return;
  if (!sec || sec === 'UI') { setTheme(SET.UI.Theme); applyColors(); }
  if (!sec || sec === 'DETECTION') { const cv = $('confThresh'); cv.value = SET.DETECTION.Conf; $('confVal').textContent = Number(cv.value).toFixed(2); }
  if (!sec || sec === 'GENERAL') {
    $('tileProfileA').value = SET.GENERAL.TileProfile; $('mdTileProfile').value = SET.GENERAL.TileProfile;
    $('overlapPct').value = SET.GENERAL.TileOverlapPct; if (typeof onProfile === 'function') onProfile();
    $('tileProfile').value = {'1024x1024': '1024x1024', '640x512': '512x640', '1280x1024': '1024x1280'}[SET.GENERAL.TileProfile];
  }
}
function downloadApplicationBackup() {
  // A normal browser navigation honours Content-Disposition and streams the ZIP download.
  window.location.assign('/api/v1/backup');
}
function downloadSupportBundle() {
  // The API streams a bounded, privacy-filtered ZIP using Content-Disposition.
  window.location.assign('/api/v1/support/bundle');
}
async function restoreApplicationBackup(file) {
  // Restore only after an explicit destructive-action confirmation.
  if (!file) return;
  if (!confirm('Restore this application backup? Current database/settings will be replaced. A safety backup will be created first.')) {
    $('restoreBackupFile').value = '';
    return;
  }
  try {
    const response = await fetch('/api/v1/backup/restore', {
      method: 'POST',
      headers: {'Content-Type': 'application/zip'},
      body: file,
      cache: 'no-store'
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.detail || ('Restore failed with HTTP ' + response.status));
    toast('Backup restored. Safety copy: ' + result.safety_backup, 'ok', 10000);
    window.setTimeout(() => window.location.reload(), 1200);
  } catch (error) {
    toast('Backup restore failed: ' + error.message, 'err', 10000);
  } finally {
    $('restoreBackupFile').value = '';
  }
}
async function loadSettings() {
  try { [SCH, SET] = await Promise.all([api('/api/v1/settings/schema'), api('/api/v1/settings')]); renderSettingsUI(); applyDerived(); }
  catch (e) { $('settingsRoot').innerHTML = '<div class="banner warn">Settings could not be loaded: ' + esc(e.message) + '</div>'; }
}

/* ================= LABEL INSPECTOR ================= */
const I = {root: '', items: [], names: {}, displayNames: {}, colors: {}, idx: -1, rel: '', boxes: [], sel: -1, tool: 'select', dirty: false, img: null, boxesOn: true, namesOn: true, drag: null, orig: '', errors: [], filter: ''};
const iC = $('inspCanvas'), iX = iC.getContext('2d');
const VI = new View($('inspWrap'), iC, v => { $('zoomI').textContent = Math.round(v.s * 100) + '%'; drawInsp(); });
const iCol = c => I.colors[c] || CLASS_COLORS[c % CLASS_COLORS.length] || '#f97316';
const iName = c => I.displayNames[String(c)] || ('Invalid class index (' + c + ')');
function parseLbl(text) {
  const boxes = [], errors = [];
  text.split(/\r?\n/).forEach((raw, n) => {
    const line = raw.trim(); if (!line || line[0] === '#') return; const t = line.split(/\s+/), L = 'Line ' + (n + 1) + ': ';
    if (t.length !== 9) { errors.push(L + 'expected 9 values (class + 4 corner points), found ' + t.length); return; }
    const cls = Number(t[0]), v = t.slice(1).map(Number);
    if (!Number.isInteger(cls) || cls < 0) { errors.push(L + 'class must be a whole number ≥ 0'); return; }
    if (Object.keys(I.names).length && !(cls in I.names)) { errors.push(L + 'class ' + cls + ' is not in data.yaml'); return; }
    if (v.some(x => !isFinite(x) || x < 0 || x > 1)) { errors.push(L + 'coordinates must be between 0 and 1'); return; }
    const p = [[v[0], v[1]], [v[2], v[3]], [v[4], v[5]], [v[6], v[7]]];
    if (!polyArea(p)) { errors.push(L + 'degenerate box (zero area)'); return; }
    boxes.push({cls, pts: p});
  });
  return {boxes, errors};
}
const lblText = () => I.boxes.map(b => b.cls + ' ' + b.pts.map(p => p[0].toFixed(6) + ' ' + p[1].toFixed(6)).join(' ')).join('\n') + (I.boxes.length ? '\n' : '');
function syncText() { $('inspText').value = lblText(); I.errors = []; $('inspErr').textContent = ''; markDirty(); }
function markDirty() { I.dirty = $('inspText').value !== I.orig; $('btnInspSave').classList.toggle('warn', I.dirty); inspChips(); }
function inspChips() {
  const it = I.items[I.idx]; $('inspPos').textContent = (I.idx + 1) + ' / ' + I.items.length;
  $('inspChips').innerHTML = it ? '<span class="chip"><b>' + esc(I.rel) + '</b></span><span class="chip">' + I.boxes.length + ' box(es)</span>' + (I.dirty ? '<span class="chip warn">unsaved</span>' : '<span class="chip good">saved</span>') + (I.errors.length ? '<span class="chip bad">' + I.errors.length + ' error(s)</span>' : '') + '<span class="chip">' + iC.width + '×' + iC.height + ' px</span>' : '';
}
function toggleI(k) { const key = k === 'boxes' ? 'boxesOn' : 'namesOn'; I[key] = !I[key]; $(k === 'boxes' ? 'tgBoxI' : 'tgNamesI').setAttribute('aria-pressed', I[key]); drawInsp(); }
function inspTool(t) { I.tool = t; $('toolSel').setAttribute('aria-pressed', t === 'select'); $('toolDraw').setAttribute('aria-pressed', t === 'draw'); $('inspWrap').classList.toggle('draw', t === 'draw'); $('inspWrap').classList.toggle('sel', t === 'select'); }
function drawInsp() {
  iX.clearRect(0, 0, iC.width, iC.height); if (!I.img) return; iX.drawImage(I.img, 0, 0);
  const W = iC.width, H = iC.height, lw = Math.max(1.5, 2 * ovScale(VI)); iX.lineJoin = 'round';
  if (I.boxesOn) I.boxes.forEach((b, i) => {
    const px = b.pts.map(p => [p[0] * W, p[1] * H]), on = i === I.sel; iX.beginPath(); px.forEach((p, k) => k ? iX.lineTo(p[0], p[1]) : iX.moveTo(p[0], p[1])); iX.closePath();
    iX.fillStyle = iCol(b.cls) + (on ? '40' : '1c'); iX.fill(); iX.strokeStyle = iCol(b.cls); iX.lineWidth = on ? lw * 1.8 : lw; iX.stroke();
    if (on) px.forEach(p => { iX.beginPath(); iX.arc(p[0], p[1], lw * 2.2, 0, 6.3); iX.fillStyle = '#fff'; iX.fill(); });
    if (I.namesOn) { const fs = Math.max(10, 13 * ovScale(VI)); iX.font = '600 ' + fs + 'px Segoe UI,sans-serif'; const tx = Math.min(...px.map(p => p[0])), ty = Math.min(...px.map(p => p[1])); const lab = iName(b.cls), tw = iX.measureText(lab).width;
      iX.fillStyle = '#000c'; iX.fillRect(tx, ty - fs - 4, tw + 8, fs + 4); iX.fillStyle = iCol(b.cls); iX.fillText(lab, tx + 4, ty - 4); }
  });
  EI.drawPreview(iX, ovScale(VI), iCol(Number($('inspClass').value) || 0));
}
function toImgI(e) { const r = iC.getBoundingClientRect(); return [(e.clientX - r.left) * iC.width / r.width, (e.clientY - r.top) * iC.height / r.height]; }
const EI = new BoxEditor({
  canvas: iC, view: VI, ready: () => !!I.img,
  items: () => I.boxesOn ? I.boxes : [],
  pts: b => b.pts.map(p => [p[0] * iC.width, p[1] * iC.height]),
  setPts: (b, q) => { b.pts = q.map(p => [clampV(p[0] / iC.width, 0, 1), clampV(p[1] / iC.height, 0, 1)]); },
  getSel: () => I.boxes[I.sel] || null,
  setSel: b => { I.sel = b ? I.boxes.indexOf(b) : -1; if (b) $('inspClass').value = String(b.cls); },
  selChanged: () => drawInsp(),
  limits: () => ({x0: 0, y0: 0, x1: iC.width, y1: iC.height}),
  drawLimits: () => ({x0: 0, y0: 0, x1: iC.width, y1: iC.height}),
  drawOnEmpty: () => I.tool === 'draw', forceDraw: () => I.tool === 'draw',
  dataOf: b => ({cls: b.cls}),
  build: (d, q) => { const b = {cls: d ? d.cls : (Number($('inspClass').value) || 0), pts: []}; EI.a.setPts(b, q); I.boxes.push(b); return b; },
  remove: b => { I.boxes.splice(I.boxes.indexOf(b), 1); },
  snapshot: () => JSON.stringify({b: I.boxes, s: I.sel}),
  restore: s => { const o = JSON.parse(s); I.boxes = o.b; I.sel = o.s; },
  redraw: () => drawInsp(),
  commit: () => { syncText(); drawInsp(); },
});
iC.addEventListener('mousemove', e => { if (!I.img) return; const [x, y] = toImgI(e); sb(undefined, 'x ' + Math.round(x) + '  y ' + Math.round(y)); });
function inspSetClass() { $('inspClass').blur(); if (I.sel >= 0 && I.boxes[I.sel]) { EI.push(); I.boxes[I.sel].cls = Number($('inspClass').value) || 0; syncText(); drawInsp(); } }
function inspDelete() { EI.remove(); }
async function inspSaveNext() { if (I.idx < 0) return; const idx = I.idx; if (I.dirty) await inspSave(); if (!I.dirty && I.idx === idx) inspStep(1); }
function inspTextChanged() { const r = parseLbl($('inspText').value); I.boxes = r.boxes; I.errors = r.errors; I.sel = -1; EI.reset(); $('inspErr').textContent = r.errors.join('\n'); markDirty(); drawInsp(); }
async function openInspector() {
  const root = $('inspRoot').value.trim(); if (!root) { toast('Enter or browse to a dataset root folder.', 'warn'); $('inspRoot').focus(); return; }
  if (I.dirty && !confirm('Discard unsaved label edits?')) return;
  try {
    const res = await api('/api/v1/labels/open', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({root})});
    store('p.inspRoot', root); I.root = res.root; I.items = res.items; I.names = res.names; I.displayNames = res.display_names || {}; I.colors = res.colors || {}; I.idx = -1; I.dirty = false;
    const ids = Object.keys(res.display_names || {}).map(Number).sort((a, b) => a - b);
    if (ids.length !== 41 || ids.some(i => !I.displayNames[String(i)])) throw new Error('Label Inspector did not receive the complete canonical 41-class taxonomy.');
    $('inspClass').innerHTML = ids.map(i => '<option value="' + i + '">' + esc(I.displayNames[String(i)]) + '</option>').join('');
    $('inspFilter').value = ''; I.filter = ''; renderInspList();
    const cleanup = res.boundary_cleanup || {};
    const cleanupMessage = (cleanup.rows_removed || cleanup.images_removed)
      ? ` · auto-removed ${cleanup.rows_removed || 0} out-of-image label(s), removed ${cleanup.images_removed || 0} image(s); originals backed up in _label_backups`
      : '';
    if (!I.items.length) {
      I.idx = -1; I.rel = ''; I.img = null; I.boxes = []; I.errors = []; I.dirty = false;
      $('inspEmpty').hidden = false; $('inspEmpty').querySelector('p').textContent = 'No images remain after invalid out-of-image annotations were removed.';
      $('inspPos').textContent = '0 / 0'; $('inspOut').textContent = cleanupMessage || 'No images found in this dataset.';
      toast('Dataset opened. No images remain.' + cleanupMessage, 'warn', 8000); return;
    }
    toast(res.count + ' image(s) found' + cleanupMessage, 'ok', 8000); await inspGoto(0, true);
  } catch (e) { toast(e.message, 'err'); }
}
function inspFilter() { I.filter = $('inspFilter').value; renderInspList(); }
const inspVisible = () => I.items.filter(x => !I.filter || (I.filter === 'labelled' ? x.boxes > 0 : I.filter === 'empty' ? x.boxes === 0 : x.invalid));
function renderInspList() {
  const v = inspVisible(), lim = v.slice(0, 1500); $('inspCount').textContent = v.length + ' of ' + I.items.length;
  $('inspTable').innerHTML = lim.length ? lim.map(x => '<tr data-i="' + x.i + '" class="' + (x.i === I.idx ? 'selected' : '') + '"><td class="n">' + (x.i + 1) + '</td><td>' + esc(x.image.split('/').slice(-1)[0]) + '</td><td class="n">' + (x.invalid ? '⚠ ' : '') + x.boxes + '</td></tr>').join('') + (v.length > lim.length ? '<tr><td colspan="3" class="empty">Showing first 1500 — use the filter.</td></tr>' : '') : '<tr><td colspan="3" class="empty">No files match.</td></tr>';
}
$('inspTable').addEventListener('click', e => { const tr = e.target.closest('tr[data-i]'); if (tr) inspGoto(Number(tr.dataset.i)); });
function inspStep(d) { if (!I.items.length) return; const v = inspVisible(); if (!v.length) return; const pos = v.findIndex(x => x.i === I.idx); inspGoto(v[Math.min(v.length - 1, Math.max(0, (pos < 0 ? 0 : pos + d)))].i); }
async function inspGoto(i, force) {
  if (i < 0 || i >= I.items.length) return; if (!force && I.dirty && !confirm('Discard unsaved edits to this label file?')) return;
  const it = I.items[i]; I.idx = i; I.rel = it.image; $('inspEmpty').hidden = true;
  try {
    const [lab] = await Promise.all([api('/api/v1/labels/label?' + qs({root: I.root, rel: it.image})), new Promise((ok, no) => { const img = new Image(); img.onload = () => { I.img = img; iC.width = img.width; iC.height = img.height; VI.mode = 'fit'; VI.fit(); ok(); }; img.onerror = () => no(new Error('Image could not be loaded')); img.src = '/api/v1/labels/image?' + qs({root: I.root, rel: it.image}) + '&t=' + Date.now(); })]);
    I.orig = lab.text; $('inspText').value = lab.text; I.boxes = lab.boxes.map(b => ({cls: b.cls, pts: b.points})); I.errors = lab.errors; I.sel = -1; I.dirty = false; EI.reset();
    $('inspErr').textContent = lab.errors.join('\n'); $('inspLblName').textContent = lab.label_path + (lab.exists ? '' : ' (new)'); $('btnInspSave').classList.remove('warn');
    renderInspList(); const row = document.querySelector('#inspTable tr.selected'); if (row) row.scrollIntoView({block: 'nearest'}); inspChips(); drawInsp(); sb(undefined, '');
  } catch (e) { toast(e.message, 'err'); }
}
function inspRevert() { if (I.idx < 0) return; I.dirty = false; inspGoto(I.idx, true); }
async function inspSave() {
  if (I.idx < 0) { toast('Open a dataset first.', 'warn'); return; }
  if (!I.dirty) { toast('No label changes to save.', 'info'); return; }
  const r = parseLbl($('inspText').value); if (r.errors.length) { I.errors = r.errors; $('inspErr').textContent = r.errors.join('\n'); toast('Fix the label errors before saving.', 'err'); return; }
  if (!r.boxes.length && !confirm('No annotations remain for this image. Delete the image and its label file from this dataset? It will no longer be used for training.')) return;
  try {
    const res = await withBusy($('btnInspSave'), r.boxes.length ? 'Saving…' : 'Deleting…', () => api('/api/v1/labels/label', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({root: I.root, image: I.rel, text: $('inspText').value})}));
    I.boxes = r.boxes; I.orig = lblText(); $('inspText').value = I.orig; I.dirty = false;
    if (res.deleted) {
      const removedAt = I.idx; I.items.splice(removedAt, 1); I.items.forEach((item, index) => { item.i = index; });
      I.idx = -1; I.rel = ''; I.img = null; I.boxes = []; I.sel = -1; I.errors = []; I.orig = ''; $('inspText').value = ''; $('inspLblName').textContent = '';
      iX.clearRect(0, 0, iC.width, iC.height); renderInspList(); inspChips();
      $('inspOut').textContent = 'Deleted image and label from dataset';
      if (I.items.length) await inspGoto(Math.min(removedAt, I.items.length - 1), true);
      else { $('inspEmpty').hidden = false; $('inspEmpty').querySelector('p').textContent = 'No images remain in this dataset.'; $('inspPos').textContent = '0 / 0'; }
      toast('Image and label deleted from the dataset.' + (res.backup ? ' Original label backed up to ' + res.backup : ''), 'ok', 6000);
    } else {
      const it = I.items[I.idx]; it.boxes = res.boxes; it.has_label = true; it.invalid = false; renderInspList(); inspChips(); drawInsp();
      $('inspOut').textContent = 'Saved ' + res.boxes + ' box(es)'; toast('Saved' + (res.backup ? ' · original backed up to ' + res.backup : ''), 'ok', 5000);
    }
    $('btnInspSave').classList.remove('warn');
  } catch (e) { toast(e.message, 'err'); }
}

/* ---------- keyboard ---------- */
document.addEventListener('keydown', e => {
  if ((e.key === '?' && !typing(e)) || e.key === 'F1') { e.preventDefault(); if (!$('help').open) $('help').showModal(); return; }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's' && curTab() === 'inspector') { e.preventDefault(); inspSave(); return; }
  if (e.altKey && /^[1-7]$/.test(e.key)) { e.preventDefault(); showTab(TABS[+e.key - 1]); return; }
  if (typing(e) || e.altKey || document.querySelector('dialog[open]')) return;
  const tab = curTab(), k = e.key.toLowerCase(), V = tab === 'annotate' ? VA : tab === 'detection' ? VD : tab === 'inspector' ? VI : null;
  const E = tab === 'annotate' ? EA : tab === 'detection' ? ED : tab === 'inspector' ? EI : null;
  if (E) {
    const mod = e.ctrlKey || e.metaKey;
    if (E.on()) {
      if (mod) {
        if (k === 'c') { e.preventDefault(); E.copy(); return; } if (k === 'x') { e.preventDefault(); E.cut(); return; } if (k === 'v') { e.preventDefault(); E.paste(); return; }
        if (k === 'd') { e.preventDefault(); E.duplicate(); return; } if (k === 'z') { e.preventDefault(); if (tab === 'annotate') undoA(); else E.undo(); return; }
      }
      if (e.shiftKey && e.key.startsWith('Arrow')) { e.preventDefault(); const st = mod ? 10 : 1; E.nudge(e.key === 'ArrowLeft' ? -st : e.key === 'ArrowRight' ? st : 0, e.key === 'ArrowUp' ? -st : e.key === 'ArrowDown' ? st : 0); return; }
      if (e.key === ' ') { e.preventDefault(); if (tab === 'annotate') markReviewed(); else if (tab === 'detection') submitReview(true); else inspSaveNext(); return; }
    }
    if (mod) return;
  }
  if (V) {
    if (e.key === '+' || e.key === '=') { V.zoomBy(1.25); return; } if (e.key === '-') { V.zoomBy(0.8); return; } if (e.key === '0') { V.fit(); return; }
    if (k === 'h') { toggleHand(tab === 'annotate' ? 'A' : tab === 'inspector' ? 'I' : 'D'); return; }
  }
  if (tab === 'annotate') {
    if (/^[1-9]$/.test(e.key) && A.hot[+e.key - 1] != null) setClass(A.hot[+e.key - 1]);
    else if (e.key === 'ArrowRight') { e.preventDefault(); stepTile(1); } else if (e.key === 'ArrowLeft') { e.preventDefault(); stepTile(-1); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); moveRow(1); } else if (e.key === 'ArrowUp') { e.preventDefault(); moveRow(-1); }
    else if (k === 'n') nextUnreviewed(); else if (e.key === 'Enter') markReviewed();
    else if (e.key === 'Escape') { if (A.pts.length) { A.pts = []; drawAnnot(); } else EA.escape(); }
    else if (e.key === 'Backspace' || ((e.ctrlKey || e.metaKey) && k === 'z')) { e.preventDefault(); undoA(); }
    else if (e.key === 'Delete') delSelected(); else if (k === 'd') dupLabel();
    else if (k === 'b') toggleA('boxes'); else if (k === 'l') toggleA('names'); else if (k === 'c') toggleA('enh'); else if (k === 'o') toggleA('poly');
  } else if (tab === 'inspector') {
    if (e.key === 'ArrowRight') { e.preventDefault(); inspStep(1); } else if (e.key === 'ArrowLeft') { e.preventDefault(); inspStep(-1); }
    else if (k === 'd') EI.duplicate(); else if (k === 'r') inspTool('draw'); else if (k === 'v') inspTool('select'); else if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); inspDelete(); }
    else if (k === 'b') toggleI('boxes'); else if (k === 'l') toggleI('names'); else if (e.key === 'Enter') inspSave(); else if (e.key === 'Escape') EI.escape();
  } else if (tab === 'detection') {
    if (k === 'j' || e.key === 'ArrowDown') { e.preventDefault(); stepDet(1); } else if (k === 'k' || e.key === 'ArrowUp') { e.preventDefault(); stepDet(-1); }
    else if (k === 'c') quickStatus('confirmed'); else if (k === 'x') quickStatus('rejected'); else if (k === 'n') quickStatus('needs_review');
    else if (e.key === 'Enter') submitReview(true); else if (k === 'z') zoomToSel(); else if (k === 'r') toggleD('rej'); else if (k === 'l') toggleD('names');
    else if (k === 'd') ED.duplicate(); else if (e.key === 'Delete') ED.remove(); else if (e.key === 'Escape') ED.escape();
  }
});
window.addEventListener('beforeunload', e => { if (A.dirty || D.dirty || I.dirty) { e.preventDefault(); e.returnValue = ''; } });

/* ---------- init ---------- */
function initializeApplicationUI() {
  setTheme(store('theme') === 'light' ? 'light' : 'dark');
  if (store('enhA') === '1') toggleA('enh'); if (store('enhD') === '1') toggleD('enh');
  ['annot', 'det'].forEach(ws => ['l', 'r'].forEach(s => { if (store('dock.' + ws + s) === '1') $(ws === 'annot' ? 'lay-annot' : 'lay-det').classList.add('hide-' + s); }));
  inspTool('select'); { const v = store('p.inspRoot'); if (v) $('inspRoot').value = v; }
  loadDetClasses($('weightsPath').value.trim()); loadSettings(); modeHint(); renderStats(); fillForm(); loadProjects(); loadClasses(); pollHealth(); setInterval(pollHealth, 10000);
  showTab(location.hash.slice(1) || store('tab') || 'projects');
}
restorePersistentUIState().finally(() => { restoreModuleDimensionPreferences(); initializeApplicationUI(); });
</script>

</body>
</html>
"""
