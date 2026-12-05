import createClient from "openapi-fetch";
import type { paths } from "./schema";

// Every call goes through Vite's /api proxy to FastAPI, on the same origin as the
// page, so the browser sends the httpOnly session cookie with each request itself.
export const api = createClient<paths>({ baseUrl: "/api" });
