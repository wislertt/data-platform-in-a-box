import { createServer, type IncomingHttpHeaders } from "node:http"
import type { AddressInfo } from "node:net"

export type Reply = {
    status?: number
    text?: string
    state?: string
    data?: unknown[][]
    error?: object
}
export type Column = { name: string; type: string }
export type Received = { method: string; path: string; headers: IncomingHttpHeaders; body: string }

/** A local server that speaks Trino's HTTP protocol: each reply is one response, linked by `nextUri`. */
export async function fakeTrino(columns: Column[], replies: Reply[]) {
    const received: Received[] = []
    let sent = 0
    const server = createServer(async (request, response) => {
        let body = ""
        for await (const chunk of request) {
            body += chunk
        }
        received.push({ method: request.method!, path: request.url!, headers: request.headers, body })
        const { status = 200, text = "busy", state, data, error } = replies[sent++]!
        const last = sent === replies.length || error !== undefined
        const nextUri = last ? undefined : `http://${request.headers.host}/v1/statement/q/${sent}`
        const stats = { state: state ?? (last ? "FINISHED" : "RUNNING") }
        response.writeHead(status, { "Content-Type": "application/json" })
        response.end(status === 200 ? JSON.stringify({ columns, data, error, nextUri, stats }) : text)
    })
    await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve))
    const { port } = server.address() as AddressInfo
    return {
        url: `http://127.0.0.1:${port}`,
        received,
        close: () => new Promise((resolve) => server.close(resolve)),
    }
}
