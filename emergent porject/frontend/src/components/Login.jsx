import { useState } from "react";
import { ChevronRight, ShieldCheck } from "lucide-react";
import { API, api } from "@/lib/api";

export function Login({ onLogin }) {
  const [mode, setMode] = useState("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [passwordConfirmation, setPasswordConfirmation] = useState("");
  const [role, setRole] = useState("investigator");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const isSignUp = mode === "signup";

  const switchMode = (nextMode) => {
    setMode(nextMode);
    setName("");
    setEmail("");
    setPassword("");
    setPasswordConfirmation("");
    setRole("investigator");
    setError("");
  };

  const submit = async (event) => {
    event.preventDefault();
    setError("");
    if (isSignUp && password !== passwordConfirmation) {
      setError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      if (isSignUp) {
        const body = {
          name,
          email,
          password,
          role,
        };
        const response = await api.register(body);
        onLogin(response.data);
      } else {
        const response = await api.login({ email, password });
        onLogin(response.data);
      }
    } catch (requestError) {
      const detail = requestError.response?.data?.detail;
      setError(
        typeof detail === "string"
          ? detail
          : requestError.response
            ? "Unable to sign in. Please check your details and try again."
            : `Can't reach the API at ${API}. Start the backend and check its MongoDB connection.`,
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="login-shell">
      <div className="login-panel">
        <div className="brand-mark">
          <ShieldCheck size={28} />
          <span>SMARTPAY<span>GUARD</span></span>
        </div>
        <div className="eyebrow">SECURITY OPERATIONS / 01</div>
        <h1>
          {isSignUp ? (
            <>Create your<br /><em>secure account.</em></>
          ) : (
            <>See risk<br /><em>before impact.</em></>
          )}
        </h1>
        <p className="login-copy">
          {isSignUp
            ? "Create an account to enter your payment fraud intelligence workspace."
            : "An explainable fraud intelligence workspace for every payment decision."}
        </p>
        <form
          onSubmit={submit}
          data-testid={isSignUp ? "signup-form" : "login-form"}
        >
          {isSignUp && (
            <label>
              Full name
              <input
                data-testid="signup-name-input"
                autoComplete="name"
                maxLength={100}
                required
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </label>
          )}
          <label>
            Work email
            <input
              data-testid={isSignUp ? "signup-email-input" : "login-email-input"}
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </label>
          <label>
            Password
            <input
              data-testid={isSignUp ? "signup-password-input" : "login-password-input"}
              type="password"
              autoComplete={isSignUp ? "new-password" : "current-password"}
              minLength={isSignUp ? 8 : undefined}
              maxLength={72}
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </label>
          {isSignUp && (
            <>
              <label>
                Confirm password
                <input
                  data-testid="signup-confirm-password-input"
                  type="password"
                  autoComplete="new-password"
                  minLength={8}
                  maxLength={72}
                  required
                  value={passwordConfirmation}
                  onChange={(event) => setPasswordConfirmation(event.target.value)}
                />
              </label>
              <label>
                Role
                <select
                  data-testid="signup-role-select"
                  value={role}
                  onChange={(event) => setRole(event.target.value)}
                >
                  <option value="investigator">Investigator</option>
                  <option value="admin">Admin</option>
                </select>
              </label>
            </>
          )}
          {error && <div className="error" role="alert" data-testid="login-error">{error}</div>}
          <button
            className="primary-btn"
            data-testid={isSignUp ? "signup-submit-button" : "login-submit-button"}
            disabled={submitting}
          >
            {submitting
              ? "Please wait..."
              : isSignUp
                ? "Create account"
                : "Enter workspace"}
            <ChevronRight size={17} />
          </button>
        </form>
        <p className="auth-switch">
          {isSignUp ? "Already have an account?" : "New to Smartpayguard?"}{" "}
          <button
            type="button"
            data-testid={isSignUp ? "show-login-button" : "show-signup-button"}
            onClick={() => switchMode(isSignUp ? "login" : "signup")}
          >
            {isSignUp ? "Sign in" : "Create account"}
          </button>
        </p>
        <small>Protected payment monitoring workspace</small>
      </div>
      <div className="login-art">
        <div className="orbit orbit-one" />
        <div className="orbit orbit-two" />
        <div className="radar"><span /><span /><span /></div>
        <div className="art-caption"><strong>HYBRID RISK ENGINE</strong><br />SUPERVISED · ANOMALY · NETWORK</div>
      </div>
    </main>
  );
}
