import { showsErrorCode } from "@/lib/error-codes"
import { M } from "./copy"

/**
 * «کد خطا: …» under an error message: the shared place every error display uses. It shows nothing for a known,
 * expected refusal (the Persian message is enough) and the code for an unexpected failure (5xx, network, unknown
 * code), where the code is what the owner reads out when asking for help. See `showsErrorCode`.
 */
export function ErrorCodeLine({ code, className = "mt-1 text-xs text-text-3" }: { code: string | null | undefined; className?: string }) {
  if (!showsErrorCode(code)) return null
  return (
    <div className={className}>
      {M.errorCode}{" "}
      <span dir="ltr" className="inline-block font-mono">
        {code}
      </span>
    </div>
  )
}
