import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ToastProvider } from "@kaleido/design-system";
import { createRoot } from "react-dom/client";
import { App } from "./shell";
import "./style.css";

document.documentElement.classList.add("kd-root");
const element = document.getElementById("root");
if (element)
  createRoot(element).render(
    <QueryClientProvider client={new QueryClient()}>
      <ToastProvider>
        <App />
      </ToastProvider>
    </QueryClientProvider>,
  );
