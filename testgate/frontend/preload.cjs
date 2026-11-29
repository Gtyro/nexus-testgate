'use strict';

// NODE_OPTIONS reaches framework CLIs launched by make/npm/shell as well as Node.
// Unrelated Node processes and framework workers keep their normal entry point.
const { realpathSync } = require('node:fs');
const { join } = require('node:path');
const Module = require('node:module');
const { pathToFileURL } = require('node:url');
const { isMainThread } = require('node:worker_threads');

if (!isMainThread) return;

const enabled = JSON.parse(process.env.TESTGATE_TIMING_ADAPTERS || '[]');
let entry;
try { entry = realpathSync(process.argv[1]).replaceAll('\\', '/'); } catch { return; }
const suffixes = {
  vitest: ['/vitest/vitest.mjs'],
  jest: ['/jest/bin/jest.js', '/jest-cli/bin/jest.js'],
  playwright: ['/@playwright/test/cli.js', '/playwright/cli.js'],
};
const framework = enabled.find(name => suffixes[name]?.some(suffix => entry.endsWith(suffix)));
if (framework) {
  if (typeof Module.register !== 'function') {
    throw new Error('Testgate frontend timing requires Node 18.19+ or 20.6+');
  }
  globalThis.__testgateOriginalArgv = [...process.argv];
  const args = process.argv.slice(2);
  const subcommand = { vitest: 'run', playwright: 'test' }[framework];
  if (subcommand && args.shift() !== subcommand) {
    throw new Error(`Testgate timing requires '${framework} ${subcommand}'`);
  }
  for (const arg of args) {
    const [option, value] = arg.split('=');
    if ((['--watch', '--watchAll', '--watch-all', '--ui', '--ui-host', '--ui-port', '--debug'].includes(option)
      || (framework === 'vitest' && option === '-w')) && value !== 'false') {
      throw new Error('Testgate timing requires a single non-interactive run');
    }
    if (['--list', '--listTests', '--showConfig', '--help', '--version', '-h', '-v'].includes(option)) {
      throw new Error('Testgate timing requires executing tests');
    }
  }
  const wrapper = join(__dirname, 'run.cjs');
  process.argv = [process.execPath, wrapper, framework, ...args];
  // Node snapshots the main entry before preloads. Route that entry explicitly
  // for both CJS and ESM; changing argv alone would run the original CLI twice.
  const load = Module._load;
  Module._load = function(request, parent, isMain) {
    if (isMain) return load.call(this, wrapper, parent, true);
    return load.call(this, request, parent, isMain);
  };
  if (entry.endsWith('.mjs')) {
    Module.register(pathToFileURL(join(__dirname, 'loader.mjs')), {
      data: { entry: pathToFileURL(entry).href, wrapper: pathToFileURL(wrapper).href },
    });
  }
}
