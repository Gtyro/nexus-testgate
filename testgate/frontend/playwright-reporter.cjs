'use strict';

const executionStarted = require('./phase.cjs');
const events = require('./events.cjs');

module.exports = class TimingReporter {
  onBegin(config, suite) {
    this.suite = suite;
    this.attempts = 0;
  }
  onTestBegin() {
    executionStarted();
  }

  onTestEnd() { this.attempts++; }

  onEnd() {
    const tests = this.suite.allTests();
    events.finishTests({ selected: tests.length, attempts: this.attempts,
      completed: tests.filter(test => test.results.length).length,
      skipped: tests.filter(test => test.results.at(-1)?.status === 'skipped').length,
    });
  }

  onExit() { events.finishSession(); }

  printsToStdio() {
    return false;
  }
};
