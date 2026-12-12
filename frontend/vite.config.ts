import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig, type Plugin } from "vite";

// Extra entry points become public facades into the same module graph as the shell.
const facades = {
  react: "src/bridge-react.ts",
  "react/jsx-runtime": "src/bridge-jsx.ts",
  "@kaleido/design-system": "src/bridge-kit.ts",
};
const version = JSON.parse(
  readFileSync(resolve(import.meta.dirname, "../packages/design-system/package.json"), "utf8"),
).version;
function sharedImports(): Plugin {
  return {
    name: "kaleido-plugin-imports",
    transformIndexHtml(html, context) {
      const imports: Record<string, string> = {};
      for (const [name, path] of Object.entries(facades)) {
        const chunk = Object.values(context.bundle ?? {}).find(
          (item) =>
            item.type === "chunk" &&
            item.isEntry &&
            item.facadeModuleId?.replaceAll("\\", "/").endsWith("/" + path),
        );
        if (!chunk && context.bundle) throw Error(`Missing plugin facade for ${name}`);
        imports[name] = "./" + (chunk?.fileName ?? path);
      }
      return html.replace(
        "<head>",
        `<head>\n    <script type="importmap">${JSON.stringify({ imports })}</script>`,
      );
    },
  };
}

export default defineConfig({
  base: "./",
  define: { __KALEIDO_KIT_VERSION__: JSON.stringify(version) },
  build: {
    rolldownOptions: {
      preserveEntrySignatures: "strict",
      input: ["index.html", ...Object.values(facades)],
    },
  },
  optimizeDeps: {
    include: [
      "@base-ui/react/button",
      "@base-ui/react/input",
      "@base-ui/react/switch",
      "@base-ui/react/checkbox",
      "@base-ui/react/radio",
      "@base-ui/react/slider",
      "@base-ui/react/separator",
      "@base-ui/react/combobox",
      "@base-ui/react/tabs",
      "@base-ui/react/radio-group",
      "@base-ui/react/alert-dialog",
      "@base-ui/react/dialog",
      "@base-ui/react/menu",
      "@base-ui/react/tooltip",
      "@base-ui/react/toast",
      "lucide-react",
    ],
  },
  plugins: [react(), tailwindcss(), sharedImports()],
});
