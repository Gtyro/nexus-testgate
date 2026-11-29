'use strict';

const { appendFileSync, openSync, closeSync } = require('node:fs');
const { join } = require('node:path');
const { randomUUID } = require('node:crypto');

const now = () => Number(process.hrtime.bigint()) / 1e9;
let testsDone = false;
let sessionDone = false;

function emit(event, fields = {}) {
  const identity = process.env.TESTGATE_ACTIVE_SESSION;
  appendFileSync(join(process.env.TESTGATE_TIMING_DIR, identity + '.jsonl'), JSON.stringify({
    schema: 1, run_id: process.env.TESTGATE_TIMING_RUN, session_id: identity,
    event, time: now(), ...fields,
  }) + '\n');
}

function start(framework, version) {
  process.env.TESTGATE_ACTIVE_SESSION = randomUUID().replaceAll('-', '');
  emit('session_started', {
    framework, pid: process.pid,
    metadata: { version, runtime: process.version, executable: process.execPath,
      argv: globalThis.__testgateOriginalArgv || process.argv, cwd: process.cwd() },
  });
  process.on('exit', () => {
    if (testsDone && !sessionDone) finishSession();
    emit('process_exiting');
  });
}

function finishTests(counts = {}) {
  if (testsDone) return;
  testsDone = true;
  emit('tests_finished', { counts });
}

function finishSession() {
  if (sessionDone) return;
  sessionDone = true;
  emit('session_finished');
}

function execution() {
  const lock = join(process.env.TESTGATE_TIMING_DIR, process.env.TESTGATE_ACTIVE_SESSION + '.execution');
  try { closeSync(openSync(lock, 'wx')); } catch (error) {
    if (error.code === 'EEXIST') return;
    throw error;
  }
  emit('execution_started');
}

module.exports = { emit, start, execution, finishTests, finishSession };
