# PostgreSQL row security policies

- URL: https://www.postgresql.org/docs/current/ddl-rowsecurity.html
- Fetched: 2026-12-07
- Claim: RLS policies apply per row before user-supplied conditions; tenant GUCs must be set connection-locally to avoid leakage across pooled connections.
- Excerpt: "In addition to the SQL-standard privilege system available through GRANT, tables can have row security policies... policy expressions are applied before user-supplied conditions."
