import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { applyCobaltSecurity, configureBuilds } from './apply-cobalt-security.mjs';

test('configure native dependencies on new and previously incomplete installs', () => {
  for (const input of ['packages:\n  - api\n',
    'allowBuilds:\n  ffmpeg-static: set this to true or false\n  other: false\nnext: true\n']) {
    const updated = configureBuilds(input);
    assert.match(updated, /ffmpeg-static: true/);
    assert.match(updated, /isolated-vm: true/);
    assert.equal(configureBuilds(updated), updated);
    if (input.includes('other')) assert.match(updated, /other: false/);
  }
  assert.match(configureBuilds('allowBuilds:\n  ffmpeg-static: false\n'), /ffmpeg-static: false/);
});

test('dependency patch is repeatable and preserves unrelated local settings', () => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'cobalt-patch-test-'));
  const target = path.join(temporary, 'checkout');
  fs.mkdirSync(target);
  const git = args => execFileSync('git', ['-c', 'core.fsmonitor=false', '-C', target, ...args], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
  try {
    git(['init']);
    git(['config', 'user.name', 'Fixture']);
    git(['config', 'user.email', 'fixture@example.test']);
    const metadata = path.join(target, 'package.json');
    const workspace = path.join(target, 'pnpm-workspace.yaml');
    fs.writeFileSync(metadata, '{"version":"1.0.0"}\n');
    const packages = 'packages:\r\n    - "api"\r\n    - "web"\r\n    - "packages/*"\r\n';
    fs.writeFileSync(workspace, packages);
    git(['add', '.']); git(['commit', '-m', 'Synthetic fixture']);
    fs.writeFileSync(metadata, '{"version":"1.0.1"}\n');
    const patch = path.join(temporary, 'security.patch');
    fs.writeFileSync(patch, git(['diff', '--', 'package.json']));
    fs.writeFileSync(metadata, '{"version":"1.0.0"}\n');
    fs.writeFileSync(path.join(temporary, 'cobalt-security-overrides.json'), JSON.stringify({ 'cookie@0.6': '^0.7.0' }));
    fs.appendFileSync(workspace, '\nallowBuilds:\n    esbuild: false\n');
    const lock = path.join(target, 'pnpm-lock.yaml');
    fs.mkdirSync(path.join(temporary, 'cobalt-api'));
    fs.writeFileSync(path.join(temporary, 'cobalt-api', 'pnpm-lock.yaml'), 'reviewed\n');
    fs.writeFileSync(lock, 'custom lock\n');
    const original = fs.readFileSync(workspace, 'utf8');
    assert.throws(() => applyCobaltSecurity(target, patch), /pnpm-lock.yaml/);
    assert.equal(fs.readFileSync(lock, 'utf8'), 'custom lock\n');
    assert.equal(fs.readFileSync(workspace, 'utf8'), original);
    assert.equal(JSON.parse(fs.readFileSync(metadata)).version, '1.0.0');
    fs.writeFileSync(lock, 'reviewed\r\n');
    fs.writeFileSync(workspace, original.replace('"web"', '"custom"'));
    assert.throws(() => applyCobaltSecurity(target, patch), /workspace/);
    assert.equal(JSON.parse(fs.readFileSync(metadata)).version, '1.0.0');
    fs.writeFileSync(workspace, original);
    assert.equal(applyCobaltSecurity(target, patch), true);
    assert.equal(JSON.parse(fs.readFileSync(metadata)).version, '1.0.1');
    const configured = fs.readFileSync(workspace, 'utf8');
    assert.match(configured, /^packages:\n  - api\n  - packages\/version-info\n/);
    assert.doesNotMatch(configured, /"web"/);
    assert.ok(configured.includes('esbuild: false'));
    assert.equal(applyCobaltSecurity(target, patch), false);
    fs.appendFileSync(workspace, '    custom: true\n');
    assert.throws(() => applyCobaltSecurity(target, patch), /overrides/);
    fs.writeFileSync(workspace, configured.replaceAll('\n', '\r\n'));
    assert.equal(applyCobaltSecurity(target, patch), false);
    fs.writeFileSync(metadata, '{"version":"unexpected-local-edit"}\n');
    assert.throws(() => applyCobaltSecurity(target, patch), /unexpected local dependency changes/);
    assert.equal(JSON.parse(fs.readFileSync(metadata)).version, 'unexpected-local-edit');
  } finally {
    const parent = path.resolve(os.tmpdir()) + path.sep;
    if (!path.resolve(temporary).startsWith(parent)) throw new Error('Unsafe test cleanup path');
    fs.rmSync(temporary, { recursive: true, force: true });
  }
});
