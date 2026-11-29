'use strict';

const { beforeAll: registerBeforeAll, jest: jestGlobals } = require('@jest/globals');
const executionStarted = jestGlobals.requireActual('./events.cjs').execution;

registerBeforeAll(() => {
  executionStarted();
});
