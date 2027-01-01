/** The operator login screen, shown only when a password is configured. */

import { useState } from "react";

import { ApiError } from "../lib/api";
import { useAuth } from "../lib/auth";

export default function Login() {
  const { login, emailRequired } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await login(email, password);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 401
          ? emailRequired ? "That email or password is not right. Try again." : "That password is not right. Try again."
          : err instanceof ApiError && err.status === 429
            ? err.message
            : "The app did not answer. Try again in a moment.",
      );
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <form onSubmit={submit}>
        <h1>Prospect Research</h1>
        <div className="panel">
          {emailRequired ? (
            <div className="field">
              <label htmlFor="em">Email</label>
              <input id="em" type="email" autoFocus autoComplete="username" required
                value={email} onChange={(e) => setEmail(e.target.value)} />
            </div>
          ) : null}
          <div className="field">
            <label htmlFor="pw">Password</label>
            <input id="pw" type="password" autoFocus={!emailRequired} autoComplete="current-password"
              value={password} onChange={(e) => setPassword(e.target.value)}
              aria-describedby={error ? "pw-error" : undefined} aria-invalid={Boolean(error)} />
          </div>
          {error ? <div id="pw-error" className="alert" role="alert">{error}</div> : null}
          <button className="btn wide" type="submit" disabled={busy || !password || (emailRequired && !email.trim())}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </div>
      </form>
    </main>
  );
}
