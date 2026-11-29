import * as Menu from "@radix-ui/react-dropdown-menu";
import { NavLink, Outlet } from "react-router";

import { label } from "../lib/format";
import { Search } from "./Search";
import { can, useMeta, useOpenAlerts, useSession, useSignOut } from "./session";
import { useTheme, type Theme } from "./theme";

interface Page {
  to: string;
  name: string;
  needs: string;
}

const PAGES: Page[] = [
  { to: "/", name: "Today", needs: "view_today" },
  { to: "/portfolio", name: "Portfolio", needs: "view_portfolio" },
  { to: "/accounts", name: "Accounts", needs: "view_accounts" },
  { to: "/health", name: "Health", needs: "view_health" },
  { to: "/reports", name: "Reports", needs: "view_reports" },
  { to: "/systems", name: "Systems", needs: "view_systems" },
  { to: "/alerts", name: "Alerts", needs: "ack_alert" },
  { to: "/drills", name: "Drills", needs: "view_systems" },
  { to: "/chaos", name: "Chaos", needs: "use_chaos" },
];

const THEMES: { value: Theme; name: string }[] = [
  { value: "system", name: "Match the system" },
  { value: "light", name: "Light" },
  { value: "dark", name: "Dark" },
];

/** The frame around every page: where you are, who you are, and the line that says the
 * data is not real. */
export function Shell() {
  const session = useSession();
  const meta = useMeta();
  const signOut = useSignOut();
  const [theme, setTheme] = useTheme();
  const me = session.data;
  const openAlerts = useOpenAlerts(can(me, "ack_alert")).data?.length ?? 0;

  return (
    <div className="shell">
      <a className="skip" href="#main">
        Skip to the page
      </a>
      <header className="rail">
        <div className="rail__brand">
          <span className="rail__name">Callboard</span>
          <span className="rail__agency">{meta.data?.agency ?? "Kestrel Lane Creators"}</span>
        </div>
        <nav className="rail__nav" aria-label="Pages">
          <ul>
            {PAGES.filter((page) => can(me, page.needs)).map((page) => (
              <li key={page.to}>
                <NavLink
                  to={page.to}
                  end={page.to === "/"}
                  className={({ isActive }) => `rail__link${isActive ? " rail__link--here" : ""}`}
                >
                  {page.name}
                  {page.to === "/alerts" && openAlerts > 0 && (
                    <span className="rail__count mono">
                      {openAlerts}
                      <span className="sr-only"> open</span>
                    </span>
                  )}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <p className="rail__notice">{meta.data?.notice ?? "Demo data. Fictional agency."}</p>
        {me && (
          <Menu.Root>
            <Menu.Trigger className="rail__person">
              <span className="rail__person-name">{me.name}</span>
              <span className="muted">{label(me.role)}</span>
            </Menu.Trigger>
            <Menu.Portal>
              <Menu.Content className="menu" align="start" sideOffset={6}>
                <Menu.Label className="menu__label">Theme</Menu.Label>
                <Menu.RadioGroup
                  value={theme}
                  onValueChange={(value) => setTheme(value as Theme)}
                >
                  {THEMES.map((option) => (
                    <Menu.RadioItem key={option.value} value={option.value} className="menu__item">
                      <Menu.ItemIndicator className="menu__check">
                        <svg viewBox="0 0 12 12" aria-hidden="true">
                          <path
                            d="M2 6.5 4.75 9 10 3"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2"
                          />
                        </svg>
                      </Menu.ItemIndicator>
                      {option.name}
                    </Menu.RadioItem>
                  ))}
                </Menu.RadioGroup>
                <Menu.Separator className="menu__rule" />
                <Menu.Item className="menu__item" onSelect={() => void signOut()}>
                  Sign out
                </Menu.Item>
              </Menu.Content>
            </Menu.Portal>
          </Menu.Root>
        )}
      </header>
      <div className="shell__body">
        <div className="topbar">
          <Search />
        </div>
        <main id="main" className="page" tabIndex={-1}>
          <Outlet />
        </main>
        <footer className="foot muted">
          <span>Days follow New York time. Rules are checked every minute.</span>
          {meta.data && (
            <span className="mono">
              {meta.data.version} at {meta.data.commit.slice(0, 7)}
            </span>
          )}
        </footer>
      </div>
    </div>
  );
}
