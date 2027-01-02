import {
  createTheme,
  type CSSVariablesResolver,
  MantineProvider,
} from "@mantine/core";
import type { ReactNode } from "react";

const theme = createTheme({
  fontFamily: "system-ui, sans-serif",
  defaultRadius: "md",
  focusRing: "auto",
});

const schemeVariables = {
  "--mantine-color-body": "var(--background)",
  "--mantine-color-text": "var(--foreground)",
  "--mantine-color-dimmed": "var(--muted-foreground)",
  "--mantine-color-default": "var(--surface)",
  "--mantine-color-default-color": "var(--foreground)",
  "--mantine-color-default-border": "var(--border-strong)",
  "--mantine-color-default-hover": "var(--raised)",
  "--mantine-primary-color-contrast": "var(--primary-foreground)",
};

const variables: CSSVariablesResolver = () => ({
  variables: {
    "--mantine-primary-color-filled": "var(--button)",
    "--mantine-primary-color-filled-hover": "var(--primary-strong)",
    "--mantine-primary-color-light": "var(--primary-soft)",
    "--mantine-primary-color-light-color": "var(--accent-text)",
    "--mantine-primary-color-light-hover": "var(--raised)",
  },
  light: schemeVariables,
  dark: schemeVariables,
});

export function DesignProvider({
  scheme,
  children,
}: {
  scheme: "light" | "dark";
  children: ReactNode;
}) {
  return (
    <MantineProvider theme={theme} forceColorScheme={scheme} cssVariablesResolver={variables}>
      {children}
    </MantineProvider>
  );
}

export {
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Checkbox,
  Drawer,
  Group,
  Menu,
  Modal,
  NativeSelect,
  Paper,
  Progress,
  Radio,
  Select,
  Stack,
  Switch,
  Text,
  TextInput,
  Timeline,
  Title,
  Tooltip,
  UnstyledButton,
} from "@mantine/core";
