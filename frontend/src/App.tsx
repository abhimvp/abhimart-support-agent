import { useState } from "react";
import Chat from "./Chat";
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

  return <Chat onLogout={handleLogout} />;
};

export default App;
