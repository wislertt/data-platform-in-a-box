import { DuckDBInstance, type DuckDBConnection } from "@duckdb/node-api"

/** How a job reaches the object store: the caller hands it the endpoint, and the keys come as AWS variables. */
export type S3 = { endpoint: string; keyId: string; secret: string; region: string }

function required(name: string): string {
    const value = process.env[name]
    if (!value) {
        throw new Error(`${name} is not set`)
    }
    return value
}

export function s3FromEnv(): S3 {
    return {
        endpoint: required("S3_ENDPOINT"),
        keyId: required("AWS_ACCESS_KEY_ID"),
        secret: required("AWS_SECRET_ACCESS_KEY"),
        region: required("AWS_REGION"),
    }
}

function literal(value: string): string {
    return `'${value.replaceAll("'", "''")}'`
}

/** A DuckDB connection; with `s3` it also reads and writes `s3://` paths on that store. */
export async function connect(s3?: S3): Promise<DuckDBConnection> {
    const connection = await (await DuckDBInstance.create(":memory:")).connect()
    if (!s3) {
        return connection
    }
    const url = new URL(s3.endpoint)
    await connection.run(
        `create secret store (
            type s3,
            key_id ${literal(s3.keyId)},
            secret ${literal(s3.secret)},
            region ${literal(s3.region)},
            endpoint ${literal(url.host)},
            url_style 'path',
            use_ssl ${url.protocol === "https:"}
        )`
    )
    return connection
}
