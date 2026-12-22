// What the reader bundle (repomap-reader.mjs) exports: the TypeScript source reader, for a whole package and for
// single files. It is a bundle of its own because it carries the TypeScript compiler (about 9 MB), which test
// processes never need to load.
export { extractStatic, readSources } from "./static.mjs";
