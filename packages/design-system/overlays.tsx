import { AlertDialog } from "@base-ui/react/alert-dialog";
import { Dialog as BaseDialog } from "@base-ui/react/dialog";
import { Menu } from "@base-ui/react/menu";
import { Tooltip as Tip } from "@base-ui/react/tooltip";
import { Toast } from "@base-ui/react/toast";
import { X } from "lucide-react";
import { useId, type ReactElement, type ReactNode } from "react";
import { Button, IconButton } from "./controls";

export function Tooltip({
  label,
  children,
  side = "top",
}: {
  label: string;
  children: ReactElement;
  side?: "top" | "right" | "bottom" | "left";
}) {
  const id = useId();
  return (
    <Tip.Root>
      <Tip.Trigger aria-describedby={id} render={children} delay={300} />
      <Tip.Portal>
        <Tip.Positioner className="kd-positioner" side={side} sideOffset={8}>
          <Tip.Popup role="tooltip" id={id} className="kd-tooltip">
            {label}
          </Tip.Popup>
        </Tip.Positioner>
      </Tip.Portal>
    </Tip.Root>
  );
}
export function DropdownMenu({
  trigger,
  items,
}: {
  trigger: ReactElement;
  items: { label: string; icon?: ReactNode; onClick: () => void; disabled?: boolean }[];
}) {
  return (
    <Menu.Root>
      <Menu.Trigger render={trigger} />
      <Menu.Portal>
        <Menu.Positioner className="kd-positioner" align="end" sideOffset={4}>
          <Menu.Popup className="kd-popup">
            {items.map(({ label, icon, ...props }) => (
              <Menu.Item className="kd-option" key={label} {...props}>
                {icon}
                {label}
              </Menu.Item>
            ))}
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}
type DialogProps = { trigger: ReactElement; title: string; description: string };
export function Dialog({
  trigger,
  title,
  description,
  children,
}: DialogProps & { children: ReactNode }) {
  return (
    <BaseDialog.Root>
      <BaseDialog.Trigger render={trigger} />
      <BaseDialog.Portal>
        <BaseDialog.Backdrop className="kd-backdrop" />
        <BaseDialog.Popup className="kd-dialog">
          <BaseDialog.Title>{title}</BaseDialog.Title>
          <BaseDialog.Description>{description}</BaseDialog.Description>
          {children}
          <BaseDialog.Close render={<Button variant="outline" />}>Schließen</BaseDialog.Close>
        </BaseDialog.Popup>
      </BaseDialog.Portal>
    </BaseDialog.Root>
  );
}
export function ConfirmDialog({
  trigger,
  title,
  description,
  confirm,
  onConfirm,
  onClose,
  defaultOpen,
}: DialogProps & {
  confirm: string;
  onConfirm: () => void;
  onClose?: () => void;
  defaultOpen?: boolean;
}) {
  return (
    <AlertDialog.Root
      defaultOpen={defaultOpen}
      onOpenChange={(open) => {
        if (!open) onClose?.();
      }}
    >
      <AlertDialog.Trigger render={trigger} />
      <AlertDialog.Portal>
        <AlertDialog.Backdrop className="kd-backdrop" />
        <AlertDialog.Popup className="kd-dialog">
          <AlertDialog.Title>{title}</AlertDialog.Title>
          <AlertDialog.Description>{description}</AlertDialog.Description>
          <div className="flex flex-wrap justify-end gap-2">
            <AlertDialog.Close render={<Button variant="outline" />}>Abbrechen</AlertDialog.Close>
            <AlertDialog.Close render={<Button variant="destructive" />} onClick={onConfirm}>
              {confirm}
            </AlertDialog.Close>
          </div>
        </AlertDialog.Popup>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
export const useToast = Toast.useToastManager;
function Notifications() {
  const { toasts } = useToast();
  return (
    <Toast.Portal>
      <Toast.Viewport aria-label="Benachrichtigungen" className="kd-toasts">
        {toasts.map((toast) => (
          <Toast.Root key={toast.id} toast={toast} className="kd-toast">
            <Toast.Content>
              <Toast.Title className="font-medium" />
              <Toast.Description className="kd-muted" />
            </Toast.Content>
            <Toast.Close render={<IconButton label="Hinweis schließen" />}>
              <X />
            </Toast.Close>
          </Toast.Root>
        ))}
      </Toast.Viewport>
    </Toast.Portal>
  );
}
export function ToastProvider({ children }: { children: ReactNode }) {
  return (
    <Toast.Provider limit={3}>
      {children}
      <Notifications />
    </Toast.Provider>
  );
}

export function ReviewDialog({
  title,
  children,
  onClose,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
}) {
  return (
    <BaseDialog.Root
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <BaseDialog.Portal>
        <BaseDialog.Backdrop className="kd-backdrop" />
        <BaseDialog.Popup className="kd-dialog" aria-describedby={undefined}>
          <BaseDialog.Title>{title}</BaseDialog.Title>
          {children}
          <BaseDialog.Close render={<Button variant="outline" />}>Schließen</BaseDialog.Close>
        </BaseDialog.Popup>
      </BaseDialog.Portal>
    </BaseDialog.Root>
  );
}
