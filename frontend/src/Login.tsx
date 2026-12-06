import { useState, type SubmitEvent } from "react";

type Account = { name: string };

// What a login request returned: the account, or the HTTP status if it failed.
export type LogInResult<T> = { account?: T; status: number };

type Props<T extends Account> = {
  title: string;
  hint: string;
  logIn: (email: string, password: string) => Promise<LogInResult<T>>;
  onLogin: (account: T) => void;
};

// The same form for customers and staff; each passes the request for its own
// login route, so the two never share an endpoint or a cookie.
const Login = <T extends Account>({ title, hint, logIn, onLogin }: Props<T>) => {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault(); // stop the browser reloading the page
    setBusy(true);
    setError(null);

    // The server sets an httpOnly cookie; the token never reaches this code.
    const { account, status } = await logIn(email, password);

    setBusy(false);
    if (account) {
      onLogin(account);
    } else if (status === 401) {
      setError("Wrong email or password.");
    } else {
      setError("Could not log in. Is the API running?");
    }
  };

  return (
    <main className="login">
      <h1>{title}</h1>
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
      <p className="hint">{hint}</p>
    </main>
  );
};

export default Login;
