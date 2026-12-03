import createClient from "openapi-fetch";
import type { paths } from "./schema";

// Every call goes through Vite's /api proxy to FastAPI.
export const api = createClient<paths>({ baseUrl: "/api" });
// The login token, kept in memory only: a page refresh logs out (W7 moves it to a cookie).
let token: string | null = null

export function setToken(value: string | null) {
  token = value
}

// Adds the token to every request, so individual calls never handle it.
api.use({
  onRequest({ request }) {
    if (token) request.headers.set('Authorization', `Bearer ${token}`)
    return request
  },
})