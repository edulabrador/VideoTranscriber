import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
import { createHash, randomUUID } from 'node:crypto';
import fs from 'node:fs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const patch = path.join(root, 'scripts', 'cobalt-security.patch');

// When updating the API lock, add the outgoing lock's LF-normalized SHA-256
// here so existing installations can upgrade without accepting arbitrary edits.
const legacyLocks = new Set([
  // Upstream at cobalt-ref.txt, then the previous full-workspace patch.
  '26a3621beb2a18611e27d2a652c1ed39da703e005168111a1958fe4c86c18d46',
  '80c05d0d76b6e7fc3a139fb9bdac8f3912361c12b467f30013c00d40190d3737',
]);
const readText = file => fs.readFileSync(file, 'utf8').replaceAll('\r\n', '\n');

function replaceFile(file, content) {
  const temporary = `${file}.${randomUUID()}.tmp`;
  try {
    fs.writeFileSync(temporary, content, { flag: 'wx' });
    fs.renameSync(temporary, file);
  } finally { if (fs.existsSync(temporary)) fs.unlinkSync(temporary); }
}

// The standalone Cobalt web app and SDK are not used by VideoTranscriber.
function apiWorkspace(source) {
  const groups = source.match(/^packages:\n(?:[ \t]+[^\n]*\n?)*/gm) ?? [];
  const api = 'packages:\n  - api\n  - packages/version-info\n';
  const prior = 'packages:\n  - "api"\n  - "web"\n  - "packages/*"\n';
  if (groups.length !== 1 || ![api, prior].includes(groups[0].replace(/^ +-/gm, '  -').trimEnd() + '\n')) {
    throw new Error('Cobalt has unexpected local dependency changes in its workspace. No files were overwritten.');
  }
  return source.replace(groups[0], api);
}

// pnpm 11 writes placeholders on a first install. Only the API's native
// dependencies need to build. Keep explicit local choices (including false).
export function configureBuilds(source) {
  const builds = {
    'ffmpeg-static': true, 'isolated-vm': true,
    esbuild: false, 'svelte-preprocess': false, 'syscall-napi': false,
  };
  if (!/^allowBuilds:/m.test(source)) source += '\nallowBuilds:\n';
  return source.replace(/^allowBuilds:[ \t]*\r?\n((?:[ \t]+[^\n]*\n?)*)/m, (_, body) => {
    const indent = body.match(/^([ \t]+)/)?.[1] || '  ';
    let updated = body.trimEnd();
    for (const [name, allowed] of Object.entries(builds)) {
      const key = new RegExp(`^([ \\t]+['"]?${name}['"]?:)[ \\t]*(.*)$`, 'm');
      if (!key.test(updated)) updated += `\n${indent}${name}: ${allowed}`;
      else updated = updated.replace(key, (line, prefix, value) =>
        value.trim() === 'set this to true or false' ? `${prefix} ${allowed}` : line);
    }
    return 'allowBuilds:\n' + updated.replace(/^\n/, '') + '\n';
  });
}

/** Apply only a reviewed dependency patch. Unexpected local edits fail before any write. */
export function applyCobaltSecurity(directory, patchFile = patch) {
  const overrides = JSON.parse(fs.readFileSync(path.join(path.dirname(patchFile), 'cobalt-security-overrides.json'), 'utf8'));
  const expected = 'overrides:\n' + Object.entries(overrides)
    .map(([key, value]) => `    ${key}: ${JSON.stringify(value)}`).join('\n');
  const workspace = path.join(directory, 'pnpm-workspace.yaml');
  const original = readText(workspace);
  const current = original.match(/^overrides:[^\n]*(?:\n[ \t]+[^\n]*)*/gm) ?? [];
  if (current.length > 1 || (current.length && current[0].trimEnd() !== expected)) {
    throw new Error('Cobalt has unexpected local dependency changes in its overrides. No files were overwritten.');
  }
  let configured = configureBuilds(apiWorkspace(original));
  if (!current.length) configured += `\n# Reviewed VideoTranscriber dependency overrides\n${expected}\n`;
  const lock = path.join(directory, 'pnpm-lock.yaml');
  const installed = readText(lock);
  const reviewed = readText(path.join(path.dirname(patchFile), 'cobalt-api', 'pnpm-lock.yaml'));
  if (installed !== reviewed && !legacyLocks.has(createHash('sha256').update(installed).digest('hex'))) {
    throw new Error('Cobalt has unexpected local dependency changes in pnpm-lock.yaml. No files were overwritten.');
  }
  const git = args => spawnSync('git', ['-C', directory, 'apply', '--ignore-space-change', ...args, patchFile], { encoding: 'utf8', windowsHide: true });
  const alreadyPatched = git(['--reverse', '--check']).status === 0;
  if (alreadyPatched && configured === original && installed === reviewed) return false;
  if (!alreadyPatched && git(['--check']).status !== 0) {
    throw new Error('Cobalt has unexpected local dependency changes. Review them before applying scripts/cobalt-security.patch. No files were overwritten.');
  }
  if (!alreadyPatched && git([]).status !== 0) throw new Error('Could not apply the reviewed Cobalt dependency patch.');
  if (installed !== reviewed) replaceFile(lock, reviewed);
  if (configured !== original) replaceFile(workspace, configured);
  return true;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const changed = applyCobaltSecurity(path.join(root, 'services', 'cobalt'));
    console.log(changed ? 'Applied reviewed Cobalt dependency fixes.' : 'Cobalt dependency fixes already present.');
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
