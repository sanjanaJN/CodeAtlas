import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import cytoscape from "cytoscape";
import svg from "cytoscape-svg";
import dagre from "cytoscape-dagre";
import { create } from "zustand";
import { jsPDF } from "jspdf";
import { drawLarge } from "./large.js";
import "./style.css";

const LARGE = 1500;
// Plain words for a connection: "create calls save", "Sure / Likely / Not sure".
const VERB = { calls: "calls", includes: "imports", uses: "reads or writes", inherits: "extends", tests: "is a test for", possible: "might call", runs: "runs", http: "calls the web address of", cochange: "often changes together with" };
const SURE = { high: "Sure", medium: "Likely", low: "Not sure" };
const STEPS = [["load", "Open project"], ["files", "My files"], ["map", "Explore map"], ["ask", "Ask a question"], ["links", "Why linked"], ["problems", "Fix mistakes"], ["impact", "If I change it"], ["flow", "Make flowchart"], ["convert", "Convert code"], ["export", "Download and share"]];
const FULL = ["python", "java", "cobol", "fortran", "sql"]; // languages that are read in detail

cytoscape.use(svg);
cytoscape.use(dagre);

// Flowchart boxes grow to fit their full text, so labels never spill onto neighbours.
const decision = (n) => ["if", "loop"].includes(n.data("kind"));
const textLines = (n) => Math.ceil(String(n.data("name")).length / (decision(n) ? 20 : 30)) || 1;
const FLOW_STYLE = { "text-wrap": "wrap", "text-overflow-wrap": "anywhere", "text-max-width": (n) => (decision(n) ? 150 : 230),
  width: (n) => (decision(n) ? 300 : 260), height: (n) => (decision(n) ? 70 + textLines(n) * 28 : 24 + textLines(n) * 15) };
const useStore = create((set) => ({ selected: null, select: (selected) => set({ selected }) }));
const COLORS = { cobol: "#F4EDE0", fortran: "#F4EDE0", python: "#F4EDE0", java: "#F4EDE0", sql: "#F4EDE0", javascript: "#F4EDE0", typescript: "#F4EDE0", go: "#F4EDE0", basic: "#F4EDE0", pascal: "#F4EDE0" };
const api = async (url, options) => {
  const r = await fetch(url, options);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Is the backend running?");
  return r.json();
};

// Layered layout, always top to bottom: every arrow points down the page and no two boxes share space.
// items: [{ id, w, h, name }], links: [[from, to]]. Returns box centres measured from the top-left corner.
// Boxes with no links are packed in rows underneath the connected ones.
const GAP = 60, RANK = 120, GROUP_PAD = 40;
function layers(items, links) {
  const pos = {}, ids = new Set(items.map((i) => i.id)), seen = new Set(), pairs = [];
  links.forEach(([a, b]) => { const k = a + "\n" + b; if (a !== b && ids.has(a) && ids.has(b) && !seen.has(k)) { seen.add(k); pairs.push([a, b]); } });
  const used = new Set(pairs.flat()), linked = items.filter((i) => used.has(i.id)), loose = items.filter((i) => !used.has(i.id));
  let w = 0, h = 0;
  if (linked.length) {
    // laid out on a scratch graph so group boxes never confuse the layout
    const tmp = cytoscape({ headless: true, styleEnabled: true, style: [{ selector: "node", style: { width: "data(w)", height: "data(h)" } }],
      elements: [...linked.map((i) => ({ data: { id: i.id, w: i.w, h: i.h } })), ...pairs.map(([a, b], k) => ({ data: { id: "e" + k, source: a, target: b } }))] });
    tmp.layout({ name: "dagre", rankDir: "TB", nodeSep: GAP, rankSep: RANK, edgeSep: 20, fit: false, animate: false }).run();
    const box = tmp.nodes().boundingBox({ includeLabels: false });
    tmp.nodes().forEach((n) => { pos[n.id()] = { x: n.position("x") - box.x1, y: n.position("y") - box.y1 }; });
    w = box.w; h = box.h; tmp.destroy();
  }
  if (loose.length) {
    const limit = Math.max(w, 700); let x = 0, y = linked.length ? h + RANK / 2 : 0, rowH = 0;
    [...loose].sort((a, b) => String(a.name).localeCompare(String(b.name))).forEach((i) => {
      if (x > 0 && x + i.w > limit) { y += rowH + 30; x = 0; rowH = 0; }
      pos[i.id] = { x: x + i.w / 2, y: y + i.h / 2 };
      x += i.w + GAP / 2; rowH = Math.max(rowH, i.h); w = Math.max(w, x - GAP / 2);
    });
    h = y + rowH;
  }
  return { pos, w, h };
}

// Folders / clusters / files are laid out as one block each (their members top to bottom inside),
// then the blocks themselves are layered top to bottom, so a group never lands on top of another.
function arrange(cy) {
  const size = (n) => ({ id: n.id(), name: n.data("name"), w: n.outerWidth(), h: n.outerHeight() });
  const owner = {}, inside = {};
  const items = cy.nodes().filter((n) => !n.isChild()).map((n) => {
    owner[n.id()] = n.id();
    if (!n.isParent()) return size(n);
    const kids = n.children();
    kids.forEach((c) => { owner[c.id()] = n.id(); });
    const inner = layers(kids.map(size), kids.edgesWith(kids).map((e) => [e.source().id(), e.target().id()]));
    const label = String(n.data("name")).length * 7 + 20, w = Math.max(inner.w, label) + 2 * GROUP_PAD;
    inside[n.id()] = inner.pos;
    return { id: n.id(), name: n.data("name"), w, h: inner.h + 2 * GROUP_PAD, dx: (w - inner.w) / 2 };
  });
  const outer = layers(items, cy.edges().map((e) => [owner[e.source().id()], owner[e.target().id()]]));
  cy.batch(() => items.forEach((i) => {
    const c = outer.pos[i.id];
    if (!inside[i.id]) return cy.getElementById(i.id).position(c);
    Object.entries(inside[i.id]).forEach(([id, p]) => cy.getElementById(id).position({ x: c.x - i.w / 2 + i.dx + p.x, y: c.y - i.h / 2 + GROUP_PAD + p.y }));
  }));
  cy.fit(undefined, 40);
  // Too big to read when fitted: start at the beginning at a readable size instead.
  if (cy.zoom() < 0.6) { const b = cy.elements().boundingBox(); cy.zoom(0.6); cy.pan({ x: 40 - b.x1 * 0.6, y: 40 - b.y1 * 0.6 }); }
}

