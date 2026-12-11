import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import cytoscape from "cytoscape";
import Editor, { DiffEditor } from "@monaco-editor/react";
import svg from "cytoscape-svg";
import { create } from "zustand";
import { jsPDF } from "jspdf";
import { drawLarge } from "./large.js";
import "./style.css";

const LARGE = 1500;

cytoscape.use(svg);
const useStore = create((set) => ({ selected: null, select: (selected) => set({ selected }) }));
const COLORS = { cobol: "#FF6B58", fortran: "#FFA08F", python: "#8FC1E8", java: "#F4EDE0", sql: "#9FD3A8", javascript: "#F2D57E", typescript: "#7FA7E0", go: "#7FD6D6", basic: "#D9A2C9", pascal: "#B7C98A" };
const api = async (url, options) => {
  const r = await fetch(url, options);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Is the backend running?");
  return r.json();
};

function App() {
  const [data, setData] = useState(null), [source, setSource] = useState(""), [message, setMessage] = useState("");
  const [question, setQuestion] = useState(""), [view, setView] = useState("calls");
  const [group, setGroup] = useState(""), [depth, setDepth] = useState(99), [mini, setMini] = useState(null), [chart, setChart] = useState(null);
  const [lang, setLang] = useState("all"), [repo, setRepo] = useState(""), latest = useRef({});
  const [tab, setTab] = useState("ask"), [problems, setProblems] = useState([]), [review, setReview] = useState(null), [busy, setBusy] = useState("");
  const [theme, setTheme] = useState(localStorage.getItem("theme") || "dark"), [steps, setSteps] = useState([]), [sim, setSim] = useState(null);
  const [flowText, setFlowText] = useState(""), [rulesText, setRulesText] = useState(""), [comments, setComments] = useState({}), [note, setNote] = useState("");
  const [views, setViews] = useState(() => JSON.parse(localStorage.getItem("views") || "{}"));
  const [targets, setTargets] = useState({ targets: {}, order: [] }), [target, setTarget] = useState(""), goto = useRef(null);
  const { selected, select } = useStore();
  const box = useRef(), cy = useRef(), editor = useRef();
  const node = data?.nodes.find((n) => n.id === selected);
  latest.current = { data, node };
  const run = (promise, then) => promise.then(then).catch((e) => setMessage(e.message));
  const open = (d) => { select(null); setChart(null); setGroup(""); setView("calls"); setData(d); setMessage(`${d.files} files, ${d.lines} lines, ${d.nodes.length} nodes. ${d.errors.join("; ")}`);
    setReview(null); run(api("/api/problems"), setProblems); run(api("/api/convert/targets"), setTargets); };
  const jumpTo = (file, line) => { goto.current = line; if (selected === file) reveal(); else select(file); };
  const post = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const fix = (p) => { setBusy("Checking fix..."); run(post("/api/fix", p).finally(() => setBusy("")), (r) => setReview({ ...r, title: `Fix: ${p.message}`, kind: "fix" })); };
  const accept = () => run(post("/api/fix/accept", { file: review.file, text: review.after }), (d) => { open(d); setTab("problems"); });
  const convert = () => { setBusy("Converting and compiling..."); run(post("/api/convert", { file: node.file, target }).finally(() => setBusy("")),
    (r) => setReview({ ...r, before: source, after: r.code, title: `${node.file} to ${r.file}`, kind: "convert" })); };
  const saveConverted = () => Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([review.after])), download: review.file }).click();
  const highlight = (ids) => {
    if (!cy.current) return;
    const all = cy.current.elements().removeClass("dim");
    if (!ids.length) return;
    const keep = all.nodes().filter((n) => ids.includes(n.id()));
    all.difference(keep.union(keep.edgesWith(keep))).addClass("dim");
  };

  useEffect(() => { run(api("/api/sample"), open); }, []);

  const folder = (n) => n.file.includes("/") ? n.file.slice(0, n.file.lastIndexOf("/")) : "(root)";

  useEffect(() => {
    if (!data || (view === "flow" && !chart)) return;
    const flowing = view === "flow", arch = view === "architecture", grouped = view === "groups";
    let nodes = flowing ? chart.nodes : data.nodes.filter((n) => (lang === "all" || n.lang === lang) &&
      (view === "files" ? n.kind === "file" : arch || n.kind !== "file" || n.file.match(/\.(cpy|inc)$/)));
    let edges = flowing ? chart.edges : data.edges.filter((e) => e.type !== "contains");
    const alias = {};
    if (view === "files") data.nodes.forEach((n) => { alias[n.id] = n.file; });
    if (grouped) {
      nodes.forEach((n) => { if (folder(n) !== group) alias[n.id] = "dir:" + folder(n); });
      const closed = [...new Set(Object.values(alias))].map((id) => ({ id, name: "[+] " + id.slice(4), lang: "config" }));
      nodes = [...nodes.filter((n) => !alias[n.id]), ...closed];
    }
    const ids = new Set(nodes.map((n) => n.id)), files = new Set(data.nodes.filter((n) => n.kind === "file").map((n) => n.id));
    edges = edges.map((e, i) => ({ ...e, id: "x" + i, source: alias[e.source] || e.source, target: alias[e.target] || e.target }))
      .filter((e) => ids.has(e.source) && ids.has(e.target) && (flowing || e.source !== e.target));
    const degree = (id) => edges.filter((e) => e.source === id || e.target === id).length;
    if (!flowing && nodes.length > LARGE) { setMini(null); cy.current = null; return drawLarge(box.current, nodes, edges, select, COLORS); }
    cy.current = cytoscape({
      container: box.current, hideEdgesOnViewport: nodes.length > 500, textureOnViewport: nodes.length > 500,
      elements: [
        ...nodes.map((n) => ({ data: { ...n, weight: view === "hotspots" ? 25 + degree(n.id) * 12 : 30, parent: arch && n.id !== n.file && files.has(n.file) ? n.file : undefined } })),
        ...edges.map((e) => ({ data: e })),
      ],
      layout: { name: arch ? "cose" : "breadthfirst", directed: true, padding: 30, animate: false },
      style: [
        { selector: "node", style: { label: "data(name)", shape: "round-rectangle", color: theme === "light" ? "#1C2733" : "#F4EDE0", "font-size": 11, "min-zoomed-font-size": 7, "background-color": (n) => COLORS[n.data("lang")] || "#c9b8e8", width: "data(weight)", height: "data(weight)" } },
        { selector: ":parent", style: { "background-opacity": 0.12, "text-valign": "top" } },
        { selector: 'node[kind = "if"], node[kind = "loop"]', style: { shape: "diamond", width: 46, height: 46 } },
        { selector: 'node[kind = "start"], node[kind = "end"], node[kind = "return"]', style: { shape: "ellipse" } },
        { selector: 'node[kind = "io"]', style: { shape: "rhomboid" } },
        { selector: 'edge[confidence = "low"]', style: { "line-style": "dashed", opacity: 0.6 } },
        { selector: "edge", style: { width: 1.5, label: "data(type)", "font-size": 8, color: "#aab", "curve-style": "bezier", "target-arrow-shape": "triangle" } },
        { selector: ".dim", style: { opacity: 0.15 } },
        { selector: "node.added", style: { "border-width": 3, "border-color": "#9FD3A8" } },
        { selector: "edge.added", style: { "line-color": "#9FD3A8", "target-arrow-color": "#9FD3A8", width: 3 } },
        { selector: "edge.bad", style: { "line-color": "#FF4D3D", "target-arrow-color": "#FF4D3D", width: 3 } },
        { selector: "node.current", style: { "border-width": 5, "border-color": "#F2D57E" } },
        { selector: "node:selected", style: { "border-width": 3, "border-color": "#fff" } },
      ],
    });
    if (view === "data") {
      const tables = cy.current.nodes('[kind = "table"]');
      cy.current.elements().difference(tables.union(tables.predecessors())).remove();
      cy.current.layout({ name: "breadthfirst", directed: true }).run();
    }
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
  }, [data, view, lang, group, chart, theme]);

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

  const track = (ed) => ed.onDidChangeCursorPosition((e) => {
    if (e.source === "api" || e.reason !== 3) return;
    const { data, node } = latest.current, line = e.position.lineNumber;
    const hit = data.nodes.filter((n) => n.file === node?.file && n.line <= line && n.end >= line)
      .sort((a, b) => a.end - a.line - (b.end - b.line))[0];
    if (hit && cy.current) { cy.current.elements().unselect(); cy.current.getElementById(hit.id).select(); }
  });
  const save = () => Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([cy.current.svg({ full: true, bg: "#142130" })], { type: "image/svg+xml" })), download: "codeatlas.svg" }).click();
  const github = (e) => {
    e.preventDefault(); setMessage("Downloading repository...");
    run(api("/api/github", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: repo }) }), open);
  };
  const flow = (id) => run(api(`/api/flow?id=${encodeURIComponent(id)}`), (r) => { select(id); setChart(r); setView("flow"); });
  const explain = () => run(api(`/api/summary?id=${encodeURIComponent(selected)}`), (r) => setMessage(r.answer));
  const jump = (e) => {
    const r = e.currentTarget.getBoundingClientRect(), { all } = mini, c = cy.current;
    const x = all.x1 + (e.clientX - r.left) / r.width * all.w, y = all.y1 + (e.clientY - r.top) / r.height * all.h;
    c.pan({ x: c.width() / 2 - x * c.zoom(), y: c.height() / 2 - y * c.zoom() });
  };
  const report = () => setMessage(`Cycles:\n${data.report.cycles.map((c) => c.join(" > ")).join("\n") || "none"}\n\nNo caller found (may be entry points):\n${data.report.uncalled.join("\n") || "none"}`);
  const upload = (file) => {
    if (!file) return;
    const body = new FormData(); body.append("file", file);
    run(api("/api/upload", { method: "POST", body }), open);
  };
  const ask = (e) => {
    e.preventDefault();
    run(api("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, node: selected }) }),
      (r) => { setMessage(r.answer); highlight(r.highlight); setSteps(r.steps || []); });
  };
  const png = () => Object.assign(document.createElement("a"), { href: cy.current.png({ full: true, scale: 2, bg: "#142130" }), download: "codeatlas.png" }).click();
  const search = (text) => {
    const found = text && cy.current.nodes().filter((n) => n.data("name").toLowerCase().includes(text.toLowerCase()));
    highlight(found ? found.map((n) => n.id()) : []);
  };

  useEffect(() => { document.body.className = theme; localStorage.setItem("theme", theme); }, [theme]);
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
  const pdf = () => { const c = cy.current; if (!c) return setMessage("PDF export needs the standard (non-WebGL) view");
    const img = c.png({ full: true, scale: 2, bg: theme === "light" ? "#ffffff" : "#142130" }), bb = c.elements().boundingBox();
    const doc = new jsPDF({ orientation: bb.w > bb.h ? "landscape" : "portrait", unit: "pt", format: "a4" }), W = doc.internal.pageSize.getWidth() - 40;
    doc.text(`CodeAtlas: ${view}${node ? " / " + node.name : ""}`, 20, 24); doc.addImage(img, "PNG", 20, 36, W, Math.min(W * bb.h / bb.w, doc.internal.pageSize.getHeight() - 56));
    doc.save("codeatlas.pdf"); };
  const baseline = () => run(post("/api/baseline", {}), (r) => setMessage(`Baseline saved (${r.saved} nodes). Load the newer version, then press Compare.`));
  const compare = () => run(api("/api/diff"), (r) => { mark("added", r.added_nodes, r.added_edges);
    setTab("ask"); setMessage(`Added nodes (green): ${r.added_nodes.length}\nAdded links: ${r.added_edges.length}\nRemoved nodes:\n${r.removed_nodes.join("\n") || "none"}\nRemoved links:\n${r.removed_edges.map((e) => e.join(" -> ")).join("\n") || "none"}`); });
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

  return (
    <main>
      <header>
        <h1>CodeAtlas</h1>
        <label>Project zip <input type="file" accept=".zip" onChange={(e) => upload(e.target.files[0])} /></label>
        <select aria-label="View" value={view} onChange={(e) => setView(e.target.value)}>
          <option value="groups">Application (grouped)</option><option value="calls">Function calls</option><option value="flow" disabled={!chart}>Statement control flow</option><option value="data">Data flow to tables</option><option value="hotspots">Hotspots</option><option value="architecture">Architecture</option><option value="files">Module (files)</option>
        </select>
        <select aria-label="Language" value={lang} onChange={(e) => setLang(e.target.value)}>
          {["all", ...Object.keys(COLORS)].map((l) => <option key={l}>{l}</option>)}
        </select>
        <form onSubmit={github}><input aria-label="GitHub URL" placeholder="https://github.com/owner/repo" value={repo} onChange={(e) => setRepo(e.target.value)} /><button>Import</button></form>
        <button onClick={report} disabled={!data}>Cycles and dead code</button>
        <button onClick={() => flow(selected)} disabled={!selected}>Control flow</button>
        <button onClick={explain} disabled={!selected}>Explain node</button>
        <select aria-label="Depth" value={depth} onChange={(e) => setDepth(+e.target.value)}>
          {[1, 2, 3, 99].map((d) => <option key={d} value={d}>{d === 99 ? "All depths" : "Depth " + d}</option>)}
        </select>
        <a href="/api/doc">Export Markdown</a>
        <button onClick={save}>Export SVG</button>
        <input aria-label="Search nodes" placeholder="Search nodes" onChange={(e) => search(e.target.value)} />
        <button onClick={png}>Export PNG</button>
        <a href="/api/export">Export HTML</a>
        <a href="/api/export/mermaid">Mermaid</a>
        <a href="/api/export/plantuml">PlantUML</a>
        <a href="/api/download">Download fixed project</a>
        <button onClick={pdf}>Export PDF</button>
        <button onClick={baseline}>Save baseline</button><button onClick={compare}>Compare with baseline</button>
        <label>Check old diagram <input type="file" accept=".mmd,.md,.txt" onChange={(e) => drift(e.target.files[0])} /></label>
        <select aria-label="Saved views" value="" onChange={(e) => loadView(e.target.value)}>
          <option value="">Saved views</option>{Object.keys(views).map((v) => <option key={v}>{v}</option>)}</select>
        <button onClick={saveView}>Save view</button><button onClick={share}>Copy link</button>
        <button onClick={() => setTheme(theme === "light" ? "dark" : "light")}>{theme === "light" ? "Dark" : "Light"} theme</button>
      </header>
      <section>
        <nav aria-label="Breadcrumbs">
          <button onClick={() => { setGroup(""); setView("groups"); }}>Application</button>
          <button onClick={() => setView("files")}>Modules</button>
          <button onClick={() => setView("calls")}>Functions</button>
          {node && <span>{node.file} / {node.name}</span>}
        </nav>
        <div ref={box} className="graph" />
        {mini && <svg className="mini" aria-label="Minimap" onClick={jump} viewBox={`${mini.all.x1} ${mini.all.y1} ${mini.all.w} ${mini.all.h}`} preserveAspectRatio="none">
          <image href={mini.src} x={mini.all.x1} y={mini.all.y1} width={mini.all.w} height={mini.all.h} preserveAspectRatio="none" />
          <rect x={mini.v.x1} y={mini.v.y1} width={mini.v.w} height={mini.v.h} fill="none" stroke="#FF6B58" vectorEffect="non-scaling-stroke" />
        </svg>}
      </section>
      <aside>
        <h2>{node ? `${node.file}:${node.line}` : "Select a node to see its source"}</h2>
        {review ? <div className="review">
          <p><b>{review.title}</b> <span className={"badge " + (review.verified ? "ok" : review.verified === false ? "bad" : "")}>
            {review.verified ? `Passes ${review.checker}` : review.verified === false ? `Fails ${review.checker}` : "Not checked: no compiler installed"}</span></p>
          <DiffEditor height="45vh" theme={theme === "light" ? "vs" : "vs-dark"} original={review.before} modified={review.after} options={{ readOnly: true, renderSideBySide: false }} />
          {review.notes?.length > 0 && <ul>{review.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
          {review.verified === false && <pre>{review.log}</pre>}
          {review.kind === "fix" ? <><button onClick={accept}>Accept</button><button onClick={() => setReview(null)}>Reject</button></>
            : <><button onClick={saveConverted}>Download {review.file}</button><button onClick={() => setReview(null)}>Close</button></>}
        </div> :
        <Editor height="55%" theme={theme === "light" ? "vs" : "vs-dark"} path={node?.file} value={source} options={{ readOnly: true, minimap: { enabled: false } }}
          onMount={(ed) => { editor.current = ed; track(ed); reveal(); }} />}
        <div role="tablist" className="tabs">
          {[["ask", "Ask"], ["links", `Connections (${links.length})`], ["problems", `Problems (${problems.length})`], ["impact", "Impact"], ["convert", "Convert"]].map(([k, l]) =>
            <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}>{l}</button>)}
        </div>
        {busy && <p>{busy}</p>}
        {tab === "links" && node && <form onSubmit={comment}><input aria-label="Comment" placeholder={`Comment on ${node.name}`} value={note} onChange={(e) => setNote(e.target.value)} /><button>Add</button></form>}
        {tab === "links" && node && (comments[node.id] || []).map((c, i) => <p key={i} className="comment">{c}</p>)}
        {tab === "links" && <ul className="list">{!node && <li>Select a node to see why it is connected.</li>}
          {links.map((e) => <li key={e.id} onClick={() => jumpTo(e.file, e.line)}>
            <b>{nameOf(e.source)} to {nameOf(e.target)}</b>: {e.reason} <span className={"conf " + e.confidence}>{e.confidence}</span>
            <code>{e.file}:{e.line} {e.snippet}</code></li>)}</ul>}
        {tab === "problems" && <form onSubmit={(e) => { e.preventDefault(); applyRules(); }}>
          <textarea aria-label="Architecture rules" rows={2} placeholder={"Architecture rules, one per line:\nui -> db"} value={rulesText} onChange={(e) => setRulesText(e.target.value)} />
          <button>Check rules</button></form>}
        {tab === "problems" && <ul className="list">{problems.length === 0 && <li>No problems found.</li>}
          {problems.map((p, i) => <li key={i} className={p.severity}>
            <span onClick={() => jumpTo(p.file, p.line)}><b>{p.file}:{p.line}</b> {p.message}<br /><small>{p.fix}</small></span>
            {p.severity !== "info" && <button onClick={() => fix(p)}>Fix</button>}</li>)}</ul>}
        {tab === "convert" && <div className="list">
          {!node ? <p>Select a file or symbol, then pick a target language.</p> : langTargets.length === 0 ? <p>No conversion for {node.lang} yet.</p> : <>
            <select aria-label="Target language" value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="">Convert {node.file} to...</option>{langTargets.map((t) => <option key={t}>{t}</option>)}</select>
            <button disabled={!target} onClick={convert}>Convert and compile</button></>}
          <p><small>Folder order (dependencies first): {targets.order.join(", ")}</small></p></div>}
        {tab === "ask" && <form onSubmit={ask}>
          <input aria-label="Question" placeholder="What breaks if I change INTEREST?" value={question} onChange={(e) => setQuestion(e.target.value)} />
          <button>Ask</button>
        </form>}
        {tab === "ask" && <div className="row">
          {steps.length > 1 && <button onClick={play}>Play trace ({steps.length} steps)</button>}
          <button disabled={!selected} onClick={business}>Business rules</button>
          {view === "flow" && chart && <button onClick={toCode}>Flowchart to code</button>}</div>}
        {tab === "ask" && <form onSubmit={(e) => { e.preventDefault(); drawText(); }}>
          <textarea aria-label="Describe a process" rows={3} placeholder={"Describe a process, one step per line:\nread order\nif amount > 1000\n  ask manager\nend"} value={flowText} onChange={(e) => setFlowText(e.target.value)} />
          <button disabled={!flowText.trim()}>Draw flowchart</button></form>}
        {tab === "ask" && <pre aria-live="polite">{message}</pre>}
        {tab === "impact" && <div className="list">
          <button disabled={!selected} onClick={simulate}>Simulate changing {node?.name || "the selected node"}</button>
          {sim && <><p>Tests to run: {sim.tests.join(", ") || "none found"}</p>
            <ul className="list">{sim.items.map((x) => <li key={x.id} onClick={() => jumpTo(x.file, x.line)}><span>{x.name} <small>{x.file}:{x.line}</small></span><b>risk {x.risk}</b></li>)}</ul>
            <button onClick={() => navigator.clipboard?.writeText(sim.summary)}>Copy pull-request summary</button></>}</div>}
      </aside>
    </main>
  );
}

createRoot(document.getElementById("root")).render(<App />);
