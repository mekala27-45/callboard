import { useEffect } from "react";
import type { ReactNode } from "react";

interface PageHeadProps {
  title: string;
  /** One line under the title: the day, the period, what the page covers. */
  children?: ReactNode;
  /** Controls that belong to the whole page. */
  actions?: ReactNode;
}

export function PageHead({ title, children, actions }: PageHeadProps) {
  useEffect(() => {
    document.title = `${title} - Callboard`;
  }, [title]);
  return (
    <div className="pagehead">
      <div>
        <h1>{title}</h1>
        {children && <p className="pagehead__sub">{children}</p>}
      </div>
      {actions && <div className="pagehead__actions">{actions}</div>}
    </div>
  );
}
