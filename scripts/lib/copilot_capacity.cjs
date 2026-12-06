"use strict";

const { createRequire } = require("node:module");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");

async function main() {
    const [operation, prefix, cli] = process.argv.slice(2);
    const manifest = join(prefix, "node_modules", "@github", "copilot-sdk", "package.json");
    if (JSON.parse(readFileSync(manifest, "utf8")).version !== "1.0.34") {
        process.exitCode = 2;
        return;
    }
    const localRequire = createRequire(join(prefix, "package.json"));
    const { CopilotClient, RuntimeConnection } = localRequire("@github/copilot-sdk");
    const client = new CopilotClient({
        connection: RuntimeConnection.forStdio({ path: cli }),
        baseDirectory: process.env.COPILOT_HOME,
        useLoggedInUser: true,
        logLevel: "none",
    });
    try {
        await client.start();
        let result;
        if (operation === "models") {
            result = await client.listModels();
        } else if (operation === "quota") {
            result = await client.rpc.account.getQuota({});
        } else {
            throw new Error("Unknown capability query");
        }
        process.stdout.write(JSON.stringify(result));
    } finally {
        await client.stop();
    }
}

main().catch(() => { process.exitCode = 1; });
