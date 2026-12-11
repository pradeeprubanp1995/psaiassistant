import { useState } from "react";
import { getApiError } from "./apiError.js";

export default function AuthScreen({ onAuthenticated }) {
  const [role, setRole] = useState("user");
  const [mode, setMode] = useState("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (role === "user" && mode === "register") {
        const registration = await fetch("/api/auth/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          body: JSON.stringify({ username, password, display_name: displayName, email, phone }),
        });
        if (!registration.ok) throw new Error(await getApiError(registration, "Registration failed"));
      }

      const login = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ username, password, role }),
      });
      if (!login.ok) throw new Error(await getApiError(login, "Login failed"));
      onAuthenticated(await login.json());
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="auth-page">
      <section className="auth-card">
        <div className="auth-brand">
          <h1>psAIAssistant</h1>
          <p>Sign in to continue</p>
        </div>
        <div className="role-switch" aria-label="Account type">
          <button type="button" className={role === "user" ? "active" : ""} onClick={() => {
            setRole("user");
            setMode("login");
            setError("");
          }}>User</button>
          <button type="button" className={role === "admin" ? "active" : ""} onClick={() => {
            setRole("admin");
            setMode("login");
            setError("");
          }}>Admin</button>
        </div>
        {role === "user" && (
          <div className="auth-mode">
            <button type="button" className={mode === "login" ? "active" : ""}
              onClick={() => setMode("login")}>Login</button>
            <button type="button" className={mode === "register" ? "active" : ""}
              onClick={() => setMode("register")}>Create account</button>
          </div>
        )}
        <form onSubmit={submit}>
          {role === "user" && mode === "register" && (
            <>
              <label>
                Name
                <input value={displayName} maxLength="120" onChange={(event) => setDisplayName(event.target.value)} />
              </label>
              <label>
                Email for notifications
                <input type="email" value={email} maxLength="255"
                  onChange={(event) => setEmail(event.target.value)} />
              </label>
              <label>
                WhatsApp number
                <input value={phone} maxLength="32" placeholder="+919876543210"
                  onChange={(event) => setPhone(event.target.value)} />
              </label>
            </>
          )}
          <label>
            Username
            <input value={username} required minLength="3" maxLength="80"
              autoComplete="username" pattern="(?:[A-Za-z0-9_.]|-)+"
              onChange={(event) => setUsername(event.target.value)} />
          </label>
          <label>
            Password
            <input type="password" value={password} required minLength={role === "user" && mode === "register" ? 8 : 1}
              maxLength="128" autoComplete={mode === "register" ? "new-password" : "current-password"}
              onChange={(event) => setPassword(event.target.value)} />
          </label>
          {error && <p className="auth-error" role="alert">{error}</p>}
          <button type="submit" disabled={busy}>
            {busy ? "Please wait…" : mode === "register" ? "Create account" : `Login as ${role}`}
          </button>
        </form>
      </section>
    </main>
  );
}
