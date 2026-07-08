/**
 * gen.ts — Generate TypeScript types from the flowforge JSON schemas.
 * Run: pnpm gen
 * Check drift without writing: pnpm gen:check
 */
import { compile } from "json-schema-to-typescript";
import { existsSync, readFileSync, writeFileSync, mkdirSync } from "fs";
import { resolve, dirname } from "path";
import { fileURLToPath } from "url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const args = new Set(process.argv.slice(2));
const checkOnly = args.delete("--check");
if (args.size > 0) {
  console.error(`Unknown argument(s): ${Array.from(args).join(", ")}`);
  process.exit(2);
}

function resolvePath(value: string | undefined, fallback: string): string {
  return value ? resolve(value) : fallback;
}

const schemaDir = resolvePath(
  process.env.FLOWFORGE_TYPES_SCHEMA_DIR,
  resolve(__dirname, "../../../python/flowforge-core/src/flowforge/dsl/schema")
);
const outDir = resolvePath(
  process.env.FLOWFORGE_TYPES_OUT_DIR,
  resolve(__dirname, "../src")
);

if (!checkOnly) {
  mkdirSync(outDir, { recursive: true });
}

interface SchemaTarget {
  schemaFile: string;
  outFile: string;
  bannerComment: string;
}

interface RenderedTarget {
  outFile: string;
  ts: string;
}

const targets: SchemaTarget[] = [
  {
    schemaFile: "workflow_def.schema.json",
    outFile: "workflow_def.ts",
    bannerComment:
      "// Generated from workflow_def.schema.json — do not edit by hand.\n// Run `pnpm gen` to regenerate.",
  },
  {
    schemaFile: "form_spec.schema.json",
    outFile: "form_spec.ts",
    bannerComment:
      "// Generated from form_spec.schema.json — do not edit by hand.\n// Run `pnpm gen` to regenerate.",
  },
  {
    schemaFile: "jtbd-1.0.schema.json",
    outFile: "jtbd.ts",
    bannerComment:
      "// Generated from jtbd-1.0.schema.json — do not edit by hand.\n// Run `pnpm gen` to regenerate.",
  },
];

async function renderTarget({
  schemaFile,
  outFile,
  bannerComment,
}: SchemaTarget): Promise<RenderedTarget> {
  const schemaPath = resolve(schemaDir, schemaFile);
  const schema = JSON.parse(readFileSync(schemaPath, "utf-8"));

  const ts = await compile(schema, schema.title ?? outFile, {
    bannerComment,
    additionalProperties: false,
    unknownAny: true,
    enableConstEnums: true,
    strictIndexSignatures: false,
    style: {
      singleQuote: false,
      semi: true,
    },
  });

  return { outFile, ts };
}

const generated: RenderedTarget[] = [];
for (const target of targets) {
  generated.push(await renderTarget(target));
}

if (checkOnly) {
  const drifted: string[] = [];
  for (const { outFile, ts } of generated) {
    const outPath = resolve(outDir, outFile);
    const current = existsSync(outPath) ? readFileSync(outPath, "utf-8") : "";
    if (current !== ts) {
      drifted.push(outFile);
    }
  }
  if (drifted.length > 0) {
    console.error("Generated TypeScript schema types are out of date:");
    for (const outFile of drifted) {
      console.error(`  - ${outFile}`);
    }
    console.error("Run `pnpm --filter @flowforge/types gen` and commit the result.");
    process.exit(1);
  }
  console.log("Generated TypeScript schema types are up to date.");
} else {
  for (const { outFile, ts } of generated) {
    const outPath = resolve(outDir, outFile);
    writeFileSync(outPath, ts);
    console.log(`Generated ${outFile}`);
  }
  console.log("Type generation complete.");
}
