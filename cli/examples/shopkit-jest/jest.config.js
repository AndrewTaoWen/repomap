// Jest compiles the TypeScript with ts-jest, the most common setup for TypeScript projects tested with Jest.
module.exports = {
  preset: "ts-jest",
  testEnvironment: "node",
  roots: ["<rootDir>/tests"],
};
