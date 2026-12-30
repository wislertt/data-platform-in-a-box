import { EXPORT_NAME, exportPayments } from "../src/payments.ts"
import { s3FromEnv } from "../src/s3.ts"

const { TRINO_URL, EXP_BUCKET } = process.env
if (!TRINO_URL || !EXP_BUCKET) {
    throw new Error("TRINO_URL and EXP_BUCKET must be set")
}
const destination = `s3://${EXP_BUCKET}/${EXPORT_NAME}`
try {
    const { rows, pages } = await exportPayments(TRINO_URL, destination, s3FromEnv())
    console.log(
        `exported ${rows} rows of mart.payment_daily, in ${pages} result pages, to ${destination}`
    )
} catch (error) {
    console.error(`export-payments failed: ${(error as Error).message}`)
    process.exitCode = 1
}
