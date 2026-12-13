// Offline checks for the installed OpenCode 1.x hook contract.
import assert from "node:assert/strict"
import {cpSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync} from "node:fs"
import {tmpdir} from "node:os"
import {dirname, join, resolve} from "node:path"
import {fileURLToPath} from "node:url"
import guard from "../.opencode/plugins/guard-writes.js"
import evidence from "../.opencode/plugins/evidence-gate.js"

const root = dirname(dirname(fileURLToPath(import.meta.url)))
const tempRoot = realpathSync(tmpdir())
const scratch = mkdtempSync(join(tempRoot, "qa-harness-hook-"))
const outcomes = []
const record = async (label, action) => {
  await action()
  outcomes.push(label)
  console.log("PASS", label)
}

try {
  for (const path of ["checks", "docs/test-rules.md", "tests/cart.py", "opencode.json"]) {
    cpSync(join(root, path), join(scratch, path), {recursive: true})
  }
  mkdirSync(join(scratch, "evidence"))
  const before = (await guard.server({directory: scratch}))["tool.execute.before"]
  const check = (tool, args) => before({tool}, {args})
  await record("guard allows scenario output", () => check("write", {filePath: "checks/example.yaml"}))
  await record("guard allows named generated test", () =>
    check("apply_patch", {patchText: "*** Add File: tests/test_ui_opencode.py\n+# Test"}))
  await record("guard blocks out-of-project edit", () =>
    assert.rejects(check("edit", {filePath: "../example.txt"}), /SITE-001/))
  await record("guard blocks protected evidence", () =>
    assert.rejects(check("write", {filePath: "evidence/run.json"}), /SITE-001/))
  await record("guard checks patch move destination", () => assert.rejects(check("apply_patch", {
    patchText: "*** Update File: docs/example.md\n*** Move to: .opencode/example.md",
  }), /SITE-001/))
  await record("guard allows configured shell command", () =>
    check("bash", {command: "python tests/cart.py lint"}))
  await record("guard blocks unlisted shell command", () =>
    assert.rejects(check("bash", {command: "echo example"}), /SITE-001/))

  const hooks = await evidence.server({directory: scratch})
  const args = {command: "python tests/cart.py live"}
  const input = {tool: "bash", callID: "offline-fixture"}
  const begin = () => hooks["tool.execute.before"](input, {args})
  const finish = (output) => hooks["tool.execute.after"]({...input, args}, output)
  const success = () => ({metadata: {exit: 0}, output: ""})
  const file = join(scratch, "evidence/run.json")
  const save = data => writeFileSync(file, JSON.stringify(data))
  await record("gate blocks missing evidence", async () => {
    await begin()
    await assert.rejects(finish(success()), /EVID-001/)
  })
  await record("gate blocks failing live command", async () => {
    await begin()
    await assert.rejects(finish({metadata: {exit: 1}, output: ""}), /EVID-001/)
  })
  await record("gate blocks earlier evidence", async () => {
    await begin()
    save({started: 1, finished: 2, steps: []})
    await assert.rejects(finish(success()), /EVID-001/)
  })
  await record("gate blocks partial evidence", async () => {
    await begin()
    const now = Date.now() / 1000
    save({started: now, finished: now, steps: []})
    await assert.rejects(finish(success()), /неполный прогон/)
  })
  await record("gate verifies complete TEST FIXTURE with Python checker", async () => {
    // Rewrite times in the temporary fixture only. This never represents a live site run.
    const sample = JSON.parse(readFileSync(join(root, "report/run.json"), "utf8"))
    await begin()
    sample.started = sample.finished = sample.catalog_snapshot.received = Date.now() / 1000
    save(sample)
    const result = success()
    await finish(result)
    assert.match(result.output, /7\/7/)
  })
  mkdirSync(join(root, "evidence"), {recursive: true})
  writeFileSync(join(root, "evidence/plugin-smoke.json"), JSON.stringify({
    finished: new Date().toISOString(), result: "PASS", mode: "offline hook checks with temporary fixture",
    checks: outcomes,
  }, null, 2) + "\n")
} finally {
  if (dirname(realpathSync(scratch)) === tempRoot && resolve(scratch) === realpathSync(scratch)) {
    rmSync(scratch, {recursive: true, force: true})
  }
}
