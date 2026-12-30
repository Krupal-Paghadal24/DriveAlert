import { ClipboardIcon, DrivesIcon, LogoutIcon, UserIcon } from "./Icons.jsx";

export default function Header({ user, route, onNavigate, onLogout, loggingOut }) {
  const canManageDrives = user?.role === "spc" || user?.role === "admin";

  return (
    <header className="topbar">
      <div className="topbar-inner">
        <button
          type="button"
          className="brand"
          onClick={() => (user ? onNavigate("/drives") : onNavigate("/login"))}
        >
          <span className="brand-eyebrow">STUDENT PLACEMENT TRACKER</span>
          <span className="brand-title">Campus Placement Desk</span>
        </button>

        {user ? (
          <nav className="nav" aria-label="Primary">
            <button
              type="button"
              className={`nav-pill ${route === "/drives" || route === "/" ? "nav-pill-active" : ""}`}
              onClick={() => onNavigate("/drives")}
              aria-current={route === "/drives" || route === "/" ? "page" : undefined}
            >
              <DrivesIcon />
              <span>Drives</span>
            </button>
            <button
              type="button"
              className={`nav-pill ${route === "/profile" ? "nav-pill-active" : ""}`}
              onClick={() => onNavigate("/profile")}
              aria-current={route === "/profile" ? "page" : undefined}
            >
              <UserIcon />
              <span>Profile</span>
            </button>
            {canManageDrives ? (
              <button
                type="button"
                className={`nav-pill ${route === "/spc" ? "nav-pill-active" : ""}`}
                onClick={() => onNavigate("/spc")}
                aria-current={route === "/spc" ? "page" : undefined}
              >
                <ClipboardIcon />
                <span>SPC</span>
              </button>
            ) : null}
            <button
              type="button"
              className="nav-pill nav-pill-ghost"
              onClick={onLogout}
              disabled={loggingOut}
              title="Sign out"
            >
              <LogoutIcon />
              <span>{loggingOut ? "Signing out..." : "Sign out"}</span>
            </button>
          </nav>
        ) : (
          <span className="header-tag">DriveAlert</span>
        )}
      </div>
    </header>
  );
}
