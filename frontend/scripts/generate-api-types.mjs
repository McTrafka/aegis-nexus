#!/usr/bin/env node
// Использование: node scripts/generate-api-types.mjs [openapi.json] [out.d.ts]
import { readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { openapiToTs } from './openapi-to-ts.mjs';

const input = process.argv[2] ?? 'contract/openapi-v11.1.json';
const output = process.argv[3] ?? 'src/api/schema.d.ts';

const raw = readFileSync(input);
const doc = JSON.parse(raw.toString('utf8'));
writeFileSync(output, openapiToTs(doc));
const sha = createHash('sha256').update(raw).digest('hex');
console.log(`${output} <- ${input} (${doc.info?.version}, sha256 ${sha})`);
