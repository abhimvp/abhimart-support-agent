import { useEffect, useState } from "react";
import Chat from "./Chat";
import Login from "./Login";
import { api } from "./api/client";
import type { components } from "./api/schema";

type Customer = components["schemas"]["CustomerRead"];

const App = () => {
  // undefined: still checking the cookie; null: logged out
  const [customer, setCustomer] = useState<Customer | null | undefined>(
    undefined,
  );

  // A refresh keeps the cookie, so ask the server who is logged in.
  useEffect(() => {
    const restore = async () => {
      const { data } = await api.GET("/auth/me");
      setCustomer(data ?? null);
    };
    restore();
  }, []);

  const handleLogout = async () => {
    await api.DELETE("/auth/session");
    setCustomer(null);
  };

  if (customer === undefined) return null; // avoids flashing the login form
  if (customer === null) return <Login onLogin={setCustomer} />;

  return <Chat customerName={customer.name} onLogout={handleLogout} />;
};

export default App;
