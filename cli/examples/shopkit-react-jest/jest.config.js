// The usual Jest setup for React components: ts-jest compiles TypeScript and JSX, and the tests run in jsdom.
module.exports = {
  preset: "ts-jest",
  testEnvironment: "jsdom",
  roots: ["<rootDir>/tests"],
};
