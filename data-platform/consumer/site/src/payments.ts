import { connect, type S3 } from "./s3.ts"
import { queryTrino, type TrinoColumn } from "./trino.ts"

export const EXPORT_NAME = "exp__payment_daily.parquet"

export type PaymentsRow = {
    paymentDate: string
    riskCategory: string
    paymentCount: string
    amountEur: string
}

/** The page's numbers, each already the text it shows. */
export type PaymentsSummary = {
    lastLogicalDate: string
    totalPayments: string
    totalAmountEur: string
    rows: PaymentsRow[]
}

function duckType({ name, type }: TrinoColumn): string {
    if (/^(date|varchar|bigint|decimal\(\d+, ?\d+\))$/.test(type)) {
        return type
    }
    if (type === "timestamp(6) with time zone") {
        return "timestamptz"
    }
    throw new Error(`mart.payment_daily.${name} has a type the export does not know: ${type}`)
}

/** `value` as text DuckDB casts exactly: a number is taken only where it holds a whole number. */
function text(value: unknown, column: TrinoColumn): string {
    if (value === null) {
        // the mart has no NULL, and `sum` would skip one and show a total that is too low
        throw new Error(`mart.payment_daily.${column.name} is NULL: the export takes no NULL`)
    }
    if (typeof value === "string") {
        return value
    }
    if (column.type === "bigint" && Number.isSafeInteger(value)) {
        return String(value)
    }
    throw new Error(
        `mart.payment_daily.${column.name} came as a ${typeof value}, not as exact ${column.type}`
    )
}

/** Write `mart.payment_daily`, read through the Trino at `trinoUrl`, to the Parquet file `destination`. */
export async function exportPayments(
    trinoUrl: string,
    destination: string,
    s3?: S3
): Promise<{ rows: number; pages: number }> {
    // every page is in hand before anything is written, so a failed query leaves no part of a file
    const { columns, rows, pages } = await queryTrino(
        trinoUrl,
        "select * from mart.payment_daily order by payment_date, risk_category"
    )
    if (rows.length === 0) {
        throw new Error("mart.payment_daily is empty: there is nothing to export")
    }
    const db = await connect(s3)
    try {
        const names = columns.map((column) => `"${column.name}"`)
        await db.run(`create table mart (${names.map((name) => `${name} varchar`).join(", ")})`)
        const appender = await db.createAppender("mart")
        for (const row of rows) {
            for (const [i, column] of columns.entries()) {
                appender.appendVarchar(text(row[i], column))
            }
            appender.endRow()
        }
        appender.closeSync()
        const casts = columns.map(
            (column, i) => `cast(${names[i]} as ${duckType(column)}) as ${names[i]}`
        )
        await db.run(`copy (select ${casts.join(", ")} from mart) to '${destination}' (format parquet)`)
    } finally {
        db.closeSync()
    }
    return { rows: rows.length, pages }
}

/** The page's numbers from the export at `source`. */
export async function readPayments(source: string, s3?: S3): Promise<PaymentsSummary> {
    const db = await connect(s3)
    try {
        const read = async (sql: string) => (await db.runAndReadAll(sql)).getRowObjectsJson()
        // the `*` makes DuckDB list the bucket: a plain s3 path counts as found whether it is there or not
        if ((await read(`select file from glob('${source}*')`)).length === 0) {
            throw new Error(`no export at ${source}: run \`export\` before \`build\``)
        }
        const from = `from read_parquet('${source}')`
        const [total] = await read(
            `select strftime(max(payment_date), '%Y-%m-%d') as "lastLogicalDate",
                sum(payment_count)::varchar as "totalPayments",
                sum(amount_eur)::varchar as "totalAmountEur"
            ${from}`
        )
        const rows = await read(
            `select strftime(payment_date, '%Y-%m-%d') as "paymentDate",
                risk_category as "riskCategory",
                payment_count::varchar as "paymentCount",
                amount_eur::varchar as "amountEur"
            ${from} order by payment_date, risk_category`
        )
        return { ...(total as Omit<PaymentsSummary, "rows">), rows: rows as PaymentsRow[] }
    } finally {
        db.closeSync()
    }
}
