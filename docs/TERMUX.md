# Termux (Android) Setup

```bash
pkg update && pkg upgrade -y
pkg install -y nodejs-lts ffmpeg git
npm install -g pnpm
pnpm install
pnpm run setup
pnpm build && pnpm start
```
Set `WORKER_CONCURRENCY=1`, `FFMPEG_THREADS=2`, and `DEFAULT_QUALITY_PRESET=fast` in `.env`.
