import createClient from "openapi-fetch";
import type { paths } from "./schema";

// Every call goes through Vite's /api proxy to FastAPI.
export const api = createClient<paths>({ baseUrl: "/api" });
