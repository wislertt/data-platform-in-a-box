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
        const waits: number[] = []
        const wait = async (milliseconds: number) => void waits.push(milliseconds)

        await assert.rejects(queryTrino(server.url, "select 1", wait), /HTTP 503/)

        assert.equal(server.received.length, 100)
        assert.deepEqual(
            waits,
            Array.from({ length: 99 }, () => 100)
        )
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

async function failure(url: string): Promise<string> {
    let message = ""
    await assert.rejects(queryTrino(url, "select 1"), (error: Error) => {
        assert.ok(error instanceof TrinoError)
        message = error.message
        return true
    })
    return message
}

test("secrets are masked in every error, Trino's own message included", async () => {
    for (const text of [
        "secret key: hunter2",
        "Secret Access Key=hunter2",
        "access key id: hunter2",
        "?X-Amz-Signature=hunter2&x=1",
        String.raw`{\"password\":\"hunter2\"}`,
        "login at http://site:hunter2@host:9",
    ]) {
        const error = { errorName: "GENERIC_INTERNAL_ERROR", message: text }
        for (const reply of [{ error }, { status: 500, text }]) {
            const server = await fakeTrino(columns, [reply])
            try {
                const message = await failure(server.url)

                assert.match(message, /\*\*\*/, text)
                assert.doesNotMatch(message, /hunter2/, text)
            } finally {
                await server.close()
            }
        }
    }
})

test("a nextUri never shows", async () => {
    const text = "no query at http://trino:8080/v1/statement/executing/q1/yKey9/3"
    const error = { errorName: "GENERIC_INTERNAL_ERROR", message: text }
    for (const reply of [{ error }, { status: 500, text }]) {
        const server = await fakeTrino(columns, [{}, reply])
        try {
            const message = await failure(server.url)

            assert.match(message, /\/v1\/statement\/\*\*\*/)
            assert.doesNotMatch(message, /yKey9/)
        } finally {
            await server.close()
        }
    }
})

test("a login inside the Trino URL never shows", async () => {
    const message = await failure("http://site:hunter2@127.0.0.1:1")

    assert.doesNotMatch(message, /hunter2/)
})

async function shownFor(text: string): Promise<string> {
    const server = await fakeTrino(columns, [{ error: { errorName: "E", message: text } }])
    try {
        return await failure(server.url)
    } finally {
        await server.close()
    }
}

test("a nextUri with escaped slashes never shows", async () => {
    const message = await shownFor(
        String.raw`{"nextUri":"http:\/\/trino:8080\/v1\/statement\/executing\/q1\/yKey9\/3"}`
    )

    assert.doesNotMatch(message, /yKey9|executing/)
})

test("a percent-encoded nextUri never shows", async () => {
    const message = await shownFor("?next=%2Fv1%2Fstatement%2Fexecuting%2Fq1%2FyKey9%2F3")

    assert.doesNotMatch(message, /yKey9|executing/)
})

test("a URL login with escaped slashes never shows", async () => {
    const message = await shownFor(String.raw`no route to http:\/\/site:hunter2@trino:8080`)

    assert.doesNotMatch(message, /hunter2/)
})

test("a quoted secret is masked up to its closing quote", async () => {
    for (const text of [
        'password="one hunter2" next',
        "password='one,hunter2' next",
        '"client_secret": "one;hunter2" next',
        String.raw`{\"token\":\"one, hunter2\"} next`,
        String.raw`"password": "one\" hunter2" next`,
        'password="one hunter2',
    ]) {
        const message = await shownFor(text)

        assert.doesNotMatch(message, /one|hunter2/, text)
        assert.equal(message.includes("next"), text.includes("next"), text)
    }
})
