// Drizzle schema for this space.
//
// One table: `samples`, the GitHub REST core-quota readings previously
// imported from an external collector's log. Nothing reads or writes
// this table anymore: the quota view is served live from the
// gitmonitor payload (see actions.ts), and the old stored-samples
// fallback was retired with the rest of the pre-payload path. The
// table is kept only so the historical rows stay put.

import { integer, sqliteTable, text } from "drizzle-orm/sqlite-core";

export const samples = sqliteTable("samples", {
  // Sample moment, epoch milliseconds (the log's JST wall-clock string
  // converted at import). Unique: re-importing the same log line is a
  // no-op, so refreshes are idempotent.
  ts: integer("ts").primaryKey(),
  // REST core quota used / remaining at that moment (pool limit 5000/h).
  used: integer("used").notNull(),
  remaining: integer("remaining").notNull(),
  // The pool's next reset moment as the log carried it ("HH:MM", JST).
  resetLabel: text("reset_label").notNull(),
});
