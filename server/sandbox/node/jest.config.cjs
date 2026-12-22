module.exports = {
  rootDir: "/workspace",
  testEnvironment: "node",
  testMatch: ["/workspace/*.test.js", "/workspace/*.test.ts"],
  transform: {
    "^.+\\.ts$": [
      "/opt/runner/node_modules/ts-jest",
      { tsconfig: "/opt/runner/tsconfig.json" },
    ],
  },
  cache: false,
  watchman: false,
};
