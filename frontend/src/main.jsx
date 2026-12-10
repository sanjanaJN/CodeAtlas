import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import cytoscape from "cytoscape";
import Editor from "@monaco-editor/react";
import svg from "cytoscape-svg";
import { create } from "zustand";
import "./style.css";

cytoscape.use(svg);
const useStore = create((set) => ({ selected: null, select: (selected) => set({ selected }) }));
const COLORS = { cobol: "#FF6B58", fortran: "#FFA08F", python: "#8FC1E8", java: "#F4EDE0", sql: "#9FD3A8" };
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
  const { selected, select } = useStore();
  const box = useRef(), cy = useRef(), editor = useRef();
  const node = data?.nodes.find((n) => n.id === selected);
  latest.current = { data, node };
  const run = (promise, then) => promise.then(then).catch((e) => setMessage(e.message));
  const open = (d) => { select(null); setChart(null); setGroup(""); setView("calls"); setData(d); setMessage(`${d.files} files, ${d.lines} lines, ${d.nodes.length} nodes. ${d.errors.join("; ")}`); };
  const highlight = (ids) => {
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
    cy.current = cytoscape({
      container: box.current,
      elements: [
        ...nodes.map((n) => ({ data: { ...n, weight: view === "hotspots" ? 25 + degree(n.id) * 12 : 30, parent: arch && n.id !== n.file && files.has(n.file) ? n.file : undefined } })),
        ...edges.map((e) => ({ data: e })),
      ],
      layout: { name: arch ? "cose" : "breadthfirst", directed: true, padding: 30, animate: false },
      style: [
        { selector: "node", style: { label: "data(name)", shape: "round-rectangle", color: "#F4EDE0", "font-size": 11, "background-color": (n) => COLORS[n.data("lang")] || "#c9b8e8", width: "data(weight)", height: "data(weight)" } },
        { selector: ":parent", style: { "background-opacity": 0.12, "text-valign": "top" } },
        { selector: "edge", style: { width: 1.5, label: "data(type)", "font-size": 8, color: "#aab", "curve-style": "bezier", "target-arrow-shape": "triangle" } },
        { selector: ".dim", style: { opacity: 0.15 } },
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
  }, [data, view, lang, group, chart]);

  useEffect(() => {
    if (!node) { setSource(""); return; }
    run(api(`/api/source?file=${encodeURIComponent(node.file)}`), (r) => setSource(r.text));
    run(api(`/api/impact?id=${encodeURIComponent(node.id)}`), (r) => {
      let seen = cy.current.getElementById(node.id), up = seen, down = seen;
      for (let i = 0; i < depth && i < 50; i++) { up = up.union(up.incomers("node")); down = down.union(down.outgoers("node")); }
      if (seen.length) highlight(up.union(down).map((n) => n.id()));
    });
  }, [selected, depth]);

  const reveal = () => {
    if (!editor.current || !node) return;
    editor.current.revealLineInCenter(node.line);
    editor.current.setSelection({ startLineNumber: node.line, startColumn: 1, endLineNumber: node.end + 1, endColumn: 1 });
  };
  useEffect(reveal, [source]);

  const track = (ed) => ed.onDidChangeCursorPosition((e) => {
    if (e.source === "api" || e.reason !== 3) return;
    const { data, node } = latest.current, line = e.position.lineNumber;
    const hit = data.nodes.filter((n) => n.file === node?.file && n.line <= line && n.end >= line)
      .sort((a, b) => a.end - a.line - (b.end - b.line))[0];
    if (hit) { cy.current.elements().unselect(); cy.current.getElementById(hit.id).select(); }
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
      (r) => { setMessage(r.answer); highlight(r.highlight); });
  };
  const png = () => Object.assign(document.createElement("a"), { href: cy.current.png({ full: true, scale: 2, bg: "#142130" }), download: "codeatlas.png" }).click();
  const search = (text) => {
    const found = text && cy.current.nodes().filter((n) => n.data("name").toLowerCase().includes(text.toLowerCase()));
    highlight(found ? found.map((n) => n.id()) : []);
  };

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
        <Editor height="55%" theme="vs-dark" path={node?.file} value={source} options={{ readOnly: true, minimap: { enabled: false } }}
          onMount={(ed) => { editor.current = ed; track(ed); reveal(); }} />
        <form onSubmit={ask}>
          <input aria-label="Question" placeholder="What breaks if I change INTEREST?" value={question} onChange={(e) => setQuestion(e.target.value)} />
          <button>Ask</button>
        </form>
        <pre aria-live="polite">{message}</pre>
      </aside>
    </main>
  );
}

createRoot(document.getElementById("root")).render(<App />);
