import assert from "node:assert/strict"
import { test } from "node:test"

import { queryTrino, TrinoError } from "../src/trino.ts"
import { fakeTrino } from "./fake_trino.ts"

const columns = [{ name: "n", type: "bigint" }]

test("the rows of every page come back, also after a busy reply", async () => {
    const server = await fakeTrino(columns, [
        {},
        { data: [[1], [2]] },
        { status: 503 },
        {},
        { data: [[3]] },
    ])
    try {
        const result = await queryTrino(server.url, "select n from t")

        assert.deepEqual(result, { columns, rows: [[1], [2], [3]], pages: 2 })
        const [first, second, busy, retried] = server.received
        assert.equal(first!.method, "POST")
        assert.equal(first!.path, "/v1/statement")
        assert.equal(first!.body, "select n from t")
        assert.equal(first!.headers["x-trino-catalog"], "pay")
        assert.equal(first!.headers["x-trino-client-capabilities"], "PARAMETRIC_DATETIME")
        assert.ok(second!.headers["x-trino-user"])
        assert.equal(busy!.path, retried!.path)
    } finally {
        await server.close()
    }
})

test("an error on a later page fails the query with Trino's words", async () => {
    const error = { errorName: "EXCEEDED_TIME_LIMIT", message: "Query ran too long" }
    const server = await fakeTrino(columns, [{ data: [[1]] }, { error }])
    try {
        await assert.rejects(
            queryTrino(server.url, "select n from t"),
            new TrinoError("EXCEEDED_TIME_LIMIT: Query ran too long")
        )
    } finally {
        await server.close()
    }
})

test("an HTTP status that is not a retry fails the query", async () => {
    const server = await fakeTrino(columns, [{ status: 500 }])
    try {
        await assert.rejects(queryTrino(server.url, "select 1"), /Trino answered HTTP 500/)
    } finally {
        await server.close()
    }
})

test("a last page of a query that is not FINISHED fails it", async () => {
    const server = await fakeTrino(columns, [{ data: [[1]], state: "RUNNING" }])
    try {
        await assert.rejects(queryTrino(server.url, "select 1"), /RUNNING, not FINISHED/)
    } finally {
        await server.close()
    }
})

test("429, 502, 503 and 504 are asked again, and no other status", async () => {
    for (const [status, asked] of [
        [429, 2],
        [502, 2],
        [503, 2],
        [504, 2],
        [500, 1],
        [501, 1],
        [404, 1],
    ] as const) {
        const server = await fakeTrino(columns, [{ status }, {}])
        try {
            await queryTrino(server.url, "select 1").catch(() => {})

            assert.equal(server.received.length, asked, `HTTP ${status}`)
        } finally {
            await server.close()
        }
    }
})

test("a Trino that stays busy is given up on after 100 attempts", async () => {
    const busy = Array.from({ length: 101 }, () => ({ status: 503 }))
    const server = await fakeTrino(columns, busy)
    try {
        await assert.rejects(queryTrino(server.url, "select 1"), /HTTP 503/)

        assert.equal(server.received.length, 100)
    } finally {
        await server.close()
    }
})

test("an HTTP 500 shows the start of the reply, with secrets masked", async () => {
    const text = `boom client-secret=hunter2 "password": "pw1" Authorization: Bearer abc.def at http://u:pw2@host ${"x".repeat(1000)}`
    const server = await fakeTrino(columns, [{ status: 500, text }])
    try {
        await assert.rejects(queryTrino(server.url, "select 1"), ({ message }: Error) => {
            assert.match(message, /HTTP 500: boom client-secret=\*\*\*/)
            assert.doesNotMatch(message, /hunter2|pw1|abc\.def|pw2/)
            assert.ok(message.length < 350)
            return true
        })
    } finally {
        await server.close()
    }
})

test("a Trino that cannot be reached is named with the reason", async () => {
    const server = await fakeTrino(columns, [])
    await server.close()

    await assert.rejects(queryTrino(server.url, "select 1"), /cannot reach Trino at .*ECONNREFUSED/)
})
