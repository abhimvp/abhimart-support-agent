import { useState } from "react";
import Login from "./Login";
import { setToken } from "./api/client";

const App = () => {
  const [loggedIn, setLoggedIn] = useState(false);

  const handleLogin = (token: string) => {
    setToken(token);
    setLoggedIn(true);
  };

  const handleLogout = () => {
    setToken(null);
    setLoggedIn(false);
  };

  if (!loggedIn) return <Login onLogin={handleLogin} />;

  return (
    <main className="app">
      <p>You are logged in.</p>
      <button onClick={handleLogout}>Log out</button>
    </main>
  );
};

export default App;
