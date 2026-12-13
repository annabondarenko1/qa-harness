import {lstatSync, readFileSync, realpathSync} from "node:fs"
import {dirname, isAbsolute, join, relative, resolve, sep} from "node:path"

const outputDirectories = new Set(["checks", "context", "docs", "fixtures", "results"])
const generatedTests = new Set(["tests/test_smartphone_cart.py", "tests/test_ui_opencode.py"])

function assertWritable(directory, destination) {
  if (typeof destination !== "string" || !destination.trim()) {
    throw Error("SITE-001: не указан путь записи")
  }
  const absolute = resolve(directory, destination)
  const path = relative(directory, absolute).split(sep).join("/")
  const [first, ...rest] = path.split("/")
  const inOutputs = outputDirectories.has(first) && rest.length > 0
  if ((!inOutputs && !generatedTests.has(path)) || isAbsolute(path) || path.includes(":")
      || path.split("/").some(part => part.startsWith("."))) {
    throw Error("SITE-001: запись вне разрешённых выходных файлов")
  }
  // Reject links even if the destination does not exist yet.
  for (let cursor = absolute; relative(directory, cursor); cursor = dirname(cursor)) {
    if (lstatSync(cursor, {throwIfNoEntry: false})?.isSymbolicLink()) {
      throw Error("SITE-001: запись через ссылку запрещена")
    }
  }
}

export default {
  id: "yupe.guard-writes",
  server: async ({directory}) => {
    const root = resolve(directory)
    const config = JSON.parse(readFileSync(join(root, "opencode.json"), "utf8"))
    const commands = Object.entries(config.permission.bash)
      .filter(([command, action]) => !command.includes("*") && ["allow", "ask"].includes(action))
      .map(([command]) => command)
    return {
      "tool.execute.before": async ({tool}, {args}) => {
        if (["shell", "bash"].includes(tool)) {
          const cwd = resolve(root, args.workdir ?? root)
          if (!commands.includes(args.command?.trim()) || realpathSync(cwd) !== realpathSync(root)) {
            throw Error("SITE-001: используйте команду из opencode.json в корне qa-harness")
          }
        } else if (["write", "edit", "multiedit"].includes(tool)) {
          assertWritable(root, args.filePath)
        } else if (tool === "apply_patch") {
          const headers = [...(args.patchText ?? "").matchAll(/^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$/gm)]
          if (!headers.length) throw Error("SITE-001: в патче нет путей для проверки")
          for (const header of headers) assertWritable(root, header[1].trim())
        }
      },
    }
  },
}
