# Termux (Android) Setup Instructions

1. Update packages and install Node.js, FFmpeg, and build tools:
   ```bash
   pkg update && pkg upgrade -y
   pkg install -y nodejs-lts ffmpeg python clang make git
   npm install -g pnpm
   ```
2. Extract `movie-recap-studio` and install dependencies:
   ```bash
   cd movie-recap-studio
   pnpm install
   pnpm setup
   ```
3. In `.env`, set `WORKER_CONCURRENCY=1`, `FFMPEG_THREADS=2`, and `DEFAULT_QUALITY_PRESET=fast`.
4. Start the studio:
   ```bash
   pnpm build && pnpm start
   ```
5. Open `http://127.0.0.1:4100` in your Android browser.
