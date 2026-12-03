#!/usr/bin/env node
const port = process.env.PORT || 4100;
const url = `http://127.0.0.1:${port}/api/health`;
try {
  const res = await fetch(url);
  if (!res.ok) process.exit(1);
  const data = await res.json();
  console.log(JSON.stringify(data, null, 2));
  process.exit(0);
} catch (err) {
  console.error('Healthcheck failed:', err instanceof Error ? err.message : err);
  process.exit(1);
}
