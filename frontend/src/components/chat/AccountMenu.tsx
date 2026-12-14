import { ChevronsUpDown, LogOut, Monitor, Moon, Sun } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

import type { ThemeChoice } from "../../hooks/useTheme";
import type { ServerInfo, UserRole } from "../../types/api";

type Status = "checking" | "healthy" | "offline";

interface AccountMenuProps {
  userName: string | null;
  role: UserRole | null;
  status: Status;
  info: ServerInfo | null;
  theme: ThemeChoice;
  onThemeChange: (theme: ThemeChoice) => void;
  onSignOut?: () => void;
  /** Avatar only, for the collapsed sidebar. */
  compact?: boolean;
}

const statusText: Record<Status, string> = {
  checking: "Connecting to the server",
  healthy: "Server connected",
  offline: "Server offline",
};

const themes: Array<{ value: ThemeChoice; label: string; icon: typeof Sun }> = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "Device", icon: Monitor },
];

/** The account button at the foot of the sidebar and its menu. */
export default function AccountMenu({
  userName,
  role,
  status,
  info,
  theme,
  onThemeChange,
  onSignOut,
  compact = false,
}: AccountMenuProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const menuId = useId();

  useEffect(() => {
    if (!open) return;

    function onPointer(event: PointerEvent) {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    }

    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }

    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const name = userName ?? "Guest";
  const roleText = role === "admin" ? "Administrator" : role === "viewer" ? "Viewer" : "Open access";
  const initial = name.slice(0, 1).toUpperCase();

  return (
    <div className={`account ${compact ? "is-compact" : ""}`} ref={rootRef}>
      {open ? (
        <div className="account-menu" id={menuId} role="menu" aria-label="Account">
          <div className="account-menu-head">
            <span aria-hidden="true" className="avatar is-large">
              {initial}
            </span>
            <span className="account-menu-who">
              <strong>{name}</strong>
              <span>{roleText}</span>
            </span>
          </div>

          <div className="account-menu-section">
            <p className="account-menu-label" id={`${menuId}-theme`}>
              Appearance
            </p>
            <div aria-labelledby={`${menuId}-theme`} className="theme-pick" role="radiogroup">
              {themes.map(({ value, label, icon: Icon }) => (
                <button
                  aria-checked={theme === value}
                  key={value}
                  role="radio"
                  title={value === "system" ? "Match the device setting" : `${label} theme`}
                  type="button"
                  onClick={() => onThemeChange(value)}
                >
                  <Icon aria-hidden="true" size={15} />
                  {label}
                </button>
              ))}
            </div>
          </div>

          <div className="account-menu-section account-status">
            <p className={`status-dot is-${status}`}>
              <span aria-hidden="true" />
              {statusText[status]}
            </p>
            {info ? <p className="account-model">Answers written by {info.answer_model}</p> : null}
          </div>

          {onSignOut ? (
            <button className="account-menu-item" role="menuitem" type="button" onClick={onSignOut}>
              <LogOut aria-hidden="true" size={16} />
              Sign out
            </button>
          ) : null}
        </div>
      ) : null}

      <button
        aria-controls={open ? menuId : undefined}
        aria-expanded={open}
        aria-haspopup="menu"
        className="account-btn"
        title={compact ? `${name}, ${roleText}` : "Account and settings"}
        type="button"
        onClick={() => setOpen((value) => !value)}
      >
        <span aria-hidden="true" className="avatar">
          {initial}
          <span className={`avatar-status is-${status}`} />
        </span>
        <span className="account-who">
          <strong>{name}</strong>
          <span>{roleText}</span>
        </span>
        <ChevronsUpDown aria-hidden="true" className="account-chevron" size={15} />
      </button>
    </div>
  );
}
