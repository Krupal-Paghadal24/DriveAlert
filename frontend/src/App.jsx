import { useCallback, useEffect, useState } from "react";
import { api, setUnauthorizedHandler } from "./api.js";
import DashboardScreen from "./components/DashboardScreen.jsx";
import Header from "./components/Header.jsx";
import { AlertCircleIcon, CapIcon } from "./components/Icons.jsx";
import LoginScreen from "./components/LoginScreen.jsx";
import ProfileScreen from "./components/ProfileScreen.jsx";
import SpcOverviewScreen from "./components/SpcOverviewScreen.jsx";
import SpcScreen from "./components/SpcScreen.jsx";

const KNOWN_ROUTES = new Set(["/", "/drives", "/profile", "/spc", "/spc/overview", "/login"]);

function isManagerRole(role) {
  return role === "spc" || role === "admin";
}

function defaultRouteForUser(user) {
  return isManagerRole(user?.role) ? "/spc" : "/drives";
}

function normalizePath(pathname, role = null) {
  const cleaned = (pathname || "/").replace(/\/+$/, "") || "/";
  if (!KNOWN_ROUTES.has(cleaned)) {
    return isManagerRole(role) ? "/spc" : "/drives";
  }
  if (cleaned === "/") {
    return isManagerRole(role) ? "/spc" : "/drives";
  }
  return cleaned;
}

export default function App() {
  const [route, setRoute] = useState(() => normalizePath(window.location.pathname));
  const [user, setUser] = useState(null);
  const [booting, setBooting] = useState(true);
  const [bootError, setBootError] = useState("");
  const [wakingUp, setWakingUp] = useState(false);
  const [sessionMessage, setSessionMessage] = useState("");
  const [loggingOut, setLoggingOut] = useState(false);
  const [offline, setOffline] = useState(
    () => typeof navigator !== "undefined" && navigator.onLine === false
  );

  const navigate = useCallback(
    (nextPath, { replace = false, role = null } = {}) => {
      const effectiveRole = role ?? user?.role ?? null;
      const normalized = normalizePath(nextPath, effectiveRole);
      if (window.location.pathname !== normalized) {
        if (replace) window.history.replaceState(null, "", normalized);
        else window.history.pushState(null, "", normalized);
      }
      setRoute(normalized);
      window.scrollTo({ top: 0, behavior: "auto" });
    },
    [user?.role]
  );

  useEffect(() => {
    function handlePopState() {
      setRoute(normalizePath(window.location.pathname, user?.role ?? null));
    }
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, [user?.role]);

  useEffect(() => {
    function onOffline() {
      setOffline(true);
    }
    function onOnline() {
      setOffline(false);
    }
    window.addEventListener("offline", onOffline);
    window.addEventListener("online", onOnline);
    return () => {
      window.removeEventListener("offline", onOffline);
      window.removeEventListener("online", onOnline);
    };
  }, []);

  useEffect(() => {
    setUnauthorizedHandler((msg) => {
      setUser(null);
      setSessionMessage(msg || "Your session expired. Please sign in again.");
      navigate("/login", { replace: true });
    });
    return () => setUnauthorizedHandler(null);
  }, [navigate]);

  const checkSession = useCallback(async () => {
    setBooting(true);
    setBootError("");
    try {
      const me = await api.me({ onSlow: setWakingUp, skipAuthRedirect: true });
      setUser(me);
      setSessionMessage("");
      const currentPath = normalizePath(window.location.pathname, me.role);
      const manager = isManagerRole(me.role);
      if (currentPath === "/login") {
        navigate(defaultRouteForUser(me), { replace: true, role: me.role });
      } else if (manager && (currentPath === "/drives" || currentPath === "/profile")) {
        navigate("/spc", { replace: true, role: me.role });
      } else if (!manager && (currentPath === "/spc" || currentPath === "/spc/overview")) {
        navigate("/drives", { replace: true, role: me.role });
      }
    } catch (err) {
      if (err.status === 401) {
        setUser(null);
        const currentPath = normalizePath(window.location.pathname);
        if (currentPath !== "/login") {
          navigate("/login", { replace: true });
        }
      } else {
        setBootError(err.message);
      }
    } finally {
      setBooting(false);
      setWakingUp(false);
    }
  }, [navigate]);

  useEffect(() => {
    checkSession();
  }, [checkSession]);

  function handleSignedIn(signedInUser) {
    setUser(signedInUser);
    setSessionMessage("");
    navigate(defaultRouteForUser(signedInUser), {
      replace: true,
      role: signedInUser.role,
    });
  }

  const handleProfileSaved = useCallback((updatedUser) => {
    setUser(updatedUser);
  }, []);

  async function handleLogout() {
    if (loggingOut) return;
    setLoggingOut(true);
    try {
      await api.logout();
    } catch {
      // Clear local session regardless if logout request failed offline.
    } finally {
      setUser(null);
      setLoggingOut(false);
      setSessionMessage("");
      navigate("/login", { replace: true });
    }
  }

  function renderAuthenticatedView() {
    const manager = isManagerRole(user?.role);
    if (manager) {
      if (route === "/spc/overview") {
        return <SpcOverviewScreen user={user} onNavigate={navigate} />;
      }
      return <SpcScreen user={user} onNavigate={navigate} />;
    }
    if (route === "/profile") {
      return <ProfileScreen user={user} onProfileSaved={handleProfileSaved} />;
    }
    if (route === "/spc" || route === "/spc/overview") {
      return <SpcScreen user={user} onNavigate={navigate} />;
    }
    return <DashboardScreen onNavigate={navigate} />;
  }

  return (
    <div className="app-shell">
      <Header
        user={user}
        route={route}
        onNavigate={navigate}
        onLogout={handleLogout}
        loggingOut={loggingOut}
      />

      {offline ? (
        <div className="offline-bar" role="status">
          <AlertCircleIcon size={15} />
          <span>You appear to be offline. Changes will fail until your connection returns.</span>
        </div>
      ) : null}

      <main className="main-content">
        {booting ? (
          <section className="boot-wrapper" aria-busy="true" aria-label="Loading DriveAlert">
            <div className="state-card">
              <div className="icon-badge icon-badge-center">
                <CapIcon size={22} />
              </div>
              <h1 className="state-title">Loading DriveAlert</h1>
              <p className="state-copy">
                {wakingUp
                  ? "The server is waking up — this can take up to a minute on the free plan. Please keep this page open."
                  : "Checking your session..."}
              </p>
              <div className="progress-bar" aria-hidden="true">
                <div className="progress-fill" />
              </div>
            </div>
          </section>
        ) : bootError ? (
          <section className="boot-wrapper">
            <div className="state-card" role="alert">
              <div className="state-icon state-icon-error">
                <AlertCircleIcon size={20} />
              </div>
              <h1 className="state-title">Cannot reach the server</h1>
              <p className="state-copy">{bootError}</p>
              <button type="button" className="btn btn-primary" onClick={checkSession}>
                Try again
              </button>
            </div>
          </section>
        ) : !user || route === "/login" ? (
          <LoginScreen sessionMessage={sessionMessage} onSignedIn={handleSignedIn} />
        ) : (
          renderAuthenticatedView()
        )}
      </main>
    </div>
  );
}
