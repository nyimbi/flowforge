# Accessibility pass: modeller

Command:

```
cd js/flowforge-host-test
pnpm exec playwright test e2e/modeller-axe.spec.ts --reporter=line
```

Result:

```
[WebServer] $ vite --config vite.config.ts
Running 1 test using 1 worker
[1/1] e2e/modeller-axe.spec.ts:4:1 › designer has no serious or critical axe violations
  1 passed (1.8s)
```

The spec runs axe on the mounted designer and asserts zero violations of
impact `serious` or `critical`. The manual screen-reader rows in
`SCREEN_READER_PASS.md` remain unrun for a human pass.
