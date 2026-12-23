DROP TABLE entry_details;
--> statement-breakpoint
DROP TABLE entries;
--> statement-breakpoint
CREATE TABLE samples (
  ts INTEGER PRIMARY KEY,
  used INTEGER NOT NULL,
  remaining INTEGER NOT NULL,
  reset_label TEXT NOT NULL
);
