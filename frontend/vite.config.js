export default {
  esbuild: { jsx: "automatic" },
  server: { host: true, proxy: { "/api": process.env.API_URL || "http://localhost:8000" } }
};
