import { integer, sqliteTable, text } from "drizzle-orm/sqlite-core";
export const samples = sqliteTable("samples", {
  ts: integer("ts").primaryKey(),
  used: integer("used").notNull(),
  remaining: integer("remaining").notNull(),
  resetLabel: text("reset_label").notNull(),
});
