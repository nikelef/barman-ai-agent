import pg from "pg";
import { attachDatabasePool } from "@neon/functions";
import { parseTriggerDelivery } from "@neon/functions/triggers";
import { runScheduledDiscovery } from "./scheduler.mjs";

const pool = new pg.Pool({connectionString: process.env.DATABASE_URL, max: 2, connectionTimeoutMillis: 10000, idleTimeoutMillis: 1000});
attachDatabasePool(pool);

export default {
  async fetch(request) {
    if (request.method !== "POST") return new Response("Method not allowed", {status: 405});
    const path = new URL(request.url).pathname;
    if (path === "/tick") {
      const delivery = await parseTriggerDelivery(request);
      if (!delivery.ok || delivery.invocation.type !== "schedule") return new Response("Unauthorized", {status: 401});
    } else return new Response("Not found", {status: 404});
    try {
      return Response.json(await runScheduledDiscovery(pool, {baseUrl: process.env.BARMAN_CLOUD_URL,
        dryRun: process.env.BARMAN_SCHEDULER_DRY_RUN === "true"}));
    } catch {
      return Response.json({status: "retry_next_tick", pc_required: false}, {status: 503});
    }
  }
};
