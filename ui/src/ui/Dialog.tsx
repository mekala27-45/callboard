import * as Radix from "@radix-ui/react-dialog";
import type { ReactNode } from "react";

interface DialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  /** One or two sentences on what the form does. Read out when the dialog opens. */
  description: string;
  children: ReactNode;
}

/** A form that needs the whole attention of the person. Escape closes it and changes nothing. */
export function Dialog({ open, onOpenChange, title, description, children }: DialogProps) {
  return (
    <Radix.Root open={open} onOpenChange={onOpenChange}>
      <Radix.Portal>
        <Radix.Overlay className="dialog__veil" />
        <Radix.Content className="dialog">
          <Radix.Title className="dialog__title">{title}</Radix.Title>
          <Radix.Description className="dialog__sub">{description}</Radix.Description>
          {children}
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  );
}
