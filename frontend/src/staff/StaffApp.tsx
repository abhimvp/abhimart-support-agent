import { useCallback, useEffect, useState } from "react";
import Login from "../Login";
import { api } from "../api/client";
import type { components } from "../api/schema";
import StaffRefunds from "./StaffRefunds";
import StaffTickets from "./StaffTickets";

type Staff = components["schemas"]["StaffMemberRead"];
type Tab = "refunds" | "tickets";

const logInStaff = async (email: string, password: string) => {
  const { data, response } = await api.POST("/staff/session", {
    body: { email, password },
  });
  return { account: data, status: response.status };
};

const StaffApp = () => {
  // undefined: still checking the cookie; null: logged out
  const [staff, setStaff] = useState<Staff | null | undefined>(undefined);
  const [tab, setTab] = useState<Tab>("refunds");

  useEffect(() => {
    const restore = async () => {
      const { data } = await api.GET("/staff/me");
      setStaff(data ?? null);
    };
    restore();
  }, []);

  // Also used when a request gets 401: the session expired.
  const handleLogout = useCallback(async () => {
    await api.DELETE("/staff/session");
    setStaff(null);
  }, []);

  if (staff === undefined) return null;
  if (staff === null)
    return (
      <Login
        title="abhimart staff"
        hint="Sample staff account: sam@staff.example.com / sam-staff-pass"
        logIn={logInStaff}
        onLogin={setStaff}
      />
    );

  return (
    <div className="staff">
      <header>
        <h1>abhimart staff</h1>
        <nav className="tabs">
          <button
            className={tab === "refunds" ? "active" : ""}
            onClick={() => setTab("refunds")}
          >
            Refunds
          </button>
          <button
            className={tab === "tickets" ? "active" : ""}
            onClick={() => setTab("tickets")}
          >
            Support tickets
          </button>
        </nav>
        <div>
          <span className="hint">{staff.name}</span>
          <button onClick={handleLogout}>Log out</button>
        </div>
      </header>
      {tab === "refunds" ? (
        <StaffRefunds onUnauthorized={handleLogout} />
      ) : (
        <StaffTickets onUnauthorized={handleLogout} />
      )}
    </div>
  );
};

export default StaffApp;
