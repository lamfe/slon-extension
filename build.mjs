// Bundles src/ into dist/extension and packs it as dist/slon.xpi.
import { build } from "esbuild";
import { execFileSync } from "node:child_process";
import { cp, mkdir, readdir, rm } from "node:fs/promises";

const out = "dist/extension";
await rm("dist", { recursive: true, force: true });
await mkdir(out, { recursive: true });

// SingleFile parts that only matter for ZIP output and for naming downloaded
// files. Slon does neither, and this script is injected into every saved page.
const stubs = {
  "compression/compression.js": "export const PROCESS_OPTION_NAMES = [];",
  "vendor/zip/zip.js": "export {};",
  "modules/public-suffixes.js": "export const PUBLIC_SUFFIXES = new Set();",
  "modules/emoji-names.js": "export const EMOJI_NAMES = {};",
};
const dropUnused = {
  name: "drop-unused",
  setup({ onLoad }) {
    onLoad({ filter: /single-file-core.*\.js$/ }, ({ path }) => {
      const stub = Object.keys(stubs).find((suffix) => path.endsWith(`/${suffix}`));
      return stub && { contents: stubs[stub], loader: "js" };
    });
  },
};
const common = { bundle: true, outdir: out, target: "firefox128", charset: "utf8", legalComments: "eof" };
await Promise.all([
  build({ ...common, format: "iife", plugins: [dropUnused], entryPoints: ["src/background.js", "src/capture.js"] }),
  build({ ...common, format: "esm", entryPoints: ["src/viewer.js", "src/popup.js", "src/options.js"] }),
  ...["manifest.json", "icon.svg", "ui.css", "viewer.html", "popup.html", "options.html"].map((file) => cp(`src/${file}`, `${out}/${file}`)),
  cp("LICENSE", `${out}/LICENSE`),
]);
const files = (await readdir(out)).sort();
execFileSync("python3", ["-m", "zipfile", "-c", "../slon.xpi", ...files], { cwd: out });
console.log(`dist/slon.xpi: ${files.join(", ")}`);
