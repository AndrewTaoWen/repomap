// What the bundle (repomap-js.mjs) exports: the recorder that runs in test processes and the rewriter that calls it.
// Runner adapters import these from the bundle, so a user's project needs no npm packages of ours.
export { GLOBAL, instrument } from "./instrument.mjs";
export { Recorder, mergeOutputs } from "./recorder.mjs";
export { repomapPlugin, vitestTestId } from "./vitest.mjs";
export { createRecordingTransformer, jestGlobalSetup, jestGlobalTeardown, jestTestId, recordingEnvironment } from "./jest.mjs";
export { loadHook, nodeTestId, nodeTestReporter, recordNodeTests, registerLoadHook } from "./node-test.mjs";
export { mochaRecordingHooks, mochaTestId } from "./mocha.mjs";
export { PROGRAM, recordProgram } from "./trace.mjs";
export { installReactHook } from "./react.mjs";
export { recordUserActionsFromProject } from "./testing-library.mjs";
