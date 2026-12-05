import { useState, type SubmitEvent } from "react";
import { api } from "./api/client";
import type { components } from "./api/schema";

type Customer = components["schemas"]["CustomerRead"];

type Props = {
  onLogin: (customer: Customer) => void;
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

    // The server sets an httpOnly cookie; the token never reaches this code.
    const { data, response } = await api.POST("/auth/session", {
      body: { email, password },
    });

    setBusy(false);
    if (data) {
      onLogin(data);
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
