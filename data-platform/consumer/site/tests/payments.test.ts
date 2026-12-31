import assert from "node:assert/strict"
import { existsSync } from "node:fs"
import { mkdtemp, readFile, rm } from "node:fs/promises"
import { tmpdir } from "node:os"
import path from "node:path"
import { after, before, test } from "node:test"

import { DuckDBInstance } from "@duckdb/node-api"

import { exportPayments, readPayments } from "../src/payments.ts"
import { fakeTrino, type Reply } from "./fake_trino.ts"

const columns = [
    { name: "payment_date", type: "date" },
    { name: "risk_category", type: "varchar" },
    { name: "payment_count", type: "bigint" },
    { name: "approved_count", type: "bigint" },
    { name: "declined_count", type: "bigint" },
    { name: "amount_eur", type: "decimal(18, 2)" },
    { name: "approved_amount_eur", type: "decimal(18, 2)" },
    { name: "_logical_date", type: "date" },
    { name: "_loaded_at", type: "timestamp(6) with time zone" },
    { name: "_source", type: "varchar" },
]

function row(day: string, risk: string, count: number, amount: string): unknown[] {
    const loaded = "2026-01-05 10:11:12.123456 UTC"
    return [day, risk, count, count, 0, amount, "0.00", day, loaded, "dbt.mart.payment_daily"]
}

let folder: string
before(async () => {
    folder = await mkdtemp(path.join(tmpdir(), "payments-test-"))
})
after(async () => {
    await rm(folder, { recursive: true, force: true })
})

async function exported(name: string, replies: Reply[]): Promise<string> {
    const server = await fakeTrino(columns, replies)
    const destination = path.join(folder, name)
    try {
        await exportPayments(server.url, destination)
        return destination
    } finally {
        await server.close()
    }
}

test("the page's numbers are exact to the cent, over every Trino page", async () => {
    // as floats 90071992547409.93 + 0.10 + 0.20 loses a cent
    const file = await exported("cents.parquet", [
        { data: [row("2026-01-01", "high", 2, "90071992547409.93")] },
        { data: [row("2026-01-01", "low", 3, "0.10"), row("2026-01-02", "low", 4, "0.20")] },
    ])

    assert.deepEqual(await readPayments(file), {
        lastLogicalDate: "2026-01-02",
        totalPayments: "9",
        totalAmountEur: "90071992547410.23",
        rows: [
            {
                paymentDate: "2026-01-01",
                riskCategory: "high",
                paymentCount: "2",
                amountEur: "90071992547409.93",
            },
            { paymentDate: "2026-01-01", riskCategory: "low", paymentCount: "3", amountEur: "0.10" },
            { paymentDate: "2026-01-02", riskCategory: "low", paymentCount: "4", amountEur: "0.20" },
        ],
    })
})

test("the export keeps every column of the mart and its type", async () => {
    const file = await exported("types.parquet", [{ data: [row("2026-01-01", "low", 1, "1.10")] }])

    const db = await (await DuckDBInstance.create(":memory:")).connect()
    try {
        const described = await db.runAndReadAll(`describe select * from read_parquet('${file}')`)
        assert.deepEqual(
            described.getRowObjectsJson().map((column) => [column.column_name, column.column_type]),
            [
                ["payment_date", "DATE"],
                ["risk_category", "VARCHAR"],
                ["payment_count", "BIGINT"],
                ["approved_count", "BIGINT"],
                ["declined_count", "BIGINT"],
                ["amount_eur", "DECIMAL(18,2)"],
                ["approved_amount_eur", "DECIMAL(18,2)"],
                ["_logical_date", "DATE"],
                ["_loaded_at", "TIMESTAMP WITH TIME ZONE"],
                ["_source", "VARCHAR"],
            ]
        )
        const loaded = await db.runAndReadAll(
            `select epoch_us(_loaded_at)::varchar as us from read_parquet('${file}')`
        )
        assert.deepEqual(loaded.getRowObjectsJson(), [{ us: "1767607872123456" }])
    } finally {
        db.closeSync()
    }
})

test("an empty table fails with a clear message and writes no file", async () => {
    await assert.rejects(exported("empty.parquet", [{}]), /mart\.payment_daily is empty/)

    assert.equal(existsSync(path.join(folder, "empty.parquet")), false)
})

test("a Trino error after the first page fails the export and writes no file", async () => {
    const error = { errorName: "CLUSTER_OUT_OF_MEMORY", message: "no memory" }
    const replies = [{ data: [row("2026-01-01", "low", 1, "1.00")] }, { error }]

    await assert.rejects(exported("broken.parquet", replies), /CLUSTER_OUT_OF_MEMORY/)

    assert.equal(existsSync(path.join(folder, "broken.parquet")), false)
})

test("money that arrives as a JSON number is refused", async () => {
    const numbered = row("2026-01-01", "low", 1, "1.00")
    numbered[5] = 1

    await assert.rejects(exported("number.parquet", [{ data: [numbered] }]), /amount_eur/)
})

test("the mart is queried in date and risk category order", async () => {
    const server = await fakeTrino(columns, [{ data: [row("2026-01-01", "low", 1, "1.00")] }])
    try {
        await exportPayments(server.url, path.join(folder, "query.parquet"))

        assert.equal(
            server.received[0]!.body,
            "select * from mart.payment_daily order by payment_date, risk_category"
        )
    } finally {
        await server.close()
    }
})

test("a NULL in any column is refused and named", async () => {
    for (const [i, { name }] of columns.entries()) {
        const holed = row("2026-01-01", "low", 1, "1.00")
        holed[i] = null

        await assert.rejects(
            exported("null.parquet", [{ data: [holed] }]),
            new RegExp(`payment_daily\\.${name} is NULL`)
        )
    }
    assert.equal(existsSync(path.join(folder, "null.parquet")), false)
})

test("an integer too large for a JavaScript number is refused", async () => {
    const huge = row("2026-01-01", "low", 2 ** 53, "1.00")

    await assert.rejects(exported("huge.parquet", [{ data: [huge] }]), /payment_count/)
})

test("a failed export leaves the old file in place", async () => {
    const file = await exported("kept.parquet", [{ data: [row("2026-01-01", "low", 1, "1.00")] }])
    const old = await readFile(file)
    const error = { errorName: "CLUSTER_OUT_OF_MEMORY", message: "no memory" }
    const replies = [{ data: [row("2026-01-02", "low", 2, "2.00")] }, { error }]

    await assert.rejects(exported("kept.parquet", replies), /CLUSTER_OUT_OF_MEMORY/)

    assert.deepEqual(await readFile(file), old)
})

test("a missing export is an error that names it", async () => {
    await assert.rejects(
        readPayments(path.join(folder, "absent.parquet")),
        /no export at .*absent\.parquet/
    )
})
