// WebGL rendering for very large graphs (thousands of nodes) with Sigma.js + graphology.
import Graph from "graphology";
import Sigma from "sigma";
import forceAtlas2 from "graphology-layout-forceatlas2";

export function drawLarge(container, nodes, edges, onSelect, colors) {
  const g = new Graph({ multi: true });
  nodes.forEach((n) => g.addNode(n.id, { label: n.name, x: Math.random(), y: Math.random(), size: 3, color: colors[n.lang] || "#c9b8e8" }));
  edges.forEach((e) => g.hasNode(e.source) && g.hasNode(e.target) && g.addEdge(e.source, e.target, { size: 0.5, color: "#55667788" }));
  forceAtlas2.assign(g, { iterations: 80, settings: forceAtlas2.inferSettings(g) });
  const r = new Sigma(g, container, { labelRenderedSizeThreshold: 8, labelColor: { color: "#F4EDE0" } });
  r.on("clickNode", ({ node }) => onSelect(node));
  return () => r.kill();
}
