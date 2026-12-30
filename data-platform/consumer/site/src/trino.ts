import { setTimeout as sleep } from "node:timers/promises"

export type TrinoColumn = { name: string; type: string }
export type TrinoResult = { columns: TrinoColumn[]; rows: unknown[][]; pages: number }

/** What Trino, or the way to it, said when a statement failed. */
export class TrinoError extends Error {}

type Page = {
    columns?: TrinoColumn[]
    data?: unknown[][]
    error?: { errorName: string; message: string }
    nextUri?: string
    stats?: { state: string }
}

// the statuses Trino's protocol says to ask again on
const BUSY = new Set([429, 502, 503, 504])
const ATTEMPTS = 100
const REPLY_SHOWN = 300

/** The start of a reply Trino, or a proxy before it, sent with a failing status, with what looks secret masked. */
function shown(reply: string): string {
    return reply
        .replace(/\s+/g, " ")
        .trim()
        .replace(/(bearer|basic) +[\w.~+/=-]+/gi, "$1 ***")
        .replace(/\/\/[^/@ ]+@/g, "//***@")
        .replace(
            /((?:secret|password|token|credential|access[-_.]?key)[\w.-]*["']? *[=:] *["']?)[^ "',;&}]+/gi,
            "$1***"
        )
        .slice(0, REPLY_SHOWN)
}

/** Why `url` gave no reply: `fetch` says only `fetch failed` and keeps the reason in `cause`. */
function lost(url: string, error: Error): never {
    const cause = error.cause as (Error & { code?: string }) | undefined
    const why = cause ? `${error.message}: ${cause.message || cause.code}` : error.message
    // the origin alone: the rest of a `nextUri` lets its holder read the query's rows
    throw new TrinoError(`cannot reach Trino at ${new URL(url).origin}: ${why}`)
}

async function page(url: string, init: RequestInit): Promise<Page> {
    for (let attempt = 1; ; attempt++) {
        const response = await fetch(url, init).catch((error: Error) => lost(url, error))
        if (response.ok) {
            return (await response.json().catch((error: Error) => lost(url, error))) as Page
        }
        const reply = await response.text().catch(() => "")
        if (!BUSY.has(response.status) || attempt === ATTEMPTS) {
            throw new TrinoError(`Trino answered HTTP ${response.status}: ${shown(reply)}`)
        }
        await sleep(100)
    }
}

/** Run one statement in catalog `pay` on the Trino at `url`; decimals, dates and timestamps stay the text Trino sent. */
export async function queryTrino(url: string, sql: string): Promise<TrinoResult> {
    const headers = {
        "X-Trino-User": "site",
        "X-Trino-Catalog": "pay",
        // without it Trino cuts timestamps to milliseconds
        "X-Trino-Client-Capabilities": "PARAMETRIC_DATETIME",
    }
    const result: TrinoResult = { columns: [], rows: [], pages: 0 }
    let current = await page(new URL("/v1/statement", url).href, { method: "POST", headers, body: sql })
    for (;;) {
        if (current.error) {
            throw new TrinoError(`${current.error.errorName}: ${current.error.message}`)
        }
        result.columns = current.columns ?? result.columns
        if (current.data) {
            result.pages++
            for (const row of current.data) {
                result.rows.push(row)
            }
        }
        if (!current.nextUri) {
            if (current.stats?.state !== "FINISHED") {
                throw new TrinoError(
                    `Trino stopped with the query ${current.stats?.state}, not FINISHED`
                )
            }
            return result
        }
        current = await page(current.nextUri, { headers })
    }
}
