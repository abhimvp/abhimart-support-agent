import { useState, type SubmitEvent } from "react";
import { api } from "./api/client";

type Props = {
  onLogin: (token: string) => void;
};

const Login = ({ onLogin }: Props) => {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault(); // stop the browser reloading the page
    setBusy(true);
    setError(null);

    // FastAPI's OAuth2 login takes form fields, not JSON, and calls the email "username".
    const { data, response } = await api.POST("/auth/login", {
      body: { username: email, password, scope: "" },
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      bodySerializer: (body) =>
        new URLSearchParams(body as Record<string, string>),
    });

    setBusy(false);
    if (data) {
      onLogin(data.access_token);
    } else if (response.status === 401) {
      setError("Wrong email or password.");
    } else {
      setError("Could not log in. Is the API running?");
    }
  };

  return (
    <main className="login">
      <h1>abhimart support</h1>
      <form onSubmit={handleSubmit}>
        <label>
          Email
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </label>
        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </label>
        {error && <p className="error">{error}</p>}
        <button type="submit" disabled={busy}>
          {busy ? "Logging in…" : "Log in"}
        </button>
      </form>
      <p className="hint">Sample account: asha@example.com / asha-dev-pass</p>
    </main>
  );
};

export default Login;
