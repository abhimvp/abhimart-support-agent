import { useEffect, useState } from "react";
import Chat from "./Chat";
import Login from "./Login";
import StaffApp from "./staff/StaffApp";
import { api } from "./api/client";
import type { components } from "./api/schema";

type Customer = components["schemas"]["CustomerRead"];

const logInCustomer = async (email: string, password: string) => {
  const { data, response } = await api.POST("/auth/session", {
    body: { email, password },
  });
  return { account: data, status: response.status };
};

const CustomerApp = () => {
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
  if (customer === null)
    return (
      <Login
        title="abhimart support"
        hint="Sample account: asha@example.com / asha-dev-pass"
        logIn={logInCustomer}
        onLogin={setCustomer}
      />
    );

  return <Chat customerName={customer.name} onLogout={handleLogout} />;
};

// /staff is the support team's screen; every other path is the customer's chat.
// Which one loads decides nothing about access: the API checks the role on
// every request.
const App = () =>
  window.location.pathname.startsWith("/staff") ? <StaffApp /> : <CustomerApp />;

export default App;
