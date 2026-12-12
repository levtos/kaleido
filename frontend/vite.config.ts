import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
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
  plugins: [react(), tailwindcss()],
});
