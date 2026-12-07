# Yjs CRDT

- URLs: https://docs.yjs.dev/ , https://github.com/yjs/yjs/blob/main/INTERNALS.md
- Fetched: 2026-12-07
- Claim: shared types merge concurrent edits without conflicts; the algorithm is YATA; state-vector based sync and updates are the practical SOTA for collaborative authoring.
- Excerpt: "Yjs exposes its internal CRDT model as shared data types that can be manipulated concurrently... changes are automatically distributed to other peers and merged without merge conflicts."
