"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");

const {
  MIN_NODE_MAJOR,
  parseNodeMajor,
  nodeVersionSupported,
  nodeVersionGuidance,
  isRootOnUnix,
} = require("../bin/node-check");

test("parseNodeMajor handles v-prefixed and bare versions", () => {
  assert.equal(parseNodeMajor("v16.13.1"), 16);
  assert.equal(parseNodeMajor("18.0.0"), 18);
  assert.equal(parseNodeMajor("v20.11.1"), 20);
  assert.equal(parseNodeMajor(""), 0);
  assert.equal(parseNodeMajor("not-a-version"), 0);
});

test("Node 16 from the macOS EBADENGINE report is rejected", () => {
  assert.equal(MIN_NODE_MAJOR, 18);
  assert.equal(nodeVersionSupported("16.13.1"), false);
  assert.equal(nodeVersionSupported("v16.13.1"), false);
  assert.equal(nodeVersionSupported("17.9.1"), false);
});

test("Node 18 and newer are accepted", () => {
  assert.equal(nodeVersionSupported("18.0.0"), true);
  assert.equal(nodeVersionSupported("v18.20.4"), true);
  assert.equal(nodeVersionSupported("20.11.1"), true);
  assert.equal(nodeVersionSupported("24.18.1"), true);
});

test("guidance is actionable and warns against sudo installs", () => {
  const text = nodeVersionGuidance("16.13.1");
  assert.match(text, /v16\.13\.1/);
  assert.match(text, /18/);
  assert.match(text, /nvm install 18/);
  assert.match(text, /brew install node/);
  assert.match(text, /不要使用 sudo/);
});

test("isRootOnUnix only flags uid 0 on non-Windows platforms", () => {
  assert.equal(isRootOnUnix("darwin", () => 0), true);
  assert.equal(isRootOnUnix("darwin", () => 501), false);
  assert.equal(isRootOnUnix("linux", () => 0), true);
  assert.equal(isRootOnUnix("win32", () => 0), false);
  assert.equal(isRootOnUnix("darwin", undefined), false);
});
