// PDF.js resolves these auxiliary files by name at render time (CJK fonts and image codecs).
import { createReadStream, existsSync, cpSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const distribution = fileURLToPath(new URL("./node_modules/pdfjs-dist/", import.meta.url));
const directories = ["cmaps", "standard_fonts", "wasm", "iccs"];

export default function pdfAssets() {
  let output;
  return {
    name: "openxiv-pdf-assets",
    configResolved(config) {
      output = resolve(config.root, config.build.outDir, "pdf-assets");
    },
    configureServer(server) {
      server.middlewares.use("/pdf-assets", (req, res, next) => {
        const match = /^\/(\w+)\/([\w.-]+)$/.exec((req.url || "").split("?")[0]);
        if (!match || !directories.includes(match[1]) || match[2].startsWith(".")) return next();
        const path = join(distribution, match[1], match[2]);
        if (!existsSync(path)) return next();
        res.setHeader("Content-Type", path.endsWith(".wasm") ? "application/wasm" :
          path.endsWith(".js") ? "text/javascript" : "application/octet-stream");
        createReadStream(path).on("error", next).pipe(res);
      });
    },
    writeBundle() {
      for (const name of directories) cpSync(join(distribution, name), join(output, name), { recursive: true });
    },
  };
}
