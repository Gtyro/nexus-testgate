'use strict';

const { finishTests } = require('./events.cjs');

module.exports = class TimingReporter {
  onRunComplete(contexts, result) {
    finishTests({
      selected: result.numTotalTests,
      completed: result.numPassedTests + result.numFailedTests + result.numPendingTests + result.numTodoTests,
      passed: result.numPassedTests, skipped: result.numPendingTests + result.numTodoTests,
      failed: result.numFailedTests,
    });
  }
};
