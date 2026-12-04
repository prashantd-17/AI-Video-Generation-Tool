#!/usr/bin/env node
const port = process.env.PORT || 4100;
const res = await fetch(`http://127.0.0.1:${port}/api/health`);
if (!res.ok) process.exit(1);
console.log(JSON.stringify(await res.json(), null, 2));
