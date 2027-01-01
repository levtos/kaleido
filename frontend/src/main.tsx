import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { DesignProvider, ToastProvider } from "@kaleido/design-system";
import { createRoot } from "react-dom/client";
import { initAppearance, useLook } from "./appearance";
import { App } from "./shell";
import "./style.css";

function Root() {
  const { resolved } = useLook();
  return (
    <DesignProvider scheme={resolved}>
      <ToastProvider>
        <App />
      </ToastProvider>
    </DesignProvider>
  );
}

document.documentElement.classList.add("kd-root");
initAppearance();
const element = document.getElementById("root");
if (element)
  createRoot(element).render(
    <QueryClientProvider client={new QueryClient()}>
      <Root />
    </QueryClientProvider>,
  );
