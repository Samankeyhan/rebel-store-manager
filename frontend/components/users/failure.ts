import { ApiError } from "@/lib/api"
import { U } from "./copy"

export type Failure = { message: string; code: string }

export function failureOf(e: unknown): Failure {
  if (!(e instanceof ApiError)) return { message: String(e), code: "UNKNOWN" }
  if (e.status === 0) return { message: U.noConnection, code: "NET_TIMEOUT" }
  return { message: e.message, code: e.code ?? `USERS_${e.status}` }
}
