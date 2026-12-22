import { spawnSync } from "node:child_process";
import { writeFileSync } from "node:fs";

const MAX_TEST_BYTES = 131072;
const mode = process.argv[2];

const FILE_BY_MODE = {
  javascript: "/workspace/regression.test.js",
  typescript: "/workspace/regression.test.ts",
};

const targetFile = FILE_BY_MODE[mode];
if (!targetFile) {
  process.stderr.write("Unsupported runner mode.\n");
  process.exit(2);
}

const chunks = [];
let total = 0;

process.stdin.on("data", (chunk) => {
  total += chunk.length;
  if (total > MAX_TEST_BYTES) {
    process.stderr.write("Test code exceeds maximum allowed payload size.\n");
    process.exit(2);
  }
  chunks.push(chunk);
});

process.stdin.on("end", () => {
  const payload = Buffer.concat(chunks);
  if (payload.length === 0) {
    process.stderr.write("No test code received on stdin.\n");
    process.exit(2);
  }

  writeFileSync(targetFile, payload);

  const result = spawnSync(
    "/opt/runner/node_modules/.bin/jest",
    [
      "--config",
      "/opt/runner/jest.config.cjs",
      "--runInBand",
      "--no-cache",
      "--no-watchman",
      "--ci",
      targetFile,
    ],
    {
      cwd: "/workspace",
      stdio: "inherit",
      env: {
        PATH: "/usr/local/bin:/usr/bin:/bin",
        HOME: "/tmp",
        NODE_ENV: "test",
        NODE_PATH: "/opt/runner/node_modules",
      },
    },
  );

  if (result.error) {
    process.stderr.write(`Jest runner failed: ${result.error.message}\n`);
    process.exit(125);
  }
  process.exit(result.status ?? 1);
});