// Plain code and diff viewers. They need nothing from the internet, so they always show up (no blank boxes).
function CodeView({ value, ed, onPick, onReady }) {
  const box = useRef(), [mark, setMark] = useState([0, 0]);
  useEffect(() => {
    ed.current = {
      revealLineInCenter: (l) => { const el = box.current?.children[l - 1]; if (el) box.current.scrollTop = el.offsetTop - box.current.clientHeight / 2; },
      setSelection: (r) => setMark([r.startLineNumber, r.endLineNumber - 1]),
      setPosition: (p) => setMark([p.lineNumber, p.lineNumber]),
    };
    if (value) onReady();
  }, [value]);
  return <div className="codeview" ref={box}>{String(value).split("\n").map((t, i) =>
    <div key={i} className={i + 1 >= mark[0] && i + 1 <= mark[1] ? "on" : ""} onClick={() => { setMark([i + 1, i + 1]); onPick(i + 1); }}><i>{i + 1}</i><code>{t || " "}</code></div>)}</div>;
}

function diffRows(before, after) {
  const a = before.split("\n"), b = after.split("\n");
  let s = 0; while (s < a.length && s < b.length && a[s] === b[s]) s++;
  let ea = a.length, eb = b.length; while (ea > s && eb > s && a[ea - 1] === b[eb - 1]) { ea--; eb--; }
  const x = a.slice(s, ea), y = b.slice(s, eb), rows = [];
  for (let i = Math.max(0, s - 3); i < s; i++) rows.push([" ", a[i], i + 1]);
  if (x.length * y.length > 2e6) { x.forEach((t, i) => rows.push(["-", t, s + i + 1])); y.forEach((t) => rows.push(["+", t, ""])); }
  else {
    const m = y.length, L = Array.from({ length: x.length + 1 }, () => new Uint32Array(m + 1));
    for (let i = x.length - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    let i = 0, j = 0;
    while (i < x.length || j < m) {
      if (i < x.length && j < m && x[i] === y[j]) { rows.push([" ", x[i], s + i + 1]); i++; j++; }
      else if (i < x.length && (j === m || L[i + 1][j] >= L[i][j + 1])) { rows.push(["-", x[i], s + i + 1]); i++; }
      else { rows.push(["+", y[j], ""]); j++; }
    }
  }
  for (let i = ea; i < Math.min(a.length, ea + 3); i++) rows.push([" ", a[i], i + 1]);
  return { rows, same: x.length === 0 && y.length === 0 };
}

function DiffView({ before, after }) {
  const { rows, same } = diffRows(String(before), String(after));
  if (same) return <p className="hint">No change: the proposed result is identical to the current file, so there is nothing to accept.</p>;
  return <div className="diffview">{rows.map(([k, t, n], i) => <div key={i} className={"d" + (k === "+" ? "add" : k === "-" ? "del" : "")}><i>{n}</i><code>{k} {t}</code></div>)}</div>;
}

// Conversion and AI fixes need a model. This box says whether one is ready and lets you set it up without touching the terminal.
function AiSetup() {
  const [st, setSt] = useState(null), [prov, setProv] = useState("gemini"), [key, setKey] = useState(""), [err, setErr] = useState(""), [open, setOpen] = useState(false);
  useEffect(() => { api("/api/ai").then(setSt).catch(() => {}); }, []);
  const save = (e) => { e.preventDefault(); setErr("");
    api("/api/ai", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ provider: prov, key }) }).then((r) => { setSt(r); setKey(""); setOpen(false); }).catch((x) => setErr(x.message)); };
  if (!st) return null;
  return <div className="aibox">
    <p><b>AI model:</b> {st.ready ? `ready (${st.provider})` : "not set up yet"} <button type="button" className="quiet" onClick={() => setOpen(!open)}>{st.ready ? "Change" : "Set up"}</button></p>
    {!st.ready && open && <p className="hint">{st.message} Conversion cannot run until this is done.</p>}
    {open && <form onSubmit={save}>
      <select aria-label="AI provider" value={prov} onChange={(e) => setProv(e.target.value)}>{[["gemini", "Google Gemini (free key)"], ["groq", "Groq (free key)"], ["anthropic", "Claude (Anthropic key)"], ["ollama", "Local Ollama (no key)"]].map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
      {prov !== "ollama" && <input type="password" aria-label="API key" placeholder="Paste API key" value={key} onChange={(e) => setKey(e.target.value)} />}
      <button disabled={prov !== "ollama" && !key.trim()}>Save and test</button></form>}
    {err && <p className="bad">{err}</p>}</div>;
}

function App() {
  const [data, setData] = useState(null), [source, setSource] = useState(""), [message, setMessage] = useState("");
  const [question, setQuestion] = useState(""), [view, setView] = useState("calls");
  const [group, setGroup] = useState(""), [depth, setDepth] = useState(99), [mini, setMini] = useState(null), [chart, setChart] = useState(null);
  const [lang, setLang] = useState("all"), [slim, setSlim] = useState(false), [detail, setDetail] = useState("statement"), [revs, setRevs] = useState("HEAD~1"), [stdin, setStdin] = useState(""), [repo, setRepo] = useState(""), latest = useRef({});
  const [tab, setTab] = useState("load"), [menu, setMenu] = useState(false), [full, setFull] = useState(false), [problems, setProblems] = useState([]), [review, setReview] = useState(null), [focus, setFocus] = useState(null), [busy, setBusy] = useState("");
  const [theme, setTheme] = useState(localStorage.getItem("atlas-theme") || "dark"), [steps, setSteps] = useState([]), [sim, setSim] = useState(null);
  const [flowText, setFlowText] = useState(""), [rulesText, setRulesText] = useState(""), [comments, setComments] = useState({}), [note, setNote] = useState("");
  const [views, setViews] = useState(() => JSON.parse(localStorage.getItem("views") || "{}"));
  const [targets, setTargets] = useState({ targets: {}, order: [] }), [target, setTarget] = useState(""), goto = useRef(null);
  const { selected, select } = useStore();
  const box = useRef(), cy = useRef(), editor = useRef();
  const node = data?.nodes.find((n) => n.id === selected);
  latest.current = { data, node };
  const folder = (n) => n.file.includes("/") ? n.file.slice(0, n.file.lastIndexOf("/")) : "(root)";
  const run = (promise, then) => promise.then(then).catch((e) => setMessage(e.message));
  const open = (d) => { select(null); setChart(null); setGroup(""); setView(d.nodes.length <= 60 ? "calls" : new Set(d.nodes.map(folder)).size > 1 ? "groups" : "files"); setData(d); setMessage(`${d.files} files, ${d.lines} lines, ${d.nodes.length} parts found. ${d.errors.join("; ")}`);
    setReview(null); setSteps([]); setSim(null); setFocus(null); run(api("/api/problems"), setProblems); run(api("/api/convert/targets"), setTargets); };
  const opened = (d) => { open(d); setTab("files"); };
  const openFile = (f) => { setFocus(null); setReview(null); setMessage(""); select(f); };
  const connections = (f) => { setFocus(f); setLang("all"); setView("files"); };
  // One picture with a flowchart for every function in the file.
  const fileFlow = (f) => {
    const parts = data.nodes.filter((n) => n.file === f && ["function", "paragraph"].includes(n.kind));
    Promise.all(parts.map((p) => api(`/api/flow?id=${encodeURIComponent(p.id)}&level=${detail}`).catch(() => null))).then((all) => {
      const merged = { nodes: [], edges: [] };
      all.forEach((c, i) => { if (!c) return;
        merged.nodes.push(...c.nodes.map((n) => ({ ...n, id: `${i}:${n.id}` })));
        merged.edges.push(...c.edges.map((e) => ({ ...e, source: `${i}:${e.source}`, target: `${i}:${e.target}` }))); });
      if (!merged.nodes.length) return setMessage("No flowchart for this file. Flowcharts work for Python, Java, COBOL, Fortran and SQL functions.");
      setMessage(""); select(f); setChart(merged); setView("flow");
    });
  };
  const jumpTo = (file, line) => { goto.current = line; if (selected === file) reveal(); else select(file); };
  const post = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const fix = (p) => { setBusy("Checking fix..."); run(post("/api/fix", p).finally(() => setBusy("")), (r) => setReview({ ...r, title: `Fix: ${p.message}`, kind: "fix" })); };
  const accept = () => run(post("/api/fix/accept", { file: review.file, text: review.after }), (d) => { open(d); setTab("problems"); });
  const convert = () => { setBusy("Converting and compiling..."); run(post("/api/convert", { file: node.file, target }).finally(() => setBusy("")),
    (r) => setReview({ ...r, before: source, after: r.code, title: `${node.file} to ${r.file}`, kind: "convert" })); };
  const saveConverted = () => Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([review.after])), download: review.file }).click();
  useEffect(() => { setTarget(""); }, [selected]);
  const highlight = (ids) => {
    if (!cy.current) return;
    const all = cy.current.elements().removeClass("dim");
    if (!ids.length) return;
    const keep = all.nodes().filter((n) => ids.includes(n.id()));
    all.difference(keep.union(keep.edgesWith(keep))).addClass("dim");
  };

  useEffect(() => {
    if (!data || (view === "flow" && !chart)) return;
    const flowing = view === "flow", arch = view === "architecture", grouped = view === "groups";
    let nodes = flowing ? chart.nodes : data.nodes.filter((n) => (lang === "all" || n.lang === lang) &&
      (view === "files" ? n.kind === "file" : arch || n.kind !== "file" || n.file.match(/\.(cpy|inc)$/)));
    if (slim && !flowing) nodes = nodes.filter((n) => !(n.kind === "function" && n.end - n.line < 3 && !data.edges.some((e) => e.source === n.id && e.type !== "contains") && data.edges.filter((e) => e.target === n.id && e.type !== "contains").length < 2));
    if (focus && view === "files") {
      const fileOf = Object.fromEntries(data.nodes.map((n) => [n.id, n.file])), near = new Set([focus]);
      data.edges.filter((e) => e.type !== "contains").forEach((e) => {
        if (fileOf[e.source] === focus) near.add(fileOf[e.target]);
        if (fileOf[e.target] === focus) near.add(fileOf[e.source]); });
      nodes = nodes.filter((n) => near.has(n.file));
    }
    let edges = flowing ? chart.edges : data.edges.filter((e) => e.type !== "contains");
    const alias = {};
    const clustered = view === "clusters";
    const boxes = clustered ? [...new Set(nodes.map((n) => n.cluster))].filter(Boolean).map((c) => ({ data: { id: "cluster" + c, name: "Cluster " + c } })) : [];
    if (view === "files") data.nodes.forEach((n) => { alias[n.id] = n.file; });
    if (grouped) {
      nodes.forEach((n) => { if (folder(n) !== group) alias[n.id] = "dir:" + folder(n); });
      const closed = [...new Set(Object.values(alias))].map((id) => ({ id, name: "[+] " + id.slice(4), lang: "config" }));
      nodes = [...nodes.filter((n) => !alias[n.id]), ...closed];
    }
    const ids = new Set(nodes.map((n) => n.id)), files = new Set(data.nodes.filter((n) => n.kind === "file").map((n) => n.id));
    edges = edges.map((e, i) => ({ ...e, id: "x" + i, source: alias[e.source] || e.source, target: alias[e.target] || e.target }))
      .filter((e) => ids.has(e.source) && ids.has(e.target) && (flowing || e.source !== e.target));
    if (!flowing) { // one line per pair of boxes, even when there are many calls between them
      const pairs = new Map();
      edges.forEach((e) => { const k = e.source + "\n" + e.target, seen = pairs.get(k); if (!seen || seen.confidence === "low") pairs.set(k, e); });
      edges = [...pairs.values()];
    }
    const degree = (id) => edges.filter((e) => e.source === id || e.target === id).length;
    if (!flowing && nodes.length > LARGE) { setMini(null); cy.current = null; return drawLarge(box.current, nodes, edges, select, COLORS); }
    const crowded = !flowing && edges.length > 80;
    cy.current = cytoscape({
      container: box.current, hideEdgesOnViewport: nodes.length > 500, textureOnViewport: nodes.length > 500,
      elements: [
        ...boxes,
        ...nodes.map((n) => ({ data: { ...n, weight: view === "hotspots" ? 25 + degree(n.id) * 12 : 30, parent: clustered && n.cluster ? "cluster" + n.cluster : arch && n.id !== n.file && files.has(n.file) ? n.file : undefined } })),
        ...edges.map((e) => ({ data: e })),
      ],
      layout: { name: "preset" },
      style: [
        { selector: "node", style: { label: "data(name)", shape: "round-rectangle", "font-family": "JetBrains Mono, monospace", "font-size": 11, "text-valign": "center", color: "#142130", "background-color": theme === "light" ? "#fff" : "#F4EDE0", "border-width": 1.5, "border-color": theme === "light" ? "#14213040" : "#F4EDE0", width: (n) => Math.min(280, Math.max(56, String(n.data("name")).length * 7 + 22)), height: view === "hotspots" ? "data(weight)" : 34, "text-max-width": 260, "text-wrap": "ellipsis" } },
        { selector: ":parent", style: { padding: GROUP_PAD, "background-opacity": 0.08, "text-valign": "top", color: theme === "light" ? "#142130" : "#F4EDE0" } },
        { selector: 'node[kind = "table"]', style: { shape: "barrel" } },
        { selector: 'node[kind = "stmt"]', style: { shape: "round-rectangle" } },
        { selector: 'node[kind = "if"], node[kind = "loop"]', style: { shape: "diamond", width: 46, height: 46 } },
        { selector: 'node[kind = "start"], node[kind = "end"], node[kind = "return"]', style: { shape: "ellipse" } },
        { selector: 'node[kind = "transform"]', style: { shape: "hexagon" } },
        { selector: 'node[kind = "io"]', style: { shape: "rhomboid" } },
        
        ...(flowing ? [{ selector: "node", style: FLOW_STYLE }] : []),
        { selector: "edge", style: { width: 1.5, label: "data(type)", "font-size": 8, "min-zoomed-font-size": 9, color: "#8b8f94", "text-background-color": theme === "light" ? "#F4EDE0" : "#142130", "text-background-opacity": 0.9, "text-background-padding": 2, "line-color": "#8b8f94", "target-arrow-color": "#8b8f94", "curve-style": flowing ? "taxi" : "bezier", "taxi-direction": "downward", "target-arrow-shape": "triangle" } },
        ...(crowded ? [{ selector: "edge", style: { opacity: 0.25, label: "" } }] : []),
        { selector: 'edge[confidence = "low"]', style: { "line-style": "dashed", "line-color": "#FF6B58", "target-arrow-color": "#FF6B58" } },
        { selector: ".dim", style: { opacity: 0.15 } },
        { selector: "node.added", style: { "border-width": 3, "border-color": "#16A34A" } },
        { selector: "edge.added", style: { "line-color": "#16A34A", "target-arrow-color": "#16A34A", width: 3 } },
        { selector: "edge.bad", style: { "line-color": "#DC2626", "target-arrow-color": "#DC2626", width: 3 } },
        { selector: "node.current", style: { "border-width": 5, "border-color": "#D97706" } },
        { selector: "node:selected", style: { "background-color": "#FF6B58", "border-color": "#FF6B58" } },
      ],
    });
    if (view === "data") {
      const tables = cy.current.nodes('[kind = "table"]');
      cy.current.elements().difference(tables.union(tables.predecessors())).remove();
      }
    arrange(cy.current);
    cy.current.on("tap", "node", (e) => {
      const id = e.target.id();
      if (id.startsWith("dir:")) setGroup(id.slice(4));
      else if (flowing) { const line = e.target.data("line"); editor.current?.revealLineInCenter(line); editor.current?.setPosition({ lineNumber: line, column: 1 }); }
      else select(id);
    });
    cy.current.on("dbltap", "node", (e) => {
      if (["function", "paragraph"].includes(e.target.data("kind"))) flow(e.target.id());
      else if (view === "files") setView("calls");
    });
    const draw = () => {
      const c = cy.current, all = c.elements().boundingBox(), v = c.extent();
      if (all.w) setMini({ src: c.png({ full: true, maxWidth: 180, maxHeight: 120 }), all, v });
    };
    draw(); cy.current.on("pan zoom", draw);
    return () => cy.current.destroy();
  }, [data, view, lang, group, chart, theme, slim, focus]);

  useEffect(() => {
    if (!node) { setSource(""); return; }
    run(api(`/api/source?file=${encodeURIComponent(node.file)}`), (r) => setSource(r.text));
    run(api(`/api/impact?id=${encodeURIComponent(node.id)}`), (r) => {
      if (!cy.current) return;
      let seen = cy.current.getElementById(node.id), up = seen, down = seen;
      for (let i = 0; i < depth && i < 50; i++) { up = up.union(up.incomers("node")); down = down.union(down.outgoers("node")); }
      if (seen.length) highlight(up.union(down).map((n) => n.id()));
    });
  }, [selected, depth]);

  const reveal = () => {
    if (!editor.current || !node) return;
    if (goto.current) { const l = goto.current; goto.current = null; editor.current.revealLineInCenter(l);
      return editor.current.setSelection({ startLineNumber: l, startColumn: 1, endLineNumber: l + 1, endColumn: 1 }); }
    editor.current.revealLineInCenter(node.line);
    editor.current.setSelection({ startLineNumber: node.line, startColumn: 1, endLineNumber: node.end + 1, endColumn: 1 });
  };
  useEffect(reveal, [source]);

  const pick = (line) => {
    const { data, node } = latest.current;
    const hit = data.nodes.filter((n) => n.file === node?.file && n.line <= line && n.end >= line)
      .sort((a, b) => a.end - a.line - (b.end - b.line))[0];
    if (hit && cy.current) { cy.current.elements().unselect(); cy.current.getElementById(hit.id).select(); }
  };
  const save = () => cy.current && Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([cy.current.svg({ full: true, bg: theme === "light" ? "#fff" : "#142130" })], { type: "image/svg+xml" })), download: "codeatlas.svg" }).click();
  const github = (e) => {
    e.preventDefault(); setMessage("Downloading repository...");
    run(api("/api/github", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: repo }) }), opened);
  };
  const flow = (id, level = detail) => run(api(`/api/flow?id=${encodeURIComponent(id)}&level=${level}`), (r) => { select(id); setChart(r); setView("flow"); });
  const explain = () => run(api(`/api/summary?id=${encodeURIComponent(selected)}`), (r) => setMessage(r.answer));
  const jump = (e) => {
    const r = e.currentTarget.getBoundingClientRect(), { all } = mini, c = cy.current;
    const x = all.x1 + (e.clientX - r.left) / r.width * all.w, y = all.y1 + (e.clientY - r.top) / r.height * all.h;
    c.pan({ x: c.width() / 2 - x * c.zoom(), y: c.height() / 2 - y * c.zoom() });
  };
  const report = () => setMessage(`Cycles:\n${data.report.cycles.map((c) => c.join(" > ")).join("\n") || "none"}\n\nNo caller found (may be entry points):\n${data.report.uncalled.join("\n") || "none"}`);
  const uploadFolder = (list) => {
    const body = new FormData(); [...list].filter((f) => !/(^|\/)(node_modules|venv|\.venv|\.git)\//.test(f.webkitRelativePath)).forEach((f) => body.append("files", f, f.webkitRelativePath));
    setMessage("Analyzing..."); run(api("/api/upload-folder", { method: "POST", body }), opened);
  };
  const go = (k) => { if (!data && k !== "load") return; setTab(k); setMenu(false); setMessage(""); setReview(null); };
  const ask = (e) => {
    e.preventDefault();
    run(api("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, node: selected }) }),
      (r) => { setMessage(r.answer); highlight(r.highlight); setSteps(r.steps || []); });
  };
  const png = () => cy.current && Object.assign(document.createElement("a"), { href: cy.current.png({ full: true, scale: 2, bg: theme === "light" ? "#fff" : "#142130" }), download: "codeatlas.png" }).click();
  const search = (text) => {
    const found = text && cy.current && cy.current.nodes().filter((n) => n.data("name").toLowerCase().includes(text.toLowerCase()));
    highlight(found ? found.map((n) => n.id()) : []);
  };

  useEffect(() => { window.dispatchEvent(new Event("resize")); }, [full]); // let the map re-measure after it is shown again
  useEffect(() => { document.body.className = theme; localStorage.setItem("atlas-theme", theme); }, [theme]);
  useEffect(() => { // restore a shared link: #view=calls&node=...
    const h = new URLSearchParams(location.hash.slice(1));
    if (h.get("view")) setView(h.get("view")); if (h.get("node")) select(h.get("node")); if (h.get("lang")) setLang(h.get("lang"));
    run(api("/api/comments"), setComments);
  }, []);
  const share = () => { location.hash = new URLSearchParams({ view, lang, ...(selected ? { node: selected } : {}) }).toString();
    navigator.clipboard?.writeText(location.href); setMessage("Link copied: " + location.href); };
  const saveView = () => { const name = `${view} ${node?.name || ""}`.trim(); const v = { ...views, [name]: { view, lang, group, selected } };
    setViews(v); localStorage.setItem("views", JSON.stringify(v)); };
  const loadView = (name) => { const v = views[name]; if (!v) return; setView(v.view); setLang(v.lang); setGroup(v.group); select(v.selected); };
  const mark = (cls, ids, edges = []) => { if (!cy.current) return; cy.current.elements().removeClass(cls);
    ids.forEach((i) => cy.current.getElementById(i).addClass(cls));
    edges.forEach(([a, b]) => cy.current.edges().filter((e) => e.data("source") === a && e.data("target") === b).addClass(cls)); };
  // Keeps very large diagrams within what a browser canvas can draw.
  const picture = () => {
    const c = cy.current, bb = c.elements().boundingBox(), scale = Math.min(2, 8000 / Math.max(bb.w, bb.h));
    return { src: c.jpg({ full: true, scale, quality: 0.95, bg: theme === "light" ? "#ffffff" : "#142130" }), w: bb.w * scale, h: bb.h * scale };
  };
  const jpg = () => { if (!cy.current) return setMessage("JPG export needs the standard (non-WebGL) view");
    Object.assign(document.createElement("a"), { href: picture().src, download: "codeatlas.jpg" }).click(); };
  // One page shaped like the diagram, so nothing is squashed or cut off.
  const pdf = () => { if (!cy.current) return setMessage("PDF export needs the standard (non-WebGL) view");
    const { src, w, h } = picture(), k = Math.min(1, 14000 / Math.max(w, h)), W = w * k, H = h * k;
    const doc = new jsPDF({ orientation: W > H ? "landscape" : "portrait", unit: "pt", format: [W + 40, H + 40] });
    doc.addImage(src, "JPEG", 20, 20, W, H);
    doc.save("codeatlas.pdf"); };
  const baseline = () => run(post("/api/baseline", {}), (r) => setMessage(`Baseline saved (${r.saved} nodes). Load the newer version, then press Compare with remembered.`));
  const compare = () => run(api("/api/diff"), (r) => { mark("added", r.added_nodes, r.added_edges);
    setMessage(`Added nodes (green): ${r.added_nodes.length}\nAdded links: ${r.added_edges.length}\nRemoved nodes:\n${r.removed_nodes.join("\n") || "none"}\nRemoved links:\n${r.removed_edges.map((e) => e.join(" -> ")).join("\n") || "none"}`); });
  const drift = (file) => file && file.text().then((text) => run(post("/api/drift", { text }), (r) => { mark("bad", [], r.only_in_code); setTab("ask");
    setMessage(`Documentation drift (red = in code but not in the diagram)\nIn the diagram but not in the code:\n${r.only_in_doc.join("\n") || "none"}\nDiagram boxes with no matching code:\n${r.missing_nodes.join("\n") || "none"}`); }));
  const applyRules = () => run(post("/api/rules", { rules: rulesText.split("\n") }), (v) => { mark("bad", [], v.map((x) => x.edge)); run(api("/api/problems"), setProblems); });
  const simulate = () => run(api(`/api/simulate?id=${encodeURIComponent(selected)}`), (r) => { setSim(r); highlight([selected, ...r.items.map((x) => x.id)]); });
  const business = () => run(api(`/api/business?id=${encodeURIComponent(selected)}`), (r) => setMessage(r.map((x) => `line ${x.line}: ${x.rule}`).join("\n") || "No business rules found"));
  const play = () => steps.forEach((s, k) => setTimeout(() => {
    if (cy.current) { cy.current.nodes().removeClass("current"); cy.current.getElementById(s.id).addClass("current"); }
    setMessage(`Step ${k + 1}/${steps.length} [${s.lang}] ${s.name}\n${s.reason}\n${s.file}:${s.line} ${s.snippet || ""}`); jumpTo(s.file, s.line);
  }, k * 1500));
  const drawText = () => run(post("/api/text-flow", { text: flowText }), (r) => { select(null); setChart(r); setView("flow"); });
  const toCode = () => run(post("/api/flow-code", { chart, name: node?.name || "process" }), (r) =>
    setReview({ title: "Flowchart to code skeleton", before: "", after: r.code, file: "flow_skeleton.py", verified: null, kind: "convert" }));
  const comment = (e) => { e.preventDefault(); if (!note.trim()) return; run(post("/api/comments", { node: selected, text: note }), (c) => { setComments(c); setNote(""); }); };

  const links = node ? data.edges.filter((e) => e.type !== "contains" && (e.source === node.id || e.target === node.id)) : [];
  const nameOf = (id) => data.nodes.find((n) => n.id === id)?.name || id;
  const langTargets = node ? targets.targets[node.lang] || [] : [];

  const at = STEPS.findIndex(([k]) => k === tab);
  const need = (text) => !node && <p className="hint">{text} Click a box on the map first.</p>;
  return (
    <main className={full ? "full" : ""}>
      <header>
        <button className="burger" aria-label="Menu" aria-expanded={menu} onClick={() => setMenu(!menu)}>☰</button>
        <h1><svg width="26" height="26" viewBox="0 0 28 28" fill="none" aria-hidden="true" stroke="currentColor" strokeWidth="1.5"><circle cx="14" cy="14" r="11.5" strokeOpacity=".45" /><path d="M14 9L9 17M14 9l5 8M10 18.5h8" /><circle cx="14" cy="6.5" r="2.5" fill="currentColor" /><circle cx="7.5" cy="18.5" r="2.5" fill="currentColor" /><circle cx="20.5" cy="18.5" r="2.5" fill="currentColor" /></svg>CodeAtlas<span className="brand-badge">CODERED’26</span></h1>
        <span className="crumb">{node ? `${node.file} / ${node.name}` : data ? `${data.files} files, ${data.lines} lines` : ""}</span>
        <button className="quiet" aria-pressed={full} onClick={() => setFull(!full)}>{full ? "Show map" : "Hide map"}</button>
        <button className="quiet" onClick={() => setTheme(theme === "light" ? "dark" : "light")}>{theme === "light" ? "Dark" : "Light"}</button>
      </header>
      {menu && <div className="shade" onClick={() => setMenu(false)} />}
      <nav className={"drawer" + (menu ? " open" : "")} aria-label="Steps">
        <ol>{STEPS.map(([k, l]) => <li key={k}><button aria-current={tab === k} disabled={!data && k !== "load"} onClick={() => go(k)}>{l}{k === "problems" && ` (${problems.length})`}</button></li>)}</ol>
      </nav>
      <section>
        <div className={"bar" + (data ? "" : " off")}>
          <div className="pills" role="group" aria-label="Zoom level">{[["groups", "Folders"], ["files", "Files"], ["calls", "Functions"]].map(([k, l]) => <button key={k} aria-pressed={view === k} onClick={() => { setFocus(null); setGroup(""); setView(k); }}>{l}</button>)}</div>
          <select aria-label="View" value={view} onChange={(e) => setView(e.target.value)}>
            <option value="groups">Folders</option><option value="files">Files</option><option value="calls">Functions</option><option value="architecture">App layers</option><option value="data">Database use</option><option value="hotspots">Busiest parts</option><option value="clusters">Related groups</option><option value="flow" disabled={!chart}>Flowchart</option>
          </select>
          <input aria-label="Search nodes" placeholder="Search the map" onChange={(e) => search(e.target.value)} />
          <button className="quiet" onClick={() => { cy.current?.fit(undefined, 30); highlight([]); }}>Fit</button>
        </div>
        <div className={"crumbs" + (data ? "" : " off")} aria-label="Breadcrumbs">
          <button onClick={() => { setGroup(""); select(null); setView("groups"); }}>Application</button>
          {node && <><span>/</span><button onClick={() => { setGroup(folder(node)); setView("groups"); }}>{folder(node)}</button><span>/</span><button onClick={() => { select(node.file); setView("files"); }}>{node.file.split("/").pop()}</button></>}
          {node && node.id !== node.file && <><span>/</span><button onClick={() => setView("calls")}>{node.name}</button>{["function", "paragraph"].includes(node.kind) && <button onClick={() => flow(node.id)}>/ statements</button>}</>}
          {node && <span className="badge">{node.level}</span>}
        </div>
        <div className="chart"><div ref={box} className="graph" />
          {!data && <div className="empty"><h3>No project open</h3><p>Choose your project folder, or paste a GitHub link, in the panel on the right. The map and all other steps unlock once a project is open.</p></div>}
          {view !== "flow" && data && <div className="legend" aria-label="Filter by language">{Object.keys(COLORS).filter((l) => data.nodes.some((n) => n.lang === l)).map((l) =>
            <button key={l} aria-pressed={lang === l} onClick={() => setLang(lang === l ? "all" : l)}><i style={{ background: COLORS[l] }} />{l} ({FULL.includes(l) ? "full" : "basic"})</button>)}</div>}
        </div>
        {mini && <svg className="mini" aria-label="Minimap" onClick={jump} viewBox={`${mini.all.x1} ${mini.all.y1} ${mini.all.w} ${mini.all.h}`} preserveAspectRatio="none">
          <image href={mini.src} x={mini.all.x1} y={mini.all.y1} width={mini.all.w} height={mini.all.h} preserveAspectRatio="none" />
          <rect x={mini.v.x1} y={mini.v.y1} width={mini.v.w} height={mini.v.h} fill="none" stroke="#FF6B58" vectorEffect="non-scaling-stroke" />
        </svg>}
      </section>
      <aside>
        <h2>{STEPS[at][1].split(" ").slice(0, -1).join(" ")} <em>{STEPS[at][1].split(" ").pop()}</em></h2>
        <div className="panel">
          <nav className="steps" aria-label="All tools">{STEPS.map(([k, l]) => <button key={k} className="quiet" aria-pressed={tab === k} disabled={!data && k !== "load"} onClick={() => go(k)}>{l}</button>)}</nav>
          {tab === "load" && !data && <p className="hint">Start here: choose your project folder, or paste a GitHub link.</p>}
          {busy && <p role="status">{busy}</p>}
          {tab === "load" && <>
            <label>Folder<input type="file" webkitdirectory="" onChange={(e) => uploadFolder(e.target.files)} /></label>
            <form onSubmit={github}><input aria-label="GitHub URL" placeholder="https://github.com/owner/repo" value={repo} onChange={(e) => setRepo(e.target.value)} /><button>Import</button></form>
</>}
          {tab === "files" && data && !review && <>
            <button className="quiet" onClick={() => { setFocus(null); setView("files"); }}>Show how all files connect</button>
            {node && node.id === node.file && <div className="filebox">
              <p><b>{node.file}</b></p>
              <div className="row"><button onClick={() => fileFlow(node.file)}>Flow of this file</button><button onClick={() => connections(node.file)}>Its connections</button></div>
              {langTargets.length ? <><AiSetup /><form onSubmit={(e) => { e.preventDefault(); convert(); }}>
                <select aria-label="Target language" value={target} onChange={(e) => setTarget(e.target.value)}><option value="">Convert to...</option>{langTargets.map((t) => <option key={t}>{t}</option>)}</select><button disabled={!langTargets.includes(target)}>Convert</button></form></> : <p className="hint">No conversion for this file type.</p>}
              <ul className="list">{problems.filter((p) => p.file === node.file).length === 0 && <li>No mistakes found in this file.</li>}
                {problems.filter((p) => p.file === node.file).map((p, i) => <li key={i} className={p.severity} onClick={() => jumpTo(p.file, p.line)}><b>Line {p.line}</b>{p.severity !== "info" && <button onClick={(e) => { e.stopPropagation(); fix(p); }}>Fix</button>}<span>{p.message}. {p.fix}</span></li>)}</ul>
              {focus && <ul className="list">{data.edges.filter((e) => e.type !== "contains" && (e.source.split("::")[0] === focus) !== (e.target.split("::")[0] === focus)).map((e, i) => <li key={i} onClick={() => jumpTo(e.file, e.line)}><b>{e.source.split("::")[0]} → {e.target.split("::")[0]}</b><span>{e.reason}</span><code>{e.file}, line {e.line}</code></li>)}</ul>}
            </div>}
            {[...new Set(data.nodes.filter((n) => n.kind === "file").map(folder))].sort().map((dir) => <details key={dir} open>
              <summary>{dir}</summary>
              {data.nodes.filter((n) => n.kind === "file" && folder(n) === dir).map((f) => { const count = problems.filter((p) => p.file === f.file).length;
                return <button key={f.id} className="quiet file" aria-pressed={selected === f.id} onClick={() => openFile(f.id)}><span>{f.file.split("/").pop()}</span>{count > 0 && <small>{count} to check</small>}</button>; })}
            </details>)}</>}
          {tab === "map" && <>
            <p className="hint">Click a box to open its source. Double-click a function for its flowchart.</p>
            <label>Language<select value={lang} onChange={(e) => setLang(e.target.value)}>{["all", ...Object.keys(COLORS)].map((l) => <option key={l}>{l}</option>)}</select></label>
            <label>How far to highlight<select value={depth} onChange={(e) => setDepth(+e.target.value)}>{[1, 2, 3, 99].map((d) => <option key={d} value={d}>{d === 99 ? "All" : d}</option>)}</select></label>
            <div className="row"><input id="slim" type="checkbox" checked={slim} onChange={(e) => setSlim(e.target.checked)} /><label htmlFor="slim">Hide small helpers</label></div>
            <div className="row"><button disabled={!selected} onClick={explain}>Explain selection</button><button disabled={!data} onClick={report}>Find loops and unused code</button></div></>}
          {tab === "ask" && <>
            <form onSubmit={ask}><input aria-label="Question" placeholder="What breaks if I change INTEREST?" value={question} onChange={(e) => setQuestion(e.target.value)} /><button>Ask</button></form>
            <div className="row">{steps.length > 1 && <button onClick={play}>Play trace ({steps.length} steps)</button>}<button disabled={!selected} onClick={business}>Explain the rules in plain words</button></div></>}
          {tab === "links" && <>{need("Shows why code is connected.")}
            <ul className="list">{links.map((e) => <li key={e.id} onClick={() => jumpTo(e.file, e.line)}><b>{nameOf(e.source)} <em>{VERB[e.type] || e.type}</em> {nameOf(e.target)}</b><span className={"conf " + e.confidence}>{SURE[e.confidence] || e.confidence}</span><span>{e.reason}</span><code>{e.file}:{e.line} {e.snippet}</code></li>)}</ul>
            {node && <><form onSubmit={comment}><input aria-label="Comment" placeholder={`Comment on ${node.name}`} value={note} onChange={(e) => setNote(e.target.value)} /><button>Add</button></form>
              {(comments[node.id] || []).map((c, i) => <p key={i} className="comment">{c}</p>)}</>}</>}
          {tab === "problems" && !review && <>
            <ul className="list">{problems.length === 0 && <li>No problems found.</li>}{problems.map((p, i) => <li key={i} className={p.severity} onClick={() => jumpTo(p.file, p.line)}><b>{p.file}, line {p.line}</b>{p.severity !== "info" && <button onClick={(e) => { e.stopPropagation(); fix(p); }}>Fix</button>}<span>{p.message}. {p.fix}</span></li>)}</ul>
            <form onSubmit={(e) => { e.preventDefault(); applyRules(); }}><textarea aria-label="Architecture rules" rows={2} placeholder="Architecture rule, e.g. api -> db" value={rulesText} onChange={(e) => setRulesText(e.target.value)} /><button>Check rules</button></form></>}
          {tab === "impact" && <>{need("Shows what a change would break.")}
            <button disabled={!selected} onClick={simulate}>Show what would break</button>
            {sim && <><p>Tests to run: {sim.tests.join(", ") || "none found"}</p><ul className="list">{sim.items.map((x) => <li key={x.id} onClick={() => jumpTo(x.file, x.line)}><span>{x.name}</span><b>risk {x.risk}</b><small>{x.file}:{x.line}</small></li>)}</ul>
              <button className="quiet" onClick={() => navigator.clipboard?.writeText(sim.summary)}>Copy summary</button></>}</>}
          {tab === "flow" && <>
            <label>Detail<select value={detail} onChange={(e) => { setDetail(e.target.value); if (view === "flow" && selected) flow(selected, e.target.value); }}><option value="business">Short</option><option value="logic">Normal</option><option value="statement">Every line</option></select></label>
            <button disabled={!["function", "paragraph"].includes(node?.kind)} onClick={() => flow(selected)}>Draw flowchart of selection</button>
            {view === "flow" && <div className="row"><button onClick={pdf}>Download PDF</button><button onClick={jpg}>Download JPG</button></div>}
            <form onSubmit={(e) => { e.preventDefault(); drawText(); }}><textarea aria-label="Describe a process" rows={5} placeholder={"Or describe steps, one per line:\nread order\nif amount > 1000\n  ask manager\nend"} value={flowText} onChange={(e) => setFlowText(e.target.value)} /><button disabled={!flowText.trim()}>Draw</button></form>
            {view === "flow" && chart && <button onClick={toCode}>Turn flowchart into code</button>}</>}
          {tab === "convert" && !review && <>{need("Converts one file.")}<AiSetup />
            {node && (langTargets.length === 0 ? <p>No conversion for {node.lang} yet.</p> : <form onSubmit={(e) => { e.preventDefault(); convert(); }}>
              <select aria-label="Target language" value={target} onChange={(e) => setTarget(e.target.value)}><option value="">Convert {node.file} to</option>{langTargets.map((t) => <option key={t}>{t}</option>)}</select><button disabled={!langTargets.includes(target)}>Convert</button></form>)}
            <div className="row">{[...new Set((data?.nodes || []).filter((n) => n.kind === "file").flatMap((n) => targets.targets[n.lang] || []))].map((t) => <button key={t} className="quiet" onClick={() => { setBusy("Converting folder..."); fetch("/api/convert-all", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ target: t }) })
              .then(async (r) => { if (!r.ok) throw new Error((await r.json()).detail); Object.assign(document.createElement("a"), { href: URL.createObjectURL(await r.blob()), download: `converted-${t}.zip` }).click(); })
              .catch((e) => setMessage(e.message)).finally(() => setBusy("")); }}>All to {t}</button>)}</div>
            <p className="hint">Convert in this order: {targets.order.join(", ")}</p></>}
          {tab === "export" && <>
            <div className="row"><button onClick={png}>PNG</button><button onClick={jpg}>JPG</button><button onClick={save}>SVG</button><button onClick={pdf}>PDF</button>
              <a href="/api/export">Interactive HTML</a><a href="/api/doc">Written report</a><a href="/api/export/mermaid">Diagram code (Mermaid)</a><a href="/api/export/plantuml">Diagram code (PlantUML)</a><a href="/api/download">Project with fixes</a></div>
            <div className="row"><button className="quiet" onClick={saveView}>Save view</button><button className="quiet" onClick={share}>Copy link</button>
              <select aria-label="Saved views" value="" onChange={(e) => loadView(e.target.value)}><option value="">Saved views</option>{Object.keys(views).map((v) => <option key={v}>{v}</option>)}</select></div>
            <div className="row"><button className="quiet" onClick={baseline}>Remember this version</button><button className="quiet" onClick={compare}>Compare with remembered</button></div>
            <form onSubmit={(e) => { e.preventDefault(); run(api(`/api/git-diff?old=${encodeURIComponent(revs)}`), (r) => { mark("added", r.added_nodes, r.added_edges); setMessage(`Since ${revs}\nAdded:\n${r.added_nodes.join("\n") || "none"}\nRemoved:\n${r.removed_nodes.join("\n") || "none"}`); }); }}><input aria-label="Older Git revision" value={revs} onChange={(e) => setRevs(e.target.value)} /><button>Compare Git versions</button></form>
            <label>Check an old diagram<input type="file" accept=".mmd,.md,.txt" onChange={(e) => drift(e.target.files[0])} /></label></>}
          {review && <div className="review">
            <p><b>{review.title}</b> <span className={"badge " + (review.verified ? "ok" : review.verified === false ? "bad" : "")}>{review.verified ? `Passes ${review.checker}` : review.verified === false ? `Fails ${review.checker}` : "Not compiler-checked"}</span></p>
            <DiffView before={review.before} after={review.after} />
            {review.notes?.length > 0 && <ul>{review.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
            {review.verified === false && <pre>{review.log}</pre>}
            {review.kind === "convert" && node && <><textarea aria-label="Test input" placeholder="Test input (optional)" value={stdin} onChange={(e) => setStdin(e.target.value)} />
              <button onClick={() => confirm("This runs the original and converted code on your computer. Continue?") && run(post("/api/behave", { file: node.file, name: review.file, code: review.after, stdin }), (r) => setMessage(`${r.match ? "Outputs match" : r.match === false ? "Outputs differ" : "Could not run"}\nOriginal:\n${r.original}\nConverted:\n${r.converted}`))}>Check both give the same output</button></>}
            <div className="row">{review.kind === "fix" ? <button disabled={review.before === review.after} onClick={accept}>Accept</button> : <button onClick={saveConverted}>Download {review.file}</button>}<button className="quiet" onClick={() => setReview(null)}>{review.kind === "fix" ? "Reject" : "Close"}</button></div></div>}
          {message && <pre aria-live="polite">{message}</pre>}
        </div>
        {node && !review && <div className="code"><small>{node.file}:{node.line}</small><CodeView key={node.file} value={source} ed={editor} onReady={reveal} onPick={pick} /></div>}
        <footer><button className="quiet" disabled={at === 0} onClick={() => go(STEPS[at - 1][0])}>Back</button><span className="route" aria-label={`Step ${at + 1} of ${STEPS.length}`}>{STEPS.map(([k, l], i) => <button key={k} title={l} aria-label={l} className={i <= at ? "done" : ""} aria-current={i === at} disabled={!data && k !== "load"} onClick={() => go(k)} />)}</span><button disabled={at === STEPS.length - 1 || !data} onClick={() => go(STEPS[at + 1][0])}>Next</button></footer>
      </aside>
    </main>
  );
}

createRoot(document.getElementById("root")).render(<App />);
